"""
Populate clearly labelled, fictional demonstration data for local ETTMS development.

WARNING:
- All users, companies, vehicles, and locations created here are FICTIONAL / DEMO ONLY.
- All fare rules are marked is_demo_rate=True and are NOT official Ethiopian tariffs.
- Default development passwords MUST be changed or never used in production.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.customers.models import CustomerProfile
from apps.drivers.models import DriverProfile
from apps.locations.models import AdministrativeRegion, City, ServiceZone
from apps.organizations.models import CompanyBranch, TaxiCompany
from apps.pricing.models import FareRule, ServiceType
from apps.vehicles.models import DriverVehicleAssignment, Vehicle


class Command(BaseCommand):
    help = "Seed fictional Ethiopian demonstration data (companies, locations, users, demo fare rules)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dev-password",
            type=str,
            default="DevOnlyPass!2026",
            help="Development-only password assigned to demo accounts (NEVER use in production).",
        )
        parser.add_argument(
            "--allow-non-debug",
            action="store_true",
            help="Explicitly override the DEBUG=False safety guard (not recommended).",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG and not options["allow_non_debug"]:
            raise CommandError(
                "Refusing to run seed_demo_data when DJANGO_DEBUG=False because it creates demo accounts "
                "including a demo superuser. Set DJANGO_DEBUG=True for local dev or pass --allow-non-debug."
            )
        dev_password = options["dev_password"]
        now = timezone.now()

        # 1. Demo Regions & Cities (illustrative only — not an official gazetteer)
        aa_region, _ = AdministrativeRegion.objects.get_or_create(
            code="ET-AA",
            defaults={
                "name": "Addis Ababa City Administration",
                "name_am": "አዲስ አበባ ከተማ አስተዳደር",
                "region_type": AdministrativeRegion.RegionType.CITY_ADMINISTRATION,
                "is_demo_data": True,
            },
        )
        oromia_region, _ = AdministrativeRegion.objects.get_or_create(
            code="ET-OR",
            defaults={
                "name": "Oromia Region",
                "name_am": "ኦሮሚያ ክልል",
                "region_type": AdministrativeRegion.RegionType.REGION,
                "is_demo_data": True,
            },
        )

        addis_city, _ = City.objects.get_or_create(
            region=aa_region,
            code="ADD",
            defaults={
                "name": "Addis Ababa",
                "name_am": "አዲስ አበባ",
                "coordinates_verified": False,
                "is_demo_data": True,
            },
        )
        adama_city, _ = City.objects.get_or_create(
            region=oromia_region,
            code="ADA",
            defaults={
                "name": "Adama",
                "name_am": "አዳማ",
                "coordinates_verified": False,
                "is_demo_data": True,
            },
        )

        demo_zones = [
            ("BOLE", "Bole", "ቦሌ"),
            ("PIASSA", "Piassa", "ፒያሳ"),
            ("MEXICO", "Mexico Square", "ሜክሲኮ አደባባይ"),
            ("MEGENAGNA", "Megenagna", "መገናኛ"),
            ("KAZANCHIS", "Kazanchis", "ካዛንችስ"),
            ("CMC", "CMC", "ሲኤምሲ"),
        ]
        zone_objs = {}
        for zcode, zname, zname_am in demo_zones:
            zone_objs[zcode], _ = ServiceZone.objects.get_or_create(
                city=addis_city,
                code=zcode,
                defaults={
                    "name": zname,
                    "name_am": zname_am,
                    "description": "Illustrative demonstration zone only.",
                    "coordinates_verified": False,
                    "is_demo_data": True,
                },
            )

        # 2. Fictional Taxi Companies & Branches
        company_a, _ = TaxiCompany.objects.get_or_create(
            code="ABYSSINIA-DEMO",
            defaults={
                "name": "Abyssinia Mobility Demo PLC",
                "legal_name": "Abyssinia Mobility Demo PLC (Fictional)",
                "support_phone": "+251911000100",
                "support_email": "support@abyssinia-demo.example",
                "default_currency": "ETB",
            },
        )
        company_b, _ = TaxiCompany.objects.get_or_create(
            code="RIFT-DEMO",
            defaults={
                "name": "Rift Valley Taxis Demo PLC",
                "legal_name": "Rift Valley Taxis Demo PLC (Fictional)",
                "support_phone": "+251911000200",
                "support_email": "support@rift-demo.example",
                "default_currency": "ETB",
            },
        )

        branch_bole, _ = CompanyBranch.objects.get_or_create(
            company=company_a,
            code="AA-BOLE",
            defaults={
                "region": aa_region,
                "city": addis_city,
                "name": "Addis Ababa - Bole Branch (Demo)",
                "address": "Bole Corridor (Demo Address)",
                "phone_number": "+251911000101",
            },
        )
        branch_bole.service_zones.set([zone_objs["BOLE"], zone_objs["KAZANCHIS"], zone_objs["CMC"]])

        branch_adama, _ = CompanyBranch.objects.get_or_create(
            company=company_b,
            code="OR-ADAMA",
            defaults={
                "region": oromia_region,
                "city": adama_city,
                "name": "Adama Central Branch (Demo)",
                "address": "Adama Main Road (Demo Address)",
                "phone_number": "+251911000201",
            },
        )

        # 3. Fictional Demo Users
        def _ensure_user(email, phone, full_name, role, company=None, branch=None, region=None, is_staff=False, is_superuser=False):
            user = User.objects.filter(email=email).first()
            if not user:
                user = User.objects.create_user(
                    email=email,
                    phone_number=phone,
                    full_name=full_name,
                    password=dev_password,
                    role=role,
                    company=company,
                    assigned_branch=branch,
                    assigned_region=region,
                    is_staff=is_staff,
                    is_superuser=is_superuser,
                )
            return user

        _ensure_user("superadmin@ettms-demo.example", "+251911000001", "Demo Super Admin", UserRole.SUPER_ADMIN, is_staff=True, is_superuser=True)
        admin_a = _ensure_user("admin@abyssinia-demo.example", "+251911000010", "Demo Company Admin A", UserRole.COMPANY_ADMIN, company=company_a)
        _ensure_user("dispatcher@abyssinia-demo.example", "+251911000011", "Demo Dispatcher Bole", UserRole.DISPATCHER, company=company_a, branch=branch_bole)
        _ensure_user("finance@abyssinia-demo.example", "+251911000012", "Demo Finance Staff A", UserRole.FINANCE_STAFF, company=company_a)
        driver_user = _ensure_user("driver1@abyssinia-demo.example", "+251911000013", "Dawit Demo Driver", UserRole.DRIVER, company=company_a, branch=branch_bole)
        customer_user = _ensure_user("customer1@ettms-demo.example", "+251911000014", "Selam Demo Customer", UserRole.CUSTOMER)

        CustomerProfile.objects.get_or_create(user=customer_user, defaults={"primary_company": company_a})
        driver_profile, _ = DriverProfile.objects.get_or_create(
            user=driver_user,
            defaults={
                "company": company_a,
                "branch": branch_bole,
                "license_number": "DEMO-LIC-001",
                "approval_status": DriverProfile.ApprovalStatus.APPROVED,
                "operational_status": DriverProfile.OperationalStatus.AVAILABLE,
                "approved_by": admin_a,
                "approved_at": now,
            },
        )
        vehicle, _ = Vehicle.objects.get_or_create(
            company=company_a,
            plate_number="DEMO-AA-1001",
            defaults={
                "branch": branch_bole,
                "make": "Toyota",
                "model_name": "Vitz (Demo)",
                "year": 2018,
                "color": "White/Blue",
                "passenger_capacity": 4,
                "status": Vehicle.Status.ACTIVE,
            },
        )
        DriverVehicleAssignment.objects.get_or_create(
            company=company_a,
            driver=driver_profile,
            vehicle=vehicle,
            is_active=True,
            defaults={"notes": "Demo vehicle assignment"},
        )

        # 4. Clearly Labelled DEMO Fare Rules (NOT OFFICIAL ETHIOPIAN TARIFFS)
        for stype, name, base, per_km, per_min, wait_min, min_fare in [
            (ServiceType.METER, "Demo Meter Rule (NOT OFFICIAL)", Decimal("50.00"), Decimal("25.00"), Decimal("3.00"), Decimal("2.00"), Decimal("80.00")),
            (ServiceType.RIDE_HAILING, "Demo Ride-Hailing Rule (NOT OFFICIAL)", Decimal("60.00"), Decimal("28.00"), Decimal("3.50"), Decimal("2.00"), Decimal("100.00")),
        ]:
            FareRule.objects.get_or_create(
                company=company_a,
                branch=branch_bole,
                service_type=stype,
                version=1,
                defaults={
                    "city": addis_city,
                    "name": name,
                    "currency": "ETB",
                    "base_fare_etb": base,
                    "per_km_rate_etb": per_km,
                    "per_minute_rate_etb": per_min,
                    "waiting_per_minute_rate_etb": wait_min,
                    "minimum_fare_etb": min_fare,
                    "booking_fee_etb": Decimal("10.00"),
                    "rounding_increment_etb": Decimal("1.00"),
                    "quote_validity_minutes": 15,
                    "effective_from": now - timedelta(days=1),
                    "is_demo_rate": True,
                    "notes": "DEMO TEST VALUES ONLY — NOT OFFICIAL ETHIOPIAN TARIFFS. Replace after regulatory verification.",
                },
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Demo data seeded successfully (fictional companies, locations, accounts, and DEMO-ONLY fare rules)."
            )
        )
