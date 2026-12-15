"""Management command to seed demo Ethiopian locations, company, branch, and fare rules."""
from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.locations.models import AdministrativeRegion, City, ServiceZone
from apps.organizations.models import CompanyBranch, TaxiCompany
from apps.pricing.models import FareRule, ServiceType


class Command(BaseCommand):
    help = "Deprecated lightweight demo seed. Prefer `python manage.py seed_demo_data`."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Refusing to run seed_demo when DJANGO_DEBUG=False.")
        self.stdout.write(
            self.style.WARNING(
                "Note: `seed_demo` is deprecated and creates minimal location/company records only. "
                "Prefer `python manage.py seed_demo_data` for full demo setup."
            )
        )
        reg, _ = AdministrativeRegion.objects.get_or_create(
            code="AA",
            defaults={
                "name": "Addis Ababa",
                "name_am": "አዲስ አበባ",
                "region_type": AdministrativeRegion.RegionType.CITY_ADMINISTRATION,
                "is_demo_data": True,
            },
        )
        city, _ = City.objects.get_or_create(
            region=reg,
            code="ADD",
            defaults={"name": "Addis Ababa", "name_am": "አዲስ አበባ", "is_demo_data": True},
        )
        zone, _ = ServiceZone.objects.get_or_create(
            city=city,
            code="BOLE",
            defaults={"name": "Bole", "name_am": "ቦሌ", "is_demo_data": True},
        )
        comp, _ = TaxiCompany.objects.get_or_create(
            code="DEMO-ET",
            defaults={"name": "Addis Demo Taxi PLC", "support_phone": "+251911000000"},
        )
        branch, _ = CompanyBranch.objects.get_or_create(
            company=comp,
            code="BOLE-1",
            defaults={"region": reg, "city": city, "name": "Bole Branch"},
        )
        branch.service_zones.add(zone)

        now = timezone.now()
        for svc, base, per_km, min_fare in [
            (ServiceType.RIDE_HAILING, "60.00", "25.00", "100.00"),
            (ServiceType.METER, "50.00", "20.00", "80.00"),
        ]:
            FareRule.objects.get_or_create(
                company=comp,
                city=city,
                branch=branch,
                service_type=svc,
                version=1,
                defaults={
                    "name": f"Demo {svc} Rule",
                    "currency": "ETB",
                    "base_fare_etb": Decimal(base),
                    "per_km_rate_etb": Decimal(per_km),
                    "per_minute_rate_etb": Decimal("3.00"),
                    "waiting_per_minute_rate_etb": Decimal("2.00"),
                    "minimum_fare_etb": Decimal(min_fare),
                    "booking_fee_etb": Decimal("10.00"),
                    "effective_from": now,
                    "is_demo_rate": True,
                },
            )
        self.stdout.write(self.style.SUCCESS(f"Seeded {comp.name} / {branch.name}"))
