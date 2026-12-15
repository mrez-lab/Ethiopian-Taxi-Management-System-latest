"""Vehicle fleet registry and driver-vehicle assignment history."""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.drivers.models import DriverProfile
from apps.organizations.models import CompanyBranch, TaxiCompany


class VehicleCategory(models.TextChoices):
    ECONOMY = "ECONOMY", _("Economy")
    COMFORT = "COMFORT", _("Comfort")
    BUSINESS = "BUSINESS", _("Business / Executive")
    SUV_XL = "SUV_XL", _("SUV / XL (6+ Seats)")
    MINIBUS = "MINIBUS", _("Minibus / Group")
    EV_GREEN = "EV_GREEN", _("Electric (Eco Green)")


VEHICLE_CATEGORY_MULTIPLIERS: dict[str, Decimal] = {
    VehicleCategory.ECONOMY: Decimal("1.00"),
    VehicleCategory.COMFORT: Decimal("1.25"),
    VehicleCategory.BUSINESS: Decimal("1.60"),
    VehicleCategory.SUV_XL: Decimal("1.50"),
    VehicleCategory.MINIBUS: Decimal("2.00"),
    VehicleCategory.EV_GREEN: Decimal("1.15"),
}

VEHICLE_CATEGORY_CATALOG: list[dict] = [
    {
        "code": VehicleCategory.ECONOMY,
        "name_en": "Economy",
        "name_am": "ኢኮኖሚ (መደበኛ)",
        "description_en": "Affordable everyday city rides",
        "description_am": "ተመጣጣኝ ዋጋ ያለው የዕለት ተዕለት ጉዞ",
        "default_seats": 4,
        "fare_multiplier": "1.00",
    },
    {
        "code": VehicleCategory.COMFORT,
        "name_en": "Comfort",
        "name_am": "ኮምፎርት (ሴዳን)",
        "description_en": "Newer AC sedans with extra legroom",
        "description_am": "ሰፊ እና አየር ማቀዝቀዣ ያለው ሴዳን",
        "default_seats": 4,
        "fare_multiplier": "1.25",
    },
    {
        "code": VehicleCategory.BUSINESS,
        "name_en": "Business",
        "name_am": "ቢዝነስ (ልዩ)",
        "description_en": "Executive sedans for corporate & VIP travel",
        "description_am": "ለስራ እና ለልዩ እንግዶች የተዘጋጀ",
        "default_seats": 4,
        "fare_multiplier": "1.60",
    },
    {
        "code": VehicleCategory.SUV_XL,
        "name_en": "SUV / XL",
        "name_am": "ኤስዩቪ / ትልቅ",
        "description_en": "Spacious 6+ seat SUVs for families & luggage",
        "description_am": "ለቤተሰብ እና ለሻንጣ የሚሆን 6+ መቀመጫ",
        "default_seats": 6,
        "fare_multiplier": "1.50",
    },
    {
        "code": VehicleCategory.MINIBUS,
        "name_en": "Minibus",
        "name_am": "ሚኒባስ (ቡድን)",
        "description_en": "Group & airport shuttle vans up to 12 seats",
        "description_am": "እስከ 12 መቀመጫ ያለው የቡድን እና የኤርፖርት መኪና",
        "default_seats": 12,
        "fare_multiplier": "2.00",
    },
    {
        "code": VehicleCategory.EV_GREEN,
        "name_en": "Electric (EV)",
        "name_am": "ኤሌክትሪክ (አረንጓዴ)",
        "description_en": "Quiet, zero-emission electric taxis",
        "description_am": "ጸጥ ያለ እና ለአካባቢ ተስማሚ የኤሌክትሪክ ታክሲ",
        "default_seats": 4,
        "fare_multiplier": "1.15",
    },
]



class Vehicle(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", _("Active")
        INACTIVE = "INACTIVE", _("Inactive")
        UNDER_MAINTENANCE = "UNDER_MAINTENANCE", _("Under Maintenance")
        SUSPENDED = "SUSPENDED", _("Suspended")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(
        TaxiCompany,
        on_delete=models.PROTECT,
        related_name="vehicles",
    )
    branch = models.ForeignKey(
        CompanyBranch,
        on_delete=models.PROTECT,
        related_name="vehicles",
    )
    make = models.CharField(max_length=80)
    model_name = models.CharField(max_length=80)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    color = models.CharField(max_length=50, blank=True)
    # Configurable plate string — do not enforce a single hard-coded Ethiopian regional plate regex
    plate_number = models.CharField(max_length=40)
    category = models.CharField(
        max_length=24,
        choices=VehicleCategory.choices,
        default=VehicleCategory.ECONOMY,
        db_index=True,
    )
    passenger_capacity = models.PositiveSmallIntegerField(default=4, validators=[MinValueValidator(1)])
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    registration_expiry = models.DateField(null=True, blank=True)
    inspection_expiry = models.DateField(null=True, blank=True)
    insurance_expiry = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["company__name", "plate_number"]
        constraints = [
            models.UniqueConstraint(fields=["company", "plate_number"], name="uniq_vehicle_plate_per_company"),
        ]
        indexes = [
            models.Index(fields=["company", "branch", "status"]),
            models.Index(fields=["company", "branch", "status", "category"]),
        ]

    @property
    def is_dispatch_eligible(self) -> bool:
        return self.is_active and self.status == self.Status.ACTIVE

    def __str__(self) -> str:
        return f"{self.plate_number} - {self.make} {self.model_name} ({self.status})"


class DriverVehicleAssignment(models.Model):
    """Historical record linking a driver to a vehicle within the same company."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(
        TaxiCompany,
        on_delete=models.PROTECT,
        related_name="driver_vehicle_assignments",
    )
    driver = models.ForeignKey(
        DriverProfile,
        on_delete=models.PROTECT,
        related_name="vehicle_assignments",
    )
    vehicle = models.ForeignKey(
        Vehicle,
        on_delete=models.PROTECT,
        related_name="driver_assignments",
    )
    assigned_at = models.DateTimeField(auto_now_add=True)
    unassigned_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-assigned_at"]
        indexes = [
            models.Index(fields=["driver", "is_active"]),
            models.Index(fields=["vehicle", "is_active"]),
        ]

    def __str__(self) -> str:
        state = "active" if self.is_active else "ended"
        return f"{self.driver.user.full_name} -> {self.vehicle.plate_number} ({state})"
