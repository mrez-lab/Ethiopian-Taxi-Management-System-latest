"""National Ethiopian location hierarchy (flexible regions, city administrations, cities, zones)."""
from __future__ import annotations

import uuid

from django.db import models
from django.utils.translation import gettext_lazy as _


class AdministrativeRegion(models.Model):
    """
    Represents an Ethiopian Region, Chartered City Administration, or Special Zone.
    Flexible by design so administrative restructuring does not require schema changes.
    """

    class RegionType(models.TextChoices):
        REGION = "REGION", _("Region")
        CITY_ADMINISTRATION = "CITY_ADMINISTRATION", _("City Administration")
        SPECIAL_ZONE = "SPECIAL_ZONE", _("Special Zone / Sub-Region")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=32, unique=True, db_index=True)
    name = models.CharField(max_length=150)
    name_am = models.CharField(
        max_length=150,
        blank=True,
        help_text=_("Optional Amharic name for localization."),
    )
    region_type = models.CharField(
        max_length=32,
        choices=RegionType.choices,
        default=RegionType.REGION,
    )
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sub_regions",
    )
    is_demo_data = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = _("Administrative Region")
        verbose_name_plural = _("Administrative Regions")

    def __str__(self) -> str:
        return f"{self.name} ({self.get_region_type_display()})"


class City(models.Model):
    """A city or town within an Ethiopian administrative region or city administration."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    region = models.ForeignKey(
        AdministrativeRegion,
        on_delete=models.PROTECT,
        related_name="cities",
    )
    code = models.CharField(max_length=32, db_index=True)
    name = models.CharField(max_length=150)
    name_am = models.CharField(max_length=150, blank=True)
    # Optional coordinates; leave blank unless verified or explicitly marked fictional
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    coordinates_verified = models.BooleanField(default=False)
    is_demo_data = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["region", "code"], name="uniq_city_code_per_region"),
        ]
        verbose_name_plural = _("Cities")

    def __str__(self) -> str:
        return f"{self.name}, {self.region.name}"


class ServiceZone(models.Model):
    """Operational service zone (e.g., neighborhood, corridor, or hub) inside a city."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    city = models.ForeignKey(City, on_delete=models.PROTECT, related_name="service_zones")
    code = models.CharField(max_length=48, db_index=True)
    name = models.CharField(max_length=150)
    name_am = models.CharField(max_length=150, blank=True)
    description = models.TextField(blank=True)
    center_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    center_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    radius_km = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    coordinates_verified = models.BooleanField(default=False)
    is_demo_data = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["city__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["city", "code"], name="uniq_service_zone_code_per_city"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.city.name})"
