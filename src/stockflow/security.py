from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash

from stockflow.config import Settings

password_hasher = PasswordHash.recommended()
# Equalize hashing work when a login email is unknown.
dummy_hash = password_hasher.hash("not-a-real-account-password")


def hash_password(value: str) -> str:
    return password_hasher.hash(value)


def verify_password(value: str, hashed: str) -> bool:
    return password_hasher.verify(value, hashed)


def issue_token(user_id: str, settings: Settings) -> str:
    issued = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": user_id,
            "iat": issued,
            "exp": issued + timedelta(minutes=settings.access_token_minutes),
            "iss": "stockflow",
            "aud": "stockflow-api",
        },
        settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )


def read_token(token: str, settings: Settings) -> str:
    payload = jwt.decode(
        token,
        settings.jwt_secret.get_secret_value(),
        algorithms=["HS256"],
        issuer="stockflow",
        audience="stockflow-api",
        options={"require": ["sub", "exp", "iat"]},
    )
    if not isinstance(payload["sub"], str):
        raise jwt.InvalidTokenError("Invalid subject")
    return payload["sub"]
