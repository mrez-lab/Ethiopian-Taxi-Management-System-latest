from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import permissions, serializers, status, views, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.accounts.models import UserRole
from apps.accounts.permissions import IsManagerOrAbove, filter_queryset_by_scope
from apps.audit.services import log_audit_event
from apps.locations.routing import calculate_route
from apps.organizations.models import CompanyBranch, TaxiCompany
from apps.pricing.models import FareRule
from apps.pricing.services import calculate_all_category_estimates, calculate_ride_hailing_estimate
from apps.vehicles.models import VEHICLE_CATEGORY_CATALOG, VehicleCategory


class FareRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = FareRule
        fields = [
            "id",
            "company",
            "city",
            "branch",
            "service_zone",
            "service_type",
            "vehicle_category",
            "name",
            "version",
            "currency",
            "base_fare_etb",
            "per_km_rate_etb",
            "per_minute_rate_etb",
            "waiting_per_minute_rate_etb",
            "minimum_fare_etb",
            "booking_fee_etb",
            "rounding_increment_etb",
            "quote_validity_minutes",
            "effective_from",
            "effective_to",
            "is_demo_rate",
            "is_active",
            "notes",
        ]

    def validate(self, attrs):
        company = attrs.get("company", getattr(self.instance, "company", None))
        branch = attrs.get("branch", getattr(self.instance, "branch", None))
        city = attrs.get("city", getattr(self.instance, "city", None))
        zone = attrs.get("service_zone", getattr(self.instance, "service_zone", None))
        eff_from = attrs.get("effective_from", getattr(self.instance, "effective_from", None))
        eff_to = attrs.get("effective_to", getattr(self.instance, "effective_to", None))
        if branch and company and branch.company_id != company.id:
            raise serializers.ValidationError({"branch": "Selected branch does not belong to the selected company."})
        if branch and city and branch.city_id != city.id:
            raise serializers.ValidationError({"city": "Selected city does not match the selected branch's city."})
        if zone and city and zone.city_id != city.id:
            raise serializers.ValidationError({"service_zone": "Selected service zone does not belong to the selected city."})
        if eff_from and eff_to and eff_to < eff_from:
            raise serializers.ValidationError({"effective_to": "effective_to cannot be earlier than effective_from."})
        return attrs


class FareRuleViewSet(viewsets.ModelViewSet):
    serializer_class = FareRuleSerializer
    filterset_fields = ["service_type", "vehicle_category", "city", "branch", "is_active", "is_demo_rate"]
    search_fields = ["name"]

    def get_permissions(self):
        if self.action in {"create", "update", "partial_update", "destroy"}:
            return [IsManagerOrAbove()]
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        if user.role in {UserRole.CUSTOMER, UserRole.DRIVER}:
            return FareRule.objects.none()
        return filter_queryset_by_scope(
            FareRule.objects.select_related("company", "city", "branch", "service_zone"),
            user,
            company_field="company",
            branch_field=None,
            region_field=None,
        )

    def _assert_rule_scope(self, company, branch):
        user = self.request.user
        if user.is_super_admin:
            return
        if not user.company_id or company.id != user.company_id:
            raise PermissionDenied("Cannot manage fare rules for another company.")
        if user.role == UserRole.REGIONAL_MANAGER and branch and branch.region_id != user.assigned_region_id:
            raise PermissionDenied("Cannot manage fare rules outside your assigned region.")
        if user.role == UserRole.BRANCH_MANAGER and (not branch or branch.id != user.assigned_branch_id):
            raise PermissionDenied("Branch managers can only manage fare rules for their own branch.")

    def perform_create(self, serializer):
        self._assert_rule_scope(serializer.validated_data["company"], serializer.validated_data.get("branch"))
        rule = serializer.save()
        log_audit_event(
            action="FARE_RULE_CREATED",
            target_model="pricing.FareRule",
            target_id=rule.id,
            actor=self.request.user,
            company=rule.company,
            after_data={"name": rule.name, "version": rule.version, "service_type": rule.service_type},
        )

    def perform_update(self, serializer):
        company = serializer.validated_data.get("company", serializer.instance.company)
        branch = serializer.validated_data.get("branch", serializer.instance.branch)
        if not self.request.user.is_super_admin and company.id != serializer.instance.company_id:
            raise PermissionDenied("Cannot move a fare rule to another company.")
        self._assert_rule_scope(company, branch)
        rule = serializer.save()
        log_audit_event(
            action="FARE_RULE_UPDATED",
            target_model="pricing.FareRule",
            target_id=rule.id,
            actor=self.request.user,
            company=rule.company,
            after_data={"name": rule.name, "version": rule.version, "is_active": rule.is_active},
        )

    def perform_destroy(self, instance):
        self._assert_rule_scope(instance.company, instance.branch)
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
        log_audit_event(
            action="FARE_RULE_DEACTIVATED",
            target_model="pricing.FareRule",
            target_id=instance.id,
            actor=self.request.user,
            company=instance.company,
            after_data={"name": instance.name, "is_active": False},
        )


def _parse_uuid(value, field_name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise DjangoValidationError(f"Invalid {field_name} UUID.") from exc


def _parse_finite_decimal(value, field_name: str) -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise DjangoValidationError(f"Invalid numeric value for {field_name}.") from exc
    if not d.is_finite():
        raise DjangoValidationError(f"{field_name} must be a finite number.")
    return d


class FareEstimateAPIView(views.APIView):
    """Estimate a ride-hailing fare in ETB without creating a booking."""

    def post(self, request):
        company_id = request.data.get("company")
        branch_id = request.data.get("branch")
        distance_km = request.data.get("estimated_distance_km")
        duration_minutes = request.data.get("estimated_duration_minutes")
        routing_provider = None
        if distance_km is None or duration_minutes is None:
            p_lat = request.data.get("pickup_latitude")
            p_lon = request.data.get("pickup_longitude")
            d_lat = request.data.get("destination_latitude")
            d_lon = request.data.get("destination_longitude")
            if None not in (p_lat, p_lon, d_lat, d_lon):
                try:
                    route = calculate_route(origin_lat=p_lat, origin_lon=p_lon, dest_lat=d_lat, dest_lon=d_lon)
                except DjangoValidationError as exc:
                    return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
                distance_km = route.distance_km
                duration_minutes = route.duration_minutes
                routing_provider = route.provider
        if not all([company_id, distance_km is not None, duration_minutes is not None]):
            return Response(
                {
                    "detail": (
                        "company and either (estimated_distance_km, estimated_duration_minutes) "
                        "or pickup/destination coordinates are required."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            company_uuid = _parse_uuid(company_id, "company")
            branch_uuid = _parse_uuid(branch_id, "branch") if branch_id else None
            dist_dec = _parse_finite_decimal(distance_km, "estimated_distance_km")
            dur_dec = _parse_finite_decimal(duration_minutes, "estimated_duration_minutes")
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)

        company = TaxiCompany.objects.filter(id=company_uuid, is_active=True).first()
        if not company:
            return Response({"detail": "Company not found."}, status=status.HTTP_404_NOT_FOUND)
        branch = (
            CompanyBranch.objects.filter(id=branch_uuid, company=company, is_active=True).first()
            if branch_uuid
            else None
        )
        if branch_uuid and not branch:
            return Response({"detail": "Branch not found."}, status=status.HTTP_404_NOT_FOUND)
        vehicle_category = request.data.get("vehicle_category") or VehicleCategory.ECONOMY
        if vehicle_category not in VehicleCategory.values:
            return Response({"detail": f"Invalid vehicle_category '{vehicle_category}'."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            calc = calculate_ride_hailing_estimate(
                company=company,
                estimated_distance_km=dist_dec,
                estimated_duration_minutes=dur_dec,
                city=branch.city if branch else None,
                branch=branch,
                vehicle_category=vehicle_category,
            )
            cat_estimates = calculate_all_category_estimates(
                company=company,
                estimated_distance_km=dist_dec,
                estimated_duration_minutes=dur_dec,
                city=branch.city if branch else None,
                branch=branch,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "currency": calc.currency,
                "vehicle_category": vehicle_category,
                "estimated_fare_etb": str(calc.total_fare_etb),
                "subtotal_etb": str(calc.subtotal_etb),
                "minimum_fare_applied": calc.minimum_fare_applied,
                "rule_version": calc.fare_rule.version,
                "quote_validity_minutes": calc.fare_rule.quote_validity_minutes,
                "is_estimate_only": True,
                "is_demo_rate": calc.fare_rule.is_demo_rate,
                "routing_provider": routing_provider,
                "category_estimates": cat_estimates,
            }
        )


class VehicleCategoryListAPIView(views.APIView):
    """Return available car types / vehicle tiers with bilingual names and multipliers."""

    permission_classes = [permissions.AllowAny]

    def get(self, request):
        return Response({"results": VEHICLE_CATEGORY_CATALOG})
