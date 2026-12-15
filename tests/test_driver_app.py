"""Tests for the Driver Web App (/driver/), driver status toggle, and enriched dispatch offers."""
from __future__ import annotations

import pytest
from django.utils import timezone

from apps.bookings.models import Booking, BookingStatus
from apps.dispatch.services import auto_dispatch
from apps.pricing.models import ServiceType


@pytest.mark.django_db
def test_driver_web_app_renders_themed_page(client):
    resp = client.get("/driver/")
    assert resp.status_code == 200
    body = resp.content.decode("utf-8")
    for marker in (
        "ETTMS Driver Portal",
        "#FDFFD4",
        "#073737",
        "World_Boundaries_and_Places",
        "/api/v1/driver-locations/",
        "/api/v1/trips/start/",
        "setDutyStatus",
    ):
        assert marker in body


@pytest.mark.django_db
def test_driver_can_toggle_duty_status_and_view_enriched_dispatch_offer(api_client, demo_env):
    driver = demo_env["driver_1"]
    api_client.force_authenticate(user=demo_env["drv_user_1"])

    # Toggle OFFLINE then back to AVAILABLE
    off_resp = api_client.post(
        f"/api/v1/drivers/{driver.id}/set-status/",
        {"operational_status": "OFFLINE"},
        format="json",
    )
    assert off_resp.status_code == 200
    assert off_resp.data["operational_status"] == "OFFLINE"

    on_resp = api_client.post(
        f"/api/v1/drivers/{driver.id}/set-status/",
        {"operational_status": "AVAILABLE"},
        format="json",
    )
    assert on_resp.status_code == 200
    assert on_resp.data["operational_status"] == "AVAILABLE"

    # Create confirmed booking and auto-dispatch to driver
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.RIDE_HAILING,
        pickup_address="Bole Airport",
        destination_address="Kazanchis",
        requested_pickup_time=timezone.now(),
        status=BookingStatus.CONFIRMED,
    )
    auto_dispatch(booking=booking, actor=demo_env["admin_a"])

    offers_resp = api_client.get("/api/v1/dispatch/")
    assert offers_resp.status_code == 200
    items = offers_resp.data["results"] if "results" in offers_resp.data else offers_resp.data
    assert len(items) == 1
    assert items[0]["pickup_address"] == "Bole Airport"
    assert items[0]["destination_address"] == "Kazanchis"
    assert items[0]["vehicle_plate"] == demo_env["vehicle_1"].plate_number
    assert items[0]["vehicle_category"] == "ECONOMY"


@pytest.mark.django_db
def test_confirm_booking_auto_dispatches_to_available_driver(api_client, demo_env):
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.METER,
        pickup_address="Meskel Square",
        destination_address="Bole",
        requested_pickup_time=timezone.now(),
        status=BookingStatus.REQUESTED,
    )
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    confirm_resp = api_client.post(f"/api/v1/bookings/{booking.id}/confirm/", {}, format="json")
    assert confirm_resp.status_code == 200
    assert confirm_resp.data["status"] == BookingStatus.ASSIGNED

    api_client.force_authenticate(user=demo_env["drv_user_1"])
    disp_resp = api_client.get("/api/v1/dispatch/")
    assert disp_resp.status_code == 200
    items = disp_resp.data["results"] if "results" in disp_resp.data else disp_resp.data
    assert len(items) == 1
    assert str(items[0]["booking"]) == str(booking.id)


@pytest.mark.django_db
def test_driver_can_list_and_claim_open_confirmed_request(api_client, demo_env):
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.RIDE_HAILING,
        pickup_address="CMC",
        destination_address="Megenagna",
        requested_pickup_time=timezone.now(),
        status=BookingStatus.CONFIRMED,
    )
    api_client.force_authenticate(user=demo_env["drv_user_1"])

    open_resp = api_client.get("/api/v1/bookings/open-requests/")
    assert open_resp.status_code == 200
    assert len(open_resp.data["results"]) == 1
    assert open_resp.data["results"][0]["id"] == str(booking.id)

    claim_resp = api_client.post(f"/api/v1/bookings/{booking.id}/claim/", {}, format="json")
    assert claim_resp.status_code == 200
    assert claim_resp.data["status"] == BookingStatus.ACCEPTED
