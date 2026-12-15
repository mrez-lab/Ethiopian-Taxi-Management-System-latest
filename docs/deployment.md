# Deployment & Production-Readiness Checklist (Debian / Ubuntu)

## Recommended Production Stack
- Debian 12 / Ubuntu 24.04 LTS
- Python 3.11+ in a dedicated virtual environment
- **Daphne (ASGI)** behind Nginx (with WebSocket upgrade headers and Let's Encrypt HTTPS certificates) — required for Django Channels `/ws/` live tracking; do not use WSGI-only Gunicorn alone for WebSockets
- Redis (`REDIS_URL`) for `channels_redis` multi-worker WebSocket channel layer and shared cache
- PostgreSQL 15+ (with automated `pg_dump` backups and WAL archiving)
- Nginx serving `/static/` (`collectstatic`) and `/media/` (with `X-Content-Type-Options: nosniff`) while `SERVE_STATIC_AND_MEDIA=False`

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
