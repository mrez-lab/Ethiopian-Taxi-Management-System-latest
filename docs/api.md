# REST API v1 Reference

Base URL: `/api/v1/`
OpenAPI Schema: `/api/schema/`
Swagger UI: `/api/docs/`

## Authentication
Token authentication (`Authorization: Token <key>`) and Session authentication are enabled.

### Register Customer
```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/register/ \
  -H "Content-Type: application/json" \
  -d '{
    "email": "rider@example.et",
    "phone_number": "0911223344",
    "full_name": "Abebe Demo",
    "password": "StrongPassword!2026"
  }'
```

### Login
```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/login/ \
  -H "Content-Type: application/json" \
  -d '{"email": "admin@abyssinia-demo.example", "password": "DevOnlyPass!2026"}'
```

## Core Endpoints
- `POST /api/v1/auth/register/` — Public customer signup.
- `POST /api/v1/auth/register-driver/` — Public driver signup (starts `PENDING` admin approval).
- `POST /api/v1/auth/login/`, `POST /api/v1/auth/logout/`
- `GET/PATCH/POST /api/v1/auth/me/` — Current authenticated user profile & validated avatar upload.
- `GET /api/v1/organizations/public-branches/` — Active taxi company branches for driver registration.
- `GET/POST /api/v1/locations/regions/`, `/cities/`, `/service-zones/`
- `POST /api/v1/locations/route-estimate/` — Route distance/duration + optional ETB fare estimates.
- `GET/POST /api/v1/organizations/companies/`, `/branches/`
- `GET /api/v1/customers/` — Scoped to self (for customers) or company/region/branch (for staff).
- `GET/POST /api/v1/drivers/`, `POST /api/v1/drivers/{id}/approve/`, `POST /api/v1/drivers/{id}/suspend/`, `POST /api/v1/drivers/{id}/set-status/`
- `GET/POST /api/v1/driver-locations/` — On-duty GPS pings only (supports `?latest_per_driver=1`).
- `GET/POST /api/v1/vehicles/`, `/driver-vehicle-assignments/`
- `GET /api/v1/pricing/vehicle-categories/` — Bilingual vehicle tier catalog.
- `GET/POST /api/v1/pricing/fare-rules/`, `POST /api/v1/pricing/estimate/`
- `GET/POST /api/v1/bookings/`
  - `GET /api/v1/bookings/open-requests/` — Confirmed unassigned requests matching driver's active vehicle.
  - `POST /api/v1/bookings/{id}/claim/` — Claim an open confirmed request as an eligible driver.
  - `POST /api/v1/bookings/{id}/quote-ride-hailing/`
  - `POST /api/v1/bookings/{id}/propose-contract/`
  - `POST /api/v1/bookings/{id}/confirm/`
  - `POST /api/v1/bookings/{id}/cancel/`
- `GET /api/v1/dispatch/`
  - `POST /api/v1/dispatch/manual/`
  - `POST /api/v1/dispatch/auto/`
  - `POST /api/v1/dispatch/{id}/accept/`
  - `POST /api/v1/dispatch/{id}/reject/`
- `GET /api/v1/trips/`
  - `POST /api/v1/trips/start/`
  - `POST /api/v1/trips/{id}/meter-tick/` (dev-only simulated meter)
  - `POST /api/v1/trips/{id}/complete/`
- `GET /api/v1/fare-adjustments/`
  - `POST /api/v1/fare-adjustments/request_adjustment/`
  - `POST /api/v1/fare-adjustments/{id}/approve/`
  - `POST /api/v1/fare-adjustments/{id}/reject/`
- `GET /api/v1/payments/`
  - `POST /api/v1/payments/initiate/` (requires `idempotency_key`)
  - `POST /api/v1/payments/{id}/confirm-cash/`
  - `POST /api/v1/payments/{id}/refund/` (requires `idempotency_key`)
- `GET /api/v1/reporting/revenue/` (supports `?date_from=YYYY-MM-DD&date_to=YYYY-MM-DD&city=<uuid>&branch=<uuid>&service_type=<type>&export=csv`)
- `GET /api/v1/reporting/operations/`
- `GET /api/v1/reporting/health/`
- `GET /api/v1/audit/logs/`

## WebSockets (Channels ASGI)
Authenticate using `Authorization: Token <key>` or `Sec-WebSocket-Protocol: ettms-auth, token.<key>` (query param `?token=` is disabled when `DJANGO_DEBUG=False` unless `ALLOW_WS_QUERY_TOKEN=True`).
- `ws/trips/<uuid:booking_id>/` — Live trip status & assigned driver GPS room.
- `ws/dispatch/company/<uuid:company_id>/` — Branch/region/company-scoped live fleet console room.
