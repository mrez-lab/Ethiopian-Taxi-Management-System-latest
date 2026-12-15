# Security, Privacy & Reliability

## Implemented Controls
- **Environment-based secrets:** `DJANGO_SECRET_KEY`, `DB_PASSWORD`, and security toggles are loaded from `.env` (never committed).
- **Server-side RBAC & Tenant Isolation:** Every ViewSet filters querysets by `company`, `assigned_region`, or `assigned_branch` on the server via `filter_queryset_by_scope()`.
- **Multi-Device Expiring Tokens & Mobile Secure Storage:** API tokens use SHA-256-hashed `UserAuthToken` rows with TTL expiration (`AUTH_TOKEN_TTL_HOURS`), per-device revocation (`/api/v1/auth/sessions/`), and all-device revocation on password reset or `all_devices=true` logout. Flutter stores tokens in `flutter_secure_storage` (Android Keystore / iOS Keychain).
- **Email Verification, Password Reset & Google Sign-In:** 6-digit OTPs and emailed verification/reset link tokens are stored SHA-256-hashed with `EMAIL_OTP_TTL_MINUTES` expiry and a 5-attempt lockout. Request endpoints return generic 200 responses to avoid account enumeration. Google Sign-In validates `aud`, `iss`, `email_verified`, and `exp` via Google's `tokeninfo` endpoint against `GOOGLE_OAUTH_CLIENT_ID`.
- **Audit Client IP & Proxy Safety:** `AuditRequestContextMiddleware` captures client IPs automatically for audit logs using `NUM_PROXIES`-aware `X-Forwarded-For` parsing so spoofed client headers are ignored.
- **Geocoding Proxy:** Place search and reverse geocoding route through cached, rate-limited backend endpoints (`/api/v1/locations/geocode/`, `/api/v1/locations/reverse-geocode/`) with a configurable `GEOCODING_BASE_URL` and `User-Agent`.
- **Rate Limiting:** DRF `ScopedRateThrottle` limits auth (`20/hour` default via `DRF_AUTH_THROTTLE_RATE`), payments (`60/hour`), geocoding (`60/minute` via `DRF_GEOCODE_THROTTLE_RATE`), and GPS pings (`120/minute` via `DRF_GPS_THROTTLE_RATE`).
- **Profile Picture Validation:** Strictly enforces extension allowlist, MIME type allowlist (excluding SVG/HTML), magic-byte signature checks, 5 MB limit, sanitized UUID-suffixed filenames, and CSP/nosniff headers on `/media/`.
- **WebSocket Security:** `AllowedHostsOriginValidator`, `Sec-WebSocket-Protocol` subprotocol auth (`ettms-auth`, `token.<key>`) so tokens are not leaked in URL logs, active-assignment gating, and branch/region scoping.
- **Data Minimization:** Payment models explicitly exclude card PAN, CVV, banking passwords, and mobile-money PINs. `DriverLocation` rejects off-duty and unapproved tracking.
- **Audit Redaction:** `apps.audit.services.sanitize_metadata()` automatically masks sensitive keys (`password`, `token`, `secret`, `cvv`, `pan`, `pin`, `api_key`, `card_number`) without falsely redacting `company` fields.
- **Dual Control:** Finance staff can request a `FareAdjustment`, but only a separate Company Admin (same company) or Super Admin can approve or reject it. Contract proposals cannot be self-confirmed by the proposer.

## Production Hardening Requirements
- Set `DJANGO_DEBUG=False`, a unique 50+ character `DJANGO_SECRET_KEY`, and explicit `DJANGO_ALLOWED_HOSTS`.
- Terminate TLS/HTTPS at Nginx or a load balancer and set `CSRF_COOKIE_SECURE=True`, `SESSION_COOKIE_SECURE=True`, `SECURE_SSL_REDIRECT=True`.
- Disable dev flags: `ENABLE_SIMULATED_METER_DEV_ONLY=False` and `ENABLE_MOCK_PAYMENT_PROVIDER_DEV_ONLY=False`.
- Rotate all passwords and never run `seed_demo_data` in production.
- Schedule automated encrypted PostgreSQL backups (`pg_dump`) and test restores periodically.
