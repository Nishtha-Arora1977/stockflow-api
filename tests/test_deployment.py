import runpy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import NullPool

from stockflow.config import Settings
from stockflow.db import make_engine


@pytest.mark.parametrize("scheme", ["postgres://", "postgresql://", "postgresql+psycopg://"])
def test_hosted_postgres_urls_use_installed_driver(scheme):
    settings = Settings(
        database_url=scheme + "user:password@db.example.com/app?sslmode=require",
        jwt_secret="a-test-secret-with-more-than-thirty-two-characters",
    )
    assert settings.database_url == (
        "postgresql+psycopg://user:password@db.example.com/app?sslmode=require"
    )


def test_vercel_entrypoint_serves_frontend_and_api(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'entrypoint.db'}")
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-with-more-than-thirty-two-characters")
    root = Path(__file__).resolve().parents[1]
    module = runpy.run_path(str(root / "app.py"))
    app = module["app"]
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/app.js").status_code == 200
        assert client.get("/health/live").json() == {"status": "ok"}
        assert client.get("/health/ready").status_code == 200
        assert client.get("/auth/me").status_code == 401


def test_serverless_postgres_does_not_retain_idle_pools(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    engine = make_engine("postgresql+psycopg://user:password@localhost/unused")
    try:
        assert isinstance(engine.pool, NullPool)
    finally:
        engine.dispose()
