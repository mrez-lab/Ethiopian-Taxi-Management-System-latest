# Functional & Non-Functional Requirements

## Functional Requirements
- **National Multi-Company Operation:** One deployment serves multiple independent Ethiopian taxi companies (`TaxiCompany`), each with branches (`CompanyBranch`) across regions, chartered city administrations, cities, and service zones.
- **Hybrid Service Types:** Every booking specifies `METER`, `CONTRACT`, or `RIDE_HAILING`.
- **Controlled State Transitions:** Enforced server-side via `apps.bookings.services.ALLOWED_TRANSITIONS` with immutable `BookingStatusHistory`.
- **Conflict Prevention:** Dispatch blocks double-assigning any driver or vehicle with an active `OFFERED`/`ACCEPTED` dispatch or `STARTED` trip.
- **Monetary Precision:** All ETB values use `DecimalField(max_digits=12, decimal_places=2)` and `ROUND_HALF_UP`.
- **Immutable Historical Pricing:** Completed trips generate an immutable `FareSnapshot`; post-completion adjustments require the dual-control `FareAdjustment` workflow.
- **Provider-Neutral Payments:** Cash and development-only mock electronic provider with `idempotency_key` enforcement and over-refund protection.

## Non-Functional Requirements
- **Security:** Server-side RBAC, strict queryset tenant scoping, rate throttling on auth/payment endpoints, secret-free audit logs, no card PAN/CVV/PIN storage.
- **Localization:** Default timezone `Africa/Addis_Ababa`, distance in kilometers, currency `ETB`, Ethiopian phone validation (`+251` / `09` / `07`), and `USE_I18N=True` with `en` and `am` (Amharic) configured.
- **Auditability:** Append-only `AuditLog` capturing actor, action, target, and sanitized before/after metadata.
