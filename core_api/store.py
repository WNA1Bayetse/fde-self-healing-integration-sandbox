"""Thread-safe in-memory store for accepted orders."""

from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock

from core_api.schemas import OrderPayload, OrderRecord


class DuplicateOrderError(Exception):
    """Raised when attempting to ingest an order_id that already exists."""

    def __init__(self, order_id: str) -> None:
        super().__init__(f"Order '{order_id}' already exists")
        self.order_id = order_id


class OrderStore:
    """Simple in-memory repository with explicit reset support for tests."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._orders: dict[str, OrderRecord] = {}

    def create(self, payload: OrderPayload) -> OrderRecord:
        with self._lock:
            if payload.order_id in self._orders:
                raise DuplicateOrderError(payload.order_id)
            record = OrderRecord(
                **payload.model_dump(),
                ingested_at=datetime.now(timezone.utc),
            )
            self._orders[payload.order_id] = record
            return record

    def get(self, order_id: str) -> OrderRecord | None:
        with self._lock:
            return self._orders.get(order_id)

    def list_all(self) -> list[OrderRecord]:
        with self._lock:
            return list(self._orders.values())

    def reset(self) -> None:
        with self._lock:
            self._orders.clear()
