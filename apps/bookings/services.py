"""Hybrid booking state machine, contract acceptance, and ride-hailing quote lifecycle."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_audit_event
from apps.bookings.models import Booking, BookingStatus, BookingStatusHistory
from apps.pricing.models import ServiceType
from apps.pricing.services import calculate_ride_hailing_estimate, quantize_etb
from apps.trips.realtime import broadcast_booking_status

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    BookingStatus.REQUESTED: {
        BookingStatus.QUOTED,
        BookingStatus.CONFIRMED,
        BookingStatus.CANCELLED,
        BookingStatus.REJECTED,
    },
    BookingStatus.QUOTED: {
        BookingStatus.CONFIRMED,
        BookingStatus.CANCELLED,
        BookingStatus.REJECTED,
    },
    BookingStatus.CONFIRMED: {
        BookingStatus.ASSIGNED,
        BookingStatus.CANCELLED,
    },
    BookingStatus.ASSIGNED: {
        BookingStatus.ACCEPTED,
        BookingStatus.CONFIRMED,  # On rejection/timeout returning to dispatch queue
        BookingStatus.CANCELLED,
        BookingStatus.REJECTED,
    },
    BookingStatus.ACCEPTED: {
        BookingStatus.DRIVER_ARRIVED,
        BookingStatus.IN_PROGRESS,
        BookingStatus.CANCELLED,
    },
    BookingStatus.DRIVER_ARRIVED: {
        BookingStatus.IN_PROGRESS,
        BookingStatus.CANCELLED,
    },
    BookingStatus.IN_PROGRESS: {
        BookingStatus.COMPLETED,
        BookingStatus.CANCELLED,
    },
    BookingStatus.COMPLETED: set(),
    BookingStatus.CANCELLED: set(),
    BookingStatus.REJECTED: set(),
}


@transaction.atomic
def transition_booking_status(
    *,
    booking: Booking,
    new_status: str,
    actor=None,
    reason: str = "",
) -> Booking:
    """Enforce controlled booking state transitions with history, cleanup, and audit logging."""
    orig_booking = booking
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    current = booking.status
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if new_status not in allowed:
        raise ValidationError(
            f"Invalid booking status transition from '{current}' to '{new_status}'."
        )

    booking.status = new_status
    if new_status == BookingStatus.CANCELLED and reason:
        booking.cancellation_reason = reason
    booking.save(update_fields=["status", "cancellation_reason", "updated_at"])

    if new_status in {BookingStatus.CANCELLED, BookingStatus.REJECTED}:
        from apps.dispatch.models import DispatchAssignment
        from apps.drivers.models import DriverProfile
        from apps.trips.models import Trip

        active_assignments = list(
            DispatchAssignment.objects.select_for_update()
            .select_related("driver")
            .filter(booking=booking, status__in=DispatchAssignment.ACTIVE_STATUSES)
        )
        now = timezone.now()
        for assignment in active_assignments:
            assignment.status = DispatchAssignment.Status.CANCELLED
            assignment.responded_at = assignment.responded_at or now
            assignment.save(update_fields=["status", "responded_at"])
            if assignment.driver.operational_status in {
                DriverProfile.OperationalStatus.ASSIGNED,
                DriverProfile.OperationalStatus.ON_TRIP,
            }:
                assignment.driver.operational_status = DriverProfile.OperationalStatus.AVAILABLE
                assignment.driver.save(update_fields=["operational_status", "updated_at"])

        active_trip = Trip.objects.select_for_update().filter(booking=booking, status=Trip.Status.STARTED).first()
        if active_trip:
            active_trip.status = Trip.Status.CANCELLED
            active_trip.ended_at = now
            active_trip.cancellation_reason = reason or f"Booking {new_status.lower()}."
            active_trip.save(update_fields=["status", "ended_at", "cancellation_reason", "updated_at"])
            if active_trip.driver.operational_status in {
                DriverProfile.OperationalStatus.ASSIGNED,
                DriverProfile.OperationalStatus.ON_TRIP,
            }:
                active_trip.driver.operational_status = DriverProfile.OperationalStatus.AVAILABLE
                active_trip.driver.save(update_fields=["operational_status", "updated_at"])

    BookingStatusHistory.objects.create(
        booking=booking,
        from_status=current,
        to_status=new_status,
        changed_by=actor if (actor and getattr(actor, "is_authenticated", False)) else None,
        reason=reason,
    )

    log_audit_event(
        action="BOOKING_STATUS_CHANGED",
        target_model="bookings.Booking",
        target_id=booking.id,
        actor=actor,
        company=booking.company,
        before_data={"status": current},
        after_data={"status": new_status, "reason": reason},
    )
    transaction.on_commit(lambda: broadcast_booking_status(booking))
    if orig_booking is not booking:
        orig_booking.status = booking.status
        orig_booking.cancellation_reason = booking.cancellation_reason
        orig_booking.updated_at = booking.updated_at
    return booking


@transaction.atomic
def quote_ride_hailing_booking(
    *,
    booking: Booking,
    estimated_distance_km: Decimal,
    estimated_duration_minutes: int,
    actor=None,
    quote_is_guaranteed: bool = False,
) -> Booking:
    """Generate and attach a time-bounded ride-hailing fare estimate to a booking."""
    if booking.service_type != ServiceType.RIDE_HAILING:
        raise ValidationError("Ride-hailing quotes apply only to RIDE_HAILING bookings.")
    if booking.status not in {BookingStatus.REQUESTED, BookingStatus.QUOTED}:
        raise ValidationError("Quotes can only be generated for REQUESTED or QUOTED bookings.")
    try:
        dist_dec = Decimal(str(estimated_distance_km))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError("Invalid estimated_distance_km value.") from exc
    if not dist_dec.is_finite() or dist_dec <= Decimal("0") or estimated_duration_minutes < 0:
        raise ValidationError("estimated_distance_km must be positive and duration cannot be negative.")

    calc = calculate_ride_hailing_estimate(
        company=booking.company,
        estimated_distance_km=dist_dec,
        estimated_duration_minutes=Decimal(str(estimated_duration_minutes)),
        city=booking.branch.city,
        branch=booking.branch,
        service_zone=booking.service_zone,
        vehicle_category=booking.vehicle_category,
    )
    now = timezone.now()
    expires_at = now + timedelta(minutes=calc.fare_rule.quote_validity_minutes)

    booking.fare_rule = calc.fare_rule
    booking.estimated_distance_km = dist_dec
    booking.estimated_duration_minutes = estimated_duration_minutes
    booking.estimated_fare_etb = calc.total_fare_etb
    booking.quote_expires_at = expires_at
    booking.quote_is_guaranteed = quote_is_guaranteed
    booking.pricing_inputs_snapshot = calc.inputs
    booking.save(
        update_fields=[
            "fare_rule",
            "estimated_distance_km",
            "estimated_duration_minutes",
            "estimated_fare_etb",
            "quote_expires_at",
            "quote_is_guaranteed",
            "pricing_inputs_snapshot",
            "updated_at",
        ]
    )

    if booking.status == BookingStatus.REQUESTED:
        transition_booking_status(
            booking=booking,
            new_status=BookingStatus.QUOTED,
            actor=actor,
            reason="Ride-hailing fare quote generated.",
        )
    return booking


@transaction.atomic
def propose_contract_price(
    *,
    booking: Booking,
    agreed_price_etb: Decimal,
    proposed_by,
) -> Booking:
    """Propose an agreed ETB price for a CONTRACT booking before confirmation."""
    orig_booking = booking
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    if booking.service_type != ServiceType.CONTRACT:
        raise ValidationError("Contract pricing applies only to CONTRACT bookings.")
    if booking.contract_locked:
        raise ValidationError("Contract price is locked after confirmation and cannot be silently altered.")
    try:
        raw_price = Decimal(str(agreed_price_etb))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError("Invalid agreed contract price.") from exc
    if not raw_price.is_finite():
        raise ValidationError("Agreed contract price must be a finite number.")
    price = quantize_etb(raw_price)
    if price <= Decimal("0.00"):
        raise ValidationError("Agreed contract price must be greater than 0 ETB.")

    old_price = str(booking.contract_agreed_price_etb) if booking.contract_agreed_price_etb else None
    booking.contract_agreed_price_etb = price
    booking.contract_proposed_by = proposed_by
    booking.save(update_fields=["contract_agreed_price_etb", "contract_proposed_by", "updated_at"])

    if booking.status == BookingStatus.REQUESTED:
        transition_booking_status(
            booking=booking,
            new_status=BookingStatus.QUOTED,
            actor=proposed_by,
            reason=f"Contract price proposed: {price} ETB.",
        )

    log_audit_event(
        action="CONTRACT_PRICE_PROPOSED",
        target_model="bookings.Booking",
        target_id=booking.id,
        actor=proposed_by,
        company=booking.company,
        before_data={"contract_agreed_price_etb": old_price},
        after_data={"contract_agreed_price_etb": str(price)},
    )
    if orig_booking is not booking:
        orig_booking.contract_agreed_price_etb = booking.contract_agreed_price_etb
        orig_booking.contract_proposed_by = booking.contract_proposed_by
        orig_booking.status = booking.status
    return booking


@transaction.atomic
def accept_and_confirm_booking(*, booking: Booking, actor, now=None) -> Booking:
    """
    Confirm a booking:
    - CONTRACT: requires agreed price, records acceptor + timestamp, locks contract price.
    - RIDE_HAILING: checks quote expiry if quoted.
    - METER: transitions directly to CONFIRMED.
    """
    orig_booking = booking
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    current_time = now or timezone.now()

    if booking.service_type == ServiceType.CONTRACT:
        if not booking.contract_agreed_price_etb or booking.contract_agreed_price_etb <= Decimal("0.00"):
            raise ValidationError("Contract booking requires a positive agreed price before confirmation.")
        if (
            booking.contract_proposed_by_id
            and actor
            and getattr(actor, "id", None) == booking.contract_proposed_by_id
        ):
            raise ValidationError(
                "The party that proposed the contract price cannot self-confirm it. "
                "Await acceptance from the other party."
            )
        booking.contract_accepted_by = actor
        booking.contract_accepted_at = current_time
        booking.contract_locked = True
        booking.save(
            update_fields=["contract_accepted_by", "contract_accepted_at", "contract_locked", "updated_at"]
        )
        log_audit_event(
            action="CONTRACT_PRICE_ACCEPTED",
            target_model="bookings.Booking",
            target_id=booking.id,
            actor=actor,
            company=booking.company,
            after_data={
                "contract_agreed_price_etb": str(booking.contract_agreed_price_etb),
                "contract_locked": True,
            },
        )
    elif booking.service_type == ServiceType.RIDE_HAILING:
        if booking.quote_expires_at and current_time > booking.quote_expires_at:
            raise ValidationError("Ride-hailing quote has expired. Please request a fresh quote.")

    updated = transition_booking_status(
        booking=booking,
        new_status=BookingStatus.CONFIRMED,
        actor=actor,
        reason="Booking confirmed.",
    )
    if orig_booking is not updated:
        orig_booking.status = updated.status
        orig_booking.contract_accepted_by = updated.contract_accepted_by
        orig_booking.contract_accepted_at = updated.contract_accepted_at
        orig_booking.contract_locked = updated.contract_locked
    return updated
