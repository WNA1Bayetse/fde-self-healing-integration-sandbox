"""FastAPI application for strict order ingestion."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, status

from core_api.schemas import OrderPayload, OrderRecord
from core_api.store import DuplicateOrderError, OrderStore


def create_app(order_store: OrderStore | None = None) -> FastAPI:
    """Factory to create a FastAPI instance with an isolated OrderStore."""
    active_store = order_store if order_store is not None else OrderStore()
    application = FastAPI(
        title="Core Ingestion API",
        version="0.1.0",
        description=(
            "Strict ingestion service enforcing ISO-8601 UTC timestamps, "
            "integer minor-unit currency amounts, and nested line-item schemas."
        ),
    )
    application.state.store = active_store

    @application.get("/health", tags=["system"])
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "orders_ingested": len(active_store.list_all()),
        }

    @application.post(
        "/v1/orders",
        response_model=OrderRecord,
        status_code=status.HTTP_201_CREATED,
        tags=["orders"],
    )
    def ingest_order(payload: OrderPayload) -> OrderRecord:
        try:
            return active_store.create(payload)
        except DuplicateOrderError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "error_code": "DUPLICATE_ORDER_ID",
                    "message": str(exc),
                    "order_id": exc.order_id,
                },
            ) from exc

    @application.get(
        "/v1/orders",
        response_model=list[OrderRecord],
        tags=["orders"],
    )
    def list_orders() -> list[OrderRecord]:
        return active_store.list_all()

    @application.get(
        "/v1/orders/{order_id}",
        response_model=OrderRecord,
        tags=["orders"],
    )
    def get_order(order_id: str) -> OrderRecord:
        record = active_store.get(order_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error_code": "ORDER_NOT_FOUND",
                    "message": f"Order '{order_id}' not found",
                },
            )
        return record

    return application


store = OrderStore()
app = create_app(store)
