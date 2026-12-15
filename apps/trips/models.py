"""Trip execution, dev-only simulated meter events, immutable fare snapshots, and fare adjustments."""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.bookings.models import Booking
from apps.dispatch.models import DispatchAssignment
from apps.drivers.models import DriverProfile
from apps.organizations.models import CompanyBranch, TaxiCompany
from apps.pricing.models import FareRule, ServiceType
from apps.vehicles.models import Vehicle


class Trip(models.Model):
    class Status(models.TextChoices):
        STARTED = "STARTED", _("Started")
        COMPLETED = "COMPLETED", _("Completed")
        CANCELLED = "CANCELLED", _("Cancelled")

    class MeterMode(models.TextChoices):
        NONE = "NONE", _("None (Contract / Quoted)")
        SIMULATED_DEV_ONLY = "SIMULATED_DEV_ONLY", _("Simulated Meter (Development Only — Not Legally Certified)")
        MANUAL_INPUT = "MANUAL_INPUT", _("Manual Distance/Time Input")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(TaxiCompany, on_delete=models.PROTECT, related_name="trips")
    branch = models.ForeignKey(CompanyBranch, on_delete=models.PROTECT, related_name="trips")
    booking = models.OneToOneField(Booking, on_delete=models.PROTECT, related_name="trip")
    dispatch_assignment = models.ForeignKey(
        DispatchAssignment, on_delete=models.PROTECT, related_name="trips"
    )
    driver = models.ForeignKey(DriverProfile, on_delete=models.PROTECT, related_name="trips")
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="trips")
    service_type = models.CharField(max_length=24, choices=ServiceType.choices, db_index=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.STARTED, db_index=True)

    pickup_address = models.CharField(max_length=255)
    destination_address = models.CharField(max_length=255)
    started_at = models.DateTimeField(db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True, db_index=True)

    odometer_start_km = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    odometer_end_km = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    actual_distance_km = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    actual_duration_minutes = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    waiting_minutes = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))

    meter_mode = models.CharField(max_length=24, choices=MeterMode.choices, default=MeterMode.NONE)
    currency = models.CharField(max_length=3, default="ETB")
    final_fare_etb = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    incident_notes = models.TextField(blank=True)
    cancellation_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["company", "status", "-started_at"]),
            models.Index(fields=["driver", "status"]),
            models.Index(fields=["vehicle", "status"]),
        ]

    def __str__(self) -> str:
        return f"Trip {self.booking.reference_code} ({self.status})"


class MeterEvent(models.Model):
    """
    Records meter start/tick/wait/stop events.
    NOTE: Simulated meter events are strictly for software development/testing only.
    """

    class EventType(models.TextChoices):
        START = "START", _("Meter Start")
        TICK = "TICK", _("Distance/Time Tick")
        WAIT_START = "WAIT_START", _("Waiting Start")
        WAIT_END = "WAIT_END", _("Waiting End")
        STOP = "STOP", _("Meter Stop")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    trip = models.ForeignKey(Trip, on_delete=models.PROTECT, related_name="meter_events")
    event_type = models.CharField(max_length=16, choices=EventType.choices)
    recorded_at = models.DateTimeField(db_index=True)
    distance_km_delta = models.DecimalField(max_digits=8, decimal_places=3, default=Decimal("0.000"))
    elapsed_seconds = models.PositiveIntegerField(default=0)
    waiting_seconds = models.PositiveIntegerField(default=0)
    is_simulated_dev_only = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["recorded_at"]

    def __str__(self) -> str:
        return f"MeterEvent({self.event_type}) on {self.trip_id}"


class FareSnapshot(models.Model):
    """
    Immutable pricing snapshot persisted when a trip completes.
    Updating a FareRule later MUST NEVER alter historical FareSnapshots.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    trip = models.OneToOneField(Trip, on_delete=models.PROTECT, related_name="fare_snapshot")
    company = models.ForeignKey(TaxiCompany, on_delete=models.PROTECT, related_name="fare_snapshots")
    applied_fare_rule = models.ForeignKey(
        FareRule, null=True, blank=True, on_delete=models.PROTECT, related_name="fare_snapshots"
    )
    applied_rule_name = models.CharField(max_length=160, blank=True)
    applied_rule_version = models.PositiveIntegerField(null=True, blank=True)
    service_type = models.CharField(max_length=24, choices=ServiceType.choices)
    currency = models.CharField(max_length=3, default="ETB")

    base_fare_etb = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    distance_charge_etb = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    time_charge_etb = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    waiting_charge_etb = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    booking_fee_etb = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    contract_price_etb = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    subtotal_etb = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    minimum_fare_applied = models.BooleanField(default=False)
    total_fare_etb = models.DecimalField(max_digits=12, decimal_places=2)

    calculation_inputs = models.JSONField(default=dict)
    is_simulated_meter = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionDenied("FareSnapshot records are immutable once created.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionDenied("FareSnapshot records cannot be deleted.")

    def __str__(self) -> str:
        return f"FareSnapshot({self.trip.booking.reference_code}: {self.total_fare_etb} {self.currency})"


class FareAdjustment(models.Model):
    """
    Controlled workflow for authorized post-completion fare adjustments.
    Finance staff cannot silently edit completed trip fares; adjustments require approval and audit logging.
    """

    class Status(models.TextChoices):
        PENDING = "PENDING", _("Pending Approval")
        APPROVED = "APPROVED", _("Approved")
        REJECTED = "REJECTED", _("Rejected")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(TaxiCompany, on_delete=models.PROTECT, related_name="fare_adjustments")
    trip = models.ForeignKey(Trip, on_delete=models.PROTECT, related_name="fare_adjustments")
    original_fare_etb = models.DecimalField(max_digits=12, decimal_places=2)
    adjusted_fare_etb = models.DecimalField(max_digits=12, decimal_places=2)
    delta_etb = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="requested_fare_adjustments"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="approved_fare_adjustments",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"FareAdjustment({self.trip.booking.reference_code}: {self.delta_etb} ETB, {self.status})"
