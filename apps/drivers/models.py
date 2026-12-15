"""Driver profiles, operational statuses, and privacy-scoped GPS location pings."""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.organizations.models import CompanyBranch, TaxiCompany


class DriverProfile(models.Model):
    class ApprovalStatus(models.TextChoices):
        PENDING = "PENDING", _("Pending Approval")
        APPROVED = "APPROVED", _("Approved")
        SUSPENDED = "SUSPENDED", _("Suspended")
        REJECTED = "REJECTED", _("Rejected")

    class OperationalStatus(models.TextChoices):
        OFFLINE = "OFFLINE", _("Offline")
        AVAILABLE = "AVAILABLE", _("Available")
        ASSIGNED = "ASSIGNED", _("Assigned")
        ON_TRIP = "ON_TRIP", _("On Trip")
        SUSPENDED = "SUSPENDED", _("Suspended")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="driver_profile",
    )
    company = models.ForeignKey(
        TaxiCompany,
        on_delete=models.PROTECT,
        related_name="drivers",
    )
    branch = models.ForeignKey(
        CompanyBranch,
        on_delete=models.PROTECT,
        related_name="drivers",
    )
    license_number = models.CharField(max_length=64)
    license_expiry_date = models.DateField(null=True, blank=True)
    document_metadata_notes = models.TextField(
        blank=True,
        help_text=_("Non-sensitive document verification metadata only."),
    )
    approval_status = models.CharField(
        max_length=24,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.PENDING,
        db_index=True,
    )
    operational_status = models.CharField(
        max_length=24,
        choices=OperationalStatus.choices,
        default=OperationalStatus.OFFLINE,
        db_index=True,
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="approved_drivers",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "license_number"],
                name="uniq_driver_license_per_company",
            ),
        ]
        indexes = [
            models.Index(fields=["company", "branch", "operational_status"]),
        ]

    @property
    def is_dispatch_eligible(self) -> bool:
        return (
            self.is_active
            and self.approval_status == self.ApprovalStatus.APPROVED
            and self.operational_status == self.OperationalStatus.AVAILABLE
        )

    def __str__(self) -> str:
        return f"Driver: {self.user.full_name} ({self.company.code} / {self.operational_status})"


class DriverLocation(models.Model):
    """
    Time-stamped driver location ping.
    Retention policy: purge or anonymize historical pings per company privacy schedule.
    Tracking should only be recorded while driver is on duty.
    """

    class Source(models.TextChoices):
        GPS = "GPS", _("Device GPS")
        NETWORK = "NETWORK", _("Network")
        WEBSOCKET = "WEBSOCKET", _("WebSocket")
        SIMULATED_DEV = "SIMULATED_DEV", _("Simulated (Dev Only)")
        MANUAL = "MANUAL", _("Manual Entry")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(
        TaxiCompany,
        on_delete=models.PROTECT,
        related_name="driver_locations",
    )
    driver = models.ForeignKey(
        DriverProfile,
        on_delete=models.PROTECT,
        related_name="location_pings",
    )
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    accuracy_meters = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    source = models.CharField(max_length=24, choices=Source.choices, default=Source.GPS)
    is_on_duty = models.BooleanField(default=True)
    recorded_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-recorded_at"]
        indexes = [
            models.Index(fields=["driver", "-recorded_at"]),
            models.Index(fields=["company", "-recorded_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.driver_id} @ ({self.latitude}, {self.longitude}) {self.recorded_at}"
