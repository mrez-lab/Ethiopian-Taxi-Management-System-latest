# System Architecture

## Modular Django App Structure

| App | Responsibility | Key Models |
|---|---|---|
| `apps.locations` | National flexible Ethiopian hierarchy | `AdministrativeRegion`, `City`, `ServiceZone` |
| `apps.organizations` | Multi-company tenant & branch management | `TaxiCompany`, `CompanyBranch` |
| `apps.accounts` | Custom User model, Ethiopian phone validation, RBAC & tenant scoping | `User` |
| `apps.customers` | Customer profile & privacy scoping | `CustomerProfile` |
| `apps.drivers` | Driver profiles, approval/suspension, on-duty GPS pings | `DriverProfile`, `DriverLocation` |
| `apps.vehicles` | Fleet registry & driver-vehicle assignment history | `Vehicle`, `DriverVehicleAssignment` |
| `apps.pricing` | Scoped Decimal ETB fare rules & calculation engine | `FareRule` |
| `apps.bookings` | Hybrid bookings (`METER`, `CONTRACT`, `RIDE_HAILING`) & state machine | `Booking`, `BookingStatusHistory` |
| `apps.dispatch` | Manual & automatic dispatch with driver/vehicle conflict guards | `DispatchAssignment` |
| `apps.trips` | Trip lifecycle, dev-only meter simulation, immutable `FareSnapshot`, dual-control `FareAdjustment` | `Trip`, `MeterEvent`, `FareSnapshot`, `FareAdjustment` |
| `apps.payments` | Provider-neutral payment & refund processing with idempotency | `Payment`, `Refund` |
| `apps.reporting` | Tenant-scoped revenue, operational summaries & CSV export | Service-layer aggregations |
| `apps.audit` | Append-only sanitized audit trail | `AuditLog` |

## Role-Based Access Control (RBAC) Matrix

| Role | Tenant Scope | Bookings & Dispatch | Drivers & Vehicles | Pricing & Finance | Audit & Reports |
|---|---|---|---|---|---|
| `SUPER_ADMIN` | All companies | Full | Full | Full | Full |
| `COMPANY_ADMIN` | Own company | Full in company | Full in company | Manage rules, approve fare adjustments | Own company |
| `REGIONAL_MANAGER` | Assigned region | Scoped to region | Scoped to region | View & manage rules | Scoped to region |
| `BRANCH_MANAGER` | Assigned branch | Scoped to branch | Approve/suspend in branch | View | Scoped to branch |
| `DISPATCHER` | Assigned branch | View & dispatch in branch | View & assign in branch | Propose contract price | No revenue report |
| `DRIVER` | Own profile | Own assigned trips only | Own profile & on-duty GPS | None | None |
| `CUSTOMER` | Own profile | Own bookings & trips only | None | Own payments only | None |
| `FINANCE_STAFF` | Own company | View | None | Initiate refunds, request fare adjustments (cannot self-approve) | Own company reports & CSV |

## Hybrid Workflow Summary

1. **Meter Taxi (`METER`)**: Requested -> Confirmed -> Dispatched -> Accepted -> Trip Started (manual or dev-only simulated meter) -> Completed with immutable `FareSnapshot` calculated from active scoped `FareRule`.
2. **Contract Taxi (`CONTRACT`)**: Requested -> Price Proposed (`QUOTED`) -> Accepted & Confirmed (`contract_locked=True`, preventing silent price changes) -> Dispatched -> Completed at exact locked contract price.
3. **Ride-Hailing (`RIDE_HAILING`)**: Requested -> Quoted with `quote_expires_at` (`QUOTED`) -> Confirmed before expiry -> Dispatched -> Completed (using guaranteed quote if flagged, or actuals per policy) with immutable `FareSnapshot`.
