from __future__ import annotations

from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.exceptions import PermissionDenied

from apps.accounts.models import UserRole
from apps.accounts.permissions import IsManagerOrAbove, IsOperationsStaff, filter_queryset_by_scope
from apps.audit.services import log_audit_event
from apps.vehicles.models import DriverVehicleAssignment, Vehicle


class VehicleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Vehicle
        fields = [
            "id",
            "company",
            "branch",
            "make",
            "model_name",
            "year",
            "color",
            "plate_number",
            "category",
            "passenger_capacity",
            "status",
            "registration_expiry",
            "inspection_expiry",
            "insurance_expiry",
            "is_active",
        ]

    def validate(self, attrs):
        company = attrs.get("company", getattr(self.instance, "company", None))
        branch = attrs.get("branch", getattr(self.instance, "branch", None))
        if company and branch and branch.company_id != company.id:
            raise serializers.ValidationError({"branch": "Selected branch does not belong to the selected company."})
        return attrs


class DriverVehicleAssignmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = DriverVehicleAssignment
        fields = ["id", "company", "driver", "vehicle", "assigned_at", "unassigned_at", "is_active", "notes"]

    def validate(self, attrs):
        company = attrs.get("company", getattr(self.instance, "company", None))
        driver = attrs.get("driver", getattr(self.instance, "driver", None))
        vehicle = attrs.get("vehicle", getattr(self.instance, "vehicle", None))
        if company and driver and driver.company_id != company.id:
            raise serializers.ValidationError({"driver": "Driver must belong to the same company."})
        if company and vehicle and vehicle.company_id != company.id:
            raise serializers.ValidationError({"vehicle": "Vehicle must belong to the same company."})
        return attrs


def _assert_company_branch_scope(user, company, branch):
    if user.is_super_admin:
        return
    if not user.company_id or company.id != user.company_id:
        raise PermissionDenied("Cannot create or modify fleet records for another company.")
    if user.role == UserRole.REGIONAL_MANAGER and branch.region_id != user.assigned_region_id:
        raise PermissionDenied("Cannot create or modify fleet records outside your assigned region.")
    if user.role == UserRole.BRANCH_MANAGER and branch.id != user.assigned_branch_id:
        raise PermissionDenied("Cannot create or modify fleet records outside your assigned branch.")


class VehicleViewSet(viewsets.ModelViewSet):
    serializer_class = VehicleSerializer
    filterset_fields = ["branch", "category", "status", "is_active"]
    search_fields = ["plate_number", "make", "model_name"]

    def get_permissions(self):
        if self.action in {"list", "retrieve"}:
            return [IsOperationsStaff()]
        return [IsManagerOrAbove()]

    def get_queryset(self):
        return filter_queryset_by_scope(
            Vehicle.objects.select_related("company", "branch"),
            self.request.user,
            company_field="company",
            branch_field="branch",
            region_field="branch__region",
        )

    def perform_create(self, serializer):
        _assert_company_branch_scope(
            self.request.user, serializer.validated_data["company"], serializer.validated_data["branch"]
        )
        vehicle = serializer.save()
        log_audit_event(
            action="VEHICLE_CREATED",
            target_model="vehicles.Vehicle",
            target_id=vehicle.id,
            actor=self.request.user,
            company=vehicle.company,
            after_data={"plate_number": vehicle.plate_number, "category": vehicle.category},
        )

    def perform_update(self, serializer):
        company = serializer.validated_data.get("company", serializer.instance.company)
        branch = serializer.validated_data.get("branch", serializer.instance.branch)
        if not self.request.user.is_super_admin and company.id != serializer.instance.company_id:
            raise PermissionDenied("Cannot transfer a vehicle to another company.")
        _assert_company_branch_scope(self.request.user, company, branch)
        vehicle = serializer.save()
        log_audit_event(
            action="VEHICLE_UPDATED",
            target_model="vehicles.Vehicle",
            target_id=vehicle.id,
            actor=self.request.user,
            company=vehicle.company,
            after_data={"plate_number": vehicle.plate_number, "status": vehicle.status, "category": vehicle.category},
        )

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.status = Vehicle.Status.INACTIVE
        instance.save(update_fields=["is_active", "status", "updated_at"])
        log_audit_event(
            action="VEHICLE_DEACTIVATED",
            target_model="vehicles.Vehicle",
            target_id=instance.id,
            actor=self.request.user,
            company=instance.company,
            after_data={"plate_number": instance.plate_number, "is_active": False},
        )


class DriverVehicleAssignmentViewSet(viewsets.ModelViewSet):
    serializer_class = DriverVehicleAssignmentSerializer
    filterset_fields = ["driver", "vehicle", "is_active"]

    def get_permissions(self):
        if self.action in {"list", "retrieve"}:
            return [IsOperationsStaff()]
        return [IsManagerOrAbove()]

    def get_queryset(self):
        return filter_queryset_by_scope(
            DriverVehicleAssignment.objects.select_related("company", "driver", "vehicle"),
            self.request.user,
            company_field="company",
            branch_field="vehicle__branch",
            region_field="vehicle__branch__region",
        )

    def perform_create(self, serializer):
        _assert_company_branch_scope(
            self.request.user, serializer.validated_data["company"], serializer.validated_data["vehicle"].branch
        )
        assignment = serializer.save()
        log_audit_event(
            action="DRIVER_VEHICLE_ASSIGNED",
            target_model="vehicles.DriverVehicleAssignment",
            target_id=assignment.id,
            actor=self.request.user,
            company=assignment.company,
            after_data={"driver_id": str(assignment.driver_id), "vehicle_id": str(assignment.vehicle_id)},
        )

    def perform_update(self, serializer):
        company = serializer.validated_data.get("company", serializer.instance.company)
        vehicle = serializer.validated_data.get("vehicle", serializer.instance.vehicle)
        if not self.request.user.is_super_admin and company.id != serializer.instance.company_id:
            raise PermissionDenied("Cannot transfer an assignment to another company.")
        _assert_company_branch_scope(self.request.user, company, vehicle.branch)
        serializer.save()

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.unassigned_at = timezone.now()
        instance.save(update_fields=["is_active", "unassigned_at"])
