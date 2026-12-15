"""Provider-neutral Ethiopian payment & refund models with strict idempotency."""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.bookings.models import Booking
from apps.customers.models import CustomerProfile
from apps.organizations.models import TaxiCompany
from apps.trips.models import Trip


class Payment(models.Model):
    """
    Tracks payment attempts in ETB.
    NEVER store card PAN, CVV, banking passwords, or mobile-money PINs.
    """

    class Method(models.TextChoices):
        CASH = "CASH", _("Cash (ETB)")
        MOCK_ELECTRONIC = "MOCK_ELECTRONIC", _("Mock Electronic Provider (Dev Only)")
        PROVIDER_PLACEHOLDER = "PROVIDER_PLACEHOLDER", _("Verified Ethiopian Provider Adapter (Configurable)")

    class Status(models.TextChoices):
        PENDING = "PENDING", _("Pending")
        SUCCEEDED = "SUCCEEDED", _("Succeeded")
        FAILED = "FAILED", _("Failed")
        REFUNDED = "REFUNDED", _("Refunded")
        PARTIALLY_REFUNDED = "PARTIALLY_REFUNDED", _("Partially Refunded")

    class ReconciliationStatus(models.TextChoices):
        UNRECONCILED = "UNRECONCILED", _("Unreconciled")
        RECONCILED = "RECONCILED", _("Reconciled")
        DISPUTED = "DISPUTED", _("Disputed")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(TaxiCompany, on_delete=models.PROTECT, related_name="payments")
    booking = models.ForeignKey(Booking, on_delete=models.PROTECT, related_name="payments")
    trip = models.ForeignKey(Trip, null=True, blank=True, on_delete=models.PROTECT, related_name="payments")
    customer = models.ForeignKey(CustomerProfile, on_delete=models.PROTECT, related_name="payments")

    method = models.CharField(max_length=24, choices=Method.choices, default=Method.CASH)
    provider_name = models.CharField(max_length=64, default="cash")
    amount_etb = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    currency = models.CharField(max_length=3, default="ETB")
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING, db_index=True)
    reconciliation_status = models.CharField(
        max_length=24,
        choices=ReconciliationStatus.choices,
        default=ReconciliationStatus.UNRECONCILED,
        db_index=True,
    )
    idempotency_key = models.CharField(max_length=128, unique=True, db_index=True)
    external_reference = models.CharField(max_length=128, blank=True, db_index=True)
    failure_reason = models.TextField(blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="created_payments",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["company", "status", "-created_at"]),
            models.Index(fields=["company", "reconciliation_status"]),
        ]

    def __str__(self) -> str:
        return f"Payment {self.amount_etb} {self.currency} ({self.method} / {self.status})"


class Refund(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", _("Pending")
        SUCCEEDED = "SUCCEEDED", _("Succeeded")
        FAILED = "FAILED", _("Failed")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(TaxiCompany, on_delete=models.PROTECT, related_name="refunds")
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    amount_etb = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    currency = models.CharField(max_length=3, default="ETB")
    reason = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    idempotency_key = models.CharField(max_length=128, unique=True, db_index=True)
    external_reference = models.CharField(max_length=128, blank=True)
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="initiated_refunds"
    )
    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Refund {self.amount_etb} {self.currency} ({self.status})"
