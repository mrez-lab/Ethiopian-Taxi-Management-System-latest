# Database Design & ER Diagram

## Design Principles
- **Primary Engine:** PostgreSQL (`django.db.backends.postgresql`), configured via environment variables.
- **Optional PostGIS:** Enable `USE_POSTGIS=True` after installing `postgis` and `gdal-bin` on Debian/Ubuntu. Standard `DecimalField` latitude/longitude columns work without PostGIS.
- **Primary Keys:** UUIDv4 primary keys for external-facing entities with composite B-tree indexes on `(company, status, created_at)` and operational foreign keys.
- **Referential Integrity:** `on_delete=models.PROTECT` on all historical operational references (`TaxiCompany`, `CompanyBranch`, `DriverProfile`, `Vehicle`, `Booking`, `Trip`, `FareRule`, `Payment`). Use soft deactivation (`is_active=False`) instead of destructive deletes.
- **Immutability:** `FareSnapshot` and `AuditLog` override `save()` and `delete()` to raise `PermissionDenied` on updates or deletions.

## Entity-Relationship Diagram (Mermaid)

```mermaid
erDiagram
    AdministrativeRegion ||--o{ City : contains
    City ||--o{ ServiceZone : contains
    TaxiCompany ||--o{ CompanyBranch : operates
    AdministrativeRegion ||--o{ CompanyBranch : hosts
    City ||--o{ CompanyBranch : hosts
    CompanyBranch }o--o{ ServiceZone : serves

    TaxiCompany ||--o{ User : scopes
    User ||--o| CustomerProfile : has
    User ||--o| DriverProfile : has

    TaxiCompany ||--o{ DriverProfile : employs
    CompanyBranch ||--o{ DriverProfile : assigns
    DriverProfile ||--o{ DriverLocation : records

    TaxiCompany ||--o{ Vehicle : owns
    CompanyBranch ||--o{ Vehicle : houses
    DriverProfile ||--o{ DriverVehicleAssignment : drives
    Vehicle ||--o{ DriverVehicleAssignment : assigned_to

    TaxiCompany ||--o{ FareRule : defines
    TaxiCompany ||--o{ Booking : receives
    CustomerProfile ||--o{ Booking : creates
    Booking ||--o{ BookingStatusHistory : tracks
    Booking ||--o{ DispatchAssignment : dispatches
    DriverProfile ||--o{ DispatchAssignment : receives
    Vehicle ||--o{ DispatchAssignment : uses

    Booking ||--o| Trip : executes
    Trip ||--o{ MeterEvent : logs
    Trip ||--o| FareSnapshot : freezes
    Trip ||--o{ FareAdjustment : adjusts

    Booking ||--o{ Payment : settles
    Payment ||--o{ Refund : refunds
    TaxiCompany ||--o{ AuditLog : audits
```
