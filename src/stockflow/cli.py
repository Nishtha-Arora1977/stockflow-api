import argparse
import getpass

from sqlalchemy import select

from stockflow.config import Settings
from stockflow.db import make_engine, make_sessions
from stockflow.models import User
from stockflow.schemas import Register
from stockflow.security import hash_password


def main():
    parser = argparse.ArgumentParser(description="Create the first StockFlow administrator")
    parser.add_argument("email")
    args = parser.parse_args()
    password = getpass.getpass("Admin password (10-128 characters): ")
    if password != getpass.getpass("Confirm password: "):
        parser.error("Passwords do not match")
    payload = Register(email=args.email, password=password)
    engine = make_engine(Settings().database_url)
    try:
        with make_sessions(engine)() as db:
            if db.scalar(select(User).where(User.email == payload.email)):
                parser.error("Email is already registered; no account was changed")
            db.add(
                User(
                    email=payload.email, password_hash=hash_password(payload.password), role="admin"
                )
            )
            db.commit()
            print("Administrator created. Sign in using /auth/token or Swagger Authorize.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
