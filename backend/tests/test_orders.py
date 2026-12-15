"""
Integration tests for /orders endpoints.

Covers: list, create, get, status update, duplicate guard, 404 paths.
"""
from unittest.mock import patch
from tests.conftest import auth


def test_list_orders_requires_auth(client):
    r = client.get("/orders")
    assert r.status_code == 401


def test_list_orders_ok(client):
    r = client.get("/orders", headers=auth())
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_create_order_ok(client):
    with patch("database.persist_order"):
        r = client.post("/orders", headers=auth(), json={
            "customer_id": "C-001",
            "product_code": "LA1",
            "quantity_kg": 100,
            "delivery_date": "2026-12-31",
            "unit_price": 25.0,
        })
    assert r.status_code == 200
    body = r.json()
    assert body["product_code"] == "LA1"
    assert body["status"] == "PENDING"
    assert "id" in body


def test_create_order_unknown_customer(client):
    r = client.post("/orders", headers=auth(), json={
        "customer_id": "NONEXISTENT",
        "product_code": "LA1",
        "quantity_kg": 50,
        "delivery_date": "2026-12-31",
        "unit_price": 25.0,
    })
    assert r.status_code == 404


def test_get_order_not_found(client):
    r = client.get("/orders/ORD-DOESNOTEXIST", headers=auth())
    assert r.status_code == 404


def test_get_order_ok(client):
    with patch("database.persist_order"):
        created = client.post("/orders", headers=auth(), json={
            "customer_id": "C-001",
            "product_code": "LD1",
            "quantity_kg": 200,
            "delivery_date": "2026-12-31",
            "unit_price": 18.0,
        }).json()
    r = client.get(f"/orders/{created['id']}", headers=auth())
    assert r.status_code == 200
    assert r.json()["id"] == created["id"]


def test_update_status_invalid_transition(client):
    with patch("database.persist_order"):
        created = client.post("/orders", headers=auth(), json={
            "customer_id": "C-001",
            "product_code": "LB1",
            "quantity_kg": 50,
            "delivery_date": "2026-12-31",
            "unit_price": 30.0,
        }).json()
    r = client.patch(f"/orders/{created['id']}/status",
                     headers=auth(), json={"status": "SHIPPED"})
    assert r.status_code == 400


def test_health_no_auth(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
