"""Shared pytest fixtures for ETTMS automated test suite."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User, UserRole
from apps.customers.models import CustomerProfile
from apps.drivers.models import DriverProfile
from apps.locations.models import AdministrativeRegion, City, ServiceZone
from apps.organizations.models import CompanyBranch, TaxiCompany
from apps.pricing.models import FareRule, ServiceType
from apps.vehicles.models import DriverVehicleAssignment, Vehicle


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def demo_env(db):
    now = timezone.now()
    region_aa = AdministrativeRegion.objects.create(
        code="AA", name="Addis Ababa", region_type=AdministrativeRegion.RegionType.CITY_ADMINISTRATION, is_demo_data=True
    )
    region_or = AdministrativeRegion.objects.create(
        code="OR", name="Oromia", region_type=AdministrativeRegion.RegionType.REGION, is_demo_data=True
    )
    city_aa = City.objects.create(region=region_aa, code="ADD", name="Addis Ababa", is_demo_data=True)
    city_adama = City.objects.create(region=region_or, code="ADA", name="Adama", is_demo_data=True)
    zone_bole = ServiceZone.objects.create(city=city_aa, code="BOLE", name="Bole", is_demo_data=True)
    zone_piassa = ServiceZone.objects.create(city=city_aa, code="PIASSA", name="Piassa", is_demo_data=True)

    company_a = TaxiCompany.objects.create(code="COMP-A", name="Company A Demo PLC")
    company_b = TaxiCompany.objects.create(code="COMP-B", name="Company B Demo PLC")

    branch_a1 = CompanyBranch.objects.create(company=company_a, region=region_aa, city=city_aa, code="A-BOLE", name="A Bole")
    branch_a1.service_zones.add(zone_bole)
    branch_a2 = CompanyBranch.objects.create(company=company_a, region=region_aa, city=city_aa, code="A-PIASSA", name="A Piassa")
    branch_a2.service_zones.add(zone_piassa)
    branch_b1 = CompanyBranch.objects.create(company=company_b, region=region_or, city=city_adama, code="B-ADAMA", name="B Adama")

    pw = "TestPass!2026"
    super_admin = User.objects.create_superuser(email="super@test.et", phone_number="+251911100001", full_name="Super Admin", password=pw)
    admin_a = User.objects.create_user(email="admin_a@test.et", phone_number="+251911100002", full_name="Admin A", password=pw, role=UserRole.COMPANY_ADMIN, company=company_a)
    admin_b = User.objects.create_user(email="admin_b@test.et", phone_number="+251911100003", full_name="Admin B", password=pw, role=UserRole.COMPANY_ADMIN, company=company_b)
    dispatcher_a1 = User.objects.create_user(email="disp_a1@test.et", phone_number="+251911100004", full_name="Dispatcher A1", password=pw, role=UserRole.DISPATCHER, company=company_a, assigned_branch=branch_a1)
    finance_a = User.objects.create_user(email="fin_a@test.et", phone_number="+251911100005", full_name="Finance A", password=pw, role=UserRole.FINANCE_STAFF, company=company_a)

    cust_user_1 = User.objects.create_user(email="cust1@test.et", phone_number="0911100006", full_name="Customer One", password=pw, role=UserRole.CUSTOMER)
    cust_user_2 = User.objects.create_user(email="cust2@test.et", phone_number="+251711100007", full_name="Customer Two", password=pw, role=UserRole.CUSTOMER)
    cust_1 = CustomerProfile.objects.create(user=cust_user_1, primary_company=company_a)
    cust_2 = CustomerProfile.objects.create(user=cust_user_2, primary_company=company_a)

    drv_user_1 = User.objects.create_user(email="drv1@test.et", phone_number="+251911100008", full_name="Driver One", password=pw, role=UserRole.DRIVER, company=company_a, assigned_branch=branch_a1)
    drv_user_2 = User.objects.create_user(email="drv2@test.et", phone_number="+251911100009", full_name="Driver Two", password=pw, role=UserRole.DRIVER, company=company_a, assigned_branch=branch_a1)

    driver_1 = DriverProfile.objects.create(
        user=drv_user_1, company=company_a, branch=branch_a1, license_number="LIC-A1",
        approval_status=DriverProfile.ApprovalStatus.APPROVED, operational_status=DriverProfile.OperationalStatus.AVAILABLE,
        approved_by=admin_a, approved_at=now,
    )
    driver_2 = DriverProfile.objects.create(
        user=drv_user_2, company=company_a, branch=branch_a1, license_number="LIC-A2",
        approval_status=DriverProfile.ApprovalStatus.APPROVED, operational_status=DriverProfile.OperationalStatus.AVAILABLE,
        approved_by=admin_a, approved_at=now,
    )

    vehicle_1 = Vehicle.objects.create(company=company_a, branch=branch_a1, make="Toyota", model_name="Vitz", plate_number="AA-DEMO-1", passenger_capacity=4)
    vehicle_2 = Vehicle.objects.create(company=company_a, branch=branch_a1, make="Hyundai", model_name="Atos", plate_number="AA-DEMO-2", passenger_capacity=4)
    DriverVehicleAssignment.objects.create(company=company_a, driver=driver_1, vehicle=vehicle_1, is_active=True)
    DriverVehicleAssignment.objects.create(company=company_a, driver=driver_2, vehicle=vehicle_2, is_active=True)

    meter_rule = FareRule.objects.create(
        company=company_a, city=city_aa, branch=branch_a1, service_type=ServiceType.METER,
        name="Test Meter Rule", version=1, currency="ETB",
        base_fare_etb=Decimal("50.00"), per_km_rate_etb=Decimal("20.00"),
        per_minute_rate_etb=Decimal("2.50"), waiting_per_minute_rate_etb=Decimal("1.50"),
        minimum_fare_etb=Decimal("80.00"), booking_fee_etb=Decimal("5.00"),
        rounding_increment_etb=Decimal("0.01"), effective_from=now - timedelta(days=1), is_demo_rate=True,
    )
    ride_rule = FareRule.objects.create(
        company=company_a, city=city_aa, branch=branch_a1, service_type=ServiceType.RIDE_HAILING,
        name="Test Ride Rule", version=1, currency="ETB",
        base_fare_etb=Decimal("60.00"), per_km_rate_etb=Decimal("25.00"),
        per_minute_rate_etb=Decimal("3.00"), waiting_per_minute_rate_etb=Decimal("2.00"),
        minimum_fare_etb=Decimal("100.00"), booking_fee_etb=Decimal("10.00"),
        rounding_increment_etb=Decimal("1.00"), quote_validity_minutes=10,
        effective_from=now - timedelta(days=1), is_demo_rate=True,
    )

    return {
        "region_aa": region_aa, "region_or": region_or,
        "city_aa": city_aa, "city_adama": city_adama,
        "zone_bole": zone_bole, "zone_piassa": zone_piassa,
        "company_a": company_a, "company_b": company_b,
        "branch_a1": branch_a1, "branch_a2": branch_a2, "branch_b1": branch_b1,
        "super_admin": super_admin, "admin_a": admin_a, "admin_b": admin_b,
        "dispatcher_a1": dispatcher_a1, "finance_a": finance_a,
        "cust_user_1": cust_user_1, "cust_user_2": cust_user_2,
        "cust_1": cust_1, "cust_2": cust_2,
        "drv_user_1": drv_user_1, "drv_user_2": drv_user_2,
        "driver_1": driver_1, "driver_2": driver_2,
        "vehicle_1": vehicle_1, "vehicle_2": vehicle_2,
        "meter_rule": meter_rule, "ride_rule": ride_rule,
    }
