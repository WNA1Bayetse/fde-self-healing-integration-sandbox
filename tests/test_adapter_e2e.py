"""End-to-end verification tests for the self-healing ETL adapter."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from adapter.pipeline import run_pipeline
from core_api.main import create_app

FIXTURE_CSV = Path("data/legacy_orders.csv")


def test_e2e_sync_legacy_orders_fixture(tmp_path: Path) -> None:
    app = create_app()
    dlq_path = tmp_path / "dead_letter_queue.json"

    with TestClient(app) as client:
        report = run_pipeline(FIXTURE_CSV, client, dlq_output_path=dlq_path)

        # Row-accounting invariant: zero silent drops.
        assert (
            report.accepted_rows + report.duplicate_rows + report.dlq_rows
            == report.total_input_rows
        )
        assert report.total_input_rows == 19
        assert report.orders_ingested == 5
        assert report.accepted_rows == 6
        assert report.duplicate_rows == 2
        assert report.dlq_rows == 11
        assert report.orders_quarantined == 1

        stored_orders = {
            order["order_id"]: order for order in client.get("/v1/orders").json()
        }
        assert set(stored_orders.keys()) == {
            "ORD-1001",
            "ORD-1002",
            "ORD-1003",
            "ORD-1004",
            "ORD-1005",
        }

        # Multi-row order grouped and deduplicated properly.
        ord_1001 = stored_orders["ORD-1001"]
        assert ord_1001["total_amount_cents"] == 125000
        assert len(ord_1001["line_items"]) == 2

        # Blank total derived from European decimal unit price.
        ord_1003 = stored_orders["ORD-1003"]
        assert ord_1003["currency"] == "EUR"
        assert ord_1003["total_amount_cents"] == 9950
        assert ord_1003["occurred_at"] == "2025-02-14T00:00:00Z"

        # Timezone offset converted to UTC.
        ord_1004 = stored_orders["ORD-1004"]
        assert ord_1004["occurred_at"] == "2025-03-10T08:15:00Z"
        assert ord_1004["currency"] == "GBP"
        assert ord_1004["total_amount_cents"] == 12000

        # Verify DLQ diagnostics JSON structure.
        assert dlq_path.exists()
        dlq_payload = json.loads(dlq_path.read_text(encoding="utf-8"))
        assert len(dlq_payload["records"]) == 11
        assert dlq_payload["summary"]["errors_by_code"] == {
            "INVALID_AMOUNT": 1,
            "INVALID_QUANTITY": 1,
            "INVALID_TIMESTAMP": 2,
            "MISSING_ID": 3,
            "NEGATIVE_AMOUNT": 2,
            "TOTAL_MISMATCH": 2,
        }
        for record in dlq_payload["records"]:
            assert {"row_number", "order_id", "stage", "error_code", "reason", "raw_row", "timestamp_utc"} <= set(
                record.keys()
            )

        # Verify idempotent re-run skips previously ingested orders cleanly.
        rerun_dlq = tmp_path / "dlq_rerun.json"
        rerun = run_pipeline(FIXTURE_CSV, client, dlq_output_path=rerun_dlq)
        assert rerun.orders_ingested == 0
        assert rerun.orders_already_existed == 5
        assert rerun.accepted_rows == 0
        assert rerun.duplicate_rows == 8
        assert rerun.dlq_rows == 11
        assert rerun.accepted_rows + rerun.duplicate_rows + rerun.dlq_rows == 19


def test_quarantines_conflicting_order_header_metadata(tmp_path: Path) -> None:
    csv_file = tmp_path / "conflict.csv"
    csv_file.write_text(
        "order_id,customer_id,order_date,currency,total_amount,sku,item_name,qty,unit_price\n"
        "ORD-500,CUST-A,2025-05-01T10:00:00Z,USD,,SKU-1,Item 1,1,10.00\n"
        "ORD-500,CUST-B,2025-05-01T10:00:00Z,USD,,SKU-2,Item 2,1,20.00\n",
        encoding="utf-8",
    )
    dlq_path = tmp_path / "dlq.json"
    app = create_app()

    with TestClient(app) as client:
        report = run_pipeline(csv_file, client, dlq_output_path=dlq_path)
        assert report.orders_ingested == 0
        assert report.orders_quarantined == 1
        assert report.dlq_rows == 2
        assert report.errors_by_code == {"ORDER_CONFLICT": 2}
