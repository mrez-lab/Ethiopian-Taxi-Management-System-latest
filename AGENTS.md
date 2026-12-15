# AGENTS.md — Ethiopian National Hybrid Taxi Management System (ETTMS)

Operational and engineering instructions for AI coding agents working on `Ethiopian-Taxi-Management-System`. Strictly grounded in `docs/architecture.md`, `docs/database.md`, `docs/security.md`, `docs/testing.md`, `docs/deployment.md`, and the existing 13-app Django/DRF + Channels + Flutter codebase.

## 1. Project Identity & Stack

* **Backend:** Django 5.1 + Django REST Framework 3.15 + `drf-spectacular` + Django Channels 4 (`daphne` ASGI)

* **Database:** PostgreSQL (`django.db.backends.postgresql` default; optional `USE_POSTGIS=True`; SQLite allowed only for local/CI testing via `DB_ENGINE=django.db.backends.sqlite3`)

* **Frontend & Mobile:** Bilingual (`en` / `am`) Customer Web App (`templates/web/customer_app.html` served at `/app/`) + Flutter Android/iOS client (`mobile_app/`)

* **Locale & Units:** Currency `ETB` (`Decimal` only, `ROUND_HALF_UP`), distance `km`, timezone `Africa/Addis_Ababa`, Ethiopian phones (`+2519...`, `+2517...`, `09...`, `07...`)

## 2. Non-Negotiable Architecture & Security Rules

1. **Tenant & RBAC Isolation (`apps/accounts/permissions.py`):**

   * Every ViewSet and WebSocket consumer must enforce server-side scoping (`SUPER_ADMIN`, `COMPANY_ADMIN`, `REGIONAL_MANAGER`, `BRANCH_MANAGER`, `DISPATCHER`, `FINANCE_STAFF`, `DRIVER`, `CUSTOMER`) via `filter_queryset_by_scope()`.

   * `CUSTOMER` users may read active companies/branches (`is_active=True`) for booking, and only their own bookings, trips, and payments.

   * `DRIVER` users may only view/act on their own assigned dispatches and trips, and `DriverLocation` must reject off-duty pings (`is_on_duty=False`).

2. **Data Integrity & Immutability (`docs/database.md`):**

   * Never use destructive deletes on operational models; keep `on_delete=models.PROTECT` and deactivate with `is_active=False`.

   * `FareSnapshot` and `AuditLog` are append-only/immutable (`save()` updates and `delete()` raise `PermissionDenied`). Never bypass this.

   * All financial/fare values must use `Decimal` (`quantize_etb()`), never `float`.

   * `FareAdjustment` requires dual control: `FINANCE_STAFF` requests, a separate `COMPANY_ADMIN` or `SUPER_ADMIN` approves.

   * `Payment` and `Refund` mutations must require and enforce unique `idempotency_key` values. Never store card PAN, CVV, banking passwords, or mobile-money PINs.

3. **Audit Redaction (`apps/audit/services.py`):**

   * Log all sensitive state transitions (`BOOKING_STATUS_CHANGED`, `DRIVER_APPROVED`, `PAYMENT_PROCESSED`, `FARE_RULE_CREATED`, etc.) via `log_audit_event()` so `sanitize_metadata()` redacts secrets (`password`, `token`, `secret`, `cvv`, `pan`, `pin`).

4. **Dev-Only & Compliance Guardrails (`docs/deployment.md`, `docs/security.md`):**

   * Keep `ENABLE_SIMULATED_METER_DEV_ONLY=False` and `ENABLE_MOCK_PAYMENT_PROVIDER_DEV_ONLY=False` in production.

   * Never mark demo tariffs (`is_demo_rate=True`) or simulated meter/mock payment outputs as production-certified Ethiopian transport or financial records.

## 3. Performance Guidelines for Any Code Changes

* **Routing (`apps/locations/routing.py`):** Reuse HTTP sessions (`requests.Session`), keep `ROUTING_TIMEOUT_SECONDS` bounded, cache identical route coordinate lookups where appropriate, and avoid blocking ASGI event loops with unguarded synchronous calls.

* **Real-Time Tracking (`apps/trips/consumers.py`, `apps/trips/realtime.py`):** Require `REDIS_URL` (`channels_redis`) in multi-worker production; avoid unbounded `DriverLocation` writes or redundant per-ping `DispatchAssignment` queries inside hot WebSocket loops.

* **Dispatch & Pricing (`apps/dispatch/services.py`, `apps/pricing/services.py`):** Prefer single-query DB exclusions/locking (`select_for_update(skip_locked=True)`) over materializing large ID sets in Python, and keep `FareRule` lookups indexed/cached.

* **Reporting (`apps/reporting/services.py`):** Add DB indexes for date-filtered `ended_at` / `processed_at` queries and combine aggregations where feasible.

* **Repo Hygiene:** Do not commit `.zip` archives, `db.sqlite3`, or `.env` files to git.

## 4. Required Verification Commands Before Any Commit or PR

Always run all three checks from the project root before considering a task complete:

```
# 1. Lint
ruff check .

# 2. Django system check
DB_ENGINE=django.db.backends.sqlite3 python manage.py check

# 3. Full automated test suite (must pass without external APIs or live gateways)
DB_ENGINE=django.db.backends.sqlite3 DB_NAME=/tmp/ettms_test.sqlite3 DJANGO_DEBUG=True pytest tests -v

```

* When modifying models, generate migrations (`python manage.py makemigrations --check --dry-run` must be clean).

* When modifying `/app/` (`templates/web/customer_app.html`) or `mobile_app/`, keep English (`en`) and Amharic (`am`) labels synchronized and preserve `Esri World Street Map` tiles (avoid `tile.openstreetmap.org` and `carto.com` due to `403`/API-key blocks in Codespaces).