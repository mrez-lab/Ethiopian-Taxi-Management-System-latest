from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import permissions, serializers, status, views, viewsets
from rest_framework.response import Response

from apps.accounts.permissions import IsSuperAdmin
from apps.locations.models import AdministrativeRegion, City, ServiceZone
from apps.locations.routing import calculate_route
from apps.organizations.models import CompanyBranch, TaxiCompany
from apps.pricing.services import calculate_all_category_estimates, calculate_ride_hailing_estimate
from apps.vehicles.models import VehicleCategory


class AdministrativeRegionSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdministrativeRegion
        fields = ["id", "code", "name", "name_am", "region_type", "parent", "is_demo_data", "is_active"]


class CitySerializer(serializers.ModelSerializer):
    class Meta:
        model = City
        fields = ["id", "region", "code", "name", "name_am", "latitude", "longitude", "coordinates_verified", "is_demo_data", "is_active"]


class ServiceZoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceZone
        fields = ["id", "city", "code", "name", "name_am", "description", "center_latitude", "center_longitude", "radius_km", "is_demo_data", "is_active"]


class _ReadOrSuperAdminMixin:
    def get_permissions(self):
        if self.action in {"list", "retrieve"}:
            return [permissions.IsAuthenticated()]
        return [IsSuperAdmin()]


class AdministrativeRegionViewSet(_ReadOrSuperAdminMixin, viewsets.ModelViewSet):
    queryset = AdministrativeRegion.objects.filter(is_active=True)
    serializer_class = AdministrativeRegionSerializer
    filterset_fields = ["region_type", "is_demo_data"]
    search_fields = ["name", "name_am", "code"]


class CityViewSet(_ReadOrSuperAdminMixin, viewsets.ModelViewSet):
    queryset = City.objects.select_related("region").filter(is_active=True)
    serializer_class = CitySerializer
    filterset_fields = ["region", "is_demo_data"]
    search_fields = ["name", "name_am", "code"]


class ServiceZoneViewSet(_ReadOrSuperAdminMixin, viewsets.ModelViewSet):
    queryset = ServiceZone.objects.select_related("city").filter(is_active=True)
    serializer_class = ServiceZoneSerializer
    filterset_fields = ["city", "is_demo_data"]
    search_fields = ["name", "name_am", "code"]




class RouteEstimateAPIView(views.APIView):
    """Compute driving distance, duration, and optional ETB fare estimate from coordinates."""

    def post(self, request):
        pickup_lat = request.data.get("pickup_latitude")
        pickup_lon = request.data.get("pickup_longitude")
        dest_lat = request.data.get("destination_latitude")
        dest_lon = request.data.get("destination_longitude")
        if None in (pickup_lat, pickup_lon, dest_lat, dest_lon):
            return Response(
                {
                    "detail": (
                        "pickup_latitude, pickup_longitude, destination_latitude, "
                        "and destination_longitude are required."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        provider_override = (
            request.data.get("provider")
            if (settings.DEBUG or getattr(request.user, "is_super_admin", False))
            else None
        )
        try:
            route = calculate_route(
                origin_lat=pickup_lat,
                origin_lon=pickup_lon,
                dest_lat=dest_lat,
                dest_lon=dest_lon,
                provider_override=provider_override,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)

        payload = {
            "distance_km": str(route.distance_km),
            "duration_minutes": route.duration_minutes,
            "provider": route.provider,
            "is_fallback_estimate": route.is_fallback_estimate,
            "geometry_geojson": route.geometry_geojson,
        }

        company_id = request.data.get("company")
        if company_id:
            try:
                company_uuid = uuid.UUID(str(company_id))
            except (TypeError, ValueError):
                return Response({"detail": "Invalid company UUID."}, status=status.HTTP_400_BAD_REQUEST)
            company = TaxiCompany.objects.filter(id=company_uuid, is_active=True).first()
            if not company:
                return Response({"detail": "Company not found."}, status=status.HTTP_404_NOT_FOUND)
            branch_id = request.data.get("branch")
            branch = None
            if branch_id:
                try:
                    branch_uuid = uuid.UUID(str(branch_id))
                except (TypeError, ValueError):
                    return Response({"detail": "Invalid branch UUID."}, status=status.HTTP_400_BAD_REQUEST)
                branch = CompanyBranch.objects.filter(id=branch_uuid, company=company, is_active=True).first()
                if not branch:
                    return Response({"detail": "Branch not found."}, status=status.HTTP_404_NOT_FOUND)
            vehicle_category = request.data.get("vehicle_category") or VehicleCategory.ECONOMY
            if vehicle_category not in VehicleCategory.values:
                return Response({"detail": f"Invalid vehicle_category '{vehicle_category}'."}, status=status.HTTP_400_BAD_REQUEST)
            try:
                calc = calculate_ride_hailing_estimate(
                    company=company,
                    estimated_distance_km=route.distance_km,
                    estimated_duration_minutes=Decimal(str(route.duration_minutes)),
                    city=branch.city if branch else None,
                    branch=branch,
                    vehicle_category=vehicle_category,
                )
                cat_estimates = calculate_all_category_estimates(
                    company=company,
                    estimated_distance_km=route.distance_km,
                    estimated_duration_minutes=Decimal(str(route.duration_minutes)),
                    city=branch.city if branch else None,
                    branch=branch,
                )
            except DjangoValidationError as exc:
                return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
            payload["vehicle_category"] = vehicle_category
            payload["estimated_fare_etb"] = str(calc.total_fare_etb)
            payload["currency"] = calc.currency
            payload["is_demo_rate"] = calc.fare_rule.is_demo_rate
            payload["category_estimates"] = cat_estimates

        return Response(payload)
