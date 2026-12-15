"""Dispatch assignment model supporting manual and automatic assignment with conflict guards."""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.bookings.models import Booking
from apps.drivers.models import DriverProfile
from apps.organizations.models import TaxiCompany
from apps.vehicles.models import Vehicle


class DispatchAssignment(models.Model):
    class Mode(models.TextChoices):
        MANUAL = "MANUAL", _("Manual Dispatch")
        AUTO = "AUTO", _("Automatic Dispatch")

    class Status(models.TextChoices):
        OFFERED = "OFFERED", _("Offered to Driver")
        ACCEPTED = "ACCEPTED", _("Accepted by Driver")
        REJECTED = "REJECTED", _("Rejected by Driver")
        TIMED_OUT = "TIMED_OUT", _("Timed Out")
        CANCELLED = "CANCELLED", _("Cancelled")
        COMPLETED = "COMPLETED", _("Completed")

    ACTIVE_STATUSES = (Status.OFFERED, Status.ACCEPTED)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(TaxiCompany, on_delete=models.PROTECT, related_name="dispatch_assignments")
    booking = models.ForeignKey(Booking, on_delete=models.PROTECT, related_name="dispatch_assignments")
    driver = models.ForeignKey(DriverProfile, on_delete=models.PROTECT, related_name="dispatch_assignments")
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="dispatch_assignments")
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="created_dispatch_assignments",
    )
    assignment_mode = models.CharField(max_length=16, choices=Mode.choices, default=Mode.MANUAL)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.OFFERED, db_index=True)
    offered_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-offered_at"]
        indexes = [
            models.Index(fields=["driver", "status"]),
            models.Index(fields=["vehicle", "status"]),
            models.Index(fields=["booking", "status"]),
        ]

    def __str__(self) -> str:
        return f"Dispatch {self.booking.reference_code} -> {self.driver.user.full_name} ({self.status})"
