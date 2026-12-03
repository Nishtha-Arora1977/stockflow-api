import pytest
from sqlalchemy.exc import IntegrityError

from stockflow.models import Product


def test_auth_required(client):
    assert client.get("/products").status_code == 401


def test_customer_cannot_manage_stock(client, actors, product):
    item = product()
    headers = actors["alice"]["headers"]
    assert (
        client.post(
            "/products",
            headers=headers,
            json={"sku": "BLOCKED", "name": "Lamp", "price_paise": 100},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/products/{item['id']}/stock", headers=headers, json={"delta": 1, "reason": "Restock"}
        ).status_code
        == 403
    )
    assert client.get(f"/products/{item['id']}/movements", headers=headers).status_code == 403


def test_adjustment_records_reason_actor_and_balance(client, actors, product):
    item = product(stock=5)
    headers = actors["staff"]["headers"]
    response = client.post(
        f"/products/{item['id']}/stock",
        headers=headers,
        json={"delta": -2, "reason": "Damaged in storage"},
    )
    assert response.json()["stock"] == 3
    rows = client.get(f"/products/{item['id']}/movements", headers=headers).json()
    assert len(rows) == 2
    assert rows[-1]["actor_id"] == actors["staff"]["id"]
    assert rows[-1]["reason"] == "Damaged in storage"
    assert rows[-1]["delta"] == -2
    assert rows[-1]["balance_after"] == 3


def test_negative_adjustment_is_atomic(client, actors, product):
    item = product(stock=2)
    headers = actors["staff"]["headers"]
    response = client.post(
        f"/products/{item['id']}/stock", headers=headers, json={"delta": -3, "reason": "Too many"}
    )
    assert response.status_code == 409
    assert client.get(f"/products/{item['id']}", headers=headers).json()["stock"] == 2
    assert len(client.get(f"/products/{item['id']}/movements", headers=headers).json()) == 1


def test_stock_cannot_be_edited_through_product_patch(client, actors, product):
    item = product()
    assert (
        client.patch(
            f"/products/{item['id']}", headers=actors["staff"]["headers"], json={"stock": 500}
        ).status_code
        == 422
    )


def test_invalid_quantities_and_patches(client, actors, product):
    item = product()
    headers = actors["staff"]["headers"]
    for delta in [0, True, 1.5]:
        assert (
            client.post(
                f"/products/{item['id']}/stock",
                headers=headers,
                json={"delta": delta, "reason": "Test"},
            ).status_code
            == 422
        )
    for patch in [{}, {"name": None}, {"price_paise": 0}]:
        assert (
            client.patch(f"/products/{item['id']}", headers=headers, json=patch).status_code == 422
        )


def test_inactive_product_hidden_from_customer(client, actors, product):
    item = product()
    assert (
        client.patch(
            f"/products/{item['id']}", headers=actors["staff"]["headers"], json={"is_active": False}
        ).status_code
        == 200
    )
    assert (
        client.get(f"/products/{item['id']}", headers=actors["alice"]["headers"]).status_code == 404
    )
    assert client.get("/products", headers=actors["alice"]["headers"]).json() == []


def test_database_enforces_nonnegative_stock(app, product):
    item = product()
    with app.state.sessions() as db, pytest.raises(IntegrityError):
        db.get(Product, item["id"]).stock = -1
        db.commit()


def test_pagination_and_validation(client, actors, product):
    product()
    product()
    product()
    headers = actors["alice"]["headers"]
    first = client.get("/products?limit=2", headers=headers).json()
    second = client.get("/products?limit=2&offset=2", headers=headers).json()
    assert len(first) == 2 and len(second) == 1
    assert not ({p["id"] for p in first} & {p["id"] for p in second})
    assert client.get("/products?limit=101", headers=headers).status_code == 422
