"""Decimal-only Ethiopian ETB pricing engine with scoped rule resolution."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.utils import timezone

from apps.pricing.models import FareRule, ServiceType
from apps.vehicles.models import (
    VEHICLE_CATEGORY_CATALOG,
    VEHICLE_CATEGORY_MULTIPLIERS,
    VehicleCategory,
)

TWO_PLACES = Decimal("0.01")


def quantize_etb(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def apply_rounding(amount: Decimal, increment: Decimal) -> Decimal:
    """Round an ETB Decimal amount to the configured increment using ROUND_HALF_UP."""
    if increment <= Decimal("0.00"):
        raise ValidationError("Rounding increment must be greater than zero.")
    units = (amount / increment).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return quantize_etb(units * increment)


@dataclass(frozen=True)
class FareCalculationResult:
    fare_rule: FareRule
    base_fare_etb: Decimal
    distance_charge_etb: Decimal
    time_charge_etb: Decimal
    waiting_charge_etb: Decimal
    booking_fee_etb: Decimal
    subtotal_etb: Decimal
    minimum_fare_applied: bool
    total_fare_etb: Decimal
    currency: str
    inputs: dict


def resolve_active_fare_rule(
    *,
    company,
    service_type: str,
    city=None,
    branch=None,
    service_zone=None,
    vehicle_category: str | None = None,
    as_of: datetime | None = None,
) -> FareRule:
    """
    Resolve the most specific active FareRule for a company/service_type at `as_of`.
    Specificity order:
      1. service_zone
      2. branch
      3. city
      4. company-wide default
    """
    when = as_of or timezone.now()
    base_qs = FareRule.objects.filter(
        company=company,
        service_type=service_type,
        is_active=True,
        effective_from__lte=when,
    ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=when))

    cat_scopes = [vehicle_category, None] if vehicle_category else [None]
    candidates = []
    for cat_scope in cat_scopes:
        scoped_qs = (
            base_qs.filter(vehicle_category=cat_scope)
            if cat_scope is not None
            else base_qs.filter(vehicle_category__isnull=True)
        )
        if service_zone is not None:
            candidates.append(scoped_qs.filter(service_zone=service_zone))
        if branch is not None:
            candidates.append(scoped_qs.filter(branch=branch, service_zone__isnull=True))
        if city is not None:
            candidates.append(scoped_qs.filter(city=city, branch__isnull=True, service_zone__isnull=True))
        candidates.append(
            scoped_qs.filter(city__isnull=True, branch__isnull=True, service_zone__isnull=True)
        )

    ver_key = f"fare_rule_ver:{company.id}"
    ver = cache.get(ver_key, 1)
    cache_ttl = int(getattr(settings, "FARE_RULE_CACHE_TTL_SECONDS", 60))
    use_cache = as_of is None and cache_ttl > 0
    rule_cache_key = (
        f"fare_rule:{company.id}:{ver}:{service_type}:{vehicle_category or ''}:"
        f"{getattr(city, 'id', '')}:{getattr(branch, 'id', '')}:{getattr(service_zone, 'id', '')}"
    )
    if use_cache:
        cached_rule = cache.get(rule_cache_key)
        if cached_rule is not None:
            return cached_rule

    for qs in candidates:
        rule = qs.order_by("-effective_from", "-version").first()
        if rule is not None:
            if use_cache:
                cache.set(rule_cache_key, rule, timeout=cache_ttl)
            return rule

    raise ValidationError(
        f"No active fare rule found for company '{company.code}' and service type '{service_type}'."
    )


def calculate_fare_from_rule(
    *,
    fare_rule: FareRule,
    distance_km: Decimal,
    duration_minutes: Decimal,
    waiting_minutes: Decimal = Decimal("0.00"),
    vehicle_category: str = VehicleCategory.ECONOMY,
) -> FareCalculationResult:
    """Compute fare breakdown in ETB using strict Decimal arithmetic."""
    try:
        distance_km = Decimal(str(distance_km))
        duration_minutes = Decimal(str(duration_minutes))
        waiting_minutes = Decimal(str(waiting_minutes))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError("Distance, duration, and waiting minutes must be valid numbers.") from exc

    if not (distance_km.is_finite() and duration_minutes.is_finite() and waiting_minutes.is_finite()):
        raise ValidationError("Distance, duration, and waiting minutes must be finite numbers.")
    if distance_km < Decimal("0") or duration_minutes < Decimal("0") or waiting_minutes < Decimal("0"):
        raise ValidationError("Distance, duration, and waiting minutes cannot be negative.")

    multiplier = (
        Decimal("1.00")
        if fare_rule.vehicle_category == vehicle_category
        else VEHICLE_CATEGORY_MULTIPLIERS.get(vehicle_category, Decimal("1.00"))
    )

    base_fare = quantize_etb(fare_rule.base_fare_etb * multiplier)
    distance_charge = quantize_etb(distance_km * fare_rule.per_km_rate_etb * multiplier)
    time_charge = quantize_etb(duration_minutes * fare_rule.per_minute_rate_etb * multiplier)
    waiting_charge = quantize_etb(waiting_minutes * fare_rule.waiting_per_minute_rate_etb * multiplier)
    booking_fee = quantize_etb(fare_rule.booking_fee_etb)

    subtotal = quantize_etb(base_fare + distance_charge + time_charge + waiting_charge + booking_fee)
    effective_minimum = quantize_etb(fare_rule.minimum_fare_etb * multiplier)
    minimum_applied = False
    raw_total = subtotal
    if raw_total < effective_minimum:
        raw_total = effective_minimum
        minimum_applied = True

    total = apply_rounding(raw_total, fare_rule.rounding_increment_etb)

    return FareCalculationResult(
        fare_rule=fare_rule,
        base_fare_etb=base_fare,
        distance_charge_etb=distance_charge,
        time_charge_etb=time_charge,
        waiting_charge_etb=waiting_charge,
        booking_fee_etb=booking_fee,
        subtotal_etb=subtotal,
        minimum_fare_applied=minimum_applied,
        total_fare_etb=total,
        currency=fare_rule.currency,
        inputs={
            "distance_km": str(distance_km),
            "duration_minutes": str(duration_minutes),
            "waiting_minutes": str(waiting_minutes),
            "base_fare_etb": str(fare_rule.base_fare_etb),
            "per_km_rate_etb": str(fare_rule.per_km_rate_etb),
            "per_minute_rate_etb": str(fare_rule.per_minute_rate_etb),
            "waiting_per_minute_rate_etb": str(fare_rule.waiting_per_minute_rate_etb),
            "booking_fee_etb": str(fare_rule.booking_fee_etb),
            "minimum_fare_etb": str(fare_rule.minimum_fare_etb),
            "rounding_increment_etb": str(fare_rule.rounding_increment_etb),
            "vehicle_category": vehicle_category,
            "category_multiplier": str(multiplier),
            "rule_id": str(fare_rule.id),
            "rule_version": fare_rule.version,
            "is_demo_rate": fare_rule.is_demo_rate,
        },
    )


def calculate_ride_hailing_estimate(
    *,
    company,
    estimated_distance_km: Decimal,
    estimated_duration_minutes: Decimal,
    city=None,
    branch=None,
    service_zone=None,
    vehicle_category: str = VehicleCategory.ECONOMY,
    as_of: datetime | None = None,
) -> FareCalculationResult:
    """Calculate an app-based ride-hailing fare estimate."""
    rule = resolve_active_fare_rule(
        company=company,
        service_type=ServiceType.RIDE_HAILING,
        city=city,
        branch=branch,
        service_zone=service_zone,
        vehicle_category=vehicle_category,
        as_of=as_of,
    )
    return calculate_fare_from_rule(
        fare_rule=rule,
        distance_km=estimated_distance_km,
        duration_minutes=estimated_duration_minutes,
        waiting_minutes=Decimal("0.00"),
        vehicle_category=vehicle_category,
    )


def calculate_all_category_estimates(
    *,
    company,
    estimated_distance_km: Decimal,
    estimated_duration_minutes: Decimal,
    city=None,
    branch=None,
    service_zone=None,
) -> list[dict]:
    """Return ETB fare estimates for every vehicle category."""
    results = []
    for item in VEHICLE_CATEGORY_CATALOG:
        calc = calculate_ride_hailing_estimate(
            company=company,
            estimated_distance_km=estimated_distance_km,
            estimated_duration_minutes=estimated_duration_minutes,
            city=city,
            branch=branch,
            service_zone=service_zone,
            vehicle_category=item["code"],
        )
        results.append(
            {
                **item,
                "estimated_fare_etb": str(calc.total_fare_etb),
                "currency": calc.currency,
            }
        )
    return results



@receiver([post_save, post_delete], sender=FareRule)
def _invalidate_fare_rule_cache(sender, instance: FareRule, **kwargs) -> None:
    ver_key = f"fare_rule_ver:{instance.company_id}"
    try:
        cache.incr(ver_key)
    except ValueError:
        cache.set(ver_key, 2, timeout=3600)
