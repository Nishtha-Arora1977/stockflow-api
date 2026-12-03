import hashlib
import json

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from stockflow.models import Order, OrderItem, Product, StockMovement, User
from stockflow.schemas import OrderCreate


def fingerprint(payload: OrderCreate) -> str:
    items = sorted((str(line.product_id), line.quantity) for line in payload.items)
    return hashlib.sha256(json.dumps(items, separators=(",", ":")).encode()).hexdigest()


def movement(
    db: Session,
    product_id: str,
    actor_id: str,
    delta: int,
    balance: int,
    reason: str,
    order_id: str | None = None,
):
    db.add(
        StockMovement(
            product_id=product_id,
            actor_id=actor_id,
            delta=delta,
            balance_after=balance,
            reason=reason,
            order_id=order_id,
        )
    )


def visible_order(db: Session, order_id: str, user: User, lock: bool = False) -> Order:
    query = select(Order).where(Order.id == order_id)
    if user.role == "customer":
        query = query.where(Order.customer_id == user.id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    order = db.scalar(query)
    if order is None:
        raise HTTPException(404, "Order not found")
    return order


def create_order(db: Session, user: User, payload: OrderCreate, key: str) -> tuple[Order, bool]:
    request_hash = fingerprint(payload)
    existing = db.scalar(
        select(Order).where(Order.customer_id == user.id, Order.idempotency_key == key)
    )
    if existing:
        if existing.request_hash != request_hash:
            raise HTTPException(409, "Idempotency key was already used with different items")
        return existing, True

    order = Order(customer_id=user.id, idempotency_key=key, request_hash=request_hash)
    db.add(order)
    try:
        # The unique constraint arbitrates simultaneous requests using the same key.
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        existing = db.scalar(
            select(Order).where(Order.customer_id == user.id, Order.idempotency_key == key)
        )
        if existing is None:
            raise
        if existing.request_hash != request_hash:
            raise HTTPException(
                409, "Idempotency key was already used with different items"
            ) from exc
        return existing, True

    quantities = {str(line.product_id): line.quantity for line in payload.items}
    # Stable lock order prevents opposing multi-product orders from deadlocking.
    products = db.scalars(
        select(Product)
        .where(Product.id.in_(quantities))
        .order_by(Product.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    if len(products) != len(quantities):
        raise HTTPException(404, "One or more products were not found")

    total = 0
    for product in products:
        quantity = quantities[product.id]
        if not product.is_active:
            raise HTTPException(409, f"Product {product.sku} is inactive")
        balance = db.scalar(
            update(Product)
            .where(Product.id == product.id, Product.stock >= quantity)
            .values(stock=Product.stock - quantity)
            .returning(Product.stock)
            .execution_options(synchronize_session=False)
        )
        if balance is None:
            raise HTTPException(409, f"Insufficient stock for {product.sku}")
        order.items.append(
            OrderItem(
                product_id=product.id, quantity=quantity, unit_price_paise=product.price_paise
            )
        )
        total += quantity * product.price_paise
        movement(db, product.id, user.id, -quantity, balance, "order_placed", order.id)
    order.total_paise = total
    db.commit()
    return order, False


def cancel_order(db: Session, user: User, order_id: str) -> Order:
    order = visible_order(db, order_id, user, lock=True)
    if order.status == "cancelled":
        return order
    if order.status != "pending":
        raise HTTPException(409, "Only pending orders can be cancelled")
    # Conditional transition also protects SQLite, which ignores FOR UPDATE.
    changed = db.scalar(
        update(Order)
        .where(Order.id == order.id, Order.status == "pending")
        .values(status="cancelled")
        .returning(Order.id)
        .execution_options(synchronize_session=False)
    )
    if changed is None:
        raise HTTPException(409, "Order changed; reload it before retrying")
    for item in sorted(order.items, key=lambda item: item.product_id):
        balance = db.scalar(
            update(Product)
            .where(Product.id == item.product_id)
            .values(stock=Product.stock + item.quantity)
            .returning(Product.stock)
            .execution_options(synchronize_session=False)
        )
        movement(db, item.product_id, user.id, item.quantity, balance, "order_cancelled", order.id)
    order.status = "cancelled"
    db.commit()
    return order


def fulfill_order(db: Session, user: User, order_id: str) -> Order:
    order = visible_order(db, order_id, user, lock=True)
    if order.status == "fulfilled":
        return order
    if order.status != "pending":
        raise HTTPException(409, "Only pending orders can be fulfilled")
    changed = db.scalar(
        update(Order)
        .where(Order.id == order.id, Order.status == "pending")
        .values(status="fulfilled")
        .returning(Order.id)
        .execution_options(synchronize_session=False)
    )
    if changed is None:
        raise HTTPException(409, "Order changed; reload it before retrying")
    order.status = "fulfilled"
    db.commit()
    return order
