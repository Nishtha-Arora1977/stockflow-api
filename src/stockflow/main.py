from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from stockflow import security, services
from stockflow.config import Settings
from stockflow.db import make_engine, make_sessions
from stockflow.dependencies import DB, Admin, CurrentUser, Manager
from stockflow.models import Order, Product, StockMovement, User
from stockflow.schemas import (
    MovementOut,
    OrderCreate,
    OrderOut,
    ProductCreate,
    ProductOut,
    ProductUpdate,
    Register,
    StaffCreate,
    StockAdjust,
    TokenOut,
    UserOut,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    engine = make_engine(config.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        engine.dispose()

    app = FastAPI(
        title="StockFlow API",
        version="0.1.0",
        lifespan=lifespan,
        description=(
            "Inventory and order management. All money is in INR paise (100 paise = INR 1)."
        ),
    )
    app.state.settings = config
    app.state.engine = engine
    app.state.sessions = make_sessions(engine)

    @app.get("/health/live", tags=["Health"])
    def live():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["Health"])
    def ready(db: DB):
        try:
            db.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            raise HTTPException(503, "Database unavailable") from exc
        return {"status": "ready"}

    def save_user(db, payload, role):
        user = User(
            email=payload.email, password_hash=security.hash_password(payload.password), role=role
        )
        db.add(user)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(409, "Email already registered") from exc
        return user

    @app.post("/auth/register", response_model=UserOut, status_code=201, tags=["Auth"])
    def register(payload: Register, db: DB):
        return save_user(db, payload, "customer")

    @app.post("/auth/token", response_model=TokenOut, tags=["Auth"])
    def login(request: Request, db: DB, form: Annotated[OAuth2PasswordRequestForm, Depends()]):
        user = db.scalar(select(User).where(User.email == form.username.strip().lower()))
        valid = security.verify_password(
            form.password, user.password_hash if user else security.dummy_hash
        )
        if not user or not valid or not user.is_active:
            raise HTTPException(
                401, "Incorrect email or password", headers={"WWW-Authenticate": "Bearer"}
            )
        return TokenOut(access_token=security.issue_token(user.id, request.app.state.settings))

    @app.get("/auth/me", response_model=UserOut, tags=["Auth"])
    def me(user: CurrentUser):
        return user

    @app.post("/admin/users", response_model=UserOut, status_code=201, tags=["Admin"])
    def create_staff(payload: StaffCreate, user: Admin, db: DB):
        return save_user(db, payload, payload.role)

    @app.post("/products", response_model=ProductOut, status_code=201, tags=["Products"])
    def add_product(payload: ProductCreate, user: Manager, db: DB):
        product = Product(
            sku=payload.sku,
            name=payload.name,
            price_paise=payload.price_paise,
            stock=payload.initial_stock,
        )
        db.add(product)
        try:
            db.flush()
            if product.stock:
                services.movement(
                    db, product.id, user.id, product.stock, product.stock, "initial_stock"
                )
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(409, "SKU already exists") from exc
        return product

    @app.get("/products", response_model=list[ProductOut], tags=["Products"])
    def list_products(
        user: CurrentUser,
        db: DB,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        query = select(Product).order_by(Product.created_at, Product.id)
        if user.role == "customer":
            query = query.where(Product.is_active.is_(True))
        return db.scalars(query.limit(limit).offset(offset)).all()

    @app.get("/products/{product_id}", response_model=ProductOut, tags=["Products"])
    def get_product(product_id: UUID, user: CurrentUser, db: DB):
        product = db.get(Product, str(product_id))
        if product is None or (not product.is_active and user.role == "customer"):
            raise HTTPException(404, "Product not found")
        return product

    @app.patch("/products/{product_id}", response_model=ProductOut, tags=["Products"])
    def edit_product(product_id: UUID, payload: ProductUpdate, user: Manager, db: DB):
        product = db.scalar(select(Product).where(Product.id == str(product_id)).with_for_update())
        if product is None:
            raise HTTPException(404, "Product not found")
        for name, value in payload.model_dump(exclude_unset=True).items():
            setattr(product, name, value)
        db.commit()
        return product

    @app.post("/products/{product_id}/stock", response_model=ProductOut, tags=["Inventory"])
    def adjust_stock(product_id: UUID, payload: StockAdjust, user: Manager, db: DB):
        balance = db.scalar(
            update(Product)
            .where(
                Product.id == str(product_id),
                Product.stock + payload.delta >= 0,
                Product.stock + payload.delta <= 2_000_000_000,
            )
            .values(stock=Product.stock + payload.delta)
            .returning(Product.stock)
            .execution_options(synchronize_session=False)
        )
        if balance is None:
            if db.get(Product, str(product_id)) is None:
                raise HTTPException(404, "Product not found")
            raise HTTPException(409, "Adjustment would put stock outside its allowed range")
        services.movement(db, str(product_id), user.id, payload.delta, balance, payload.reason)
        db.commit()
        db.expire_all()
        return db.get(Product, str(product_id))

    @app.get(
        "/products/{product_id}/movements", response_model=list[MovementOut], tags=["Inventory"]
    )
    def history(
        product_id: UUID,
        user: Manager,
        db: DB,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        if db.get(Product, str(product_id)) is None:
            raise HTTPException(404, "Product not found")
        return db.scalars(
            select(StockMovement)
            .where(StockMovement.product_id == str(product_id))
            .order_by(StockMovement.created_at, StockMovement.id)
            .limit(limit)
            .offset(offset)
        ).all()

    @app.post("/orders", response_model=OrderOut, status_code=201, tags=["Orders"])
    def place_order(
        payload: OrderCreate,
        user: CurrentUser,
        db: DB,
        response: Response,
        key: Annotated[
            str,
            Header(
                alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$"
            ),
        ],
    ):
        if user.role != "customer":
            raise HTTPException(403, "Use a customer account to place orders")
        order, replayed = services.create_order(db, user, payload, key)
        if replayed:
            response.status_code = 200
            response.headers["Idempotency-Replayed"] = "true"
        return order

    @app.get("/orders", response_model=list[OrderOut], tags=["Orders"])
    def list_orders(
        user: CurrentUser,
        db: DB,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        query = select(Order).order_by(Order.created_at.desc(), Order.id)
        if user.role == "customer":
            query = query.where(Order.customer_id == user.id)
        return db.scalars(query.limit(limit).offset(offset)).all()

    @app.get("/orders/{order_id}", response_model=OrderOut, tags=["Orders"])
    def get_order(order_id: UUID, user: CurrentUser, db: DB):
        return services.visible_order(db, str(order_id), user)

    @app.post("/orders/{order_id}/cancel", response_model=OrderOut, tags=["Orders"])
    def cancel(order_id: UUID, user: CurrentUser, db: DB):
        return services.cancel_order(db, user, str(order_id))

    @app.post("/orders/{order_id}/fulfill", response_model=OrderOut, tags=["Orders"])
    def fulfill(order_id: UUID, user: Manager, db: DB):
        return services.fulfill_order(db, user, str(order_id))

    app.mount("/", StaticFiles(directory=Path(__file__).parent / "web", html=True), name="web")
    return app
