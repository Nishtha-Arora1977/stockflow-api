# StockFlow API

![StockFlow dashboard](docs/screenshots/dashboard.jpg)

A backend project for managing products, stock, and customer orders. Built with
Python, FastAPI, SQLAlchemy, and PostgreSQL. Designed to make backend behaviour
easy to demonstrate: role checks, database transactions, order retries, price
snapshots, and competing requests for limited stock.

## What it does

- Customer registration and JWT login with Argon2 password hashing.
- Admin, staff, and customer permissions, checked against the database on each request.
- Products, price changes, and deactivation; stock cannot be edited through a generic product update.
- Stock adjustments with a reason, actor, timestamp, resulting balance, and optional order reference.
- Atomic multi-product orders: either all items are reserved or nothing changes.
- Per-customer idempotency keys: retry the same checkout without creating another order.
- Cancellation restores stock once; fulfillment and cancellation cannot both succeed.
- Prices are captured on order items, so later catalogue changes do not rewrite old totals.
- Alembic migrations, Docker Compose, Swagger UI, and automated PostgreSQL tests.

All monetary values are integer **INR paise**. For example, `25000` means INR 250.00.
This project does not charge cards, process payments, or implement shipping.

## Quick start

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), and Docker Desktop.

```bash
uv sync --frozen
uv run python scripts/init_env.py
docker compose up -d db
uv run alembic upgrade head
uv run python -m stockflow.cli admin@example.com
uv run uvicorn stockflow.main:create_app --factory --reload
```

Open **http://127.0.0.1:8000/docs**. Use `/auth/token` or the Swagger **Authorize**
button; the OAuth username field takes the email address. The administrator
password is entered privately in the terminal. Public registration always creates
a customer. Only an administrator can create staff via `POST /admin/users`.

The generated `.env` contains random local secrets and is ignored by Git.
Database port `55432` is bound to localhost so it does not conflict with typical
PostgreSQL installations. Never reuse local demo credentials in a public deployment.

### Run everything in Docker

```bash
uv run python scripts/init_env.py
docker compose up --build -d
docker compose exec api uv run --no-sync python -m stockflow.cli admin@example.com
```

The migration service finishes before the API starts. Swagger UI is available at
the same URL. `docker compose down` stops the application and keeps the database
volume. Do not remove the volume unless you intend to delete its data.

## Demo walkthrough

1. Sign in as admin and create a staff account at `/admin/users`.
2. As staff, create a product with SKU `LAMP-001`, price `25000`, and stock `5`.
3. Register a customer and sign in as that customer.
4. Place an order for two units using an `Idempotency-Key` header, e.g. `checkout-001`.
5. Repeat the same request and key: the API returns the original order with `200`
   and `Idempotency-Replayed: true`; stock stays at three.
6. Change the quantity but reuse the key: the API returns `409`.
7. Cancel the original order: stock returns to five. Repeat cancellation: stock
   stays at five. Inspect the movement history as staff.
8. Place another order and fulfill it as staff. Cancelling a fulfilled order returns `409`.

An example order body:

```json
{"items": [{"product_id": "COPY-THE-PRODUCT-UUID-HERE", "quantity": 2}]}
```

The new order response is `201`. Requests use bearer authentication. IDs are UUIDs.
`GET /products` and `GET /orders` support `limit` (1-100) and `offset`.

## Roles

| Action | Customer | Staff | Admin |
| --- | --- | --- | --- |
| View active products | Yes | Yes | Yes |
| View inactive products | No | Yes | Yes |
| Create/edit products and adjust stock | No | Yes | Yes |
| Read stock history | No | Yes | Yes |
| Place an order | Own account | No | No |
| Read/cancel an order | Own orders | All orders | All orders |
| Fulfill pending orders | No | Yes | Yes |
| Create staff accounts | No | No | Yes |

Customers receive `404` for other customers' order IDs. Roles and account status
are read from the database rather than trusted from JWT claims.

## Tests

```bash
uv run pytest -q
```

Without `TEST_DATABASE_URL`, tests use temporary SQLite files and skip the five
PostgreSQL concurrency tests. SQLite tests are useful for quick feedback, but are
not evidence of PostgreSQL locking behaviour.

For the generated local Docker setup, run the helper below. It creates a separate
`stockflow_test` database if needed and runs all tests without printing secrets:

```bash
uv run python scripts/test_postgres.py
```

Alternatively, create a **dedicated** PostgreSQL database named
`stockflow_test`, then set `TEST_DATABASE_URL` to its SQLAlchemy connection URL:

```bash
TEST_DATABASE_URL='postgresql+psycopg://USER:PASSWORD@localhost:55432/stockflow_test' uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

Each PostgreSQL test creates and removes its own randomly named schema. The test
fixture refuses any database name that does not end in `_test`. Never point it at
a production database. GitHub Actions runs migrations and the complete suite on
a PostgreSQL service, including all concurrency tests.

## Important implementation choices

- **Overselling:** lock product rows in a stable order and decrement using a
  conditional SQL update. A database check also rejects negative stock.
- **Transactions:** order, items, stock changes, and movement records commit
  together. An insufficient-stock error rolls back the entire request.
- **Retries:** a unique database constraint on `(customer_id, idempotency_key)`
  arbitrates simultaneous duplicates. A hash of sorted product/quantity pairs
  rejects the same key with a different body. Keys for successful orders do not
  expire in this version. Failed requests do not consume a key.
- **Replays:** return the existing order, including its current lifecycle status
  and original item prices. A cancelled order replay does not place a new order.
- **Order lifecycle:** pending orders reserve stock immediately. Cancelling
  releases it; fulfilling does not deduct it again. There is no payment state.
- **Migrations:** run `uv run alembic revision --autogenerate -m "description"`
  after a schema change, review it, then run `uv run alembic upgrade head`.

## Scope and next steps

This is a portfolio backend, not a production commerce platform. Before a public
production deployment it needs HTTPS/proxy configuration, login throttling,
email verification, password-reset and token-revocation flows, monitoring,
backups, and a deliberate policy for abandoned pending orders. Stock adjustments
are not idempotent: check history before retrying an adjustment after a timeout.
There is no multi-warehouse model, payment integration, or claimed
performance benchmark. Those can be added after the core flows are understood.

## Project structure

```text
src/stockflow/      API, schemas, authentication, models, transaction services
migrations/        versioned database schema
tests/             access-control, inventory, order, and concurrency tests
scripts/           local environment setup
.github/workflows/ PostgreSQL CI
```

Reference documentation: [FastAPI security](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/),
[SQLAlchemy ORM](https://docs.sqlalchemy.org/en/20/orm/),
[PostgreSQL explicit locking](https://www.postgresql.org/docs/16/explicit-locking.html).

## Browser dashboard

The app serves a responsive dashboard at **http://127.0.0.1:8000/**. It uses the
real API for products, inventory adjustments, stock history, orders, and checkout.
Session tokens are stored in sessionStorage for the current tab.

To create a local sample workspace:

```bash
uv run python scripts/seed_demo.py
docker compose up --build -d
```

Choose **Try demo workspace** on the sign-in page. The sample administrator is
`demo@example.com`; the sample customer is `customer@example.com`. Their local
demo password is `StockFlowDemo!2026`. These public sample credentials are only
for an explicitly seeded localhost workspace. Do not seed them in a public or
production database. Seeding will not overwrite existing accounts or reset stock.
The dashboard includes a customer-demo switch so checkout can be tried separately
from staff actions.

## Vercel deployment

The root `app.py` exports the application for Vercel's FastAPI runtime. See
[the deployment guide](docs/DEPLOYMENT.md) for project settings, hosted PostgreSQL,
required secrets, migrations, and checks. Vercel does not run the local Docker
database. The local demo sign-in shortcut is hidden on hosted domains.
