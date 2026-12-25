"""Strict Pydantic v2 schemas for the Core Ingestion API."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ISO_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
ISO_8601_TZ_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$"
)


class LineItem(BaseModel):
    """Single validated line item nested inside an order."""

    model_config = ConfigDict(extra="forbid", strict=True)

    sku: str = Field(..., min_length=1, description="Non-empty product SKU.")
    description: str = Field(..., min_length=1, description="Line-item description.")
    quantity: int = Field(..., gt=0, description="Strict positive integer quantity.")
    unit_price_cents: int = Field(
        ...,
        ge=0,
        description="Strict non-negative integer unit price in minor currency units (cents).",
    )

    @field_validator("sku", "description")
    @classmethod
    def require_non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("value must not be blank or whitespace only")
        if stripped != value:
            raise ValueError("value must not have leading or trailing whitespace")
        return value


class OrderPayload(BaseModel):
    """Strict ingestion contract enforced by POST /v1/orders."""

    model_config = ConfigDict(extra="forbid", strict=True)

    order_id: str = Field(..., min_length=1, description="Unique order identifier.")
    customer_id: str = Field(..., min_length=1, description="Unique customer identifier.")
    occurred_at: datetime = Field(
        ...,
        description="Timezone-aware ISO-8601 timestamp (e.g. 2025-01-15T14:30:00Z).",
    )
    currency: str = Field(
        ...,
        description="Uppercase 3-letter ISO-4217 currency code (e.g. USD, EUR, GBP).",
    )
    total_amount_cents: int = Field(
        ...,
        ge=0,
        description="Strict non-negative integer total in minor currency units (cents).",
    )
    line_items: list[LineItem] = Field(
        ...,
        min_length=1,
        description="One or more validated order line items.",
    )

    @field_validator("order_id", "customer_id")
    @classmethod
    def require_clean_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("identifier must not be blank or whitespace only")
        if stripped != value:
            raise ValueError("identifier must not have leading or trailing whitespace")
        return value

    @field_validator("currency")
    @classmethod
    def require_iso_currency(cls, value: str) -> str:
        if not ISO_CURRENCY_RE.match(value):
            raise ValueError("currency must be a 3-letter uppercase ISO-4217 code")
        return value

    @field_validator("occurred_at", mode="before")
    @classmethod
    def require_iso_8601_with_tz(cls, value: object) -> datetime:
        if isinstance(value, datetime):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("occurred_at must include timezone information")
            return value.astimezone(timezone.utc)
        if not isinstance(value, str):
            raise ValueError("occurred_at must be a timezone-aware ISO-8601 string")
        if not ISO_8601_TZ_RE.match(value):
            raise ValueError(
                "occurred_at must match ISO-8601 with explicit timezone "
                "(e.g. 2025-01-15T14:30:00Z)"
            )
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("occurred_at must include timezone information")
        return parsed.astimezone(timezone.utc)

    @model_validator(mode="after")
    def verify_line_item_total(self) -> OrderPayload:
        computed_total = sum(
            item.quantity * item.unit_price_cents for item in self.line_items
        )
        if computed_total != self.total_amount_cents:
            raise ValueError(
                f"total_amount_cents ({self.total_amount_cents}) does not match "
                f"sum of line items ({computed_total})"
            )
        return self


class OrderRecord(OrderPayload):
    """Stored representation returned by the Core Ingestion API."""

    ingested_at: datetime = Field(
        ...,
        description="UTC timestamp when the order was accepted by the API.",
    )
