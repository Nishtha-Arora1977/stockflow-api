# Deploying StockFlow on Vercel

StockFlow has two supported runtime layouts:

- **Local Docker:** PostgreSQL and the API run in separate containers.
- **Vercel:** the root `app.py` exports the FastAPI app, including the dashboard.
  PostgreSQL must be hosted separately. Docker Compose is not run by Vercel.

## Project settings

Import `Nishtha-Arora1977/stockflow-api` and use:

- Root Directory: repository root (leave it unset).
- Framework Preset: FastAPI (also declared in `vercel.json`).
- Build Command and Output Directory: leave at the framework defaults.
- Python: 3.12, declared in `.python-version`.

Do not use `src/stockflow/web` as the Root Directory. It contains the frontend,
but the frontend also needs the Python API in the same deployment.

## Required environment variables

Add these in Vercel Project Settings, for each environment you deploy to:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | Hosted PostgreSQL connection string from your database provider |
| `JWT_SECRET` | A newly generated random secret of at least 32 characters |
| `ACCESS_TOKEN_MINUTES` | Optional; defaults to 30 |

Both `postgresql://` and `postgres://` connection strings are normalized to the
installed psycopg driver. Explicit `postgresql+psycopg://` URLs also work. Keep
the provider's SSL and pooling options. Prefer the provider's pooled endpoint
when available. Use a dedicated application database, not a shared work database.

`localhost`, `127.0.0.1`, and Docker hostname `db` refer to different machines in
Vercel. The generated local `.env` cannot be reused as a hosted database URL.
The `.vercelignore` file excludes local secrets from CLI uploads.

Generate a signing secret locally without committing it:

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

## Prepare the hosted schema once

Run migrations from a trusted terminal using the hosted environment variables.
For example, set them in the terminal without putting credentials in Git, then:

```bash
uv run alembic upgrade head
uv run python -m stockflow.cli YOUR_ADMIN_EMAIL
```

The CLI privately prompts for the administrator password. Sign in to the hosted
dashboard with that account and add products. Do not run `seed_demo.py` against
a public database; its known demo credentials are meant for localhost only.
The dashboard hides its local-demo shortcut on hosted domains.

Migrations are intentionally not run on function cold starts or automatically
against a production database during a build. Review and apply schema changes
as a separate release step.

## Verify after redeploying

- `/health/live` returns 200 if the function starts.
- `/health/ready` returns 200 if PostgreSQL is reachable.
- `/` displays the dashboard sign-in screen.
- Registration/login require the migrated schema and a reachable database.
- Verify an authenticated product request before considering deployment complete.

No ephemeral SQLite fallback is used for a hosted deployment. Missing secrets
or a database connection must be fixed rather than silently discarding orders.

This first version still needs the production hardening described in README,
including login throttling, password reset, backups, and monitoring.

Reference: https://vercel.com/docs/frameworks/backend/fastapi
