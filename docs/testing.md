# Testing Guide

The automated test suite (`tests/test_ettms_suite.py`) covers all 18 required business and security areas without calling external APIs, live GPS services, or real payment gateways:

1. Custom user model, Ethiopian phone normalization (`+251`/`09`/`07`), and password non-exposure
2. Company/tenant data isolation (Company A vs Company B)
3. Customer privacy (cross-customer booking & profile isolation)
4. Branch scoping for dispatchers
5. Booking creation & company-branch consistency validation
6. Controlled booking state transitions & history
7. Driver acceptance and rejection (queue return)
8. Dispatch conflict prevention (driver double-assignment blocked)
9. Vehicle conflict prevention (vehicle double-assignment blocked)
10. Meter fare calculation, minimum fare & dev-only simulated meter ticks
11. Contract fare confirmation & post-confirmation lock immutability
12. Ride-hailing quote expiry enforcement
13. Decimal rounding (`ROUND_HALF_UP`, whole-Birr and cent increments)
14. Historical `FareSnapshot` immutability after `FareRule` updates
15. Payment success/failure & strict `idempotency_key` protection
16. Cancellation & refund rules (partial refund + over-refund guard)
17. Reporting access control, financial metric separation, CSV export & fare adjustment dual-control
18. Append-only `AuditLog` creation & automatic secret redaction

## Running Tests
```bash
# Against PostgreSQL (default configured in .env)
pytest -v

# Against local SQLite (offline/CI convenience)
DB_ENGINE=django.db.backends.sqlite3 DB_NAME=/tmp/ettms_test.sqlite3 DJANGO_DEBUG=True pytest -v
```
