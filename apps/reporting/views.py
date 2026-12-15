from __future__ import annotations

import uuid
from datetime import date

from channels.layers import get_channel_layer
from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.http import HttpResponse
from rest_framework import status, views
from rest_framework.response import Response

from apps.accounts.permissions import IsFinanceOrAdmin, filter_queryset_by_scope
from apps.bookings.models import Booking
from apps.drivers.models import DriverProfile
from apps.organizations.models import CompanyBranch, TaxiCompany
from apps.reporting.services import (
    export_revenue_csv,
    get_financial_revenue_summary,
    get_operations_summary,
)
from apps.trips.models import Trip
from apps.vehicles.models import Vehicle


class RevenueReportView(views.APIView):
    permission_classes = [IsFinanceOrAdmin]

    def get(self, request):
        raw_from = request.query_params.get("date_from")
        raw_to = request.query_params.get("date_to")
        raw_branch = request.query_params.get("branch")
        raw_city = request.query_params.get("city")
        try:
            date_from = date.fromisoformat(raw_from) if raw_from else None
            date_to = date.fromisoformat(raw_to) if raw_to else None
            branch_id = str(uuid.UUID(raw_branch)) if raw_branch else None
            city_id = str(uuid.UUID(raw_city)) if raw_city else None
        except ValueError as exc:
            return Response({"detail": f"Invalid filter parameter: {exc}"}, status=status.HTTP_400_BAD_REQUEST)
        if date_from and date_to and date_to < date_from:
            return Response({"detail": "date_to cannot be earlier than date_from."}, status=status.HTTP_400_BAD_REQUEST)

        summary = get_financial_revenue_summary(
            user=request.user,
            date_from=date_from,
            date_to=date_to,
            service_type=request.query_params.get("service_type"),
            branch_id=branch_id,
            city_id=city_id,
        )
        if request.query_params.get("export") == "csv":
            csv_text = export_revenue_csv(summary)
            resp = HttpResponse(csv_text, content_type="text/csv")
            resp["Content-Disposition"] = 'attachment; filename="ettms_revenue_report.csv"'
            return resp
        return Response(summary)


class OperationsReportView(views.APIView):
    permission_classes = [IsFinanceOrAdmin]

    def get(self, request):
        return Response(get_operations_summary(user=request.user))



class SystemHealthReportView(views.APIView):
    """Live system health and operational counts for admin & finance dashboards."""

    permission_classes = [IsFinanceOrAdmin]

    def get(self, request):
        db_ok = True
        try:
            connection.ensure_connection()
        except Exception:
            db_ok = False

        cache_ok = True
        try:
            cache.set("ettms_health_probe", "1", timeout=10)
            cache_ok = cache.get("ettms_health_probe") == "1"
        except Exception:
            cache_ok = False

        user = request.user
        drivers_qs = filter_queryset_by_scope(
            DriverProfile.objects.filter(is_active=True),
            user,
            company_field="company",
            branch_field="branch",
            region_field="branch__region",
        )
        vehicles_qs = filter_queryset_by_scope(
            Vehicle.objects.filter(is_active=True),
            user,
            company_field="company",
            branch_field="branch",
            region_field="branch__region",
        )
        bookings_qs = filter_queryset_by_scope(
            Booking.objects.all(),
            user,
            company_field="company",
            branch_field="branch",
            region_field="branch__region",
        )
        trips_qs = filter_queryset_by_scope(
            Trip.objects.all(),
            user,
            company_field="company",
            branch_field="branch",
            region_field="branch__region",
        )
        companies_count = (
            TaxiCompany.objects.filter(is_active=True).count()
            if user.is_super_admin
            else (1 if user.company_id else 0)
        )
        branches_qs = filter_queryset_by_scope(
            CompanyBranch.objects.filter(is_active=True),
            user,
            company_field="company",
            branch_field=None,
            region_field="region",
        )

        ws_layer = get_channel_layer()
        channel_backend = (
            settings.CHANNEL_LAYERS.get("default", {}).get("BACKEND", "")
            if hasattr(settings, "CHANNEL_LAYERS")
            else ""
        )
        ws_status = "ASGI Ready" if ws_layer is not None else "Unavailable"

        return Response(
            {
                "status": "HEALTHY" if (db_ok and cache_ok and ws_layer is not None) else "DEGRADED",
                "checks": {
                    "database": "OK" if db_ok else "ERROR",
                    "cache": "OK" if cache_ok else "ERROR",
                    "routing_provider": getattr(settings, "ROUTING_PROVIDER", "haversine"),
                    "websockets": ws_status,
                    "channel_layer": "redis" if "redis" in channel_backend.lower() else "in_memory",
                },
                "counts": {
                    "companies": companies_count,
                    "branches": branches_qs.count(),
                    "drivers_total": drivers_qs.count(),
                    "drivers_online": drivers_qs.filter(
                        approval_status=DriverProfile.ApprovalStatus.APPROVED,
                        operational_status=DriverProfile.OperationalStatus.AVAILABLE,
                    ).count(),
                    "vehicles_active": vehicles_qs.filter(status=Vehicle.Status.ACTIVE).count(),
                    "bookings_total": bookings_qs.count(),
                    "trips_active": trips_qs.filter(status=Trip.Status.STARTED).count(),
                    "trips_completed": trips_qs.filter(status=Trip.Status.COMPLETED).count(),
                },
            }
        )
