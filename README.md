# Ethiopian National Hybrid Taxi Management System (ETTMS)

A modular, multi-company **Django + Django REST Framework + PostgreSQL** backend for national hybrid taxi operations across Ethiopia. Supports **Meter Taxi**, **Contract Taxi (Agreed Price)**, and **App-Based Ride-Hailing** in **ETB (Ethiopian Birr)**, **kilometers**, and **Africa/Addis_Ababa** timezone, with English and Amharic localization readiness.

> **IMPORTANT REGULATORY & SAFETY NOTICE**
> - This software is a first production-minded engineering implementation and is **not** legally certified, officially approved by Ethiopian transport authorities, or penetration-tested.
> - **Tariffs & Regulations:** No official Ethiopian government tariffs, licensing rules, or municipal fare schedules are hard-coded. All bundled demo fare rules are marked `is_demo_rate=True` (**NOT OFFICIAL**) and must be replaced after verifying current requirements with the relevant regional/city transport authorities.
> - **Simulated Meter:** The built-in meter simulation (`SIMULATED_DEV_ONLY`) is strictly for software development and testing. It is **not** a legally approved commercial taximeter.
> - **Payments:** No live Ethiopian electronic payment provider is integrated. Verify provider API documentation, licensing, and commercial terms before integrating any real payment gateway.

## Architecture & Included Modules

- **Backend:** Python 3.11+, Django 5.1, Django REST Framework 3.15, Django Channels 4 (`daphne` ASGI), PostgreSQL (`psycopg`), `django-filter`, `drf-spectacular` (OpenAPI/Swagger), `python-dotenv`, `pytest-django`, `ruff`.
- **13 Domain Apps:** `accounts`, `locations`, `organizations`, `customers`, `drivers`, `vehicles`, `pricing`, `bookings`, `dispatch`, `trips`, `payments`, `reporting`, `audit`.
- **UI & Clients:** Bilingual (`en`/`am`) Customer Web App (`/app/`), Driver Web Portal (`/driver/`), Admin System Health & Stats Dashboard (`/admin-dashboard/`), Django Admin (`/admin/`), OpenAPI/Swagger UI (`/api/docs/`), REST API (`/api/v1/`), WebSocket tracking (`/ws/`), and Flutter passenger client (`mobile_app/`).

## Quick Setup on Debian / Ubuntu

### 1. Install system dependencies
```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip postgresql postgresql-contrib libpq-dev
```

### 2. Create PostgreSQL role and database
```bash
sudo -u postgres psql << 'SQL'
CREATE USER ettms_user WITH PASSWORD 'CHANGE_ME_STRONG_PASSWORD';
CREATE DATABASE ettms_db OWNER ettms_user;
ALTER ROLE ettms_user SET client_encoding TO 'utf8';
ALTER ROLE ettms_user SET default_transaction_isolation TO 'read committed';
ALTER ROLE ettms_user SET timezone TO 'Africa/Addis_Ababa';
GRANT ALL PRIVILEGES ON DATABASE ettms_db TO ettms_user;
SQL
```

### 3. Set up virtual environment and install Python packages
```bash
cd Ethiopian-Taxi-Management-System-latest
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure environment variables
```bash
cp .env.example .env
# Edit .env and set DJANGO_SECRET_KEY, DB_PASSWORD, and DJANGO_ALLOWED_HOSTS
```

### 5. Run checks, migrations, and optional demo data
```bash
python3 manage.py check
python3 manage.py migrate
python3 manage.py createsuperuser
# Optional: seed fictional demonstration data (uses dev-only password)
python3 manage.py seed_demo_data --dev-password "ChangeMeDev!2026"
```

### 6. Start the development server
```bash
python3 manage.py runserver 127.0.0.1:8000
```
- Django Admin: `http://127.0.0.1:8000/admin/`
- API Base: `http://127.0.0.1:8000/api/v1/`
- Interactive OpenAPI / Swagger Docs: `http://127.0.0.1:8000/api/docs/`

## Running Automated Tests

With PostgreSQL (ensure `ettms_user` has `CREATEDB` privilege for test DB creation):
```bash
pytest -v
```

Offline / local SQLite test mode (no PostgreSQL daemon required):
```bash
DB_ENGINE=django.db.backends.sqlite3 DB_NAME=/tmp/ettms_test.sqlite3 DJANGO_DEBUG=True pytest -v
```

## Troubleshooting (Debian / PostgreSQL)

- **`FATAL: Peer authentication failed for user "ettms_user"`**: Ensure `DB_HOST=127.0.0.1` in `.env` so `psycopg` connects over TCP (`md5`/`scram-sha-256`) rather than Unix peer socket auth.
- **`permission denied to create database` during pytest**: Run `sudo -u postgres psql -c "ALTER USER ettms_user CREATEDB;"` in development only.
- **`python3 -m venv` fails on Debian**: Install `sudo apt-get install -y python3-venv`.
- **Port 5432 connection refused**: Check `sudo systemctl status postgresql` and start with `sudo systemctl start postgresql`.

## Documentation Index

- [Architecture & RBAC Matrix](docs/architecture.md)
- [Functional & Non-Functional Requirements](docs/requirements.md)
- [Database Schema & Mermaid ER Diagram](docs/database.md)
- [REST API v1 Reference & Examples](docs/api.md)
- [Security, Privacy & Compliance Guide](docs/security.md)
- [Testing Guide](docs/testing.md)
- [Deployment & Production-Readiness Checklist](docs/deployment.md)
- [Ethiopia Localization & Operational Notes](docs/ethiopia_localization_and_operations.md)

## Implementation Progress Checklist

- [x] Phase 0–1: Environment config, custom User model, PostgreSQL env setup, `.env.example`, `.gitignore`
- [x] Phase 2–3: All 13 domain apps, models, constraints, indexes, migrations, and Django Admin
- [x] Phase 4: Hybrid booking state machine, Decimal ETB pricing engine, contract lock, quote expiry, dev-only simulated meter, dispatch conflict checks, trips, immutable FareSnapshots, provider-neutral payments with idempotency, reporting, audit logs
- [x] Phase 5: Authenticated `/api/v1/` endpoints, tenant/role permissions, pagination/filtering, OpenAPI docs
- [x] Phase 6: Fictional demo data command (`seed_demo_data`) with clearly marked demo rates
- [x] Phase 7–9: Comprehensive automated `pytest` suite, `ruff` lint pass, full documentation
- [x] Phase 10: Docker Compose + Nginx production stack (`Dockerfile`, `docker-compose.yml`, `deploy/nginx/ettms.conf`), multi-device expiring tokens, Gmail SMTP email OTP/link verification & password reset, Google Sign-In (`GOOGLE_OAUTH_CLIENT_ID`), cached geocoding proxy, Driver WebSocket offers (`ws/driver/offers/`), admin contract/dispatch & fare-adjustment panels, `expire_dispatch_offers` & `purge_old_locations` commands, `flutter_secure_storage` mobile client

## Flutter Mobile App Setup
`flutter` SDK is not bundled with the backend repo. From `mobile_app/`:
```bash
flutter pub get
flutter run --dart-define=ETTMS_BASE_URL=http://10.0.2.2:8000
```
