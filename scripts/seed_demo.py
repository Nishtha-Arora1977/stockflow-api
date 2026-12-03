"""Explicitly seed sample data for a localhost-only demo. Never run in production."""

from sqlalchemy import select
from sqlalchemy.engine import make_url

from stockflow.config import Settings
from stockflow.db import make_engine, make_sessions
from stockflow.models import Product, User
from stockflow.schemas import OrderCreate
from stockflow.security import hash_password
from stockflow.services import cancel_order, create_order, fulfill_order, movement


def main():
    settings = Settings()
    if make_url(settings.database_url).host not in {"localhost", "127.0.0.1", "db"}:
        raise SystemExit("Demo seeding is restricted to a localhost or local Docker database.")
    engine = make_engine(settings.database_url)
    try:
        with make_sessions(engine)() as db:
            users = {}
            for email, role in [
                ("demo@example.com", "admin"),
                ("customer@example.com", "customer"),
            ]:
                user = db.scalar(select(User).where(User.email == email))
                if user is None:
                    user = User(
                        email=email, role=role, password_hash=hash_password("StockFlowDemo!2026")
                    )
                    db.add(user)
                    db.flush()
                elif user.role != role:
                    raise SystemExit(
                        "Demo email has a different role. Existing accounts were not changed."
                    )
                users[role] = user
            db.commit()
            products = {}
            for sku, name, price, stock in [
                ("LAMP-001", "Arc Desk Lamp", 249900, 26),
                ("PLNT-002", "Ribbed Planter", 89900, 43),
                ("NOTE-003", "Everyday Notebook", 39900, 70),
                ("ORG-004", "Oak Desk Organiser", 149900, 4),
                ("PEND-005", "Cloud Pendant", 349900, 0),
                ("PEN-006", "Focus Pen Set", 59900, 38),
                ("MUG-007", "Ceramic Mug", 79900, 3),
                ("TRAY-008", "Cable Tray", 129900, 12),
            ]:
                product = db.scalar(select(Product).where(Product.sku == sku))
                if product is None:
                    product = Product(sku=sku, name=name, price_paise=price, stock=stock)
                    db.add(product)
                    db.flush()
                    if stock:
                        movement(db, product.id, users["admin"].id, stock, stock, "initial_stock")
                products[sku] = product
            db.commit()
            for i, (sku, quantity) in enumerate(
                [
                    ("LAMP-001", 2),
                    ("PLNT-002", 1),
                    ("NOTE-003", 2),
                    ("PEN-006", 1),
                    ("TRAY-008", 1),
                ]
            ):
                payload = OrderCreate(
                    items=[{"product_id": products[sku].id, "quantity": quantity}]
                )
                order, replayed = create_order(db, users["customer"], payload, f"local-demo-{i}")
                if not replayed and i == 0:
                    fulfill_order(db, users["admin"], order.id)
                elif not replayed and i == 4:
                    cancel_order(db, users["customer"], order.id)
            print("Demo ready: demo@example.com and customer@example.com")
            print("Choose Try demo workspace on the local dashboard.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
