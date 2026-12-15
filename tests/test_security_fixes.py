"""Automated security & workflow tests covering the 5 critical/high audit findings."""
from __future__ import annotations

from decimal import Decimal

import pytest
from django.utils import timezone

from apps.bookings.models import Booking
from apps.dispatch.services import auto_dispatch
from apps.pricing.models import ServiceType


@pytest.mark.django_db
def test_critical_authorization_and_server_fare_checks(api_client, client, demo_env):
    # 1. Create & confirm a Ride-Hailing booking for cust_1
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.RIDE_HAILING,
        pickup_address="Bole <script>alert(1)</script>",
        pickup_latitude=Decimal("9.019200"),
        pickup_longitude=Decimal("38.752500"),
        destination_address="Piassa",
        destination_latitude=Decimal("9.035000"),
        destination_longitude=Decimal("38.746000"),
        requested_pickup_time=timezone.now(),
        status="CONFIRMED",
        estimated_fare_etb=Decimal("250.00"),
    )

    # 2. Issue 3: Customer & another driver cannot submit GPS locations for driver_1
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    r_gps_cust = api_client.post(
        "/api/v1/driver-locations/",
        {
            "driver": str(demo_env["driver_1"].id),
            "latitude": "9.019200",
            "longitude": "38.752500",
            "is_on_duty": True,
            "recorded_at": timezone.now().isoformat(),
        },
        format="json",
    )
    assert r_gps_cust.status_code == 403

    api_client.force_authenticate(user=demo_env["drv_user_2"])
    r_gps_other_drv = api_client.post(
        "/api/v1/driver-locations/",
        {
            "driver": str(demo_env["driver_1"].id),
            "latitude": "9.019200",
            "longitude": "38.752500",
            "is_on_duty": True,
            "recorded_at": timezone.now().isoformat(),
        },
        format="json",
    )
    assert r_gps_other_drv.status_code == 403

    # Driver 1 submits own GPS location -> 201
    api_client.force_authenticate(user=demo_env["drv_user_1"])
    r_gps_ok = api_client.post(
        "/api/v1/driver-locations/",
        {
            "driver": str(demo_env["driver_1"].id),
            "latitude": "9.019200",
            "longitude": "38.752500",
            "is_on_duty": True,
            "recorded_at": timezone.now().isoformat(),
        },
        format="json",
    )
    assert r_gps_ok.status_code == 201

    # 3. Issue 4: Dispatch accept/reject cannot be called by another driver or customer
    assignment = auto_dispatch(booking=booking, actor=demo_env["dispatcher_a1"])
    api_client.force_authenticate(user=demo_env["drv_user_2"])
    r_acc_other = api_client.post(f"/api/v1/dispatch/{assignment.id}/accept/")
    assert r_acc_other.status_code in (403, 404)

    api_client.force_authenticate(user=demo_env["drv_user_1"])
    r_acc_ok = api_client.post(f"/api/v1/dispatch/{assignment.id}/accept/")
    assert r_acc_ok.status_code == 200

    # 4. Issue 2: Customer cannot start or complete a trip
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    r_start_cust = api_client.post("/api/v1/trips/start/", {"booking": str(booking.id)}, format="json")
    assert r_start_cust.status_code == 403

    api_client.force_authenticate(user=demo_env["drv_user_1"])
    r_start_drv = api_client.post("/api/v1/trips/start/", {"booking": str(booking.id)}, format="json")
    assert r_start_drv.status_code == 201
    trip_id = r_start_drv.json()["id"]

    # Customer cannot complete trip or alter distance/fare
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    r_comp_cust = api_client.post(
        f"/api/v1/trips/{trip_id}/complete/",
        {"actual_distance_km": "1.0", "actual_duration_minutes": "1.0"},
        format="json",
    )
    assert r_comp_cust.status_code == 403

    # 5. Issue 1: Premature payment before trip completion is blocked, and driver cannot initiate payment
    r_pay_early = api_client.post(
        "/api/v1/payments/initiate/",
        {"booking": str(booking.id), "method": "CASH", "amount_etb": "10.00", "idempotency_key": "k-early"},
        format="json",
    )
    assert r_pay_early.status_code == 400

    api_client.force_authenticate(user=demo_env["drv_user_1"])
    r_pay_drv = api_client.post(
        "/api/v1/payments/initiate/",
        {"booking": str(booking.id), "method": "CASH", "idempotency_key": "k-drv"},
        format="json",
    )
    assert r_pay_drv.status_code == 403

    # Driver completes trip -> server computes final_fare_etb
    r_comp_drv = api_client.post(
        f"/api/v1/trips/{trip_id}/complete/",
        {"actual_distance_km": "5.0", "actual_duration_minutes": "15.0"},
        format="json",
    )
    assert r_comp_drv.status_code == 200
    final_fare = r_comp_drv.json()["final_fare_etb"]

    # Tampered client payment amount is rejected; server-derived payment succeeds; duplicate is blocked
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    r_pay_tamper = api_client.post(
        "/api/v1/payments/initiate/",
        {"booking": str(booking.id), "method": "CASH", "amount_etb": "1.00", "idempotency_key": "k-tamper"},
        format="json",
    )
    assert r_pay_tamper.status_code == 400

    r_pay_ok = api_client.post(
        "/api/v1/payments/initiate/",
        {"booking": str(booking.id), "method": "CASH", "idempotency_key": "k-ok-1"},
        format="json",
    )
    assert r_pay_ok.status_code == 201
    assert Decimal(r_pay_ok.json()["amount_etb"]) == Decimal(final_fare)

    r_pay_dup = api_client.post(
        "/api/v1/payments/initiate/",
        {"booking": str(booking.id), "method": "CASH", "idempotency_key": "k-ok-2"},
        format="json",
    )
    assert r_pay_dup.status_code == 400

    # 6. Issue 5: XSS escaping & workflow controls present in web templates
    drv_html = client.get("/driver/").content.decode("utf-8")
    assert "esc(a.pickup_address" in drv_html
    assert "watchPosition" in drv_html

    cust_html = client.get("/app/").content.decode("utf-8")
    assert "propose-contract" in cust_html
    assert "agreed_price_etb" in cust_html
    assert "proposed_price_etb" not in cust_html
    assert "cancelCustomerBooking" in cust_html
    assert '100.00' not in cust_html


@pytest.mark.django_db
def test_driver_profile_and_gps_immutability_and_cash_confirmation(api_client, demo_env):
    # 1. Driver cannot change company, branch, or operational_status via PATCH /drivers/{id}/
    api_client.force_authenticate(user=demo_env["drv_user_1"])
    drv = demo_env["driver_1"]
    orig_company_id = drv.company_id
    patch_resp = api_client.patch(
        f"/api/v1/drivers/{drv.id}/",
        {"company": str(demo_env["company_b"].id), "operational_status": "ON_TRIP", "document_metadata_notes": "Updated note"},
        format="json",
    )
    assert patch_resp.status_code == 200
    drv.refresh_from_db()
    assert drv.company_id == orig_company_id
    assert drv.operational_status != "ON_TRIP"
    assert drv.document_metadata_notes == "Updated note"

    # 2. DriverLocation is immutable after creation & resolves driver from authenticated user
    gps_resp = api_client.post(
        "/api/v1/driver-locations/",
        {"latitude": "9.019200", "longitude": "38.752500", "is_on_duty": True, "recorded_at": timezone.now().isoformat()},
        format="json",
    )
    assert gps_resp.status_code == 201
    loc_id = gps_resp.json()["id"]
    assert gps_resp.json()["driver"] == str(drv.id)
    assert api_client.patch(f"/api/v1/driver-locations/{loc_id}/", {"driver": str(demo_env["driver_2"].id)}, format="json").status_code == 405
    assert api_client.delete(f"/api/v1/driver-locations/{loc_id}/").status_code == 405

    # 3. Cash payment requires confirmation & idempotency key cannot cross bookings
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.CONTRACT,
        pickup_address="Bole",
        destination_address="Airport",
        requested_pickup_time=timezone.now(),
        status="REQUESTED",
    )
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    prop = api_client.post(f"/api/v1/bookings/{booking.id}/propose-contract/", {"agreed_price_etb": "450.00"}, format="json")
    assert prop.status_code == 200
    # Proposer cannot self-confirm their own contract price
    assert api_client.post(f"/api/v1/bookings/{booking.id}/confirm/").status_code == 400
    # Counterparty (dispatcher) confirms and locks the contract price
    api_client.force_authenticate(user=demo_env["dispatcher_a1"])
    assert api_client.post(f"/api/v1/bookings/{booking.id}/confirm/").status_code == 200

    from apps.dispatch.models import DispatchAssignment
    assignment = DispatchAssignment.objects.get(booking=booking)
    api_client.force_authenticate(user=demo_env["drv_user_1"])
    assert api_client.post(f"/api/v1/dispatch/{assignment.id}/accept/").status_code == 200
    trip_id = api_client.post("/api/v1/trips/start/", {"booking": str(booking.id)}, format="json").json()["id"]
    assert api_client.post(f"/api/v1/trips/{trip_id}/complete/", {}, format="json").status_code == 200

    # Customer initiates cash -> PENDING (not SUCCEEDED!)
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    pay_resp = api_client.post(
        "/api/v1/payments/initiate/",
        {"booking": str(booking.id), "method": "CASH", "idempotency_key": "cash-idem-1"},
        format="json",
    )
    assert pay_resp.status_code == 201
    pay_id = pay_resp.json()["id"]
    assert pay_resp.json()["status"] == "PENDING"

    # Customer cannot confirm own cash payment
    assert api_client.post(f"/api/v1/payments/{pay_id}/confirm-cash/").status_code == 403

    # Assigned driver confirms cash collection -> SUCCEEDED & RECONCILED
    api_client.force_authenticate(user=demo_env["drv_user_1"])
    conf_resp = api_client.post(f"/api/v1/payments/{pay_id}/confirm-cash/")
    assert conf_resp.status_code == 200
    assert conf_resp.json()["status"] == "SUCCEEDED"
    assert conf_resp.json()["reconciliation_status"] == "RECONCILED"
