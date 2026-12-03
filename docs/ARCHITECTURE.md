# Architecture and design notes

## Request path

```mermaid
flowchart LR
  Client[Swagger / API client] --> API[FastAPI routes and validation]
  API --> Auth[JWT identity + current database role]
  Auth --> Service[Order transaction services]
  API --> Inventory[Inventory operations]
  Service --> DB[(PostgreSQL)]
  Inventory --> DB
  DB --> Audit[Stock movement history]
```

This is a single service. It uses synchronous SQLAlchemy sessions in FastAPI's
thread pool. Each request gets a separate session. Mutation routes commit only
after all required writes succeed; the dependency rolls back unfinished work.

## Data model

- `users`: email, Argon2 password hash, role, and account status.
- `products`: SKU, name, integer price in paise, available stock, active status.
- `orders`: customer, idempotency key, request fingerprint, lifecycle, total.
- `order_items`: product, quantity, and unit price captured at checkout.
- `stock_movements`: signed stock change, resulting balance, actor, reason, order.

Unique constraints protect emails, SKUs, customer checkout keys, and product lines
within an order. Check constraints reject negative stock and invalid quantities.
Large balances and totals use 64-bit database integers; monetary calculations
do not use floating-point values.

## Ordering and retries

1. Validate the body and normalize the product/quantity pairs for hashing.
2. Check the customer's existing idempotency key.
3. Insert the new pending order and flush its unique key. A concurrent duplicate
   waits for the winning transaction, then reads that order after rollback.
4. Lock product rows in sorted UUID order. This makes multi-product lock order
   consistent, even when clients send the same products in different orders.
5. Conditionally decrement each stock value and create price snapshots and stock
   movements. An unavailable item fails the entire transaction.
6. Commit once. A later retry returns the saved order without another decrement.

The key is scoped to the authenticated customer. Different items with the same
key return a conflict. Failed orders do not keep their key, allowing a retry
after stock is replenished. Successful keys do not expire in this version.

## Lifecycle

```mermaid
stateDiagram-v2
  [*] --> pending: reserve stock
  pending --> cancelled: restore stock once
  pending --> fulfilled: keep stock reservation
```

The API locks the order row and conditionally transitions only a pending order.
Repeating an already-completed transition returns the current order. Conflicting
transitions return 409. Customers can only inspect/cancel their own orders;
staff and administrators can inspect all orders and fulfill them.

## Why tests use PostgreSQL

SQLite is convenient for fast route and validation tests but ignores `FOR UPDATE`.
The five concurrency tests must run against PostgreSQL to exercise real row
locking, conflicting lifecycle transitions, and unique-key arbitration. CI runs
the complete suite against PostgreSQL. Every test gets an isolated schema in a
dedicated database whose name ends in `_test`.

## Deliberate limits

There is no payment workflow, abandoned-order expiry, refresh-token/logout
revocation system, or frontend. An order reserves stock as soon as it is created.
The stock ledger records changes, but privileged direct database edits remain
outside the API's audit guarantees. A future admin audit log can also record
price and name edits. HTTP rate limiting, deployment hardening, backups, and
monitoring are deployment work, not claims made by this first version.
