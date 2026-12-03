"""Run the complete suite against a separate local PostgreSQL test database."""

import os
import subprocess
import sys

from sqlalchemy import text
from sqlalchemy.engine import make_url

from stockflow.config import Settings
from stockflow.db import make_engine


def main():
    settings = Settings()
    url = make_url(settings.database_url)
    if url.get_backend_name() != "postgresql" or url.host not in {"localhost", "127.0.0.1"}:
        raise SystemExit("This helper only prepares a local PostgreSQL test database.")
    engine = make_engine(url.render_as_string(hide_password=False))
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            exists = conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": "stockflow_test"}
            )
            if not exists:
                conn.execute(text("CREATE DATABASE stockflow_test"))
    finally:
        engine.dispose()
    env = dict(os.environ)
    env["TEST_DATABASE_URL"] = url.set(database="stockflow_test").render_as_string(
        hide_password=False
    )
    print("Running all tests against the dedicated stockflow_test database.", flush=True)
    raise SystemExit(
        subprocess.call([sys.executable, "-m", "pytest", "-q", *sys.argv[1:]], env=env)
    )


if __name__ == "__main__":
    main()
