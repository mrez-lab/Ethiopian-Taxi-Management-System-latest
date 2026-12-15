"""
Comprehensive automated test suite covering all 18 required ETTMS test areas:
1. Custom user model & role permissions
2. Company/tenant data isolation
3. Customer privacy
4. Branch & service-zone scoping
5. Booking creation & validation
6. Booking status transitions
7. Driver acceptance / rejection
8. Dispatch conflict prevention
9. Vehicle conflict prevention
10. Meter fare calculation & dev-only simulated meter
11. Contract fare confirmation & immutability
12. Ride-hailing quote expiry
13. Decimal rounding
14. Historical fare snapshot immutability
15. Payment success/failure & idempotency
16. Cancellation & refund rules
17. Reporting access control & financial metrics
18. Audit log creation, immutability & secret redaction
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.services import log_audit_event
from apps.bookings.models import Booking, BookingStatus
from apps.bookings.services import (
    accept_and_confirm_booking,
    propose_contract_price,
    quote_ride_hailing_booking,
    transition_booking_status,
)
from apps.dispatch.services import (
    auto_dispatch,
    driver_accept_assignment,
    driver_reject_assignment,
    manual_dispatch,
)
from apps.payments.models import Payment
from apps.payments.services import initiate_payment, process_refund
from apps.pricing.models import ServiceType
from apps.pricing.services import apply_rounding, calculate_fare_from_rule
from apps.trips.services import (
    approve_fare_adjustment,
    complete_trip,
    record_simulated_meter_tick,
    request_fare_adjustment,
    start_trip,
)


def _make_booking(env, *, service_type=ServiceType.METER, branch=None, customer=None, company=None):
    return Booking.objects.create(
        company=company or env["company_a"],
        branch=branch or env["branch_a1"],
        service_zone=env["zone_bole"] if (branch is None or branch == env["branch_a1"]) else None,
        customer=customer or env["cust_1"],
        service_type=service_type,
        pickup_address="Bole Medhanialem",
        destination_address="Mexico Square",
        requested_pickup_time=timezone.now() + timedelta(minutes=10),
        passenger_count=2,
    )


# 1. Custom user model, Ethiopian phone validation, and role permissions
def test_01_custom_user_and_ethiopian_phone_validation(demo_env, api_client):
    assert demo_env["cust_user_1"].phone_number == "+251911100006"  # normalized from 09...
    assert demo_env["cust_user_2"].phone_number == "+251711100007"  # +2517... supported
    with pytest.raises(ValidationError):
        User.objects.create_user(email="bad@test.et", phone_number="+15551234567", full_name="US Phone", password="ValidPassword!2026")

    # API /auth/me must never expose password hash
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    resp = api_client.get("/api/v1/auth/me/")
    assert resp.status_code == 200
    assert "password" not in resp.data


# 2. Company/tenant data isolation
def test_02_company_tenant_data_isolation(demo_env, api_client):
    b_a = _make_booking(demo_env, company=demo_env["company_a"], branch=demo_env["branch_a1"])
    b_b = _make_booking(demo_env, company=demo_env["company_b"], branch=demo_env["branch_b1"])

    api_client.force_authenticate(user=demo_env["admin_a"])
    resp = api_client.get("/api/v1/bookings/")
    ids = {item["id"] for item in resp.data["results"]}
    assert str(b_a.id) in ids
    assert str(b_b.id) not in ids

    # Direct detail access to Company B booking must return 404
    resp_detail = api_client.get(f"/api/v1/bookings/{b_b.id}/")
    assert resp_detail.status_code == 404


# 3. Customer privacy
def test_03_customer_privacy(demo_env, api_client):
    b1 = _make_booking(demo_env, customer=demo_env["cust_1"])
    b2 = _make_booking(demo_env, customer=demo_env["cust_2"])

    api_client.force_authenticate(user=demo_env["cust_user_1"])
    resp = api_client.get("/api/v1/bookings/")
    ids = {item["id"] for item in resp.data["results"]}
    assert str(b1.id) in ids
    assert str(b2.id) not in ids
    assert api_client.get(f"/api/v1/bookings/{b2.id}/").status_code == 404

    # Customer 1 cannot see Customer 2's profile
    prof_resp = api_client.get("/api/v1/customers/")
    prof_ids = {item["id"] for item in prof_resp.data["results"]}
    assert str(demo_env["cust_1"].id) in prof_ids
    assert str(demo_env["cust_2"].id) not in prof_ids


# 4. Branch and service-zone scoping
def test_04_branch_scoping_for_dispatcher(demo_env, api_client):
    b_branch1 = _make_booking(demo_env, branch=demo_env["branch_a1"])
    b_branch2 = _make_booking(demo_env, branch=demo_env["branch_a2"])

    api_client.force_authenticate(user=demo_env["dispatcher_a1"])
    resp = api_client.get("/api/v1/bookings/")
    ids = {item["id"] for item in resp.data["results"]}
    assert str(b_branch1.id) in ids
    assert str(b_branch2.id) not in ids


# 5. Booking creation and validation
def test_05_booking_creation_validation(demo_env, api_client):
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    # Branch from Company B paired with Company A must fail validation
    payload = {
        "company": str(demo_env["company_a"].id),
        "branch": str(demo_env["branch_b1"].id),
        "customer": str(demo_env["cust_1"].id),
        "service_type": ServiceType.METER,
        "pickup_address": "Bole",
        "destination_address": "Piassa",
        "requested_pickup_time": (timezone.now() + timedelta(minutes=15)).isoformat(),
        "passenger_count": 1,
    }
    resp = api_client.post("/api/v1/bookings/", payload, format="json")
    assert resp.status_code == 400


# 6. Booking status transitions
def test_06_booking_status_transitions(demo_env):
    booking = _make_booking(demo_env)
    # Cannot jump directly from REQUESTED to COMPLETED
    with pytest.raises(ValidationError):
        transition_booking_status(booking=booking, new_status=BookingStatus.COMPLETED, actor=demo_env["dispatcher_a1"])

    transition_booking_status(booking=booking, new_status=BookingStatus.CONFIRMED, actor=demo_env["dispatcher_a1"])
    booking.refresh_from_db()
    assert booking.status == BookingStatus.CONFIRMED
    assert booking.status_history.count() == 1


# 7. Driver acceptance / rejection
def test_07_driver_accept_and_reject(demo_env):
    booking = _make_booking(demo_env)
    accept_and_confirm_booking(booking=booking, actor=demo_env["cust_user_1"])
    assignment = manual_dispatch(
        booking=booking, driver=demo_env["driver_1"], vehicle=demo_env["vehicle_1"], dispatcher=demo_env["dispatcher_a1"]
    )
    driver_reject_assignment(assignment=assignment, actor=demo_env["drv_user_1"], reason="Traffic blockage")
    booking.refresh_from_db()
    demo_env["driver_1"].refresh_from_db()
    assert booking.status == BookingStatus.CONFIRMED
    assert demo_env["driver_1"].operational_status == "AVAILABLE"

    # Re-dispatch to driver 2 and accept
    assignment2 = manual_dispatch(
        booking=booking, driver=demo_env["driver_2"], vehicle=demo_env["vehicle_2"], dispatcher=demo_env["dispatcher_a1"]
    )
    driver_accept_assignment(assignment=assignment2, actor=demo_env["drv_user_2"])
    booking.refresh_from_db()
    assert booking.status == BookingStatus.ACCEPTED


# 8. Dispatch conflict prevention (same driver double-assignment)
def test_08_dispatch_driver_conflict_prevention(demo_env):
    b1 = _make_booking(demo_env)
    b2 = _make_booking(demo_env)
    accept_and_confirm_booking(booking=b1, actor=demo_env["cust_user_1"])
    accept_and_confirm_booking(booking=b2, actor=demo_env["cust_user_1"])

    manual_dispatch(booking=b1, driver=demo_env["driver_1"], vehicle=demo_env["vehicle_1"], dispatcher=demo_env["dispatcher_a1"])
    with pytest.raises(ValidationError):
        manual_dispatch(booking=b2, driver=demo_env["driver_1"], vehicle=demo_env["vehicle_2"], dispatcher=demo_env["dispatcher_a1"])


# 9. Vehicle conflict prevention (same vehicle double-assignment)
def test_09_vehicle_conflict_prevention(demo_env):
    b1 = _make_booking(demo_env)
    b2 = _make_booking(demo_env)
    accept_and_confirm_booking(booking=b1, actor=demo_env["cust_user_1"])
    accept_and_confirm_booking(booking=b2, actor=demo_env["cust_user_1"])

    manual_dispatch(booking=b1, driver=demo_env["driver_1"], vehicle=demo_env["vehicle_1"], dispatcher=demo_env["dispatcher_a1"])
    with pytest.raises(ValidationError):
        manual_dispatch(booking=b2, driver=demo_env["driver_2"], vehicle=demo_env["vehicle_1"], dispatcher=demo_env["dispatcher_a1"])


# 10. Meter fare calculation & dev-only simulated meter
def test_10_meter_fare_calculation_and_simulated_meter(demo_env):
    # Minimum fare enforcement
    short_calc = calculate_fare_from_rule(
        fare_rule=demo_env["meter_rule"], distance_km=Decimal("0.5"), duration_minutes=Decimal("2"), waiting_minutes=Decimal("0")
    )
    assert short_calc.minimum_fare_applied is True
    assert short_calc.total_fare_etb == Decimal("80.00")

    # Full meter trip with dev-only simulated ticks
    booking = _make_booking(demo_env, service_type=ServiceType.METER)
    accept_and_confirm_booking(booking=booking, actor=demo_env["cust_user_1"])
    assignment = auto_dispatch(booking=booking, actor=demo_env["dispatcher_a1"])
    driver_accept_assignment(assignment=assignment, actor=assignment.driver.user)

    trip = start_trip(booking=booking, actor=assignment.driver.user, use_simulated_meter_dev_only=True)
    record_simulated_meter_tick(trip=trip, distance_km_delta=Decimal("5.000"), elapsed_seconds=600, waiting_seconds=120)
    completed_trip, snapshot = complete_trip(trip=trip, actor=assignment.driver.user)

    # 50 base + (5*20=100) + (10*2.50=25) + (2*1.50=3) + 5 booking = 183.00 ETB
    assert completed_trip.final_fare_etb == Decimal("183.00")
    assert snapshot.total_fare_etb == Decimal("183.00")
    assert snapshot.is_simulated_meter is True


# 11. Contract fare confirmation and immutability
def test_11_contract_fare_confirmation_and_immutability(demo_env):
    booking = _make_booking(demo_env, service_type=ServiceType.CONTRACT)
    propose_contract_price(booking=booking, agreed_price_etb=Decimal("450.00"), proposed_by=demo_env["dispatcher_a1"])
    accept_and_confirm_booking(booking=booking, actor=demo_env["cust_user_1"])
    booking.refresh_from_db()
    assert booking.contract_locked is True

    # Attempting to silently alter contract price after confirmation must fail
    with pytest.raises(ValidationError):
        propose_contract_price(booking=booking, agreed_price_etb=Decimal("500.00"), proposed_by=demo_env["dispatcher_a1"])

    assignment = auto_dispatch(booking=booking, actor=demo_env["dispatcher_a1"])
    driver_accept_assignment(assignment=assignment, actor=assignment.driver.user)
    trip = start_trip(booking=booking, actor=assignment.driver.user)
    completed, snapshot = complete_trip(trip=trip, actor=assignment.driver.user)
    assert completed.final_fare_etb == Decimal("450.00")
    assert snapshot.contract_price_etb == Decimal("450.00")


# 12. Ride-hailing quote expiry
def test_12_ride_hailing_quote_expiry(demo_env):
    booking = _make_booking(demo_env, service_type=ServiceType.RIDE_HAILING)
    quote_ride_hailing_booking(
        booking=booking, estimated_distance_km=Decimal("8.0"), estimated_duration_minutes=20, actor=demo_env["cust_user_1"]
    )
    assert booking.status == BookingStatus.QUOTED
    assert booking.estimated_fare_etb == Decimal("330.00")  # 60 + 200 + 60 + 10

    # Confirming AFTER quote_expires_at must fail
    expired_time = booking.quote_expires_at + timedelta(seconds=1)
    with pytest.raises(ValidationError):
        accept_and_confirm_booking(booking=booking, actor=demo_env["cust_user_1"], now=expired_time)


# 13. Decimal rounding
def test_13_decimal_rounding():
    assert apply_rounding(Decimal("123.49"), Decimal("1.00")) == Decimal("123.00")
    assert apply_rounding(Decimal("123.50"), Decimal("1.00")) == Decimal("124.00")
    assert apply_rounding(Decimal("123.455"), Decimal("0.01")) == Decimal("123.46")


# 14. Historical fare snapshot immutability
def test_14_historical_fare_snapshot_immutability(demo_env):
    booking = _make_booking(demo_env, service_type=ServiceType.METER)
    accept_and_confirm_booking(booking=booking, actor=demo_env["cust_user_1"])
    assignment = auto_dispatch(booking=booking, actor=demo_env["dispatcher_a1"])
    driver_accept_assignment(assignment=assignment, actor=assignment.driver.user)
    trip = start_trip(booking=booking, actor=assignment.driver.user)
    _, snapshot = complete_trip(
        trip=trip, actor=assignment.driver.user, actual_distance_km=Decimal("4.0"), actual_duration_minutes=Decimal("10")
    )
    original_total = snapshot.total_fare_etb

    # Updating the fare rule later must NOT alter historical snapshot
    demo_env["meter_rule"].per_km_rate_etb = Decimal("99.00")
    demo_env["meter_rule"].save()
    snapshot.refresh_from_db()
    assert snapshot.total_fare_etb == original_total

    # Direct modification or deletion of FareSnapshot must raise PermissionDenied
    snapshot.total_fare_etb = Decimal("1.00")
    with pytest.raises(PermissionDenied):
        snapshot.save()
    with pytest.raises(PermissionDenied):
        snapshot.delete()


# 15. Payment success/failure and idempotency
def test_15_payment_success_failure_and_idempotency(demo_env):
    booking = _make_booking(demo_env)
    p1, created1 = initiate_payment(
        booking=booking, method=Payment.Method.MOCK_ELECTRONIC, amount_etb=Decimal("200.00"),
        idempotency_key="idem-pay-001", actor=demo_env["cust_user_1"],
    )
    assert created1 is True
    assert p1.status == Payment.Status.SUCCEEDED

    # Replaying the exact same idempotency_key returns existing record without double-charging
    p1_dup, created_dup = initiate_payment(
        booking=booking, method=Payment.Method.MOCK_ELECTRONIC, amount_etb=Decimal("200.00"),
        idempotency_key="idem-pay-001", actor=demo_env["cust_user_1"],
    )
    assert created_dup is False
    assert p1_dup.id == p1.id
    assert Payment.objects.filter(booking=booking).count() == 1

    # Simulated failure
    p_fail, _ = initiate_payment(
        booking=booking, method=Payment.Method.MOCK_ELECTRONIC, amount_etb=Decimal("50.00"),
        idempotency_key="idem-pay-fail", actor=demo_env["cust_user_1"],
        provider_metadata={"simulate_failure": True, "failure_reason": "Insufficient balance"},
    )
    assert p_fail.status == Payment.Status.FAILED


# 16. Cancellation and refund rules
def test_16_cancellation_and_refund_rules(demo_env):
    booking = _make_booking(demo_env)
    payment, _ = initiate_payment(
        booking=booking, method=Payment.Method.CASH, amount_etb=Decimal("300.00"),
        idempotency_key="idem-cash-001", actor=demo_env["dispatcher_a1"],
    )
    transition_booking_status(booking=booking, new_status=BookingStatus.CANCELLED, actor=demo_env["cust_user_1"], reason="Plans changed")

    # Partial refund
    r1, created = process_refund(
        payment=payment, amount_etb=Decimal("100.00"), reason="Partial cancellation refund",
        idempotency_key="idem-ref-001", actor=demo_env["finance_a"],
    )
    assert created is True
    payment.refresh_from_db()
    assert payment.status == Payment.Status.PARTIALLY_REFUNDED

    # Over-refund beyond remaining 200 ETB must fail
    with pytest.raises(ValidationError):
        process_refund(
            payment=payment, amount_etb=Decimal("250.00"), reason="Excessive refund",
            idempotency_key="idem-ref-002", actor=demo_env["finance_a"],
        )


# 17. Reporting access control & fare adjustment dual-control
def test_17_reporting_access_control_and_fare_adjustment(demo_env, api_client):
    # Customer denied access to revenue reports
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    assert api_client.get("/api/v1/reporting/revenue/").status_code == 403

    # Complete a contract trip + pay + partial refund
    booking = _make_booking(demo_env, service_type=ServiceType.CONTRACT)
    propose_contract_price(booking=booking, agreed_price_etb=Decimal("500.00"), proposed_by=demo_env["dispatcher_a1"])
    accept_and_confirm_booking(booking=booking, actor=demo_env["cust_user_1"])
    assignment = auto_dispatch(booking=booking, actor=demo_env["dispatcher_a1"])
    driver_accept_assignment(assignment=assignment, actor=assignment.driver.user)
    trip = start_trip(booking=booking, actor=assignment.driver.user)
    complete_trip(trip=trip, actor=assignment.driver.user)

    pay, _ = initiate_payment(booking=booking, method=Payment.Method.CASH, amount_etb=Decimal("500.00"), idempotency_key="rep-pay-1", actor=demo_env["finance_a"])
    process_refund(payment=pay, amount_etb=Decimal("50.00"), reason="Courtesy credit", idempotency_key="rep-ref-1", actor=demo_env["finance_a"])

    # Finance staff gets accurate scoped revenue report + CSV export
    api_client.force_authenticate(user=demo_env["finance_a"])
    resp = api_client.get("/api/v1/reporting/revenue/")
    assert resp.status_code == 200
    assert resp.data["gross_fare_etb"] == "500.00"
    assert resp.data["paid_amount_etb"] == "500.00"
    assert resp.data["refunded_amount_etb"] == "50.00"
    assert resp.data["net_amount_etb"] == "450.00"

    csv_resp = api_client.get("/api/v1/reporting/revenue/?export=csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp["Content-Type"]

    # Company B admin sees 0.00 (tenant isolation on reports)
    api_client.force_authenticate(user=demo_env["admin_b"])
    resp_b = api_client.get("/api/v1/reporting/revenue/")
    assert resp_b.data["gross_fare_etb"] == "0.00"

    # Finance staff cannot self-approve a fare adjustment; Company Admin can
    adj = request_fare_adjustment(trip=trip, adjusted_fare_etb=Decimal("450.00"), reason="Route detour credit", requested_by=demo_env["finance_a"])
    with pytest.raises(PermissionDenied):
        approve_fare_adjustment(adjustment=adj, approver=demo_env["finance_a"])
    approve_fare_adjustment(adjustment=adj, approver=demo_env["admin_a"])
    trip.refresh_from_db()
    assert trip.final_fare_etb == Decimal("450.00")


# 18. Audit log creation, secret redaction & append-only immutability
def test_18_audit_log_creation_and_secret_redaction(demo_env):
    entry = log_audit_event(
        action="SENSITIVE_TEST",
        target_model="accounts.User",
        target_id=demo_env["admin_a"].id,
        actor=demo_env["admin_a"],
        company=demo_env["company_a"],
        after_data={"role": "COMPANY_ADMIN", "password": "plain-secret-value", "mobile_money_pin": "1234"},
    )
    assert entry.after_data["password"] == "[REDACTED]"
    assert entry.after_data["mobile_money_pin"] == "[REDACTED]"
    assert entry.after_data["role"] == "COMPANY_ADMIN"

    # Append-only enforcement
    entry.action = "TAMPERED"
    with pytest.raises(PermissionDenied):
        entry.save()
    with pytest.raises(PermissionDenied):
        entry.delete()
