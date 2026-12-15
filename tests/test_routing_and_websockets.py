"""Automated tests for OSRM/Google Maps routing and Django Channels WebSocket live tracking."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import Mock, patch

import pytest
import requests
from asgiref.sync import async_to_sync, sync_to_async
from channels.testing import WebsocketCommunicator
from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.bookings.models import Booking
from apps.dispatch.models import DispatchAssignment
from apps.locations.routing import (
    GoogleMapsRoutingProvider,
    OSRMRoutingProvider,
    calculate_route,
)
from apps.pricing.models import ServiceType
from config.asgi import application


def test_osrm_routing_provider_parses_response(settings):
    settings.OSRM_BASE_URL = "https://router.project-osrm.org"
    mock_resp = Mock()
    mock_resp.raise_for_status = Mock()
    mock_resp.json.return_value = {
        "code": "Ok",
        "routes": [
            {
                "distance": 5420.0,
                "duration": 780.0,
                "geometry": {"type": "LineString", "coordinates": [[38.78, 8.99], [38.75, 9.03]]},
            }
        ],
    }
    with patch("apps.locations.routing._HTTP_SESSION.get", return_value=mock_resp) as mock_get:
        result = OSRMRoutingProvider().route(
            origin_lat=8.995, origin_lon=38.785, dest_lat=9.033, dest_lon=38.750
        )
    assert mock_get.called
    assert result.provider == "osrm"
    assert result.distance_km == Decimal("5.42")
    assert result.duration_minutes == 13
    assert result.is_fallback_estimate is False
    assert result.geometry_geojson["type"] == "LineString"


def test_google_maps_routing_requires_key_and_parses_response():
    with pytest.raises(ValidationError):
        GoogleMapsRoutingProvider(api_key="").route(
            origin_lat=8.995, origin_lon=38.785, dest_lat=9.033, dest_lon=38.750
        )

    mock_resp = Mock()
    mock_resp.raise_for_status = Mock()
    mock_resp.json.return_value = {
        "status": "OK",
        "routes": [{"legs": [{"distance": {"value": 8150}, "duration": {"value": 1140}}]}],
    }
    with patch("apps.locations.routing._HTTP_SESSION.get", return_value=mock_resp):
        result = GoogleMapsRoutingProvider(api_key="test-key").route(
            origin_lat=8.995, origin_lon=38.785, dest_lat=9.033, dest_lon=38.750
        )
    assert result.provider == "google_maps"
    assert result.distance_km == Decimal("8.15")
    assert result.duration_minutes == 19


def test_calculate_route_falls_back_to_haversine_on_network_error(settings):
    settings.ROUTING_PROVIDER = "osrm"
    settings.ROUTING_ALLOW_HAVERSINE_FALLBACK = True
    with patch("apps.locations.routing._HTTP_SESSION.get", side_effect=requests.Timeout("timed out")):
        result = calculate_route(
            origin_lat=8.995, origin_lon=38.785, dest_lat=9.033, dest_lon=38.750
        )
    assert result.provider == "haversine_fallback"
    assert result.is_fallback_estimate is True
    assert result.distance_km > Decimal("0.50")
    assert result.duration_minutes >= 2


def test_route_estimate_and_auto_quote_endpoints(api_client, demo_env, settings):
    settings.ROUTING_PROVIDER = "haversine"
    api_client.force_authenticate(user=demo_env["cust_user_1"])

    # 1. Route estimate endpoint with company fare calculation
    resp = api_client.post(
        "/api/v1/locations/route-estimate/",
        {
            "pickup_latitude": 8.995,
            "pickup_longitude": 38.785,
            "destination_latitude": 9.033,
            "destination_longitude": 38.750,
            "company": str(demo_env["company_a"].id),
            "branch": str(demo_env["branch_a1"].id),
        },
        format="json",
    )
    assert resp.status_code == 200
    assert resp.data["provider"] == "haversine_fallback"
    assert Decimal(resp.data["estimated_fare_etb"]) > Decimal("0.00")

    # 2. Pricing estimate using coordinates instead of manual distance
    resp_est = api_client.post(
        "/api/v1/pricing/estimate/",
        {
            "company": str(demo_env["company_a"].id),
            "branch": str(demo_env["branch_a1"].id),
            "pickup_latitude": 8.995,
            "pickup_longitude": 38.785,
            "destination_latitude": 9.033,
            "destination_longitude": 38.750,
        },
        format="json",
    )
    assert resp_est.status_code == 200
    assert resp_est.data["routing_provider"] == "haversine_fallback"

    # 3. Booking quote-ride-hailing auto-computes distance & duration from booking coordinates
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        service_zone=demo_env["zone_bole"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.RIDE_HAILING,
        pickup_address="Bole Medhanialem",
        requested_pickup_time=timezone.now(),
        pickup_latitude=Decimal("8.995000"),
        pickup_longitude=Decimal("38.785000"),
        destination_address="Piassa",
        destination_latitude=Decimal("9.033000"),
        destination_longitude=Decimal("38.750000"),
    )
    resp_quote = api_client.post(
        f"/api/v1/bookings/{booking.id}/quote-ride-hailing/",
        {},
        format="json",
    )
    assert resp_quote.status_code == 200
    assert Decimal(resp_quote.data["estimated_distance_km"]) > Decimal("0.00")
    assert Decimal(resp_quote.data["estimated_fare_etb"]) > Decimal("0.00")


@pytest.mark.django_db(transaction=True)
def test_websocket_trip_and_dispatch_live_tracking(demo_env):
    async def _run():
        booking = await sync_to_async(Booking.objects.create)(
            company=demo_env["company_a"],
            branch=demo_env["branch_a1"],
            service_zone=demo_env["zone_bole"],
            customer=demo_env["cust_1"],
            service_type=ServiceType.RIDE_HAILING,
            pickup_address="Bole",
        requested_pickup_time=timezone.now(),
            destination_address="Kazanchis",
            status="ACCEPTED",
        )
        await sync_to_async(DispatchAssignment.objects.create)(
            company=demo_env["company_a"],
            booking=booking,
            driver=demo_env["driver_1"],
            vehicle=demo_env["vehicle_1"],
                status=DispatchAssignment.Status.ACCEPTED,
            expires_at=timezone.now(),
        )

        cust_token, _ = await sync_to_async(Token.objects.get_or_create)(user=demo_env["cust_user_1"])
        driver_token, _ = await sync_to_async(Token.objects.get_or_create)(user=demo_env["drv_user_1"])
        disp_token, _ = await sync_to_async(Token.objects.get_or_create)(user=demo_env["dispatcher_a1"])
        other_admin_token, _ = await sync_to_async(Token.objects.get_or_create)(user=demo_env["admin_b"])

        # Unauthorized cross-company admin cannot join trip room
        unauth_comm = WebsocketCommunicator(
            application, f"/ws/trips/{booking.id}/?token={other_admin_token.key}"
        )
        connected, close_code = await unauth_comm.connect()
        assert not connected
        assert close_code == 4003

        # Cross-company admin cannot join company A dispatch room
        unauth_disp = WebsocketCommunicator(
            application, f"/ws/dispatch/company/{demo_env['company_a'].id}/?token={other_admin_token.key}"
        )
        connected_d, close_d = await unauth_disp.connect()
        assert not connected_d
        assert close_d == 4003

        # Customer & Driver join trip room; Dispatcher joins company dispatch room
        cust_comm = WebsocketCommunicator(application, f"/ws/trips/{booking.id}/?token={cust_token.key}")
        drv_comm = WebsocketCommunicator(application, f"/ws/trips/{booking.id}/?token={driver_token.key}")
        disp_comm = WebsocketCommunicator(
            application, f"/ws/dispatch/company/{demo_env['company_a'].id}/?token={disp_token.key}"
        )

        assert (await cust_comm.connect())[0] is True
        assert (await drv_comm.connect())[0] is True
        assert (await disp_comm.connect())[0] is True

        assert (await cust_comm.receive_json_from())["event"] == "connected"
        assert (await drv_comm.receive_json_from())["event"] == "connected"
        assert (await disp_comm.receive_json_from())["event"] == "connected"

        # Driver sends live GPS update over WebSocket -> Customer receives it
        await drv_comm.send_json_to(
            {
                "type": "location_update",
                "latitude": "9.005123",
                "longitude": "38.775456",
                "accuracy_meters": 6.5,
            }
        )
        cust_msg = await cust_comm.receive_json_from()
        assert cust_msg["event"] == "driver_location"
        assert cust_msg["latitude"] == "9.005123"
        assert cust_msg["source"] == "WEBSOCKET"

        await cust_comm.disconnect()
        await drv_comm.disconnect()
        await disp_comm.disconnect()

    async_to_sync(_run)()
