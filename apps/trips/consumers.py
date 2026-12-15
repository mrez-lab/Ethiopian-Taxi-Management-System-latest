"""Django Channels WebSocket consumers for live trip tracking and dispatcher fleet monitoring."""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from apps.accounts.models import UserRole
from apps.bookings.models import Booking
from apps.dispatch.models import DispatchAssignment
from apps.drivers.models import DriverLocation, DriverProfile
from apps.trips.realtime import (
    dispatch_company_group_name,
    driver_offers_group_name,
    trip_group_name,
)


@database_sync_to_async
def _user_can_access_booking(user, booking_id: str) -> tuple[bool, bool]:
    """Return (allowed, is_assigned_driver)."""
    if not user or not user.is_authenticated or not user.is_active:
        return False, False
    booking = Booking.objects.select_related("company", "branch", "customer").filter(id=booking_id).first()
    if not booking:
        return False, False

    if user.is_super_admin:
        return True, False
    if user.role == UserRole.CUSTOMER:
        return booking.customer.user_id == user.id, False
    if user.role == UserRole.DRIVER:
        is_assigned = booking.dispatch_assignments.filter(
            driver__user_id=user.id,
            status__in=DispatchAssignment.ACTIVE_STATUSES,
        ).exists()
        return is_assigned, is_assigned
    if user.role == UserRole.COMPANY_ADMIN:
        return user.company_id == booking.company_id, False
    if user.role == UserRole.REGIONAL_MANAGER:
        return user.company_id == booking.company_id and user.assigned_region_id == booking.branch.region_id, False
    if user.role in {UserRole.BRANCH_MANAGER, UserRole.DISPATCHER}:
        return user.company_id == booking.company_id and user.assigned_branch_id == booking.branch_id, False
    return False, False


@database_sync_to_async
def _user_can_access_company_dispatch(user, company_id: str) -> tuple[bool, dict]:
    if not user or not user.is_authenticated or not user.is_active:
        return False, {}
    if user.is_super_admin:
        return True, {"scope": "all"}
    if user.role == UserRole.COMPANY_ADMIN and str(user.company_id) == str(company_id):
        return True, {"scope": "company"}
    if user.role == UserRole.REGIONAL_MANAGER and str(user.company_id) == str(company_id) and user.assigned_region_id:
        return True, {"scope": "region", "region_id": str(user.assigned_region_id)}
    if (
        user.role in {UserRole.BRANCH_MANAGER, UserRole.DISPATCHER}
        and str(user.company_id) == str(company_id)
        and user.assigned_branch_id
    ):
        return True, {"scope": "branch", "branch_id": str(user.assigned_branch_id)}
    return False, {}


def _event_matches_scope(scope_info: dict, event: dict) -> bool:
    scope_type = scope_info.get("scope")
    if scope_type in {"all", "company"}:
        return True
    if scope_type == "region":
        return event.get("region_id") == scope_info.get("region_id")
    if scope_type == "branch":
        return event.get("branch_id") == scope_info.get("branch_id")
    return False


@database_sync_to_async
def _record_driver_ws_ping(user, latitude, longitude, accuracy_meters):
    driver = DriverProfile.objects.select_related("branch").filter(user=user, is_active=True).first()
    if not driver or driver.approval_status != DriverProfile.ApprovalStatus.APPROVED:
        return None, False
    if driver.operational_status in {
        DriverProfile.OperationalStatus.OFFLINE,
        DriverProfile.OperationalStatus.SUSPENDED,
    }:
        return None, False
    try:
        lat_dec = Decimal(str(latitude))
        lon_dec = Decimal(str(longitude))
    except (InvalidOperation, ValueError, TypeError):
        return None, False
    if not (lat_dec.is_finite() and lon_dec.is_finite()):
        return None, False
    if not (Decimal("-90") <= lat_dec <= Decimal("90") and Decimal("-180") <= lon_dec <= Decimal("180")):
        return None, False

    acc_dec = None
    if accuracy_meters is not None:
        try:
            acc_cand = Decimal(str(accuracy_meters))
            if acc_cand.is_finite() and acc_cand >= Decimal("0"):
                acc_dec = acc_cand.quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError, TypeError):
            acc_dec = None

    min_interval = int(getattr(settings, "DRIVER_LOCATION_MIN_INTERVAL_SECONDS", 5))
    throttle_key = f"ws_gps_db:{driver.id}"
    if min_interval > 0 and cache.get(throttle_key):
        return driver, False
    loc = DriverLocation.objects.create(
        company=driver.company,
        driver=driver,
        latitude=lat_dec.quantize(Decimal("0.000001")),
        longitude=lon_dec.quantize(Decimal("0.000001")),
        accuracy_meters=acc_dec,
        source=DriverLocation.Source.WEBSOCKET,
        is_on_duty=True,
        recorded_at=timezone.now(),
    )
    if min_interval > 0:
        cache.set(throttle_key, 1, timeout=min_interval)
    return loc, True


class TripTrackingConsumer(AsyncWebsocketConsumer):
    """WebSocket room for a single booking/trip: ws/trips/<booking_id>/"""

    async def connect(self):
        self.booking_id = str(self.scope["url_route"]["kwargs"]["booking_id"])
        self.group_name = trip_group_name(self.booking_id)
        allowed, is_driver = await _user_can_access_booking(self.scope.get("user"), self.booking_id)
        if not allowed:
            await self.close(code=4003)
            return
        self.is_assigned_driver = is_driver
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        subprotocol = self.scope.get("ws_subprotocol")
        if subprotocol:
            await self.accept(subprotocol=subprotocol)
        else:
            await self.accept()
        await self.send(text_data=json.dumps({"event": "connected", "booking_id": self.booking_id}))

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data or not getattr(self, "is_assigned_driver", False):
            return
        try:
            data = json.loads(text_data)
        except json.JSONDecodeError:
            return
        if data.get("type") == "location_update" and "latitude" in data and "longitude" in data:
            obj, persisted = await _record_driver_ws_ping(
                self.scope["user"],
                data["latitude"],
                data["longitude"],
                data.get("accuracy_meters"),
            )
            if obj:
                driver = obj.driver if persisted else obj
                driver_id = str(driver.id)
                company_id = str(obj.company_id)
                branch_id = str(driver.branch_id) if driver.branch_id else None
                region_id = str(driver.branch.region_id) if driver.branch_id else None
                recorded_at = obj.recorded_at.isoformat() if persisted else timezone.now().isoformat()
                acc_out = (
                    float(obj.accuracy_meters)
                    if persisted and obj.accuracy_meters is not None
                    else data.get("accuracy_meters")
                )
                payload = {
                    "type": "driver.location",
                    "driver_id": driver_id,
                    "company_id": company_id,
                    "branch_id": branch_id,
                    "region_id": region_id,
                    "latitude": str(obj.latitude if persisted else data["latitude"]),
                    "longitude": str(obj.longitude if persisted else data["longitude"]),
                    "accuracy_meters": acc_out if isinstance(acc_out, (int, float, type(None))) else None,
                    "source": DriverLocation.Source.WEBSOCKET,
                    "is_on_duty": True,
                    "recorded_at": recorded_at,
                }
                await self.channel_layer.group_send(self.group_name, payload)
                await self.channel_layer.group_send(dispatch_company_group_name(company_id), payload)

    async def driver_location(self, event):
        await self.send(text_data=json.dumps({"event": "driver_location", **event}))

    async def booking_status(self, event):
        await self.send(text_data=json.dumps({"event": "booking_status", **event}))


class CompanyDispatchConsumer(AsyncWebsocketConsumer):
    """WebSocket room for live dispatcher map: ws/dispatch/company/<company_id>/"""

    async def connect(self):
        self.company_id = str(self.scope["url_route"]["kwargs"]["company_id"])
        self.group_name = dispatch_company_group_name(self.company_id)
        allowed, scope_info = await _user_can_access_company_dispatch(self.scope.get("user"), self.company_id)
        if not allowed:
            await self.close(code=4003)
            return
        self.dispatch_scope = scope_info
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        subprotocol = self.scope.get("ws_subprotocol")
        if subprotocol:
            await self.accept(subprotocol=subprotocol)
        else:
            await self.accept()
        await self.send(text_data=json.dumps({"event": "connected", "company_id": self.company_id}))

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def driver_location(self, event):
        if _event_matches_scope(getattr(self, "dispatch_scope", {}), event):
            await self.send(text_data=json.dumps({"event": "driver_location", **event}))

    async def booking_status(self, event):
        if _event_matches_scope(getattr(self, "dispatch_scope", {}), event):
            await self.send(text_data=json.dumps({"event": "booking_status", **event}))

    async def dispatch_offer(self, event):
        if _event_matches_scope(getattr(self, "dispatch_scope", {}), event):
            await self.send(text_data=json.dumps({"event": "dispatch_offer", **event}))


@database_sync_to_async
def _get_driver_profile_for_ws(user):
    if not user or not user.is_authenticated or not user.is_active or user.role != UserRole.DRIVER:
        return None
    return DriverProfile.objects.filter(user=user, is_active=True).first()


class DriverOffersConsumer(AsyncWebsocketConsumer):
    """WebSocket room for real-time driver dispatch offers: ws/driver/offers/"""

    async def connect(self):
        driver = await _get_driver_profile_for_ws(self.scope.get("user"))
        if not driver:
            await self.close(code=4003)
            return
        self.driver_id = str(driver.id)
        self.group_name = driver_offers_group_name(self.driver_id)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        subprotocol = self.scope.get("ws_subprotocol")
        if subprotocol:
            await self.accept(subprotocol=subprotocol)
        else:
            await self.accept()
        await self.send(text_data=json.dumps({"event": "connected", "driver_id": self.driver_id}))

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def dispatch_offer(self, event):
        await self.send(text_data=json.dumps({"event": "dispatch_offer", **event}))
