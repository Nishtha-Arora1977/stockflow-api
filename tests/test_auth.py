from datetime import UTC, datetime, timedelta

import jwt

from stockflow.models import User
from tests.conftest import PASSWORD


def test_public_registration_cannot_choose_role(client):
    response = client.post(
        "/auth/register",
        json={"email": "attacker@example.com", "password": PASSWORD, "role": "admin"},
    )
    assert response.status_code == 422


def test_register_login_and_me(client, app):
    password = "six123"
    assert (
        client.post(
            "/auth/register", json={"email": "short@example.com", "password": "five5"}
        ).status_code
        == 422
    )
    response = client.post(
        "/auth/register", json={"email": "New@EXAMPLE.com", "password": password}
    )
    assert response.status_code == 201
    assert response.json()["role"] == "customer"
    assert "password_hash" not in response.json()
    with app.state.sessions() as db:
        user = db.get(User, response.json()["id"])
        assert user.password_hash != password
        assert user.password_hash.startswith("$argon2")
    token = client.post("/auth/token", data={"username": "new@example.com", "password": password})
    assert token.status_code == 200
    headers = {"Authorization": "Bearer " + token.json()["access_token"]}
    assert client.get("/auth/me", headers=headers).json()["email"] == "new@example.com"


def test_duplicate_email_case_insensitive(client):
    payload = {"email": "person@example.com", "password": PASSWORD}
    assert client.post("/auth/register", json=payload).status_code == 201
    payload["email"] = "PERSON@EXAMPLE.COM"
    assert client.post("/auth/register", json=payload).status_code == 409


def test_invalid_credentials_are_generic(client, actors):
    for email in [actors["alice"]["email"], "unknown@example.com"]:
        response = client.post("/auth/token", data={"username": email, "password": "wrong"})
        assert response.status_code == 401
        assert response.json()["detail"] == "Incorrect email or password"


def test_expired_and_modified_tokens_rejected(client, app, actors):
    expired = jwt.encode(
        {
            "sub": actors["alice"]["id"],
            "iss": "stockflow",
            "aud": "stockflow-api",
            "iat": datetime.now(UTC) - timedelta(hours=2),
            "exp": datetime.now(UTC) - timedelta(hours=1),
        },
        app.state.settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    for token in [expired, "invalid.token.value"]:
        assert (
            client.get("/auth/me", headers={"Authorization": "Bearer " + token}).status_code == 401
        )


def test_role_is_checked_from_database(client, app, actors):
    with app.state.sessions() as db:
        db.get(User, actors["staff"]["id"]).role = "customer"
        db.commit()
    assert (
        client.post(
            "/products",
            headers=actors["staff"]["headers"],
            json={"sku": "TEST", "name": "Lamp", "price_paise": 100},
        ).status_code
        == 403
    )


def test_disabled_account_token_rejected(client, app, actors):
    with app.state.sessions() as db:
        db.get(User, actors["alice"]["id"]).is_active = False
        db.commit()
    assert client.get("/auth/me", headers=actors["alice"]["headers"]).status_code == 401


def test_only_admin_can_create_staff(client, actors):
    payload = {"email": "newstaff@example.com", "password": PASSWORD, "role": "staff"}
    assert (
        client.post("/admin/users", headers=actors["staff"]["headers"], json=payload).status_code
        == 403
    )
    response = client.post("/admin/users", headers=actors["admin"]["headers"], json=payload)
    assert response.status_code == 201
    assert response.json()["role"] == "staff"
