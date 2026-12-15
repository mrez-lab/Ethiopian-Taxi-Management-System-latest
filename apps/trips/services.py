"""Trip execution, dev-only simulated meter, immutable fare snapshot, and fare adjustment workflow."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import UserRole
from apps.audit.services import log_audit_event
from apps.bookings.models import Booking, BookingStatus
from apps.bookings.services import transition_booking_status
from apps.dispatch.models import DispatchAssignment
from apps.drivers.models import DriverProfile
from apps.pricing.models import ServiceType
from apps.pricing.services import calculate_fare_from_rule, quantize_etb, resolve_active_fare_rule
from apps.trips.models import FareAdjustment, FareSnapshot, MeterEvent, Trip


def _assert_trip_operator(*, actor, driver: DriverProfile, company, branch) -> None:
    if not actor or not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Authentication required.")
    if getattr(actor, "is_super_admin", False):
        return
    if actor.role == UserRole.DRIVER and driver.user_id == actor.id:
        return
    if actor.role == UserRole.COMPANY_ADMIN and actor.company_id == company.id:
        return
    if actor.role == UserRole.REGIONAL_MANAGER:
        if actor.company_id == company.id and actor.assigned_region_id and actor.assigned_region_id == branch.region_id:
            return
        raise PermissionDenied("Outside your assigned regional scope.")
    if actor.role in {UserRole.BRANCH_MANAGER, UserRole.DISPATCHER}:
        if actor.company_id == company.id and actor.assigned_branch_id and actor.assigned_branch_id == branch.id:
            return
        raise PermissionDenied("Outside your assigned branch scope.")
    raise PermissionDenied("Only the assigned driver or authorized operations staff can perform this action.")


@transaction.atomic
def start_trip(
    *,
    booking: Booking,
    actor,
    odometer_start_km: Decimal | None = None,
    use_simulated_meter_dev_only: bool = False,
) -> Trip:
    """Start a trip only after valid booking acceptance and dispatch assignment."""
    booking = Booking.objects.select_for_update().select_related("company", "branch").get(pk=booking.pk)
    if booking.status not in {BookingStatus.ACCEPTED, BookingStatus.DRIVER_ARRIVED}:
        raise ValidationError(
            f"Trip can only start when booking is ACCEPTED or DRIVER_ARRIVED (current: {booking.status})."
        )
    if Trip.objects.filter(booking=booking).exists():
        raise ValidationError("A trip already exists for this booking.")

    assignment = (
        DispatchAssignment.objects.filter(booking=booking, status=DispatchAssignment.Status.ACCEPTED)
        .order_by("-responded_at")
        .first()
    )
    if not assignment:
        raise ValidationError("Booking has no accepted dispatch assignment.")
    _assert_trip_operator(
        actor=actor,
        driver=assignment.driver,
        company=booking.company,
        branch=booking.branch,
    )

    meter_mode = Trip.MeterMode.NONE
    if booking.service_type == ServiceType.METER:
        if use_simulated_meter_dev_only:
            if not getattr(settings, "ENABLE_SIMULATED_METER_DEV_ONLY", False):
                raise ValidationError("Simulated meter is disabled in this environment.")
            meter_mode = Trip.MeterMode.SIMULATED_DEV_ONLY
        else:
            meter_mode = Trip.MeterMode.MANUAL_INPUT

    now = timezone.now()
    trip = Trip.objects.create(
        company=booking.company,
        branch=booking.branch,
        booking=booking,
        dispatch_assignment=assignment,
        driver=assignment.driver,
        vehicle=assignment.vehicle,
        service_type=booking.service_type,
        status=Trip.Status.STARTED,
        pickup_address=booking.pickup_address,
        destination_address=booking.destination_address,
        started_at=now,
        odometer_start_km=odometer_start_km,
        meter_mode=meter_mode,
        currency=booking.currency,
    )

    assignment.driver.operational_status = DriverProfile.OperationalStatus.ON_TRIP
    assignment.driver.save(update_fields=["operational_status", "updated_at"])

    if meter_mode == Trip.MeterMode.SIMULATED_DEV_ONLY:
        MeterEvent.objects.create(
            trip=trip,
            event_type=MeterEvent.EventType.START,
            recorded_at=now,
            is_simulated_dev_only=True,
            metadata={"notice": "DEVELOPMENT SIMULATION ONLY - NOT A CERTIFIED COMMERCIAL TAXIMETER"},
        )

    transition_booking_status(
        booking=booking,
        new_status=BookingStatus.IN_PROGRESS,
        actor=actor,
        reason="Trip started.",
    )
    log_audit_event(
        action="TRIP_STARTED",
        target_model="trips.Trip",
        target_id=trip.id,
        actor=actor,
        company=trip.company,
        after_data={"booking": booking.reference_code, "meter_mode": meter_mode},
    )
    return trip


@transaction.atomic
def record_simulated_meter_tick(
    *,
    trip: Trip,
    distance_km_delta: Decimal,
    elapsed_seconds: int,
    waiting_seconds: int = 0,
) -> MeterEvent:
    """Record a development-only simulated meter tick on an active METER trip."""
    if not getattr(settings, "ENABLE_SIMULATED_METER_DEV_ONLY", False):
        raise ValidationError("Simulated meter is disabled in this environment.")
    if trip.status != Trip.Status.STARTED:
        raise ValidationError("Meter ticks can only be recorded on a STARTED trip.")
    if trip.meter_mode != Trip.MeterMode.SIMULATED_DEV_ONLY:
        raise ValidationError("Trip is not configured for dev-only simulated meter mode.")
    try:
        dist_delta = Decimal(str(distance_km_delta))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError("Invalid distance_km_delta value.") from exc
    if not dist_delta.is_finite() or dist_delta < Decimal("0"):
        raise ValidationError("distance_km_delta cannot be negative or non-finite.")
    if elapsed_seconds < 0 or waiting_seconds < 0:
        raise ValidationError("elapsed_seconds and waiting_seconds cannot be negative.")

    event = MeterEvent.objects.create(
        trip=trip,
        event_type=MeterEvent.EventType.TICK,
        recorded_at=timezone.now(),
        distance_km_delta=dist_delta,
        elapsed_seconds=elapsed_seconds,
        waiting_seconds=waiting_seconds,
        is_simulated_dev_only=True,
        metadata={"simulated": True},
    )
    trip.actual_distance_km += dist_delta
    trip.actual_duration_minutes += (Decimal(elapsed_seconds) / Decimal("60")).quantize(Decimal("0.01"))
    trip.waiting_minutes += (Decimal(waiting_seconds) / Decimal("60")).quantize(Decimal("0.01"))
    trip.save(update_fields=["actual_distance_km", "actual_duration_minutes", "waiting_minutes", "updated_at"])
    return event


@transaction.atomic
def complete_trip(
    *,
    trip: Trip,
    actor,
    actual_distance_km: Decimal | None = None,
    actual_duration_minutes: Decimal | None = None,
    waiting_minutes: Decimal | None = None,
    odometer_end_km: Decimal | None = None,
    incident_notes: str = "",
) -> tuple[Trip, FareSnapshot]:
    """Complete a trip, compute final fare in Decimal ETB, and create an immutable FareSnapshot."""
    orig_trip = trip
    trip = (
        Trip.objects.select_for_update()
        .select_related("company", "branch__city", "booking", "driver", "dispatch_assignment")
        .get(pk=trip.pk)
    )
    _assert_trip_operator(
        actor=actor,
        driver=trip.driver,
        company=trip.company,
        branch=trip.branch,
    )
    if trip.status != Trip.Status.STARTED:
        raise ValidationError("Only a STARTED trip can be completed.")

    now = timezone.now()
    allow_manual_driver_measurements = bool(
        getattr(settings, "DEBUG", False) or getattr(settings, "ENABLE_SIMULATED_METER_DEV_ONLY", False)
    )
    is_ops_staff = getattr(actor, "is_super_admin", False) or actor.role in {
        UserRole.COMPANY_ADMIN,
        UserRole.REGIONAL_MANAGER,
        UserRole.BRANCH_MANAGER,
        UserRole.DISPATCHER,
    }
    if actor.role == UserRole.DRIVER and not allow_manual_driver_measurements:
        # In production mode, derive measurements from server timestamps & booking/meter telemetry
        elapsed_min = max(Decimal("1.00"), Decimal(str(round((now - trip.started_at).total_seconds() / 60.0, 2))))
        trip.actual_duration_minutes = elapsed_min
        if trip.booking.estimated_distance_km is not None:
            trip.actual_distance_km = trip.booking.estimated_distance_km
    else:
        if actual_distance_km is not None:
            try:
                dist_val = Decimal(str(actual_distance_km))
            except (InvalidOperation, ValueError, TypeError) as exc:
                raise ValidationError("Invalid actual_distance_km value.") from exc
            if not dist_val.is_finite() or dist_val < Decimal("0") or dist_val > Decimal("2000"):
                raise ValidationError("actual_distance_km must be between 0 and 2000 km.")
            if actor.role == UserRole.DRIVER and not is_ops_staff and trip.booking.estimated_distance_km:
                max_allowed = trip.booking.estimated_distance_km * Decimal("3.0") + Decimal("5.0")
                min_allowed = max(Decimal("0"), trip.booking.estimated_distance_km * Decimal("0.2"))
                if dist_val > max_allowed or dist_val < min_allowed:
                    raise ValidationError("Submitted distance exceeds allowed tolerance from route estimate.")
            trip.actual_distance_km = dist_val
        if actual_duration_minutes is not None:
            try:
                dur_val = Decimal(str(actual_duration_minutes))
            except (InvalidOperation, ValueError, TypeError) as exc:
                raise ValidationError("Invalid actual_duration_minutes value.") from exc
            if not dur_val.is_finite() or dur_val < Decimal("0") or dur_val > Decimal("1440"):
                raise ValidationError("actual_duration_minutes must be between 0 and 1440 minutes.")
            trip.actual_duration_minutes = dur_val
    if waiting_minutes is not None:
        try:
            wait_val = Decimal(str(waiting_minutes))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValidationError("Invalid waiting_minutes value.") from exc
        if not wait_val.is_finite() or wait_val < Decimal("0") or wait_val > Decimal("1440"):
            raise ValidationError("waiting_minutes must be between 0 and 1440 minutes.")
        trip.waiting_minutes = wait_val
    if odometer_end_km is not None:
        try:
            odo_end = Decimal(str(odometer_end_km))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValidationError("Invalid odometer_end_km value.") from exc
        if not odo_end.is_finite() or odo_end < Decimal("0"):
            raise ValidationError("odometer_end_km must be a non-negative number.")
        if trip.odometer_start_km is not None and odo_end < trip.odometer_start_km:
            raise ValidationError("odometer_end_km cannot be less than odometer_start_km.")
        trip.odometer_end_km = odo_end
    if incident_notes:
        trip.incident_notes = incident_notes

    if trip.meter_mode == Trip.MeterMode.SIMULATED_DEV_ONLY:
        MeterEvent.objects.create(
            trip=trip,
            event_type=MeterEvent.EventType.STOP,
            recorded_at=now,
            is_simulated_dev_only=True,
            metadata={"notice": "DEVELOPMENT SIMULATION ONLY"},
        )

    booking = trip.booking
    if trip.service_type == ServiceType.CONTRACT:
        if not booking.contract_agreed_price_etb:
            raise ValidationError("Contract trip has no agreed contract price.")
        agreed = quantize_etb(booking.contract_agreed_price_etb)
        snapshot = FareSnapshot.objects.create(
            trip=trip,
            company=trip.company,
            applied_fare_rule=booking.fare_rule,
            applied_rule_name="Agreed Contract Price",
            applied_rule_version=1,
            service_type=ServiceType.CONTRACT,
            currency=trip.currency,
            contract_price_etb=agreed,
            subtotal_etb=agreed,
            minimum_fare_applied=False,
            total_fare_etb=agreed,
            calculation_inputs={
                "contract_agreed_price_etb": str(agreed),
                "contract_accepted_at": str(booking.contract_accepted_at),
            },
            is_simulated_meter=False,
        )
        final_fare = agreed
    else:
        rule = booking.fare_rule or resolve_active_fare_rule(
            company=trip.company,
            service_type=trip.service_type,
            city=trip.branch.city,
            branch=trip.branch,
            service_zone=booking.service_zone,
            vehicle_category=booking.vehicle_category,
            as_of=trip.started_at,
        )
        # If ride-hailing quote was explicitly guaranteed, honor the quoted fare; otherwise compute actuals
        if (
            trip.service_type == ServiceType.RIDE_HAILING
            and booking.quote_is_guaranteed
            and booking.estimated_fare_etb is not None
        ):
            guaranteed = quantize_etb(booking.estimated_fare_etb)
            snapshot = FareSnapshot.objects.create(
                trip=trip,
                company=trip.company,
                applied_fare_rule=rule,
                applied_rule_name=rule.name,
                applied_rule_version=rule.version,
                service_type=trip.service_type,
                currency=trip.currency,
                subtotal_etb=guaranteed,
                minimum_fare_applied=False,
                total_fare_etb=guaranteed,
                calculation_inputs={
                    "quote_is_guaranteed": True,
                    "quoted_fare_etb": str(guaranteed),
                    "actual_distance_km": str(trip.actual_distance_km),
                    "actual_duration_minutes": str(trip.actual_duration_minutes),
                    "vehicle_category": booking.vehicle_category,
                },
                is_simulated_meter=False,
            )
            final_fare = guaranteed
        else:
            calc = calculate_fare_from_rule(
                fare_rule=rule,
                distance_km=trip.actual_distance_km,
                duration_minutes=trip.actual_duration_minutes,
                waiting_minutes=trip.waiting_minutes,
                vehicle_category=booking.vehicle_category,
            )
            snapshot = FareSnapshot.objects.create(
                trip=trip,
                company=trip.company,
                applied_fare_rule=rule,
                applied_rule_name=rule.name,
                applied_rule_version=rule.version,
                service_type=trip.service_type,
                currency=calc.currency,
                base_fare_etb=calc.base_fare_etb,
                distance_charge_etb=calc.distance_charge_etb,
                time_charge_etb=calc.time_charge_etb,
                waiting_charge_etb=calc.waiting_charge_etb,
                booking_fee_etb=calc.booking_fee_etb,
                subtotal_etb=calc.subtotal_etb,
                minimum_fare_applied=calc.minimum_fare_applied,
                total_fare_etb=calc.total_fare_etb,
                calculation_inputs=calc.inputs,
                is_simulated_meter=(trip.meter_mode == Trip.MeterMode.SIMULATED_DEV_ONLY),
            )
            final_fare = calc.total_fare_etb

    trip.status = Trip.Status.COMPLETED
    trip.ended_at = now
    trip.final_fare_etb = final_fare
    trip.save(
        update_fields=[
            "status",
            "ended_at",
            "actual_distance_km",
            "actual_duration_minutes",
            "waiting_minutes",
            "odometer_end_km",
            "incident_notes",
            "final_fare_etb",
            "updated_at",
        ]
    )

    trip.dispatch_assignment.status = DispatchAssignment.Status.COMPLETED
    trip.dispatch_assignment.save(update_fields=["status"])

    trip.driver.operational_status = DriverProfile.OperationalStatus.AVAILABLE
    trip.driver.save(update_fields=["operational_status", "updated_at"])

    transition_booking_status(
        booking=booking,
        new_status=BookingStatus.COMPLETED,
        actor=actor,
        reason=f"Trip completed. Final fare: {final_fare} {trip.currency}.",
    )

    log_audit_event(
        action="TRIP_COMPLETED",
        target_model="trips.Trip",
        target_id=trip.id,
        actor=actor,
        company=trip.company,
        after_data={
            "final_fare_etb": str(final_fare),
            "snapshot_id": str(snapshot.id),
            "is_simulated_meter": snapshot.is_simulated_meter,
        },
    )
    if orig_trip is not trip:
        for attr in (
            "status",
            "ended_at",
            "actual_distance_km",
            "actual_duration_minutes",
            "waiting_minutes",
            "odometer_end_km",
            "incident_notes",
            "final_fare_etb",
            "updated_at",
        ):
            setattr(orig_trip, attr, getattr(trip, attr))
    return trip, snapshot


@transaction.atomic
def request_fare_adjustment(
    *,
    trip: Trip,
    adjusted_fare_etb: Decimal,
    reason: str,
    requested_by,
) -> FareAdjustment:
    """Create a pending fare adjustment request (does NOT alter the completed trip until approved)."""
    if trip.status != Trip.Status.COMPLETED or trip.final_fare_etb is None:
        raise ValidationError("Fare adjustments can only be requested on completed trips.")
    if not reason or not reason.strip():
        raise ValidationError("A reason is required for a fare adjustment request.")
    try:
        raw_fare = Decimal(str(adjusted_fare_etb))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError("Invalid adjusted_fare_etb value.") from exc
    if not raw_fare.is_finite():
        raise ValidationError("adjusted_fare_etb must be a finite number.")
    new_fare = quantize_etb(raw_fare)
    if new_fare < Decimal("0.00"):
        raise ValidationError("Adjusted fare cannot be negative.")
    delta = quantize_etb(new_fare - trip.final_fare_etb)
    adj = FareAdjustment.objects.create(
        company=trip.company,
        trip=trip,
        original_fare_etb=trip.final_fare_etb,
        adjusted_fare_etb=new_fare,
        delta_etb=delta,
        reason=reason.strip(),
        requested_by=requested_by,
    )
    log_audit_event(
        action="FARE_ADJUSTMENT_REQUESTED",
        target_model="trips.FareAdjustment",
        target_id=adj.id,
        actor=requested_by,
        company=trip.company,
        after_data={"original": str(adj.original_fare_etb), "adjusted": str(adj.adjusted_fare_etb), "reason": adj.reason},
    )
    return adj


@transaction.atomic
def approve_fare_adjustment(*, adjustment: FareAdjustment, approver) -> FareAdjustment:
    """Only Company Admin (same company) or Super Admin may approve a fare adjustment (strict dual-control)."""
    orig_adj = adjustment
    adjustment = FareAdjustment.objects.select_for_update().select_related("trip").get(pk=adjustment.pk)
    is_super = getattr(approver, "is_super_admin", False)
    if not is_super:
        if approver.role != UserRole.COMPANY_ADMIN or approver.company_id != adjustment.company_id:
            raise PermissionDenied("Only Company Admin (same company) or Super Admin can approve fare adjustments.")
    if adjustment.requested_by_id == approver.id:
        raise PermissionDenied("Dual-control policy: requester cannot self-approve a fare adjustment.")
    if adjustment.status != FareAdjustment.Status.PENDING:
        raise ValidationError("Only PENDING fare adjustments can be approved.")

    adjustment.status = FareAdjustment.Status.APPROVED
    adjustment.approved_by = approver
    adjustment.decided_at = timezone.now()
    adjustment.save(update_fields=["status", "approved_by", "decided_at"])

    old_fare = adjustment.trip.final_fare_etb
    adjustment.trip.final_fare_etb = adjustment.adjusted_fare_etb
    adjustment.trip.save(update_fields=["final_fare_etb", "updated_at"])

    log_audit_event(
        action="FARE_ADJUSTMENT_APPROVED",
        target_model="trips.FareAdjustment",
        target_id=adjustment.id,
        actor=approver,
        company=adjustment.company,
        before_data={"final_fare_etb": str(old_fare)},
        after_data={"final_fare_etb": str(adjustment.adjusted_fare_etb), "delta_etb": str(adjustment.delta_etb)},
    )
    if orig_adj is not adjustment:
        orig_adj.status = adjustment.status
        orig_adj.approved_by = adjustment.approved_by
        orig_adj.decided_at = adjustment.decided_at
    return adjustment


@transaction.atomic
def reject_fare_adjustment(*, adjustment: FareAdjustment, approver, reason: str = "") -> FareAdjustment:
    """Reject a PENDING fare adjustment (same dual-control authority as approval)."""
    orig_adj = adjustment
    adjustment = FareAdjustment.objects.select_for_update().get(pk=adjustment.pk)
    is_super = getattr(approver, "is_super_admin", False)
    if not is_super:
        if approver.role != UserRole.COMPANY_ADMIN or approver.company_id != adjustment.company_id:
            raise PermissionDenied("Only Company Admin (same company) or Super Admin can reject fare adjustments.")
    if adjustment.requested_by_id == approver.id:
        raise PermissionDenied("Dual-control policy: requester cannot self-reject a fare adjustment.")
    if adjustment.status != FareAdjustment.Status.PENDING:
        raise ValidationError("Only PENDING fare adjustments can be rejected.")

    adjustment.status = FareAdjustment.Status.REJECTED
    adjustment.approved_by = approver
    adjustment.decided_at = timezone.now()
    adjustment.save(update_fields=["status", "approved_by", "decided_at"])

    log_audit_event(
        action="FARE_ADJUSTMENT_REJECTED",
        target_model="trips.FareAdjustment",
        target_id=adjustment.id,
        actor=approver,
        company=adjustment.company,
        after_data={"status": adjustment.status, "reason": reason},
    )
    if orig_adj is not adjustment:
        orig_adj.status = adjustment.status
        orig_adj.approved_by = adjustment.approved_by
        orig_adj.decided_at = adjustment.decided_at
    return adjustment
