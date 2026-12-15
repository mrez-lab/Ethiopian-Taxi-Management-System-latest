"""Helpers to broadcast real-time driver locations and booking status updates over Channels."""
from __future__ import annotations

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from apps.bookings.models import BookingStatus


def trip_group_name(booking_id) -> str:
    return f"trip_{booking_id}"


def dispatch_company_group_name(company_id) -> str:
    return f"dispatch_company_{company_id}"


def driver_offers_group_name(driver_id) -> str:
    return f"driver_offers_{driver_id}"


def broadcast_dispatch_offer(assignment) -> None:
    """Push newly created dispatch offers to the assigned driver and company dispatch console."""
    channel_layer = get_channel_layer()
    if channel_layer is None:
        return
    booking = assignment.booking
    payload = {
        "type": "dispatch.offer",
        "assignment_id": str(assignment.id),
        "booking_id": str(assignment.booking_id),
        "reference_code": booking.reference_code,
        "status": assignment.status,
        "pickup_address": booking.pickup_address,
        "destination_address": booking.destination_address,
        "vehicle_category": booking.vehicle_category,
        "company_id": str(assignment.company_id),
        "branch_id": str(booking.branch_id),
        "region_id": str(booking.branch.region_id) if getattr(booking, "branch", None) else None,
        "expires_at": assignment.expires_at.isoformat() if assignment.expires_at else None,
    }
    send = async_to_sync(channel_layer.group_send)
    send(driver_offers_group_name(assignment.driver_id), payload)
    send(dispatch_company_group_name(assignment.company_id), payload)


def broadcast_driver_location(driver_location) -> None:
    """Push an on-duty driver location ping to company dispatchers and active trip subscribers."""
    channel_layer = get_channel_layer()
    if channel_layer is None:
        return

    payload = {
        "type": "driver.location",
        "driver_id": str(driver_location.driver_id),
        "company_id": str(driver_location.company_id),
        "branch_id": str(driver_location.driver.branch_id) if getattr(driver_location, "driver", None) else None,
        "region_id": (
            str(driver_location.driver.branch.region_id)
            if getattr(driver_location, "driver", None) and getattr(driver_location.driver, "branch", None)
            else None
        ),
        "latitude": str(driver_location.latitude),
        "longitude": str(driver_location.longitude),
        "accuracy_meters": (
            float(driver_location.accuracy_meters) if driver_location.accuracy_meters is not None else None
        ),
        "source": driver_location.source,
        "is_on_duty": driver_location.is_on_duty,
        "recorded_at": driver_location.recorded_at.isoformat(),
    }
    send = async_to_sync(channel_layer.group_send)
    send(dispatch_company_group_name(driver_location.company_id), payload)

    # Also notify any active booking rooms assigned to this driver
    from apps.dispatch.models import DispatchAssignment

    active_assignments = DispatchAssignment.objects.filter(
        driver_id=driver_location.driver_id,
        status=DispatchAssignment.Status.ACCEPTED,
        booking__status__in=[
            BookingStatus.ACCEPTED,
            BookingStatus.DRIVER_ARRIVED,
            BookingStatus.IN_PROGRESS,
        ],
    ).values_list("booking_id", flat=True)
    for booking_id in active_assignments:
        send(trip_group_name(booking_id), payload)


def broadcast_booking_status(booking) -> None:
    """Push booking status changes to trip subscribers and the company dispatch console."""
    channel_layer = get_channel_layer()
    if channel_layer is None:
        return

    payload = {
        "type": "booking.status",
        "booking_id": str(booking.id),
        "reference_code": booking.reference_code,
        "status": booking.status,
        "company_id": str(booking.company_id),
        "branch_id": str(booking.branch_id),
        "region_id": str(booking.branch.region_id) if getattr(booking, "branch", None) else None,
        "updated_at": booking.updated_at.isoformat() if booking.updated_at else None,
    }
    send = async_to_sync(channel_layer.group_send)
    send(trip_group_name(booking.id), payload)
    send(dispatch_company_group_name(booking.company_id), payload)
