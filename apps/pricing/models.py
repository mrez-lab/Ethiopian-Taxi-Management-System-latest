"""Configurable multi-tenant Ethiopian fare rules (ETB, kilometers, Decimal)."""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.locations.models import City, ServiceZone
from apps.organizations.models import CompanyBranch, TaxiCompany
from apps.vehicles.models import VehicleCategory


class ServiceType(models.TextChoices):
    METER = "METER", _("Meter Taxi")
    CONTRACT = "CONTRACT", _("Contract Taxi (Agreed Price)")
    RIDE_HAILING = "RIDE_HAILING", _("App-Based Ride-Hailing")


class FareRule(models.Model):
    """
    Scoped fare rule supporting meter, contract, and ride-hailing pricing.
    NEVER assume one universal Ethiopian tariff — configure per company/city/branch/zone.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(
        TaxiCompany,
        on_delete=models.PROTECT,
        related_name="fare_rules",
    )
    city = models.ForeignKey(
        City,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="fare_rules",
    )
    branch = models.ForeignKey(
        CompanyBranch,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="fare_rules",
    )
    service_zone = models.ForeignKey(
        ServiceZone,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="fare_rules",
    )
    service_type = models.CharField(max_length=24, choices=ServiceType.choices, db_index=True)
    vehicle_category = models.CharField(
        max_length=24,
        choices=VehicleCategory.choices,
        null=True,
        blank=True,
        db_index=True,
        help_text=_("Optional car type override; leave blank to apply company multiplier."),
    )
    name = models.CharField(max_length=160)
    version = models.PositiveIntegerField(default=1)
    currency = models.CharField(max_length=3, default="ETB")

    # All monetary values strictly Decimal — never binary float
    base_fare_etb = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0.00"))]
    )
    per_km_rate_etb = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0.00"))]
    )
    per_minute_rate_etb = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0.00"))]
    )
    waiting_per_minute_rate_etb = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0.00"))]
    )
    minimum_fare_etb = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0.00"))]
    )
    booking_fee_etb = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0.00"))]
    )
    rounding_increment_etb = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal("0.01"),
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text=_("Rounding step in ETB (e.g., 0.01 for exact cents or 1.00 for whole Birr)."),
    )
    quote_validity_minutes = models.PositiveIntegerField(default=15)

    effective_from = models.DateTimeField(db_index=True)
    effective_to = models.DateTimeField(null=True, blank=True, db_index=True)
    is_demo_rate = models.BooleanField(
        default=False,
        help_text=_("Marks illustrative/test rates that are NOT official Ethiopian tariffs."),
    )
    is_active = models.BooleanField(default=True, db_index=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-effective_from", "-version"]
        indexes = [
            models.Index(fields=["company", "service_type", "is_active", "effective_from"]),
        ]

    def __str__(self) -> str:
        tag = " [DEMO - NOT OFFICIAL]" if self.is_demo_rate else ""
        return f"{self.company.code} {self.service_type} v{self.version}: {self.name}{tag}"
