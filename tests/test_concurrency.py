from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

pytestmark = pytest.mark.postgres


def run_parallel(functions):
    barrier = Barrier(len(functions))

    def call(fn):
        barrier.wait(timeout=15)
        return fn()

    with ThreadPoolExecutor(max_workers=len(functions)) as executor:
        return list(executor.map(call, functions))


def test_concurrent_buyers_cannot_oversell(client, actors, product, order):
    item = product(stock=3)
    responses = run_parallel(
        [
            lambda i=i: order([{"product_id": item["id"], "quantity": 1}], key=f"buyer-{i}")
            for i in range(6)
        ]
    )
    codes = [r.status_code for r in responses]
    assert codes.count(201) == 3 and codes.count(409) == 3
    assert (
        client.get(f"/products/{item['id']}", headers=actors["alice"]["headers"]).json()["stock"]
        == 0
    )


def test_concurrent_retries_create_one_order(client, actors, product, order):
    item = product(stock=5)
    responses = run_parallel(
        [
            lambda: order([{"product_id": item["id"], "quantity": 2}], key="same-checkout")
            for _ in range(4)
        ]
    )
    assert sorted(r.status_code for r in responses) == [200, 200, 200, 201]
    assert len({r.json()["id"] for r in responses}) == 1
    assert (
        client.get(f"/products/{item['id']}", headers=actors["alice"]["headers"]).json()["stock"]
        == 3
    )


def test_concurrent_cancellations_restore_once(client, actors, product, order):
    item = product(stock=5)
    placed = order([{"product_id": item["id"], "quantity": 2}]).json()
    responses = run_parallel(
        [
            lambda: client.post(
                f"/orders/{placed['id']}/cancel", headers=actors["alice"]["headers"]
            )
            for _ in range(4)
        ]
    )
    assert all(r.status_code == 200 for r in responses)
    headers = actors["staff"]["headers"]
    assert client.get(f"/products/{item['id']}", headers=headers).json()["stock"] == 5
    rows = client.get(f"/products/{item['id']}/movements", headers=headers).json()
    assert sum(r["reason"] == "order_cancelled" for r in rows) == 1


def test_cancel_and_fulfill_cannot_both_win(client, actors, product, order):
    item = product(stock=5)
    placed = order([{"product_id": item["id"], "quantity": 2}]).json()
    path = f"/orders/{placed['id']}"
    responses = run_parallel(
        [
            lambda: client.post(path + "/cancel", headers=actors["alice"]["headers"]),
            lambda: client.post(path + "/fulfill", headers=actors["staff"]["headers"]),
        ]
    )
    assert sorted(r.status_code for r in responses) == [200, 409]
    headers = actors["staff"]["headers"]
    state = client.get(path, headers=headers).json()["status"]
    stock = client.get(f"/products/{item['id']}", headers=headers).json()["stock"]
    assert (state, stock) in [("fulfilled", 3), ("cancelled", 5)]


def test_opposing_product_order_avoids_deadlock(product, order):
    a, b = product(stock=2), product(stock=2)
    items = [{"product_id": p["id"], "quantity": 1} for p in [a, b]]
    responses = run_parallel(
        [
            lambda: order(items, key="forward"),
            lambda: order(list(reversed(items)), key="reverse"),
        ]
    )
    assert all(r.status_code == 201 for r in responses)
