"""Tests for Car Type / Vehicle Category selection, pricing multipliers, dispatch matching, and web UI."""
from __future__ import annotations

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.bookings.models import Booking, BookingStatus
from apps.dispatch.services import auto_dispatch, manual_dispatch
from apps.pricing.models import ServiceType
from apps.vehicles.models import DriverVehicleAssignment, Vehicle, VehicleCategory


@pytest.mark.django_db
def test_vehicle_categories_catalog_endpoint(api_client):
    resp = api_client.get("/api/v1/pricing/vehicle-categories/")
    assert resp.status_code == 200
    codes = [item["code"] for item in resp.data["results"]]
    assert codes == ["ECONOMY", "COMFORT", "BUSINESS", "SUV_XL", "MINIBUS", "EV_GREEN"]


@pytest.mark.django_db
def test_web_app_renders_car_type_options(client):
    resp = client.get("/app/")
    assert resp.status_code == 200
    body = resp.content.decode("utf-8")
    for label in ("Economy", "Comfort", "Business", "SUV / XL", "Minibus", "Electric (EV)"):
        assert label in body
    assert 'id="car-type-grid"' in body


@pytest.mark.django_db
def test_route_estimate_and_booking_quote_apply_category_multiplier(api_client, demo_env, settings):
    settings.ROUTING_PROVIDER = "haversine"
    api_client.force_authenticate(user=demo_env["cust_user_1"])

    econ_resp = api_client.post(
        "/api/v1/locations/route-estimate/",
        {
            "pickup_latitude": "8.9950",
            "pickup_longitude": "38.7850",
            "destination_latitude": "9.0330",
            "destination_longitude": "38.7500",
            "company": str(demo_env["company_a"].id),
            "branch": str(demo_env["branch_a1"].id),
            "vehicle_category": VehicleCategory.ECONOMY,
        },
        format="json",
    )
    assert econ_resp.status_code == 200
    assert len(econ_resp.data["category_estimates"]) == 6

    comfort_resp = api_client.post(
        "/api/v1/locations/route-estimate/",
        {
            "pickup_latitude": "8.9950",
            "pickup_longitude": "38.7850",
            "destination_latitude": "9.0330",
            "destination_longitude": "38.7500",
            "company": str(demo_env["company_a"].id),
            "branch": str(demo_env["branch_a1"].id),
            "vehicle_category": VehicleCategory.COMFORT,
        },
        format="json",
    )
    assert comfort_resp.status_code == 200
    assert Decimal(comfort_resp.data["estimated_fare_etb"]) > Decimal(econ_resp.data["estimated_fare_etb"])


@pytest.mark.django_db
def test_dispatch_enforces_vehicle_category_match(demo_env):
    # demo_env["vehicle_1"] defaults to ECONOMY
    comfort_booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.RIDE_HAILING,
        vehicle_category=VehicleCategory.COMFORT,
        pickup_address="Bole",
        destination_address="Piassa",
        requested_pickup_time=timezone.now(),
        status=BookingStatus.CONFIRMED,
    )

    with pytest.raises(ValidationError, match="car type"):
        manual_dispatch(
            booking=comfort_booking,
            driver=demo_env["driver_1"],
            vehicle=demo_env["vehicle_1"],
            dispatcher=demo_env["admin_a"],
        )

    comfort_car = Vehicle.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        make="Toyota",
        model_name="Corolla",
        plate_number="AA-COMFORT-01",
        category=VehicleCategory.COMFORT,
        passenger_capacity=4,
    )
    DriverVehicleAssignment.objects.filter(driver=demo_env["driver_1"], is_active=True).update(is_active=False)
    DriverVehicleAssignment.objects.create(
        company=demo_env["company_a"],
        driver=demo_env["driver_1"],
        vehicle=comfort_car,
        is_active=True,
    )

    assignment = auto_dispatch(booking=comfort_booking, actor=demo_env["admin_a"])
    assert assignment.vehicle == comfort_car
