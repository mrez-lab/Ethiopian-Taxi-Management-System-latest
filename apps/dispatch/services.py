"""Manual and automatic dispatch services with strict driver/vehicle conflict prevention."""
from __future__ import annotations

import math
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import UserRole
from apps.audit.services import log_audit_event
from apps.bookings.models import Booking, BookingStatus
from apps.bookings.services import transition_booking_status
from apps.dispatch.models import DispatchAssignment
from apps.drivers.models import DriverLocation, DriverProfile
from apps.trips.models import Trip
from apps.trips.realtime import broadcast_dispatch_offer
from apps.vehicles.models import DriverVehicleAssignment, Vehicle


@transaction.atomic
def expire_stale_dispatch_offers(*, company=None, now=None) -> int:
    """Expire OFFERED assignments past expires_at and release locked drivers/bookings."""
    current = now or timezone.now()
    qs = DispatchAssignment.objects.select_for_update().select_related("driver", "booking").filter(
        status=DispatchAssignment.Status.OFFERED,
        expires_at__isnull=False,
        expires_at__lt=current,
    )
    if company is not None:
        qs = qs.filter(company=company)
    expired = list(qs)
    for assignment in expired:
        assignment.status = DispatchAssignment.Status.TIMED_OUT
        assignment.responded_at = current
        assignment.save(update_fields=["status", "responded_at"])
        if assignment.driver.operational_status == DriverProfile.OperationalStatus.ASSIGNED:
            assignment.driver.operational_status = DriverProfile.OperationalStatus.AVAILABLE
            assignment.driver.save(update_fields=["operational_status", "updated_at"])
        if assignment.booking.status == BookingStatus.ASSIGNED:
            transition_booking_status(
                booking=assignment.booking,
                new_status=BookingStatus.CONFIRMED,
                actor=None,
                reason="Dispatch offer timed out.",
            )
    return len(expired)


def _validate_dispatch_eligibility(*, booking: Booking, driver: DriverProfile, vehicle: Vehicle) -> None:
    if booking.status != BookingStatus.CONFIRMED:
        raise ValidationError(
            f"Booking must be in CONFIRMED status to dispatch (current: {booking.status})."
        )
    if driver.company_id != booking.company_id or vehicle.company_id != booking.company_id:
        raise ValidationError("Driver, vehicle, and booking must belong to the same taxi company.")
    if driver.branch_id != booking.branch_id or vehicle.branch_id != booking.branch_id:
        raise ValidationError("Driver and vehicle must belong to the booking's branch.")
    if not driver.is_dispatch_eligible:
        raise ValidationError("Driver is not approved and available for dispatch.")
    if not vehicle.is_dispatch_eligible:
        raise ValidationError("Vehicle is not active and available for dispatch.")
    if vehicle.passenger_capacity < booking.passenger_count:
        raise ValidationError("Vehicle passenger capacity is less than booking passenger count.")
    if vehicle.category != booking.vehicle_category:
        raise ValidationError("Vehicle category does not match booking car type.")

    # Conflict checks: prevent double-assignment for booking, driver, or vehicle
    if DispatchAssignment.objects.filter(
        booking=booking, status__in=DispatchAssignment.ACTIVE_STATUSES
    ).exists():
        raise ValidationError("Booking already has an active dispatch assignment.")

    if DispatchAssignment.objects.filter(
        driver=driver, status__in=DispatchAssignment.ACTIVE_STATUSES
    ).exists() or Trip.objects.filter(driver=driver, status=Trip.Status.STARTED).exists():
        raise ValidationError("Driver already has an active dispatch assignment or ongoing trip.")

    if DispatchAssignment.objects.filter(
        vehicle=vehicle, status__in=DispatchAssignment.ACTIVE_STATUSES
    ).exists() or Trip.objects.filter(vehicle=vehicle, status=Trip.Status.STARTED).exists():
        raise ValidationError("Vehicle already has an active dispatch assignment or ongoing trip.")


@transaction.atomic
def manual_dispatch(
    *,
    booking: Booking,
    driver: DriverProfile,
    vehicle: Vehicle,
    dispatcher,
    timeout_seconds: int | None = None,
    notes: str = "",
) -> DispatchAssignment:
    """Manually assign an eligible driver and vehicle to a confirmed booking."""
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    driver = DriverProfile.objects.select_for_update().select_related("user").get(pk=driver.pk)
    vehicle = Vehicle.objects.select_for_update().get(pk=vehicle.pk)
    _validate_dispatch_eligibility(booking=booking, driver=driver, vehicle=vehicle)

    timeout = timeout_seconds or getattr(settings, "DISPATCH_OFFER_TIMEOUT_SECONDS", 120)
    expires_at = timezone.now() + timedelta(seconds=timeout)

    assignment = DispatchAssignment.objects.create(
        company=booking.company,
        booking=booking,
        driver=driver,
        vehicle=vehicle,
        assigned_by=dispatcher,
        assignment_mode=DispatchAssignment.Mode.MANUAL,
        status=DispatchAssignment.Status.OFFERED,
        expires_at=expires_at,
        notes=notes,
    )

    driver.operational_status = DriverProfile.OperationalStatus.ASSIGNED
    driver.save(update_fields=["operational_status", "updated_at"])

    transition_booking_status(
        booking=booking,
        new_status=BookingStatus.ASSIGNED,
        actor=dispatcher,
        reason=f"Manually dispatched to driver {driver.user.full_name} ({vehicle.plate_number}).",
    )

    log_audit_event(
        action="DISPATCH_ASSIGNED",
        target_model="dispatch.DispatchAssignment",
        target_id=assignment.id,
        actor=dispatcher,
        company=booking.company,
        after_data={
            "booking": booking.reference_code,
            "driver_id": str(driver.id),
            "vehicle_id": str(vehicle.id),
            "mode": DispatchAssignment.Mode.MANUAL,
        },
    )
    transaction.on_commit(lambda: broadcast_dispatch_offer(assignment))
    return assignment


@transaction.atomic
def auto_dispatch(*, booking: Booking, actor=None) -> DispatchAssignment:
    """
    Basic automatic assignment selecting an approved, available driver in the booking's branch
    with an active eligible vehicle assignment and sufficient passenger capacity.
    """
    expire_stale_dispatch_offers(company=booking.company)
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    if booking.status != BookingStatus.CONFIRMED:
        raise ValidationError("Booking must be CONFIRMED for automatic dispatch.")

    active_assignments = DispatchAssignment.objects.filter(
        company=booking.company, status__in=DispatchAssignment.ACTIVE_STATUSES
    )
    active_trips = Trip.objects.filter(company=booking.company, status=Trip.Status.STARTED)

    eligible_links = (
        DriverVehicleAssignment.objects.select_for_update(skip_locked=True)
        .select_related("driver", "driver__user", "vehicle")
        .filter(
            company=booking.company,
            is_active=True,
            driver__branch=booking.branch,
            driver__is_active=True,
            driver__approval_status=DriverProfile.ApprovalStatus.APPROVED,
            driver__operational_status=DriverProfile.OperationalStatus.AVAILABLE,
            vehicle__branch=booking.branch,
            vehicle__is_active=True,
            vehicle__status=Vehicle.Status.ACTIVE,
            vehicle__passenger_capacity__gte=booking.passenger_count,
            vehicle__category=booking.vehicle_category,
        )
        .exclude(driver_id__in=active_assignments.values("driver_id"))
        .exclude(driver_id__in=active_trips.values("driver_id"))
        .exclude(vehicle_id__in=active_assignments.values("vehicle_id"))
        .exclude(vehicle_id__in=active_trips.values("vehicle_id"))
        .order_by("assigned_at")
    )

    candidates = list(eligible_links)
    if not candidates:
        raise ValidationError("No eligible available driver and vehicle found in this branch.")

    link = candidates[0]
    if booking.pickup_latitude is not None and booking.pickup_longitude is not None and len(candidates) > 1:
        def haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
            r = 6371.0
            dlat = math.radians(lat2 - lat1)
            dlon = math.radians(lon2 - lon1)
            a = (
                math.sin(dlat / 2) ** 2
                + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
            )
            a = min(1.0, max(0.0, a))
            return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))

        pickup_lat = float(booking.pickup_latitude)
        pickup_lng = float(booking.pickup_longitude)
        driver_ids = [c.driver_id for c in candidates]
        latest_coords = {}
        fresh_cutoff = timezone.now() - timedelta(minutes=15)
        loc_qs = (
            DriverLocation.objects.filter(
                driver_id__in=driver_ids, is_on_duty=True, recorded_at__gte=fresh_cutoff
            )
            .order_by("driver_id", "-recorded_at")
            .only("driver_id", "latitude", "longitude", "recorded_at")
        )
        for loc in loc_qs.iterator(chunk_size=100):
            if loc.driver_id not in latest_coords:
                latest_coords[loc.driver_id] = (float(loc.latitude), float(loc.longitude))
                if len(latest_coords) == len(driver_ids):
                    break
        candidates.sort(
            key=lambda c: haversine_distance_km(
                latest_coords[c.driver_id][0], latest_coords[c.driver_id][1], pickup_lat, pickup_lng
            )
            if c.driver_id in latest_coords
            else 999999.0
        )
        link = candidates[0]

    timeout = getattr(settings, "DISPATCH_OFFER_TIMEOUT_SECONDS", 120)
    assignment = DispatchAssignment.objects.create(
        company=booking.company,
        booking=booking,
        driver=link.driver,
        vehicle=link.vehicle,
        assigned_by=actor if (actor and getattr(actor, "is_authenticated", False)) else None,
        assignment_mode=DispatchAssignment.Mode.AUTO,
        status=DispatchAssignment.Status.OFFERED,
        expires_at=timezone.now() + timedelta(seconds=timeout),
        notes="Auto-assigned by availability and branch eligibility.",
    )
    link.driver.operational_status = DriverProfile.OperationalStatus.ASSIGNED
    link.driver.save(update_fields=["operational_status", "updated_at"])

    transition_booking_status(
        booking=booking,
        new_status=BookingStatus.ASSIGNED,
        actor=actor,
        reason=f"Auto-dispatched to {link.driver.user.full_name} ({link.vehicle.plate_number}).",
    )
    log_audit_event(
        action="DISPATCH_ASSIGNED",
        target_model="dispatch.DispatchAssignment",
        target_id=assignment.id,
        actor=actor,
        company=booking.company,
        after_data={
            "booking": booking.reference_code,
            "driver_id": str(link.driver_id),
            "vehicle_id": str(link.vehicle_id),
            "mode": DispatchAssignment.Mode.AUTO,
        },
    )
    transaction.on_commit(lambda: broadcast_dispatch_offer(assignment))
    return assignment


def _assert_dispatch_responder(*, assignment: DispatchAssignment, actor) -> None:
    if not actor or not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Authentication required.")
    if getattr(actor, "is_super_admin", False):
        return
    if actor.role == UserRole.DRIVER and assignment.driver.user_id == actor.id:
        return
    if actor.role == UserRole.COMPANY_ADMIN and actor.company_id == assignment.company_id:
        return
    if (
        actor.role == UserRole.REGIONAL_MANAGER
        and actor.company_id == assignment.company_id
        and actor.assigned_region_id
        and actor.assigned_region_id == assignment.booking.branch.region_id
    ):
        return
    if (
        actor.role in {UserRole.BRANCH_MANAGER, UserRole.DISPATCHER}
        and actor.company_id == assignment.company_id
        and actor.assigned_branch_id
        and actor.assigned_branch_id == assignment.booking.branch_id
    ):
        return
    raise PermissionDenied("Only the assigned driver or authorized operations staff can respond to this dispatch.")


def driver_accept_assignment(*, assignment: DispatchAssignment, actor) -> DispatchAssignment:
    _assert_dispatch_responder(assignment=assignment, actor=actor)
    orig_assignment = assignment
    timed_out = False
    with transaction.atomic():
        assignment = (
            DispatchAssignment.objects.select_for_update()
            .select_related("driver", "booking__branch")
            .get(pk=assignment.pk)
        )
        if assignment.status != DispatchAssignment.Status.OFFERED:
            raise ValidationError("Only OFFERED assignments can be accepted.")
        if assignment.expires_at and timezone.now() > assignment.expires_at:
            assignment.status = DispatchAssignment.Status.TIMED_OUT
            assignment.responded_at = timezone.now()
            assignment.save(update_fields=["status", "responded_at"])
            assignment.driver.operational_status = DriverProfile.OperationalStatus.AVAILABLE
            assignment.driver.save(update_fields=["operational_status", "updated_at"])
            transition_booking_status(
                booking=assignment.booking,
                new_status=BookingStatus.CONFIRMED,
                actor=actor,
                reason="Dispatch offer timed out.",
            )
            timed_out = True
        else:
            assignment.status = DispatchAssignment.Status.ACCEPTED
            assignment.responded_at = timezone.now()
            assignment.save(update_fields=["status", "responded_at"])

            transition_booking_status(
                booking=assignment.booking,
                new_status=BookingStatus.ACCEPTED,
                actor=actor,
                reason="Driver accepted assignment.",
            )
            log_audit_event(
                action="DISPATCH_ACCEPTED",
                target_model="dispatch.DispatchAssignment",
                target_id=assignment.id,
                actor=actor,
                company=assignment.company,
                after_data={"status": assignment.status},
            )
    if orig_assignment is not assignment:
        orig_assignment.status = assignment.status
        orig_assignment.responded_at = assignment.responded_at
    if timed_out:
        raise ValidationError("Dispatch offer has timed out.")
    return assignment


@transaction.atomic
def driver_reject_assignment(*, assignment: DispatchAssignment, actor, reason: str = "") -> DispatchAssignment:
    orig_assignment = assignment
    assignment = (
        DispatchAssignment.objects.select_for_update()
        .select_related("driver", "booking__branch")
        .get(pk=assignment.pk)
    )
    _assert_dispatch_responder(assignment=assignment, actor=actor)
    if assignment.status != DispatchAssignment.Status.OFFERED:
        raise ValidationError("Only OFFERED assignments can be rejected.")

    assignment.status = DispatchAssignment.Status.REJECTED
    assignment.responded_at = timezone.now()
    assignment.rejection_reason = reason
    assignment.save(update_fields=["status", "responded_at", "rejection_reason"])

    assignment.driver.operational_status = DriverProfile.OperationalStatus.AVAILABLE
    assignment.driver.save(update_fields=["operational_status", "updated_at"])

    transition_booking_status(
        booking=assignment.booking,
        new_status=BookingStatus.CONFIRMED,
        actor=actor,
        reason=f"Driver rejected assignment: {reason or 'no reason provided'}. Returned to queue.",
    )
    log_audit_event(
        action="DISPATCH_REJECTED",
        target_model="dispatch.DispatchAssignment",
        target_id=assignment.id,
        actor=actor,
        company=assignment.company,
        after_data={"status": assignment.status, "reason": reason},
    )
    if orig_assignment is not assignment:
        orig_assignment.status = assignment.status
        orig_assignment.responded_at = assignment.responded_at
        orig_assignment.rejection_reason = assignment.rejection_reason
    return assignment
