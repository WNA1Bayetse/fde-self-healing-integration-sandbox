"""Strict contract tests for the FastAPI Core Ingestion API."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from fastapi.testclient import TestClient

from core_api.main import create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def valid_order_payload() -> dict[str, Any]:
    return {
        "order_id": "ORD-9001",
        "customer_id": "CUST-99",
        "occurred_at": "2025-01-15T14:30:00Z",
        "currency": "USD",
        "total_amount_cents": 125000,
        "line_items": [
            {
                "sku": "SKU-A",
                "description": "Enterprise Widget",
                "quantity": 2,
                "unit_price_cents": 50000,
            },
            {
                "sku": "SKU-B",
                "description": "Onboarding Pack",
                "quantity": 1,
                "unit_price_cents": 25000,
            },
        ],
    }


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "orders_ingested": 0}


def test_ingest_valid_order_and_retrieve(client: TestClient) -> None:
    payload = valid_order_payload()
    create_resp = client.post("/v1/orders", json=payload)
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["order_id"] == "ORD-9001"
    assert created["total_amount_cents"] == 125000
    assert len(created["line_items"]) == 2
    assert "ingested_at" in created

    fetch_resp = client.get("/v1/orders/ORD-9001")
    assert fetch_resp.status_code == 200
    assert fetch_resp.json()["customer_id"] == "CUST-99"

    list_resp = client.get("/v1/orders")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1


def test_duplicate_order_returns_409(client: TestClient) -> None:
    payload = valid_order_payload()
    assert client.post("/v1/orders", json=payload).status_code == 201
    dup = client.post("/v1/orders", json=payload)
    assert dup.status_code == 409
    assert dup.json()["detail"]["error_code"] == "DUPLICATE_ORDER_ID"


@pytest.mark.parametrize(
    "mutator",
    [
        lambda p: p.__setitem__("occurred_at", "2025-01-15T14:30:00"),  # naive timestamp
        lambda p: p.__setitem__("occurred_at", "02/03/2025"),  # legacy date format
        lambda p: p.__setitem__("occurred_at", "2025-01-15"),  # date-only string
        lambda p: p.__setitem__("total_amount_cents", "125000"),  # string instead of int
        lambda p: p.__setitem__("total_amount_cents", 1250.00),  # float instead of int
        lambda p: p.__setitem__("total_amount_cents", 99999),  # mismatched sum
        lambda p: p.__setitem__("currency", "usd"),  # lowercase currency
        lambda p: p.__setitem__("currency", "$"),  # symbol currency
        lambda p: p.__setitem__("order_id", "   "),  # blank ID
        lambda p: p.__setitem__("line_items", []),  # empty line items
        lambda p: p.__setitem__("unexpected", "boom"),  # extra field forbidden
        lambda p: p["line_items"][0].__setitem__("quantity", 0),  # non-positive qty
        lambda p: p["line_items"][0].__setitem__("quantity", "2"),  # string qty
        lambda p: p["line_items"][0].__setitem__("unit_price_cents", 500.0),  # float price
    ],
)
def test_strict_schema_rejects_invalid_payloads(client: TestClient, mutator: Any) -> None:
    payload = copy.deepcopy(valid_order_payload())
    mutator(payload)
    response = client.post("/v1/orders", json=payload)
    assert response.status_code == 422, f"Expected 422 for payload={payload}"
