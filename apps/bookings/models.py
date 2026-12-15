"""Hybrid booking model (METER, CONTRACT, RIDE_HAILING) and status transition history."""
from __future__ import annotations

import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.customers.models import CustomerProfile
from apps.locations.models import ServiceZone
from apps.organizations.models import CompanyBranch, TaxiCompany
from apps.pricing.models import FareRule, ServiceType
from apps.vehicles.models import VehicleCategory


def _generate_booking_reference() -> str:
    return f"BK-{uuid.uuid4().hex[:10].upper()}"


class BookingStatus(models.TextChoices):
    REQUESTED = "REQUESTED", _("Requested")
    QUOTED = "QUOTED", _("Quoted")
    CONFIRMED = "CONFIRMED", _("Confirmed")
    ASSIGNED = "ASSIGNED", _("Assigned")
    ACCEPTED = "ACCEPTED", _("Accepted")
    DRIVER_ARRIVED = "DRIVER_ARRIVED", _("Driver Arrived")
    IN_PROGRESS = "IN_PROGRESS", _("In Progress")
    COMPLETED = "COMPLETED", _("Completed")
    CANCELLED = "CANCELLED", _("Cancelled")
    REJECTED = "REJECTED", _("Rejected")


class Booking(models.Model):
    """Represents a meter, contract, or app-based ride-hailing booking."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reference_code = models.CharField(
        max_length=32, unique=True, default=_generate_booking_reference, db_index=True
    )
    company = models.ForeignKey(TaxiCompany, on_delete=models.PROTECT, related_name="bookings")
    branch = models.ForeignKey(CompanyBranch, on_delete=models.PROTECT, related_name="bookings")
    service_zone = models.ForeignKey(
        ServiceZone, null=True, blank=True, on_delete=models.PROTECT, related_name="bookings"
    )
    customer = models.ForeignKey(CustomerProfile, on_delete=models.PROTECT, related_name="bookings")
    service_type = models.CharField(max_length=24, choices=ServiceType.choices, db_index=True)
    vehicle_category = models.CharField(
        max_length=24,
        choices=VehicleCategory.choices,
        default=VehicleCategory.ECONOMY,
        db_index=True,
    )

    pickup_address = models.CharField(max_length=255)
    pickup_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    pickup_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    destination_address = models.CharField(max_length=255)
    destination_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    destination_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    requested_pickup_time = models.DateTimeField(db_index=True)
    passenger_count = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)])
    special_instructions = models.TextField(blank=True)

    status = models.CharField(
        max_length=24,
        choices=BookingStatus.choices,
        default=BookingStatus.REQUESTED,
        db_index=True,
    )
    currency = models.CharField(max_length=3, default="ETB")

    # Pricing / Quote / Contract fields
    fare_rule = models.ForeignKey(
        FareRule, null=True, blank=True, on_delete=models.PROTECT, related_name="bookings"
    )
    estimated_distance_km = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    estimated_duration_minutes = models.PositiveIntegerField(null=True, blank=True)
    estimated_fare_etb = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    quote_expires_at = models.DateTimeField(null=True, blank=True)
    quote_is_guaranteed = models.BooleanField(
        default=False,
        help_text=_("If False, estimated fare is an estimate and final fare may differ per policy."),
    )
    pricing_inputs_snapshot = models.JSONField(default=dict, blank=True)

    # Contract taxi fields
    contract_agreed_price_etb = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    contract_proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="proposed_contract_bookings",
    )
    contract_accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="accepted_contract_bookings",
    )
    contract_accepted_at = models.DateTimeField(null=True, blank=True)
    contract_locked = models.BooleanField(default=False)

    cancellation_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["company", "branch", "status"]),
            models.Index(fields=["company", "service_type", "created_at"]),
            models.Index(fields=["customer", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.reference_code} ({self.service_type} - {self.status})"


class BookingStatusHistory(models.Model):
    """Immutable log of every booking status transition."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    booking = models.ForeignKey(Booking, on_delete=models.PROTECT, related_name="status_history")
    from_status = models.CharField(max_length=24, choices=BookingStatus.choices, blank=True)
    to_status = models.CharField(max_length=24, choices=BookingStatus.choices)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="booking_status_changes",
    )
    reason = models.TextField(blank=True)
    changed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-changed_at"]
        verbose_name_plural = _("Booking Status Histories")

    def __str__(self) -> str:
        return f"{self.booking.reference_code}: {self.from_status} -> {self.to_status}"
