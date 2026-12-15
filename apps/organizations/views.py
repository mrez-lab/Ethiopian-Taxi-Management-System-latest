from __future__ import annotations

from django.utils import timezone
from rest_framework import permissions, response, serializers, status, views, viewsets
from rest_framework.exceptions import PermissionDenied

from apps.accounts.models import UserRole
from apps.accounts.permissions import (
    IsCompanyAdminOrAbove,
    IsManagerOrAbove,
    IsSuperAdmin,
    filter_queryset_by_scope,
)
from apps.organizations.models import CompanyBranch, TaxiCompany


class TaxiCompanySerializer(serializers.ModelSerializer):
    class Meta:
        model = TaxiCompany
        fields = ["id", "code", "name", "legal_name", "registration_number", "support_phone", "support_email", "default_currency", "is_active", "created_at"]


class CompanyBranchSerializer(serializers.ModelSerializer):
    class Meta:
        model = CompanyBranch
        fields = ["id", "company", "region", "city", "service_zones", "code", "name", "address", "phone_number", "effective_from", "effective_to", "is_active"]

    def validate(self, attrs):
        region = attrs.get("region") or getattr(self.instance, "region", None)
        city = attrs.get("city") or getattr(self.instance, "city", None)
        eff_from = attrs.get("effective_from", getattr(self.instance, "effective_from", None))
        eff_to = attrs.get("effective_to", getattr(self.instance, "effective_to", None))
        if region and city and city.region_id != region.id:
            raise serializers.ValidationError({"city": "Selected city does not belong to the selected region."})
        if eff_from and eff_to and eff_to < eff_from:
            raise serializers.ValidationError({"effective_to": "effective_to cannot be earlier than effective_from."})
        return attrs


class TaxiCompanyViewSet(viewsets.ModelViewSet):
    serializer_class = TaxiCompanySerializer
    search_fields = ["name", "code"]
    filterset_fields = ["is_active"]

    def get_permissions(self):
        if self.action in {"create", "destroy"}:
            return [IsSuperAdmin()]
        if self.action in {"list", "retrieve"}:
            return [permissions.IsAuthenticated()]
        return [IsCompanyAdminOrAbove()]

    def get_queryset(self):
        user = self.request.user
        if user.is_super_admin:
            return TaxiCompany.objects.all()
        if user.role == UserRole.CUSTOMER:
            return TaxiCompany.objects.filter(is_active=True)
        if user.company_id:
            return TaxiCompany.objects.filter(id=user.company_id)
        return TaxiCompany.objects.none()

    def perform_update(self, serializer):
        user = self.request.user
        if not user.is_super_admin:
            for locked in ("code", "is_active", "default_currency"):
                if locked in serializer.validated_data and serializer.validated_data[locked] != getattr(serializer.instance, locked):
                    raise PermissionDenied(f"Only a super administrator can modify '{locked}'.")
        serializer.save()

    def perform_destroy(self, instance):
        instance.deactivate()


class CompanyBranchViewSet(viewsets.ModelViewSet):
    serializer_class = CompanyBranchSerializer
    search_fields = ["name", "code", "city__name"]
    filterset_fields = ["company", "region", "city", "is_active"]

    def get_permissions(self):
        if self.action in {"list", "retrieve"}:
            return [permissions.IsAuthenticated()]
        return [IsManagerOrAbove()]

    def get_queryset(self):
        qs = CompanyBranch.objects.select_related("company", "region", "city")
        if self.request.user.role == UserRole.CUSTOMER:
            return qs.filter(is_active=True, company__is_active=True)
        return filter_queryset_by_scope(
            qs,
            self.request.user,
            company_field="company",
            branch_field=None,
            region_field="region",
        )

    def _assert_branch_scope(self, company, region):
        user = self.request.user
        if user.is_super_admin:
            return
        if not user.company_id or company.id != user.company_id:
            raise PermissionDenied("Cannot create or modify branches for another company.")
        if user.role == UserRole.REGIONAL_MANAGER and user.assigned_region_id != region.id:
            raise PermissionDenied("Cannot create or modify branches outside your assigned region.")
        if user.role == UserRole.BRANCH_MANAGER:
            raise PermissionDenied("Branch managers cannot create or reassign company branches.")

    def perform_create(self, serializer):
        self._assert_branch_scope(serializer.validated_data["company"], serializer.validated_data["region"])
        serializer.save()

    def perform_update(self, serializer):
        company = serializer.validated_data.get("company", serializer.instance.company)
        region = serializer.validated_data.get("region", serializer.instance.region)
        if not self.request.user.is_super_admin and company.id != serializer.instance.company_id:
            raise PermissionDenied("Cannot transfer a branch to another company.")
        user = self.request.user
        if user.role == UserRole.BRANCH_MANAGER:
            if not user.assigned_branch_id or serializer.instance.id != user.assigned_branch_id:
                raise PermissionDenied("Branch managers can only update their own branch.")
            if region.id != serializer.instance.region_id:
                raise PermissionDenied("Branch managers cannot reassign branch region.")
        else:
            self._assert_branch_scope(company, region)
        serializer.save()

    def perform_destroy(self, instance):
        if self.request.user.role == UserRole.BRANCH_MANAGER:
            raise PermissionDenied("Branch managers cannot deactivate branches.")
        instance.is_active = False
        instance.deactivated_at = timezone.now()
        instance.save(update_fields=["is_active", "deactivated_at", "updated_at"])

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        self.perform_destroy(instance)
        return response.Response(status=status.HTTP_204_NO_CONTENT)


class PublicBranchListView(views.APIView):
    """Public list of active taxi company branches for driver registration."""

    permission_classes = [permissions.AllowAny]

    def get(self, request):
        branches = (
            CompanyBranch.objects.select_related("company", "city")
            .filter(is_active=True, company__is_active=True)
            .order_by("company__name", "name")
        )
        data = [
            {
                "id": str(b.id),
                "code": b.code,
                "name": b.name,
                "company": str(b.company_id),
                "company_name": b.company.name,
                "city_name": b.city.name,
            }
            for b in branches
        ]
        return response.Response(data)
