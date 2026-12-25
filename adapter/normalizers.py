"""Pure normalization utilities for messy legacy ERP exports."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

SENTINEL_VALUES = frozenset(
    {"", "null", "none", "n/a", "na", "nan", "nil", "undefined", "-", "tbd"}
)

SYMBOL_TO_CURRENCY = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
}

SUPPORTED_CURRENCIES = frozenset({"USD", "EUR", "GBP", "CAD", "AUD", "CHF", "JPY"})

CURRENCY_PREFIX_RE = re.compile(r"^([A-Za-z]{3})\s+(.+)$")
CURRENCY_SUFFIX_RE = re.compile(r"^(.+?)\s+([A-Za-z]{3})$")
PLAIN_NUMBER_RE = re.compile(r"^\d+(?:\.\d+)?$")
INTEGER_RE = re.compile(r"^\d+$")
ISO_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")

LEGACY_DATETIME_FORMATS = (
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d-%b-%Y",
    "%d-%B-%Y",
    "%m/%d/%Y",
)


class NormalizationError(ValueError):
    """Structured error raised when a field cannot be safely normalized."""

    def __init__(self, error_code: str, field: str, reason: str) -> None:
        super().__init__(reason)
        self.error_code = error_code
        self.field = field
        self.reason = reason


def is_sentinel(raw: str | None) -> bool:
    """Return True if raw string is None or a known empty/placeholder sentinel."""
    if raw is None:
        return True
    return raw.strip().lower() in SENTINEL_VALUES


def normalize_id(raw: str | None, field_name: str) -> str:
    """Trim an identifier while rejecting blanks and legacy null sentinels."""
    if is_sentinel(raw):
        raise NormalizationError(
            error_code="MISSING_ID",
            field=field_name,
            reason=f"{field_name} is missing or sentinel value ({raw!r})",
        )
    assert raw is not None
    return raw.strip()


def normalize_text(raw: str | None, field_name: str) -> str:
    """Trim descriptive text while rejecting blanks and sentinels."""
    if is_sentinel(raw):
        raise NormalizationError(
            error_code="MISSING_FIELD",
            field=field_name,
            reason=f"{field_name} is missing or sentinel value ({raw!r})",
        )
    assert raw is not None
    return raw.strip()


def normalize_currency_code(raw: str | None) -> str | None:
    """Return uppercase ISO-4217 code if provided, else None for blank/sentinel."""
    if is_sentinel(raw):
        return None
    assert raw is not None
    code = raw.strip().upper()
    if not ISO_CURRENCY_RE.match(code):
        raise NormalizationError(
            error_code="INVALID_CURRENCY",
            field="currency",
            reason=f"Unsupported currency code {raw!r}",
        )
    return code


def parse_iso_timestamp(raw: str | None, field_name: str = "order_date") -> str:
    """Normalize mixed legacy date strings into strict UTC ISO-8601 format."""
    if is_sentinel(raw):
        raise NormalizationError(
            error_code="INVALID_TIMESTAMP",
            field=field_name,
            reason=f"{field_name} is missing or sentinel value ({raw!r})",
        )
    assert raw is not None
    cleaned = raw.strip()

    # 1. Try ISO-8601 with explicit timezone (Z or +/-HH:MM).
    if "T" in cleaned and (
        cleaned.endswith("Z")
        or re.search(r"[+-]\d{2}:\d{2}$", cleaned) is not None
    ):
        try:
            parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        except ValueError as exc:
            raise NormalizationError(
                error_code="INVALID_TIMESTAMP",
                field=field_name,
                reason=f"Unparseable ISO-8601 timestamp {raw!r}: {exc}",
            ) from exc
        if parsed.tzinfo is not None and parsed.utcoffset() is not None:
            return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 2. Try explicit legacy formats (naive values normalized to UTC).
    for fmt in LEGACY_DATETIME_FORMATS:
        try:
            parsed = datetime.strptime(cleaned, fmt)
            return parsed.replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue

    raise NormalizationError(
        error_code="INVALID_TIMESTAMP",
        field=field_name,
        reason=f"Unrecognized or invalid date/timestamp {raw!r}",
    )


def _normalize_numeric_separators(numeric_str: str) -> str:
    """Resolve US vs European thousand/decimal separators without using float."""
    if "," in numeric_str and "." in numeric_str:
        # Whichever separator occurs last is treated as the decimal separator.
        if numeric_str.rfind(",") > numeric_str.rfind("."):
            return numeric_str.replace(".", "").replace(",", ".")
        return numeric_str.replace(",", "")

    if "," in numeric_str:
        parts = numeric_str.split(",")
        # Single comma followed by 1-2 digits -> European decimal (e.g. 49,75).
        if len(parts) == 2 and 1 <= len(parts[1]) <= 2:
            return numeric_str.replace(",", ".")
        # Otherwise treat commas as thousands separators (e.g. 1,250).
        return numeric_str.replace(",", "")

    return numeric_str


def parse_currency_cents(
    raw: str | None,
    *,
    field_name: str,
    currency_hint: str | None = None,
    default_currency: str = "USD",
) -> tuple[int, str]:
    """Parse messy currency strings into exact integer cents and ISO currency code."""
    if is_sentinel(raw):
        raise NormalizationError(
            error_code="INVALID_AMOUNT",
            field=field_name,
            reason=f"{field_name} is missing or sentinel value ({raw!r})",
        )
    assert raw is not None
    cleaned = raw.strip()

    # Reject accounting parentheses negatives such as "(15.00)" or "($15.00)".
    if cleaned.startswith("(") and cleaned.endswith(")"):
        raise NormalizationError(
            error_code="NEGATIVE_AMOUNT",
            field=field_name,
            reason=f"{field_name} cannot be negative ({raw!r})",
        )

    detected_currency: str | None = None

    # Extract explicit ISO currency prefix or suffix (e.g. "USD 45.50").
    prefix_match = CURRENCY_PREFIX_RE.match(cleaned)
    suffix_match = CURRENCY_SUFFIX_RE.match(cleaned)
    if prefix_match:
        code = prefix_match.group(1).upper()
        if code in SUPPORTED_CURRENCIES:
            detected_currency = code
            cleaned = prefix_match.group(2).strip()
    elif suffix_match:
        code = suffix_match.group(2).upper()
        if code in SUPPORTED_CURRENCIES:
            detected_currency = code
            cleaned = suffix_match.group(1).strip()

    # Reject leading minus sign after stripping currency code prefix.
    if cleaned.startswith("-"):
        raise NormalizationError(
            error_code="NEGATIVE_AMOUNT",
            field=field_name,
            reason=f"{field_name} cannot be negative ({raw!r})",
        )

    # Extract leading or trailing currency symbol (e.g. "$", "€", "£").
    if cleaned and cleaned[0] in SYMBOL_TO_CURRENCY:
        symbol_currency = SYMBOL_TO_CURRENCY[cleaned[0]]
        if detected_currency and detected_currency != symbol_currency:
            raise NormalizationError(
                error_code="CURRENCY_MISMATCH",
                field=field_name,
                reason=f"Conflicting currency markers in {raw!r}",
            )
        detected_currency = symbol_currency
        cleaned = cleaned[1:].strip()
    elif cleaned and cleaned[-1] in SYMBOL_TO_CURRENCY:
        symbol_currency = SYMBOL_TO_CURRENCY[cleaned[-1]]
        if detected_currency and detected_currency != symbol_currency:
            raise NormalizationError(
                error_code="CURRENCY_MISMATCH",
                field=field_name,
                reason=f"Conflicting currency markers in {raw!r}",
            )
        detected_currency = symbol_currency
        cleaned = cleaned[:-1].strip()

    # Check again in case sign appeared after symbol (e.g. "$-20.00").
    if cleaned.startswith("-"):
        raise NormalizationError(
            error_code="NEGATIVE_AMOUNT",
            field=field_name,
            reason=f"{field_name} cannot be negative ({raw!r})",
        )

    normalized_number = _normalize_numeric_separators(cleaned)
    if not PLAIN_NUMBER_RE.match(normalized_number):
        raise NormalizationError(
            error_code="INVALID_AMOUNT",
            field=field_name,
            reason=f"Unparseable currency amount {raw!r}",
        )

    try:
        decimal_value = Decimal(normalized_number)
    except InvalidOperation as exc:
        raise NormalizationError(
            error_code="INVALID_AMOUNT",
            field=field_name,
            reason=f"Invalid decimal amount {raw!r}: {exc}",
        ) from exc

    cents = int(
        (decimal_value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) * 100
    )

    if currency_hint and detected_currency and currency_hint != detected_currency:
        raise NormalizationError(
            error_code="CURRENCY_MISMATCH",
            field=field_name,
            reason=(
                f"{field_name} currency ({detected_currency}) disagrees with "
                f"row currency ({currency_hint})"
            ),
        )

    resolved_currency = detected_currency or currency_hint or default_currency
    return cents, resolved_currency


def parse_positive_int(raw: str | None, field_name: str = "qty") -> int:
    """Parse a strict positive integer from a CSV string."""
    if is_sentinel(raw):
        raise NormalizationError(
            error_code="INVALID_QUANTITY",
            field=field_name,
            reason=f"{field_name} is missing or sentinel value ({raw!r})",
        )
    assert raw is not None
    cleaned = raw.strip()
    if not INTEGER_RE.match(cleaned):
        raise NormalizationError(
            error_code="INVALID_QUANTITY",
            field=field_name,
            reason=f"{field_name} must be a positive integer ({raw!r})",
        )
    value = int(cleaned)
    if value <= 0:
        raise NormalizationError(
            error_code="INVALID_QUANTITY",
            field=field_name,
            reason=f"{field_name} must be greater than zero ({raw!r})",
        )
    return value
