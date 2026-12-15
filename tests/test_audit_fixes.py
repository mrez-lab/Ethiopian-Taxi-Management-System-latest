"""Regression tests covering all security, crash, RBAC, pricing, audit, and UI fixes."""
from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from channels.testing import WebsocketCommunicator
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.audit.services import sanitize_metadata
from apps.bookings.models import Booking, BookingStatus
from apps.bookings.services import (
    accept_and_confirm_booking,
    propose_contract_price,
    transition_booking_status,
)
from apps.dispatch.models import DispatchAssignment
from apps.dispatch.services import (
    driver_accept_assignment,
    expire_stale_dispatch_offers,
    manual_dispatch,
)
from apps.drivers.models import DriverLocation, DriverProfile
from apps.payments.models import Payment
from apps.payments.services import initiate_payment, process_refund
from apps.pricing.models import ServiceType
from apps.trips.models import FareAdjustment, Trip
from apps.trips.realtime import broadcast_driver_location
from apps.trips.services import (
    approve_fare_adjustment,
    complete_trip,
    record_simulated_meter_tick,
    reject_fare_adjustment,
    request_fare_adjustment,
    start_trip,
)
from apps.vehicles.models import DriverVehicleAssignment, Vehicle, VehicleCategory
from config.asgi import application


@pytest.mark.django_db
def test_company_branch_write_access_restricted_to_managers(api_client, demo_env):
    branch_id = demo_env["branch_a1"].id
    payload = {
        "company": str(demo_env["company_a"].id),
        "region": str(demo_env["region_aa"].id),
        "city": str(demo_env["city_aa"].id),
        "code": "HACK-1",
        "name": "Unauthorized Branch",
    }
    # Customer cannot create, patch, or delete branches
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    assert api_client.post("/api/v1/organizations/branches/", payload, format="json").status_code == 403
    assert api_client.patch(f"/api/v1/organizations/branches/{branch_id}/", {"name": "Pwned"}, format="json").status_code == 403
    assert api_client.delete(f"/api/v1/organizations/branches/{branch_id}/").status_code == 403

    # Driver & dispatcher cannot write branches
    api_client.force_authenticate(user=demo_env["drv_user_1"])
    assert api_client.post("/api/v1/organizations/branches/", payload, format="json").status_code == 403
    api_client.force_authenticate(user=demo_env["dispatcher_a1"])
    assert api_client.post("/api/v1/organizations/branches/", payload, format="json").status_code == 403

    # Company A admin cannot create branch on Company B
    api_client.force_authenticate(user=demo_env["admin_a"])
    cross_payload = {**payload, "company": str(demo_env["company_b"].id), "region": str(demo_env["region_or"].id), "city": str(demo_env["city_adama"].id)}
    assert api_client.post("/api/v1/organizations/branches/", cross_payload, format="json").status_code == 403

    # Company A admin can create branch on Company A
    ok = api_client.post("/api/v1/organizations/branches/", payload, format="json")
    assert ok.status_code == 201


@pytest.mark.django_db
def test_profile_picture_rejects_spoofed_html_svg_and_bad_magic_bytes(api_client, demo_env, tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path
    api_client.force_authenticate(user=demo_env["cust_user_1"])

    spoof_html = SimpleUploadedFile("evil.html", b"<script>alert(1)</script>", content_type="image/png")
    assert api_client.patch("/api/v1/auth/me/", {"profile_picture": spoof_html}, format="multipart").status_code == 400

    spoof_svg = SimpleUploadedFile("evil.svg", b"<svg onload=alert(1)></svg>", content_type="image/svg+xml")
    assert api_client.patch("/api/v1/auth/me/", {"profile_picture": spoof_svg}, format="multipart").status_code == 400

    fake_png = SimpleUploadedFile("fake.png", b"not-a-real-png", content_type="image/png")
    assert api_client.patch("/api/v1/auth/me/", {"profile_picture": fake_png}, format="multipart").status_code == 400


@pytest.mark.django_db
def test_registration_validation_returns_400_instead_of_500(api_client, demo_env):
    # Duplicate email
    dup = api_client.post(
        "/api/v1/auth/register/",
        {
            "email": demo_env["cust_user_1"].email,
            "phone_number": "+251911889900",
            "full_name": "Dup Email",
            "password": "StrongPassword!2026",
        },
        format="json",
    )
    assert dup.status_code == 400
    assert "email" in dup.data

    # Invalid Ethiopian phone
    bad_phone = api_client.post(
        "/api/v1/auth/register/",
        {
            "email": "unique1@test.et",
            "phone_number": "+15551234567",
            "full_name": "Bad Phone",
            "password": "StrongPassword!2026",
        },
        format="json",
    )
    assert bad_phone.status_code == 400
    assert "phone_number" in bad_phone.data

    # Weak common password
    weak_pw = api_client.post(
        "/api/v1/auth/register/",
        {
            "email": "unique2@test.et",
            "phone_number": "+251911889911",
            "full_name": "Weak Pw",
            "password": "password12345",
        },
        format="json",
    )
    assert weak_pw.status_code == 400
    assert "password" in weak_pw.data


@pytest.mark.django_db
def test_revenue_report_supports_date_and_city_filters_without_500(api_client, demo_env):
    api_client.force_authenticate(user=demo_env["finance_a"])
    today = timezone.localdate().isoformat()
    resp = api_client.get(
        f"/api/v1/reporting/revenue/?date_from={today}&date_to={today}&city={demo_env['city_aa'].id}"
    )
    assert resp.status_code == 200
    assert resp.data["currency"] == "ETB"

    assert api_client.get("/api/v1/reporting/revenue/?date_from=not-a-date").status_code == 400
    assert api_client.get("/api/v1/reporting/revenue/?city=not-a-uuid").status_code == 400
    assert api_client.get(
        "/api/v1/reporting/revenue/?date_from=2026-12-20&date_to=2026-12-10"
    ).status_code == 400


@pytest.mark.django_db
def test_complete_trip_applies_vehicle_category_multiplier(demo_env):
    suv = Vehicle.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        make="Toyota",
        model_name="Land Cruiser",
        plate_number="AA-SUV-99",
        category=VehicleCategory.SUV_XL,
        passenger_capacity=6,
    )
    DriverVehicleAssignment.objects.filter(driver=demo_env["driver_1"], is_active=True).update(is_active=False)
    DriverVehicleAssignment.objects.create(
        company=demo_env["company_a"], driver=demo_env["driver_1"], vehicle=suv, is_active=True
    )

    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.METER,
        vehicle_category=VehicleCategory.SUV_XL,
        pickup_address="Bole",
        destination_address="CMC",
        requested_pickup_time=timezone.now(),
        passenger_count=2,
    )
    accept_and_confirm_booking(booking=booking, actor=demo_env["cust_user_1"])
    assignment = manual_dispatch(
        booking=booking, driver=demo_env["driver_1"], vehicle=suv, dispatcher=demo_env["dispatcher_a1"]
    )
    driver_accept_assignment(assignment=assignment, actor=demo_env["drv_user_1"])
    trip = start_trip(booking=booking, actor=demo_env["drv_user_1"])
    completed, snapshot = complete_trip(
        trip=trip,
        actor=demo_env["drv_user_1"],
        actual_distance_km=Decimal("4.0"),
        actual_duration_minutes=Decimal("10.0"),
    )
    # Economy: (50 + 80 + 25) + 5 = 160.00; SUV_XL (1.50x): (75 + 120 + 37.50) + 5 = 237.50
    assert completed.final_fare_etb == Decimal("237.50")
    assert snapshot.calculation_inputs["vehicle_category"] == VehicleCategory.SUV_XL
    assert snapshot.calculation_inputs["category_multiplier"] == "1.50"


def test_audit_sanitize_metadata_does_not_redact_company():
    cleaned = sanitize_metadata(
        {
            "company": "ABYSSINIA",
            "company_id": "123",
            "company_name": "Demo PLC",
            "dispatch_panel": "ok",
            "mapping": "v1",
            "password": "secret",
            "mobile_money_pin": "4321",
            "card_pan": "4111111111111111",
            "api_key": "sk-test",
        }
    )
    assert cleaned["company"] == "ABYSSINIA"
    assert cleaned["company_id"] == "123"
    assert cleaned["company_name"] == "Demo PLC"
    assert cleaned["dispatch_panel"] == "ok"
    assert cleaned["mapping"] == "v1"
    assert cleaned["password"] == "[REDACTED]"
    assert cleaned["mobile_money_pin"] == "[REDACTED]"
    assert cleaned["card_pan"] == "[REDACTED]"
    assert cleaned["api_key"] == "[REDACTED]"


@pytest.mark.django_db
def test_broadcast_driver_location_serializes_decimal_accuracy_as_json(demo_env):
    loc = DriverLocation.objects.create(
        company=demo_env["company_a"],
        driver=demo_env["driver_1"],
        latitude=Decimal("9.010000"),
        longitude=Decimal("38.760000"),
        accuracy_meters=Decimal("4.25"),
        source=DriverLocation.Source.GPS,
        is_on_duty=True,
        recorded_at=timezone.now(),
    )
    sent_payloads = []

    class DummyLayer:
        async def group_send(self, group, message):
            json.dumps(message)  # Must be strictly JSON-serializable for Redis
            sent_payloads.append((group, message))

    with patch("apps.trips.realtime.get_channel_layer", return_value=DummyLayer()):
        broadcast_driver_location(loc)

    assert len(sent_payloads) >= 1
    assert sent_payloads[0][1]["accuracy_meters"] == 4.25


@pytest.mark.django_db
def test_cancel_in_progress_booking_cleans_up_trip_dispatch_and_driver(demo_env):
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.METER,
        pickup_address="Bole",
        destination_address="Piassa",
        requested_pickup_time=timezone.now(),
    )
    accept_and_confirm_booking(booking=booking, actor=demo_env["cust_user_1"])
    assignment = manual_dispatch(
        booking=booking,
        driver=demo_env["driver_1"],
        vehicle=demo_env["vehicle_1"],
        dispatcher=demo_env["dispatcher_a1"],
    )
    driver_accept_assignment(assignment=assignment, actor=demo_env["drv_user_1"])
    trip = start_trip(booking=booking, actor=demo_env["drv_user_1"])

    transition_booking_status(
        booking=booking, new_status=BookingStatus.CANCELLED, actor=demo_env["dispatcher_a1"], reason="Emergency"
    )
    assignment.refresh_from_db()
    trip.refresh_from_db()
    demo_env["driver_1"].refresh_from_db()
    assert assignment.status == DispatchAssignment.Status.CANCELLED
    assert trip.status == Trip.Status.CANCELLED
    assert demo_env["driver_1"].operational_status == DriverProfile.OperationalStatus.AVAILABLE


@pytest.mark.django_db
def test_contract_self_confirm_and_booking_tampering_blocked(api_client, demo_env):
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.CONTRACT,
        pickup_address="Bole",
        destination_address="Adama",
        requested_pickup_time=timezone.now(),
    )
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    # Cannot mutate contract price or guaranteed flag via PATCH
    assert api_client.patch(
        f"/api/v1/bookings/{booking.id}/", {"contract_agreed_price_etb": "0.01"}, format="json"
    ).status_code == 403
    # Propose contract price -> self-confirm blocked
    assert api_client.post(
        f"/api/v1/bookings/{booking.id}/propose-contract/", {"agreed_price_etb": "10.00"}, format="json"
    ).status_code == 200
    assert api_client.post(f"/api/v1/bookings/{booking.id}/confirm/").status_code == 400
    # Missing/bad decimal returns 400 (not 404 or 500)
    assert api_client.post(f"/api/v1/bookings/{booking.id}/propose-contract/", {}, format="json").status_code == 400
    assert api_client.post(
        f"/api/v1/bookings/{booking.id}/propose-contract/", {"agreed_price_etb": "abc"}, format="json"
    ).status_code == 400

    # Staff can confirm customer's proposed price
    propose_contract_price(booking=booking, agreed_price_etb=Decimal("400.00"), proposed_by=demo_env["cust_user_1"])
    api_client.force_authenticate(user=demo_env["dispatcher_a1"])
    assert api_client.post(f"/api/v1/bookings/{booking.id}/confirm/").status_code == 200


@pytest.mark.django_db
def test_vehicle_fare_rule_and_driver_rbac_fixes(api_client, demo_env):
    # Cross-company vehicle write blocked for Company A admin
    api_client.force_authenticate(user=demo_env["admin_a"])
    assert api_client.post(
        "/api/v1/vehicles/",
        {
            "company": str(demo_env["company_b"].id),
            "branch": str(demo_env["branch_b1"].id),
            "make": "Toyota",
            "model_name": "Yaris",
            "plate_number": "XB-123",
        },
        format="json",
    ).status_code == 403

    # Dispatcher cannot create vehicles or patch drivers
    api_client.force_authenticate(user=demo_env["dispatcher_a1"])
    assert api_client.post(
        "/api/v1/vehicles/",
        {
            "company": str(demo_env["company_a"].id),
            "branch": str(demo_env["branch_a1"].id),
            "make": "Toyota",
            "model_name": "Yaris",
            "plate_number": "XA-123",
        },
        format="json",
    ).status_code == 403
    assert api_client.patch(
        f"/api/v1/drivers/{demo_env['driver_1'].id}/", {"company": str(demo_env["company_b"].id)}, format="json"
    ).status_code == 403

    # Customer cannot list drivers even if company is set
    cust = demo_env["cust_user_1"]
    cust.company = demo_env["company_a"]
    cust.save(update_fields=["company"])
    api_client.force_authenticate(user=cust)
    drv_list = api_client.get("/api/v1/drivers/").json()
    items = drv_list["results"] if isinstance(drv_list, dict) else drv_list
    assert items == []

    # Offline driver cannot submit GPS ping even with is_on_duty=True
    drv = demo_env["driver_1"]
    drv.operational_status = DriverProfile.OperationalStatus.OFFLINE
    drv.save(update_fields=["operational_status"])
    api_client.force_authenticate(user=demo_env["drv_user_1"])
    assert api_client.post(
        "/api/v1/driver-locations/",
        {
            "latitude": "9.019200",
            "longitude": "38.752500",
            "is_on_duty": True,
            "recorded_at": timezone.now().isoformat(),
        },
        format="json",
    ).status_code == 400


@pytest.mark.django_db
def test_superuser_cannot_self_approve_fare_adjustment_and_reject_works(demo_env):
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.CONTRACT,
        pickup_address="Bole",
        destination_address="Piassa",
        requested_pickup_time=timezone.now(),
    )
    propose_contract_price(booking=booking, agreed_price_etb=Decimal("300.00"), proposed_by=demo_env["dispatcher_a1"])
    accept_and_confirm_booking(booking=booking, actor=demo_env["cust_user_1"])
    a = manual_dispatch(
        booking=booking, driver=demo_env["driver_1"], vehicle=demo_env["vehicle_1"], dispatcher=demo_env["dispatcher_a1"]
    )
    driver_accept_assignment(assignment=a, actor=demo_env["drv_user_1"])
    trip = start_trip(booking=booking, actor=demo_env["drv_user_1"])
    complete_trip(trip=trip, actor=demo_env["drv_user_1"])

    adj = request_fare_adjustment(
        trip=trip, adjusted_fare_etb=Decimal("250.00"), reason="Detour", requested_by=demo_env["super_admin"]
    )
    with pytest.raises(PermissionDenied):
        approve_fare_adjustment(adjustment=adj, approver=demo_env["super_admin"])

    reject_fare_adjustment(adjustment=adj, approver=demo_env["admin_a"], reason="Not justified")
    adj.refresh_from_db()
    assert adj.status == FareAdjustment.Status.REJECTED


@pytest.mark.django_db
def test_expire_stale_dispatch_offers_and_refund_validation(demo_env):
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.METER,
        pickup_address="Bole",
        destination_address="Piassa",
        requested_pickup_time=timezone.now(),
        status=BookingStatus.CONFIRMED,
    )
    assignment = manual_dispatch(
        booking=booking,
        driver=demo_env["driver_1"],
        vehicle=demo_env["vehicle_1"],
        dispatcher=demo_env["dispatcher_a1"],
        timeout_seconds=1,
    )
    assignment.expires_at = timezone.now() - timedelta(seconds=5)
    assignment.save(update_fields=["expires_at"])

    assert expire_stale_dispatch_offers(company=demo_env["company_a"]) == 1
    assignment.refresh_from_db()
    booking.refresh_from_db()
    demo_env["driver_1"].refresh_from_db()
    assert assignment.status == DispatchAssignment.Status.TIMED_OUT
    assert booking.status == BookingStatus.CONFIRMED
    assert demo_env["driver_1"].operational_status == DriverProfile.OperationalStatus.AVAILABLE

    # Blank refund idempotency_key or reason rejected
    pay, _ = initiate_payment(
        booking=booking,
        method=Payment.Method.CASH,
        amount_etb=Decimal("100.00"),
        idempotency_key="audit-ref-pay",
        actor=demo_env["finance_a"],
    )
    with pytest.raises(ValidationError):
        process_refund(
            payment=pay, amount_etb=Decimal("10.00"), reason="", idempotency_key="r1", actor=demo_env["finance_a"]
        )
    with pytest.raises(ValidationError):
        process_refund(
            payment=pay, amount_etb=Decimal("10.00"), reason="ok", idempotency_key="   ", actor=demo_env["finance_a"]
        )


@pytest.mark.django_db
def test_meter_tick_rejects_negative_and_seed_commands_guard_non_debug(demo_env, settings):
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.METER,
        pickup_address="Bole",
        destination_address="Piassa",
        requested_pickup_time=timezone.now(),
    )
    accept_and_confirm_booking(booking=booking, actor=demo_env["cust_user_1"])
    a = manual_dispatch(
        booking=booking, driver=demo_env["driver_1"], vehicle=demo_env["vehicle_1"], dispatcher=demo_env["dispatcher_a1"]
    )
    driver_accept_assignment(assignment=a, actor=demo_env["drv_user_1"])
    trip = start_trip(booking=booking, actor=demo_env["drv_user_1"], use_simulated_meter_dev_only=True)
    with pytest.raises(ValidationError):
        record_simulated_meter_tick(trip=trip, distance_km_delta=Decimal("-1.0"), elapsed_seconds=60)
    with pytest.raises(ValidationError):
        record_simulated_meter_tick(trip=trip, distance_km_delta=Decimal("1.0"), elapsed_seconds=-10)

    settings.DEBUG = False
    with pytest.raises(CommandError):
        call_command("seed_demo_data")
    with pytest.raises(CommandError):
        call_command("seed_demo")


@pytest.mark.django_db(transaction=True)
def test_websocket_subprotocol_auth_and_rejected_driver_blocked(demo_env):
    async def _run():
        booking = await sync_to_async(Booking.objects.create)(
            company=demo_env["company_a"],
            branch=demo_env["branch_a1"],
            customer=demo_env["cust_1"],
            service_type=ServiceType.RIDE_HAILING,
            pickup_address="Bole",
            destination_address="Piassa",
            requested_pickup_time=timezone.now(),
            status=BookingStatus.CONFIRMED,
        )
        await sync_to_async(DispatchAssignment.objects.create)(
            company=demo_env["company_a"],
            booking=booking,
            driver=demo_env["driver_2"],
            vehicle=demo_env["vehicle_2"],
            status=DispatchAssignment.Status.REJECTED,
        )
        cust_token, _ = await sync_to_async(Token.objects.get_or_create)(user=demo_env["cust_user_1"])
        drv2_token, _ = await sync_to_async(Token.objects.get_or_create)(user=demo_env["drv_user_2"])

        # Subprotocol auth succeeds for customer without ?token= in URL
        cust_comm = WebsocketCommunicator(
            application,
            f"/ws/trips/{booking.id}/",
            subprotocols=["ettms-auth", f"token.{cust_token.key}"],
        )
        connected, subproto = await cust_comm.connect()
        assert connected is True
        assert subproto == "ettms-auth"
        assert (await cust_comm.receive_json_from())["event"] == "connected"
        await cust_comm.disconnect()

        # Driver who REJECTED the offer cannot join trip tracking room
        rej_comm = WebsocketCommunicator(
            application,
            f"/ws/trips/{booking.id}/",
            subprotocols=["ettms-auth", f"token.{drv2_token.key}"],
        )
        connected_r, code_r = await rej_comm.connect()
        assert connected_r is False
        assert code_r == 4003

    async_to_sync(_run)()


@pytest.mark.django_db
def test_web_templates_xss_and_field_fixes(client):
    adm = client.get("/admin-dashboard/").content.decode("utf-8")
    assert "v.category || \"ECONOMY\"" in adm
    assert "v.vehicle_category" not in adm
    assert "/api/v1/auth/logout/" in adm
    assert "latest_per_driver=1" in adm
    assert "safeMediaUrl(me.profile_picture_url)" in adm

    drv = client.get("/driver/").content.decode("utf-8")
    assert "esc(t.pickup_address)" in drv
    assert "esc(b.company_name)" in drv
    assert "stopDriverBackgroundTasks" in drv
    assert 'value="5.2"' not in drv
    assert 'value="14"' not in drv

    cust = client.get("/app/").content.decode("utf-8")
    assert "seed_demo_data" in cust
    assert "ettms-auth" in cust
    assert "?token=" not in cust
    assert "esc(p.method)" in cust
    assert "line.textContent" in cust
