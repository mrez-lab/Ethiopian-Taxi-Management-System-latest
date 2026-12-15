# Deployment & Production-Readiness Checklist (Debian / Ubuntu)

## Recommended Production Stack
- Debian 12 / Ubuntu 24.04 LTS
- Python 3.11+ in a dedicated virtual environment
- **Daphne (ASGI)** behind Nginx (with WebSocket upgrade headers and Let's Encrypt HTTPS certificates) — required for Django Channels `/ws/` live tracking; do not use WSGI-only Gunicorn alone for WebSockets
- Redis (`REDIS_URL`) for `channels_redis` multi-worker WebSocket channel layer and shared cache
- PostgreSQL 15+ (with automated `pg_dump` backups and WAL archiving)
- Nginx serving `/static/` (`collectstatic`) and `/media/` (with `X-Content-Type-Options: nosniff`) while `SERVE_STATIC_AND_MEDIA=False`

## Docker Compose Quickstart (PostgreSQL + Redis + Daphne + Scheduler + Nginx)
```bash
cp .env.example .env
# Set DJANGO_SECRET_KEY, POSTGRES_PASSWORD, DJANGO_ALLOWED_HOSTS, FRONTEND_BASE_URL,
# Gmail App Password (EMAIL_HOST_USER / EMAIL_HOST_PASSWORD), and optional GOOGLE_OAUTH_CLIENT_ID.
docker compose up -d --build
```
Services included:
- `db` (`postgres:16-alpine`) and `redis` (`redis:7-alpine`) with healthchecks
- `web` running `migrate`, `collectstatic`, and `daphne --proxy-headers config.asgi:application`
- `scheduler` running `expire_dispatch_offers` every 60s and `purge_old_locations --days ${GPS_RETENTION_DAYS:-30}` daily
- `nginx` serving `/static/`, hardened `/media/` (`nosniff` + sandbox CSP), and WebSocket-upgraded `/ws/`

## Gmail SMTP & Google OAuth Setup
- **Email Verification & Password Reset (Gmail):** Do **not** use your regular Gmail password. Enable 2-Step Verification on the Google account, create an **App Password**, and set:
  - `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`
  - `EMAIL_HOST=smtp.gmail.com`, `EMAIL_PORT=587`, `EMAIL_USE_TLS=True`
  - `EMAIL_HOST_USER=your-account@gmail.com`
  - `EMAIL_HOST_PASSWORD=<16-char Google App Password>`
  - `DEFAULT_FROM_EMAIL=ETTMS <your-account@gmail.com>`
  - `FRONTEND_BASE_URL=https://your-domain.et`
- **Google Sign-In:** In Google Cloud Console -> APIs & Services -> Credentials -> Create **OAuth 2.0 Client ID (Web application)**, add your origin (e.g. `https://your-domain.et` and `http://127.0.0.1:8000` for local testing) to **Authorized JavaScript origins**, and set `GOOGLE_OAUTH_CLIENT_ID=<client-id>.apps.googleusercontent.com`.

## Scheduled Maintenance Commands
```bash
python manage.py expire_dispatch_offers
python manage.py purge_old_locations --days 30
python manage.py purge_old_locations --days 30 --dry-run
```

## Backup & Restore Commands
```bash
# Backup
pg_dump -U ettms_user -h 127.0.0.1 -F c ettms_db > ettms_backup_$(date +%F).dump

# Restore
pg_restore -U ettms_user -h 127.0.0.1 -d ettms_db --clean --if-exists ettms_backup_YYYY-MM-DD.dump
```

## Production-Readiness Checklist
- [ ] `DJANGO_DEBUG=False` and strong random `DJANGO_SECRET_KEY` set in environment (startup fails fast if missing)
- [ ] `ENABLE_SIMULATED_METER_DEV_ONLY=False` and `ENABLE_MOCK_PAYMENT_PROVIDER_DEV_ONLY=False`
- [ ] `SERVE_STATIC_AND_MEDIA=False` and `ALLOW_WS_QUERY_TOKEN=False`
- [ ] `REDIS_URL` configured for multi-worker Channels WebSockets
- [ ] Explicit `CSRF_TRUSTED_ORIGINS` (no wildcards) and `DJANGO_ALLOWED_HOSTS` set
- [ ] HTTPS enabled with `CSRF_COOKIE_SECURE=True`, `SESSION_COOKIE_SECURE=True`, `SECURE_SSL_REDIRECT=True`, `SECURE_HSTS_SECONDS=31536000`
- [ ] PostgreSQL credentials rotated and least-privilege DB role configured
- [ ] Self-hosted OSRM or licensed routing API configured (avoid public demo OSRM/Nominatim endpoints)
- [ ] Official Ethiopian municipal/regional tariffs verified and entered (all `is_demo_rate=True` rules removed)
- [ ] Taximeter hardware certification verified with relevant Ethiopian transport authorities
- [ ] Electronic payment provider API, business eligibility, and commercial terms verified and integrated
- [ ] Independent security review and load testing completed
- [ ] Monitoring, structured log aggregation, and automated DB backup restoration tested
