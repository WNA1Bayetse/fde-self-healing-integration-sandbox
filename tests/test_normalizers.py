"""Unit tests for legacy field normalizers."""

from __future__ import annotations

import pytest

from adapter.normalizers import (
    NormalizationError,
    normalize_id,
    parse_currency_cents,
    parse_iso_timestamp,
    parse_positive_int,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2025-01-15T14:30:00Z", "2025-01-15T14:30:00Z"),
        ("2025-03-10T10:15:00+02:00", "2025-03-10T08:15:00Z"),
        ("2025-03-10T10:15:00-05:00", "2025-03-10T15:15:00Z"),
        ("02/03/2025", "2025-02-03T00:00:00Z"),
        ("14-Feb-2025", "2025-02-14T00:00:00Z"),
        ("2025/04/01 09:00:00", "2025-04-01T09:00:00Z"),
        ("2025-04-01", "2025-04-01T00:00:00Z"),
    ],
)
def test_parse_iso_timestamp_valid(raw: str, expected: str) -> None:
    assert parse_iso_timestamp(raw) == expected


@pytest.mark.parametrize("raw", ["", "TBD", "NULL", "2025-13-45", "32-Jan-2025", "not-a-date"])
def test_parse_iso_timestamp_invalid(raw: str) -> None:
    with pytest.raises(NormalizationError) as exc_info:
        parse_iso_timestamp(raw)
    assert exc_info.value.error_code == "INVALID_TIMESTAMP"


@pytest.mark.parametrize(
    ("raw", "hint", "expected"),
    [
        ("$1,250.00", "USD", (125000, "USD")),
        ("USD 45.50", None, (4550, "USD")),
        ("45.5", None, (4550, "USD")),
        ("€49,75", "EUR", (4975, "EUR")),
        ("1.234,56 €", "EUR", (123456, "EUR")),
        ("£120.00", "GBP", (12000, "GBP")),
        ("19.99", None, (1999, "USD")),
        ("1,250", "USD", (125000, "USD")),
    ],
)
def test_parse_currency_cents_valid(
    raw: str,
    hint: str | None,
    expected: tuple[int, str],
) -> None:
    assert parse_currency_cents(raw, field_name="unit_price", currency_hint=hint) == expected


@pytest.mark.parametrize(
    ("raw", "expected_code"),
    [
        ("N/A", "INVALID_AMOUNT"),
        ("", "INVALID_AMOUNT"),
        ("(15.00)", "NEGATIVE_AMOUNT"),
        ("-20.00", "NEGATIVE_AMOUNT"),
        ("$-20.00", "NEGATIVE_AMOUNT"),
        ("abc", "INVALID_AMOUNT"),
    ],
)
def test_parse_currency_cents_invalid(raw: str, expected_code: str) -> None:
    with pytest.raises(NormalizationError) as exc_info:
        parse_currency_cents(raw, field_name="unit_price")
    assert exc_info.value.error_code == expected_code


def test_parse_currency_cents_rejects_currency_mismatch() -> None:
    with pytest.raises(NormalizationError) as exc_info:
        parse_currency_cents("€10.00", field_name="unit_price", currency_hint="USD")
    assert exc_info.value.error_code == "CURRENCY_MISMATCH"


@pytest.mark.parametrize("raw", ["", "   ", "NULL", "null", "N/A", "none", "nan", "-"])
def test_normalize_id_rejects_sentinels(raw: str) -> None:
    with pytest.raises(NormalizationError) as exc_info:
        normalize_id(raw, "order_id")
    assert exc_info.value.error_code == "MISSING_ID"


def test_normalize_id_strips_whitespace() -> None:
    assert normalize_id("  ORD-1002  ", "order_id") == "ORD-1002"


@pytest.mark.parametrize("raw", ["0", "-1", "1.5", "", "two"])
def test_parse_positive_int_rejects_invalid(raw: str) -> None:
    with pytest.raises(NormalizationError) as exc_info:
        parse_positive_int(raw)
    assert exc_info.value.error_code == "INVALID_QUANTITY"
