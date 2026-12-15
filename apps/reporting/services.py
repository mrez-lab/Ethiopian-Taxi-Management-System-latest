"""Tenant-scoped operational and financial reporting services (ETB)."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.accounts.permissions import filter_queryset_by_scope
from apps.audit.models import AuditLog
from apps.bookings.models import Booking
from apps.payments.models import Payment, Refund
from apps.pricing.services import quantize_etb
from apps.trips.models import FareAdjustment, Trip


def get_financial_revenue_summary(
    *,
    user: User,
    date_from=None,
    date_to=None,
    service_type: str | None = None,
    branch_id: str | None = None,
    city_id: str | None = None,
) -> dict:
    """
    Compute gross fare, paid amount, outstanding amount, refunds, and net revenue in ETB.
    Strictly scoped to the requesting user's company/region/branch permissions.
    """
    trips_qs = filter_queryset_by_scope(
        Trip.objects.filter(status=Trip.Status.COMPLETED),
        user,
        company_field="company",
        branch_field="branch",
        region_field="branch__region",
    )
    payments_qs = filter_queryset_by_scope(
        Payment.objects.all(),
        user,
        company_field="company",
        branch_field="booking__branch",
        region_field="booking__branch__region",
    )
    refunds_qs = filter_queryset_by_scope(
        Refund.objects.filter(status=Refund.Status.SUCCEEDED),
        user,
        company_field="company",
        branch_field="payment__booking__branch",
        region_field="payment__booking__branch__region",
    )

    tz = timezone.get_current_timezone()
    if date_from:
        if isinstance(date_from, str):
            date_from = date.fromisoformat(date_from)
        start_dt = timezone.make_aware(datetime.combine(date_from, time.min), tz)
        trips_qs = trips_qs.filter(ended_at__gte=start_dt)
        payments_qs = payments_qs.filter(processed_at__gte=start_dt)
        refunds_qs = refunds_qs.filter(processed_at__gte=start_dt)
    if date_to:
        if isinstance(date_to, str):
            date_to = date.fromisoformat(date_to)
        end_dt = timezone.make_aware(datetime.combine(date_to + timedelta(days=1), time.min), tz)
        trips_qs = trips_qs.filter(ended_at__lt=end_dt)
        payments_qs = payments_qs.filter(processed_at__lt=end_dt)
        refunds_qs = refunds_qs.filter(processed_at__lt=end_dt)
    if service_type:
        trips_qs = trips_qs.filter(service_type=service_type)
        payments_qs = payments_qs.filter(booking__service_type=service_type)
        refunds_qs = refunds_qs.filter(payment__booking__service_type=service_type)
    if branch_id:
        trips_qs = trips_qs.filter(branch_id=branch_id)
        payments_qs = payments_qs.filter(booking__branch_id=branch_id)
        refunds_qs = refunds_qs.filter(payment__booking__branch_id=branch_id)
    if city_id:
        trips_qs = trips_qs.filter(branch__city_id=city_id)
        payments_qs = payments_qs.filter(booking__branch__city_id=city_id)
        refunds_qs = refunds_qs.filter(payment__booking__branch__city_id=city_id)

    gross_fare = quantize_etb(trips_qs.aggregate(v=Sum("final_fare_etb"))["v"] or Decimal("0.00"))
    paid_amount = quantize_etb(
        payments_qs.filter(
            status__in=[Payment.Status.SUCCEEDED, Payment.Status.PARTIALLY_REFUNDED, Payment.Status.REFUNDED]
        ).aggregate(v=Sum("amount_etb"))["v"]
        or Decimal("0.00")
    )
    refunded_amount = quantize_etb(refunds_qs.aggregate(v=Sum("amount_etb"))["v"] or Decimal("0.00"))
    net_amount = quantize_etb(paid_amount - refunded_amount)
    outstanding_amount = quantize_etb(max(Decimal("0.00"), gross_fare - paid_amount))

    by_service_type = list(
        trips_qs.values("service_type")
        .annotate(trip_count=Count("id"), gross_fare_etb=Sum("final_fare_etb"))
        .order_by("service_type")
    )
    for row in by_service_type:
        row["gross_fare_etb"] = str(quantize_etb(row["gross_fare_etb"] or Decimal("0.00")))

    return {
        "currency": "ETB",
        "completed_trip_count": trips_qs.count(),
        "gross_fare_etb": str(gross_fare),
        "paid_amount_etb": str(paid_amount),
        "refunded_amount_etb": str(refunded_amount),
        "net_amount_etb": str(net_amount),
        "outstanding_amount_etb": str(outstanding_amount),
        "by_service_type": by_service_type,
    }


def get_operations_summary(*, user: User) -> dict:
    bookings_qs = filter_queryset_by_scope(
        Booking.objects.all(), user, company_field="company", branch_field="branch", region_field="branch__region"
    )
    trips_qs = filter_queryset_by_scope(
        Trip.objects.all(), user, company_field="company", branch_field="branch", region_field="branch__region"
    )
    adjustments_qs = filter_queryset_by_scope(
        FareAdjustment.objects.all(),
        user,
        company_field="company",
        branch_field="trip__branch",
        region_field="trip__branch__region",
    )
    audits_count = None
    if user.is_super_admin or user.role in {UserRole.COMPANY_ADMIN, UserRole.FINANCE_STAFF}:
        audits_count = filter_queryset_by_scope(
            AuditLog.objects.all(), user, company_field="company", branch_field=None, region_field=None
        ).count()

    return {
        "bookings_by_status": list(bookings_qs.values("status").annotate(count=Count("id")).order_by("status")),
        "bookings_by_service_type": list(
            bookings_qs.values("service_type").annotate(count=Count("id")).order_by("service_type")
        ),
        "trips_by_status": list(trips_qs.values("status").annotate(count=Count("id")).order_by("status")),
        "driver_activity": list(
            trips_qs.values("driver__id", "driver__user__full_name")
            .annotate(trip_count=Count("id"), total_distance_km=Sum("actual_distance_km"))
            .order_by("-trip_count")[:25]
        ),
        "vehicle_utilization": list(
            trips_qs.values("vehicle__id", "vehicle__plate_number")
            .annotate(trip_count=Count("id"), total_distance_km=Sum("actual_distance_km"))
            .order_by("-trip_count")[:25]
        ),
        "fare_adjustments_count": adjustments_qs.count(),
        "audit_events_count": audits_count,
    }


def export_revenue_csv(summary: dict) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["metric", "value", "currency"])
    for key in ["gross_fare_etb", "paid_amount_etb", "refunded_amount_etb", "net_amount_etb", "outstanding_amount_etb"]:
        writer.writerow([key, summary[key], summary["currency"]])
    return output.getvalue()
