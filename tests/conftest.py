import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

from stockflow.config import Settings
from stockflow.db import Base, make_engine
from stockflow.main import create_app
from stockflow.models import User
from stockflow.security import hash_password, issue_token

PASSWORD = "StrongTestPassword123!"


def pytest_collection_modifyitems(config, items):
    if not os.environ.get("TEST_DATABASE_URL"):
        for item in items:
            if "postgres" in item.keywords:
                item.add_marker(
                    pytest.mark.skip(
                        reason="Set TEST_DATABASE_URL for PostgreSQL concurrency tests"
                    )
                )


@pytest.fixture
def app(tmp_path):
    base_url = os.environ.get("TEST_DATABASE_URL")
    cleanup = None
    if base_url:
        parsed = make_url(base_url)
        if parsed.get_backend_name() != "postgresql" or not (parsed.database or "").endswith(
            "_test"
        ):
            pytest.fail(
                "TEST_DATABASE_URL must point to a dedicated PostgreSQL database ending in _test"
            )
        admin_engine = make_engine(base_url)
        schema = "test_" + uuid.uuid4().hex
        with admin_engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        database_url = parsed.update_query_dict(
            {"options": f"-csearch_path={schema}"}
        ).render_as_string(hide_password=False)
        cleanup = (admin_engine, schema)
    else:
        database_url = f"sqlite:///{tmp_path / 'stockflow.db'}"
    settings = Settings(
        database_url=database_url, jwt_secret="a-test-only-secret-that-is-at-least-32-characters"
    )
    instance = create_app(settings)
    Base.metadata.create_all(instance.state.engine)
    yield instance
    instance.state.engine.dispose()
    if cleanup:
        admin_engine, schema = cleanup
        with admin_engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def actors(app):
    result = {}
    with app.state.sessions() as db:
        hashed = hash_password(PASSWORD)
        for name, role in [
            ("admin", "admin"),
            ("staff", "staff"),
            ("alice", "customer"),
            ("bob", "customer"),
        ]:
            user = User(email=f"{name}@example.com", password_hash=hashed, role=role)
            db.add(user)
            db.flush()
            result[name] = {
                "id": user.id,
                "email": user.email,
                "headers": {"Authorization": "Bearer " + issue_token(user.id, app.state.settings)},
            }
        db.commit()
    return result


@pytest.fixture
def product(client, actors):
    def create(stock=10, price=25000):
        response = client.post(
            "/products",
            headers=actors["staff"]["headers"],
            json={
                "sku": "SKU-" + uuid.uuid4().hex[:10].upper(),
                "name": "Desk lamp",
                "price_paise": price,
                "initial_stock": stock,
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    return create


@pytest.fixture
def order(client, actors):
    def create(items, key=None, actor="alice"):
        headers = {**actors[actor]["headers"], "Idempotency-Key": key or str(uuid.uuid4())}
        return client.post("/orders", headers=headers, json={"items": items})

    return create
