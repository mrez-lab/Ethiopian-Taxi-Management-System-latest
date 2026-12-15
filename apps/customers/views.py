from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from rest_framework import mixins, serializers, viewsets
from rest_framework.exceptions import PermissionDenied

from apps.accounts.models import UserRole
from apps.accounts.validators import normalize_ethiopian_phone
from apps.customers.models import CustomerProfile


class CustomerProfileSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(source="user.full_name", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    phone_number = serializers.CharField(source="user.phone_number", read_only=True)

    class Meta:
        model = CustomerProfile
        fields = [
            "id",
            "full_name",
            "email",
            "phone_number",
            "primary_company",
            "emergency_contact_name",
            "emergency_contact_phone",
            "account_status",
            "created_at",
        ]
        read_only_fields = ["id", "primary_company", "account_status", "created_at"]

    def validate_emergency_contact_phone(self, value: str) -> str:
        if not value or not value.strip():
            return ""
        try:
            return normalize_ethiopian_phone(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc


class CustomerProfileViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = CustomerProfileSerializer
    search_fields = ["user__full_name", "user__phone_number", "user__email"]

    def perform_update(self, serializer):
        user = self.request.user
        if user.role == UserRole.CUSTOMER and serializer.instance.user_id != user.id:
            raise PermissionDenied("Customers can only update their own profile.")
        if user.role != UserRole.CUSTOMER and not user.is_super_admin:
            raise PermissionDenied("Only the customer or a super administrator can edit emergency contact details.")
        serializer.save()

    def get_queryset(self):
        user = self.request.user
        qs = CustomerProfile.objects.select_related("user", "primary_company")
        if user.is_super_admin:
            return qs
        if user.role == UserRole.CUSTOMER:
            return qs.filter(user=user)
        if user.role in {
            UserRole.COMPANY_ADMIN,
            UserRole.FINANCE_STAFF,
        } and user.company_id:
            return qs.filter(Q(primary_company_id=user.company_id) | Q(bookings__company_id=user.company_id)).distinct()
        if user.role == UserRole.REGIONAL_MANAGER and user.company_id and user.assigned_region_id:
            return qs.filter(
                bookings__company_id=user.company_id,
                bookings__branch__region_id=user.assigned_region_id,
            ).distinct()
        if user.role in {UserRole.BRANCH_MANAGER, UserRole.DISPATCHER} and user.company_id and user.assigned_branch_id:
            return qs.filter(
                bookings__company_id=user.company_id,
                bookings__branch_id=user.assigned_branch_id,
            ).distinct()
        return qs.none()
