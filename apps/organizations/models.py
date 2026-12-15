"""Multi-company tenant hierarchy: TaxiCompany and CompanyBranch."""
from __future__ import annotations

import uuid

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.locations.models import AdministrativeRegion, City, ServiceZone


class TaxiCompany(models.Model):
    """Top-level tenant representing an independent Ethiopian taxi company or operator."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=32, unique=True, db_index=True)
    name = models.CharField(max_length=180)
    legal_name = models.CharField(max_length=200, blank=True)
    registration_number = models.CharField(
        max_length=100,
        blank=True,
        help_text=_("Configurable business/transport license reference; verify locally."),
    )
    support_phone = models.CharField(max_length=20, blank=True)
    support_email = models.EmailField(blank=True)
    default_currency = models.CharField(max_length=3, default="ETB")
    is_active = models.BooleanField(default=True, db_index=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = _("Taxi Company")
        verbose_name_plural = _("Taxi Companies")

    def deactivate(self) -> None:
        self.is_active = False
        self.deactivated_at = timezone.now()
        self.save(update_fields=["is_active", "deactivated_at", "updated_at"])

    def __str__(self) -> str:
        return f"{self.name} [{self.code}]"


class CompanyBranch(models.Model):
    """A regional or city operational branch belonging to a TaxiCompany."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(
        TaxiCompany,
        on_delete=models.PROTECT,
        related_name="branches",
    )
    region = models.ForeignKey(
        AdministrativeRegion,
        on_delete=models.PROTECT,
        related_name="company_branches",
    )
    city = models.ForeignKey(
        City,
        on_delete=models.PROTECT,
        related_name="company_branches",
    )
    service_zones = models.ManyToManyField(
        ServiceZone,
        blank=True,
        related_name="company_branches",
    )
    code = models.CharField(max_length=48, db_index=True)
    name = models.CharField(max_length=180)
    address = models.CharField(max_length=255, blank=True)
    phone_number = models.CharField(max_length=20, blank=True)
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["company__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["company", "code"], name="uniq_branch_code_per_company"),
        ]
        verbose_name = _("Company Branch")
        verbose_name_plural = _("Company Branches")

    def __str__(self) -> str:
        return f"{self.company.code} - {self.name} ({self.city.name})"
