"""Generate local credentials without storing secrets in Git."""

import secrets
from pathlib import Path

target = Path(".env")
password = secrets.token_hex(24)
settings = (
    f"POSTGRES_PASSWORD={password}\n"
    f"DATABASE_URL=postgresql+psycopg://stockflow:{password}@127.0.0.1:55432/stockflow\n"
    f"JWT_SECRET={secrets.token_hex(32)}\n"
    "ACCESS_TOKEN_MINUTES=30\n"
)
try:
    with target.open("x") as stream:
        stream.write(settings)
    target.chmod(0o600)
    print("Created .env with random local secrets. Existing files are never overwritten.")
except FileExistsError:
    print(".env already exists; nothing changed.")
