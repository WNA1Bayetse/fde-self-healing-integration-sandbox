"""Self-healing ETL pipeline: extract -> normalize -> deduplicate -> sync."""

from __future__ import annotations

import csv
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx

from adapter.dlq import DeadLetterQueue
from adapter.normalizers import (
    NormalizationError,
    is_sentinel,
    normalize_currency_code,
    normalize_id,
    normalize_text,
    parse_currency_cents,
    parse_iso_timestamp,
    parse_positive_int,
)

logger = logging.getLogger("adapter.pipeline")


@dataclass(frozen=True)
class NormalizedLineRow:
    """Validated flat ERP row ready for deduplication and grouping."""

    row_number: int
    order_id: str
    customer_id: str
    occurred_at: str
    currency: str
    stated_total_cents: int | None
    sku: str
    description: str
    quantity: int
    unit_price_cents: int
    raw_row: dict[str, str]

    @property
    def dedup_key(self) -> tuple[str, str, int, int]:
        return (self.order_id, self.sku, self.quantity, self.unit_price_cents)


@dataclass(frozen=True)
class SyncReport:
    """Run summary guaranteeing zero silent drops."""

    total_input_rows: int
    accepted_rows: int
    duplicate_rows: int
    dlq_rows: int
    orders_ingested: int
    orders_already_existed: int
    orders_quarantined: int
    errors_by_code: dict[str, int]
    dlq_path: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _normalize_row(
    row_number: int,
    raw_row: dict[str, str],
    default_currency: str = "USD",
) -> NormalizedLineRow:
    order_id = normalize_id(raw_row.get("order_id"), "order_id")
    customer_id = normalize_id(raw_row.get("customer_id"), "customer_id")
    occurred_at = parse_iso_timestamp(raw_row.get("order_date"), "order_date")
    sku = normalize_id(raw_row.get("sku"), "sku")
    description = normalize_text(raw_row.get("item_name"), "item_name")
    quantity = parse_positive_int(raw_row.get("qty"), "qty")

    row_currency_hint = normalize_currency_code(raw_row.get("currency"))

    unit_price_cents, price_currency = parse_currency_cents(
        raw_row.get("unit_price"),
        field_name="unit_price",
        currency_hint=row_currency_hint,
        default_currency=default_currency,
    )

    stated_total_cents: int | None = None
    raw_total = raw_row.get("total_amount")
    if not is_sentinel(raw_total):
        total_cents, total_currency = parse_currency_cents(
            raw_total,
            field_name="total_amount",
            currency_hint=row_currency_hint or price_currency,
            default_currency=price_currency,
        )
        stated_total_cents = total_cents
        resolved_currency = total_currency
    else:
        resolved_currency = price_currency

    return NormalizedLineRow(
        row_number=row_number,
        order_id=order_id,
        customer_id=customer_id,
        occurred_at=occurred_at,
        currency=resolved_currency,
        stated_total_cents=stated_total_cents,
        sku=sku,
        description=description,
        quantity=quantity,
        unit_price_cents=unit_price_cents,
        raw_row=dict(raw_row),
    )


def _validate_order_group(
    order_id: str,
    rows: list[NormalizedLineRow],
) -> tuple[dict[str, Any] | None, tuple[str, str] | None]:
    """Validate grouped rows and build strict OrderPayload dict."""
    first = rows[0]

    for row in rows[1:]:
        if row.customer_id != first.customer_id:
            return None, (
                "ORDER_CONFLICT",
                f"Conflicting customer_id for order '{order_id}': "
                f"{first.customer_id!r} vs {row.customer_id!r}",
            )
        if row.occurred_at != first.occurred_at:
            return None, (
                "ORDER_CONFLICT",
                f"Conflicting order_date for order '{order_id}': "
                f"{first.occurred_at!r} vs {row.occurred_at!r}",
            )
        if row.currency != first.currency:
            return None, (
                "CURRENCY_MISMATCH",
                f"Conflicting currency for order '{order_id}': "
                f"{first.currency!r} vs {row.currency!r}",
            )

    non_null_totals = {r.stated_total_cents for r in rows if r.stated_total_cents is not None}
    if len(non_null_totals) > 1:
        return None, (
            "TOTAL_MISMATCH",
            f"Conflicting stated total_amount values for order '{order_id}': "
            f"{sorted(non_null_totals)}",
        )

    computed_total = sum(row.quantity * row.unit_price_cents for row in rows)
    if non_null_totals:
        stated_total = next(iter(non_null_totals))
        if stated_total != computed_total:
            return None, (
                "TOTAL_MISMATCH",
                f"Stated total_amount_cents ({stated_total}) does not match "
                f"sum of line items ({computed_total})",
            )
        final_total = stated_total
    else:
        final_total = computed_total

    payload = {
        "order_id": order_id,
        "customer_id": first.customer_id,
        "occurred_at": first.occurred_at,
        "currency": first.currency,
        "total_amount_cents": final_total,
        "line_items": [
            {
                "sku": row.sku,
                "description": row.description,
                "quantity": row.quantity,
                "unit_price_cents": row.unit_price_cents,
            }
            for row in rows
        ],
    }
    return payload, None


def run_pipeline(
    input_csv: Path | str,
    client: httpx.Client,
    *,
    dlq_output_path: Path | str | None = "dead_letter_queue.json",
    default_currency: str = "USD",
) -> SyncReport:
    """Execute extract -> normalize -> deduplicate -> validate -> ingest loop."""
    csv_path = Path(input_csv)
    dlq = DeadLetterQueue(source_file=csv_path.as_posix())

    total_input_rows = 0
    duplicate_rows = 0
    accepted_rows = 0
    orders_ingested = 0
    orders_already_existed = 0
    orders_quarantined = 0

    seen_line_keys: set[tuple[str, str, int, int]] = set()
    grouped_orders: dict[str, list[NormalizedLineRow]] = {}

    # Stage 1 & 2: Extract + Normalize + Row-level Deduplication
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row_number, raw_row in enumerate(reader, start=2):
            total_input_rows += 1
            raw_order_id = (raw_row.get("order_id") or "").strip() or None
            try:
                normalized = _normalize_row(
                    row_number, raw_row, default_currency=default_currency
                )
            except NormalizationError as exc:
                dlq.add(
                    row_number=row_number,
                    order_id=raw_order_id,
                    stage="parse",
                    error_code=exc.error_code,
                    reason=exc.reason,
                    raw_row=raw_row,
                )
                continue

            if normalized.dedup_key in seen_line_keys:
                duplicate_rows += 1
                logger.info(
                    "Duplicate line skipped row=%d order_id=%s sku=%s",
                    row_number,
                    normalized.order_id,
                    normalized.sku,
                )
                continue

            seen_line_keys.add(normalized.dedup_key)
            grouped_orders.setdefault(normalized.order_id, []).append(normalized)

    # Stage 3 & 4: Validate grouped order payloads and sync to Core API
    for order_id, rows in grouped_orders.items():
        payload, validation_error = _validate_order_group(order_id, rows)
        if validation_error is not None or payload is None:
            error_code, reason = validation_error or ("VALIDATION_ERROR", "Invalid order")
            orders_quarantined += 1
            for row in rows:
                dlq.add(
                    row_number=row.row_number,
                    order_id=order_id,
                    stage="validate",
                    error_code=error_code,
                    reason=reason,
                    raw_row=row.raw_row,
                )
            continue

        try:
            response = client.post("/v1/orders", json=payload)
        except httpx.HTTPError as exc:
            orders_quarantined += 1
            for row in rows:
                dlq.add(
                    row_number=row.row_number,
                    order_id=order_id,
                    stage="ingest",
                    error_code="TRANSPORT_ERROR",
                    reason=str(exc),
                    raw_row=row.raw_row,
                )
            continue

        if response.status_code == 201:
            orders_ingested += 1
            accepted_rows += len(rows)
        elif response.status_code == 409:
            orders_already_existed += 1
            duplicate_rows += len(rows)
            logger.info("Order '%s' already ingested (409 Conflict); skipping", order_id)
        else:
            orders_quarantined += 1
            detail = response.text
            for row in rows:
                dlq.add(
                    row_number=row.row_number,
                    order_id=order_id,
                    stage="ingest",
                    error_code=f"API_HTTP_{response.status_code}",
                    reason=detail,
                    raw_row=row.raw_row,
                )

    dlq_rows = len(dlq.entries)
    if accepted_rows + duplicate_rows + dlq_rows != total_input_rows:
        raise RuntimeError(
            "Row accounting invariant violated: "
            f"accepted={accepted_rows} + duplicates={duplicate_rows} + "
            f"dlq={dlq_rows} != total={total_input_rows}"
        )

    written_path: str | None = None
    summary = {
        "total_input_rows": total_input_rows,
        "accepted_rows": accepted_rows,
        "duplicate_rows": duplicate_rows,
        "dlq_rows": dlq_rows,
        "orders_ingested": orders_ingested,
        "orders_already_existed": orders_already_existed,
        "orders_quarantined": orders_quarantined,
        "errors_by_code": dlq.error_counts(),
    }

    if dlq_output_path is not None:
        written_path = str(dlq.write(dlq_output_path, summary))

    return SyncReport(
        total_input_rows=total_input_rows,
        accepted_rows=accepted_rows,
        duplicate_rows=duplicate_rows,
        dlq_rows=dlq_rows,
        orders_ingested=orders_ingested,
        orders_already_existed=orders_already_existed,
        orders_quarantined=orders_quarantined,
        errors_by_code=dlq.error_counts(),
        dlq_path=written_path,
    )
