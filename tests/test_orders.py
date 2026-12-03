from sqlalchemy import func, select

from stockflow.models import Order


def line(product, quantity=1):
    return {"product_id": product["id"], "quantity": quantity}


def test_order_snapshots_prices_and_reserves_stock(client, actors, product, order):
    item = product(stock=5, price=12500)
    response = order([line(item, 2)])
    assert response.status_code == 201
    assert response.json()["total_paise"] == 25000
    assert response.json()["items"][0]["unit_price_paise"] == 12500
    assert (
        client.get(f"/products/{item['id']}", headers=actors["alice"]["headers"]).json()["stock"]
        == 3
    )


def test_replay_does_not_duplicate_order_or_stock(client, app, actors, product, order):
    item = product(stock=5)
    first = order([line(item, 2)], key="checkout-1")
    replay = order([line(item, 2)], key="checkout-1")
    assert first.status_code == 201 and replay.status_code == 200
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert first.json()["id"] == replay.json()["id"]
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Order)) == 1
    assert (
        client.get(f"/products/{item['id']}", headers=actors["alice"]["headers"]).json()["stock"]
        == 3
    )


def test_key_reuse_with_different_payload_conflicts(product, order):
    item = product()
    assert order([line(item)], key="same-key").status_code == 201
    assert order([line(item, 2)], key="same-key").status_code == 409


def test_key_is_scoped_per_customer(product, order):
    item = product()
    a = order([line(item)], key="same-key", actor="alice")
    b = order([line(item)], key="same-key", actor="bob")
    assert a.status_code == b.status_code == 201
    assert a.json()["id"] != b.json()["id"]


def test_item_order_does_not_change_fingerprint(product, order):
    items = [line(product()), line(product())]
    first = order(items, key="ordered")
    replay = order(list(reversed(items)), key="ordered")
    assert replay.status_code == 200
    assert replay.json()["id"] == first.json()["id"]


def test_failed_order_rolls_back_all_lines(client, app, actors, product, order):
    products = sorted([product(stock=5), product(stock=5)], key=lambda item: item["id"])
    last = products[-1]
    headers = actors["staff"]["headers"]
    client.post(
        f"/products/{last['id']}/stock",
        headers=headers,
        json={"delta": -5, "reason": "Empty stock"},
    )
    assert order([line(p) for p in products], key="retryable").status_code == 409
    assert client.get(f"/products/{products[0]['id']}", headers=headers).json()["stock"] == 5
    assert len(client.get(f"/products/{products[0]['id']}/movements", headers=headers).json()) == 1
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Order)) == 0
    client.post(
        f"/products/{last['id']}/stock", headers=headers, json={"delta": 1, "reason": "Restocked"}
    )
    assert order([line(p) for p in products], key="retryable").status_code == 201


def test_customer_cannot_read_or_cancel_someone_elses_order(client, actors, product, order):
    result = order([line(product())]).json()
    for suffix, method in [("", client.get), ("/cancel", client.post)]:
        assert (
            method(f"/orders/{result['id']}{suffix}", headers=actors["bob"]["headers"]).status_code
            == 404
        )
    assert client.get("/orders", headers=actors["bob"]["headers"]).json() == []


def test_cancellation_restores_stock_exactly_once(client, actors, product, order):
    item = product(stock=5)
    result = order([line(item, 2)]).json()
    for _ in range(2):
        response = client.post(f"/orders/{result['id']}/cancel", headers=actors["alice"]["headers"])
        assert response.status_code == 200 and response.json()["status"] == "cancelled"
    headers = actors["staff"]["headers"]
    assert client.get(f"/products/{item['id']}", headers=headers).json()["stock"] == 5
    rows = client.get(f"/products/{item['id']}/movements", headers=headers).json()
    assert [r["reason"] for r in rows].count("order_cancelled") == 1


def test_fulfillment_permissions_and_terminal_state(client, actors, product, order):
    result = order([line(product())]).json()
    path = f"/orders/{result['id']}"
    assert client.post(path + "/fulfill", headers=actors["alice"]["headers"]).status_code == 403
    for _ in range(2):
        assert (
            client.post(path + "/fulfill", headers=actors["staff"]["headers"]).json()["status"]
            == "fulfilled"
        )
    assert client.post(path + "/cancel", headers=actors["alice"]["headers"]).status_code == 409


def test_cancelled_order_cannot_be_fulfilled(client, actors, product, order):
    result = order([line(product())]).json()
    path = f"/orders/{result['id']}"
    assert client.post(path + "/cancel", headers=actors["alice"]["headers"]).status_code == 200
    assert client.post(path + "/fulfill", headers=actors["staff"]["headers"]).status_code == 409


def test_replay_preserves_original_price_after_product_change(client, actors, product, order):
    item = product(price=10000)
    first = order([line(item)], key="price-test").json()
    client.patch(
        f"/products/{item['id']}", headers=actors["staff"]["headers"], json={"price_paise": 50000}
    )
    assert order([line(item)], key="price-test").json()["total_paise"] == first["total_paise"]


def test_large_totals_use_64_bit_storage(product, order):
    item = product(stock=100, price=100_000_000)
    response = order([line(item, 100)])
    assert response.status_code == 201
    assert response.json()["total_paise"] == 10_000_000_000


def test_order_input_is_validated(client, actors, product, order):
    item = product()
    for quantity in [0, -1, 1.5, True]:
        assert order([line(item, quantity)]).status_code == 422
    assert order([line(item), line(item)]).status_code == 422
    assert order([]).status_code == 422
    assert (
        client.post(
            "/orders", headers=actors["alice"]["headers"], json={"items": [line(item)]}
        ).status_code
        == 422
    )


def test_inactive_products_cannot_be_ordered(client, actors, product, order):
    item = product()
    client.patch(
        f"/products/{item['id']}", headers=actors["staff"]["headers"], json={"is_active": False}
    )
    assert order([line(item)]).status_code == 409
