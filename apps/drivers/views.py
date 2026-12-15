from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from rest_framework import decorators, mixins, permissions, response, serializers, status, viewsets
from rest_framework.exceptions import PermissionDenied as DRFPermissionDenied
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.models import UserRole
from apps.accounts.permissions import IsManagerOrAbove, filter_queryset_by_scope
from apps.audit.services import log_audit_event
from apps.drivers.models import DriverLocation, DriverProfile
from apps.trips.realtime import broadcast_driver_location


class DriverProfileSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(source="user.full_name", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    phone_number = serializers.CharField(source="user.phone_number", read_only=True)
    company_name = serializers.CharField(source="company.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)

    class Meta:
        model = DriverProfile
        fields = [
            "id",
            "full_name",
            "email",
            "phone_number",
            "company",
            "company_name",
            "branch",
            "branch_name",
            "license_number",
            "license_expiry_date",
            "approval_status",
            "operational_status",
            "is_active",
            "approved_at",
        ]
        read_only_fields = ["id", "approval_status", "approved_at"]


class DriverSelfUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = DriverProfile
        fields = ["license_expiry_date", "document_metadata_notes"]


class DriverLocationSerializer(serializers.ModelSerializer):
    driver = serializers.PrimaryKeyRelatedField(queryset=DriverProfile.objects.all(), required=False)
    driver_name = serializers.CharField(source="driver.user.full_name", read_only=True)
    driver_status = serializers.CharField(source="driver.operational_status", read_only=True)

    class Meta:
        model = DriverLocation
        fields = [
            "id",
            "company",
            "driver",
            "driver_name",
            "driver_status",
            "latitude",
            "longitude",
            "accuracy_meters",
            "source",
            "is_on_duty",
            "recorded_at",
        ]
        read_only_fields = ["id", "company"]

    def validate_latitude(self, value):
        if value < -90 or value > 90:
            raise serializers.ValidationError("Latitude must be between -90 and 90.")
        return value

    def validate_longitude(self, value):
        if value < -180 or value > 180:
            raise serializers.ValidationError("Longitude must be between -180 and 180.")
        return value

    def validate_recorded_at(self, value):
        now = timezone.now()
        if value > now + timedelta(minutes=5):
            raise serializers.ValidationError("recorded_at cannot be more than 5 minutes in the future.")
        if value < now - timedelta(hours=24):
            raise serializers.ValidationError("recorded_at cannot be older than 24 hours.")
        return value

    def validate_source(self, value):
        if value == DriverLocation.Source.SIMULATED_DEV and not getattr(
            settings, "ENABLE_SIMULATED_METER_DEV_ONLY", False
        ):
            raise serializers.ValidationError("Simulated GPS locations are disabled in this environment.")
        return value


class DriverProfileViewSet(viewsets.ModelViewSet):
    serializer_class = DriverProfileSerializer
    filterset_fields = ["branch", "approval_status", "operational_status", "is_active"]
    search_fields = ["user__full_name", "license_number"]

    def get_permissions(self):
        if self.action in {"create", "destroy", "approve", "suspend"}:
            return [IsManagerOrAbove()]
        if self.action in {"update", "partial_update"}:
            if self.request.user and self.request.user.is_authenticated and self.request.user.role == UserRole.DRIVER:
                return [permissions.IsAuthenticated()]
            return [IsManagerOrAbove()]
        return super().get_permissions()

    def get_serializer_class(self):
        if self.request.user.role == UserRole.DRIVER and self.action in {"update", "partial_update"}:
            return DriverSelfUpdateSerializer
        return DriverProfileSerializer

    def get_queryset(self):
        user = self.request.user
        qs = DriverProfile.objects.select_related("user", "company", "branch")
        if user.role == UserRole.CUSTOMER:
            return qs.none()
        if user.role == UserRole.DRIVER:
            return qs.filter(user=user)
        return filter_queryset_by_scope(qs, user, company_field="company", branch_field="branch", region_field="branch__region")

    def perform_create(self, serializer):
        raise serializers.ValidationError(
            {"detail": "Use /api/v1/auth/register-driver/ or Django Admin to create driver profiles linked to a user account."}
        )

    def perform_update(self, serializer):
        user = self.request.user
        if user.role != UserRole.DRIVER and not user.is_super_admin:
            new_company = serializer.validated_data.get("company", serializer.instance.company)
            new_branch = serializer.validated_data.get("branch", serializer.instance.branch)
            if new_company.id != serializer.instance.company_id or new_branch.company_id != serializer.instance.company_id:
                raise DRFPermissionDenied("Cannot move a driver profile to another company.")
            if user.role == UserRole.REGIONAL_MANAGER and new_branch.region_id != user.assigned_region_id:
                raise DRFPermissionDenied("Cannot assign driver outside your assigned region.")
            if user.role == UserRole.BRANCH_MANAGER and new_branch.id != user.assigned_branch_id:
                raise DRFPermissionDenied("Cannot assign driver outside your assigned branch.")
        serializer.save()

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.operational_status = DriverProfile.OperationalStatus.OFFLINE
        instance.save(update_fields=["is_active", "operational_status", "updated_at"])

    @decorators.action(detail=True, methods=["post"], permission_classes=[IsManagerOrAbove])
    def approve(self, request, pk=None):
        driver = self.get_object()
        old = driver.approval_status
        driver.approval_status = DriverProfile.ApprovalStatus.APPROVED
        driver.approved_by = request.user
        driver.approved_at = timezone.now()
        update_fields = ["approval_status", "approved_by", "approved_at", "updated_at"]
        if driver.operational_status == DriverProfile.OperationalStatus.SUSPENDED:
            driver.operational_status = DriverProfile.OperationalStatus.OFFLINE
            update_fields.append("operational_status")
        driver.save(update_fields=update_fields)
        log_audit_event(
            action="DRIVER_APPROVED",
            target_model="drivers.DriverProfile",
            target_id=driver.id,
            actor=request.user,
            company=driver.company,
            before_data={"approval_status": old},
            after_data={"approval_status": driver.approval_status},
        )
        return response.Response(self.get_serializer(driver).data)

    @decorators.action(detail=True, methods=["post"], permission_classes=[IsManagerOrAbove])
    def suspend(self, request, pk=None):
        driver = self.get_object()
        old = driver.approval_status
        driver.approval_status = DriverProfile.ApprovalStatus.SUSPENDED
        driver.operational_status = DriverProfile.OperationalStatus.SUSPENDED
        driver.save(update_fields=["approval_status", "operational_status", "updated_at"])
        log_audit_event(
            action="DRIVER_SUSPENDED",
            target_model="drivers.DriverProfile",
            target_id=driver.id,
            actor=request.user,
            company=driver.company,
            before_data={"approval_status": old},
            after_data={"approval_status": driver.approval_status},
        )
        return response.Response(self.get_serializer(driver).data)

    @decorators.action(detail=True, methods=["post"], url_path="set-status")
    def set_status(self, request, pk=None):
        driver = self.get_object()
        if request.user.role in {UserRole.CUSTOMER, UserRole.FINANCE_STAFF}:
            return response.Response(
                {"detail": "You do not have permission to change driver duty status."},
                status=status.HTTP_403_FORBIDDEN,
            )
        new_status = request.data.get("operational_status")
        if new_status not in {
            DriverProfile.OperationalStatus.AVAILABLE,
            DriverProfile.OperationalStatus.OFFLINE,
        }:
            return response.Response(
                {"detail": "Operational status must be AVAILABLE or OFFLINE."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not driver.is_active or driver.approval_status != DriverProfile.ApprovalStatus.APPROVED:
            return response.Response(
                {"detail": "Driver must be active and approved before going online."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if driver.operational_status in {
            DriverProfile.OperationalStatus.ASSIGNED,
            DriverProfile.OperationalStatus.ON_TRIP,
        }:
            return response.Response(
                {"detail": "Cannot change duty status while assigned to a booking or on an active trip."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        driver.operational_status = new_status
        driver.save(update_fields=["operational_status", "updated_at"])
        return response.Response(self.get_serializer(driver).data)


class DriverLocationViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = DriverLocationSerializer
    filterset_fields = ["driver", "source", "is_on_duty"]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "gps"

    def get_queryset(self):
        user = self.request.user
        qs = DriverLocation.objects.select_related("driver", "driver__user", "company")
        if user.role == UserRole.DRIVER:
            return qs.filter(driver__user=user)
        if user.role in {UserRole.CUSTOMER, UserRole.FINANCE_STAFF}:
            return qs.none()
        return filter_queryset_by_scope(
            qs, user, company_field="company", branch_field="driver__branch", region_field="driver__branch__region"
        )

    def list(self, request, *args, **kwargs):
        if request.query_params.get("latest_per_driver") in {"1", "true", "yes"}:
            qs = self.filter_queryset(self.get_queryset()).filter(is_on_duty=True).order_by("driver_id", "-recorded_at")
            latest = []
            seen_drivers = set()
            for loc in qs.iterator(chunk_size=200):
                if loc.driver_id in seen_drivers:
                    continue
                seen_drivers.add(loc.driver_id)
                latest.append(loc)
                if len(latest) >= 200:
                    break
            return response.Response({"results": self.get_serializer(latest, many=True).data})
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer):
        user = self.request.user
        if user.role in {UserRole.CUSTOMER, UserRole.FINANCE_STAFF}:
            raise PermissionDenied("Only drivers or authorized operations staff can submit GPS locations.")
        driver = serializer.validated_data.get("driver")
        if user.role == UserRole.DRIVER:
            own_driver = DriverProfile.objects.filter(user=user).first()
            if not own_driver:
                raise PermissionDenied("No driver profile linked to this account.")
            if driver is not None and driver.id != own_driver.id:
                raise PermissionDenied("Drivers can only submit GPS locations for their own profile.")
            driver = own_driver
        else:
            if driver is None:
                raise serializers.ValidationError({"driver": "Driver ID is required for staff submissions."})
            if not user.is_super_admin:
                scoped = filter_queryset_by_scope(
                    DriverProfile.objects.filter(id=driver.id),
                    user,
                    company_field="company",
                    branch_field="branch",
                    region_field="branch__region",
                )
                if not scoped.exists():
                    raise PermissionDenied("Cannot submit GPS locations outside your organizational scope.")
        if not driver.is_active or driver.approval_status != DriverProfile.ApprovalStatus.APPROVED:
            raise serializers.ValidationError("Driver must be active and approved before submitting GPS locations.")
        if driver.operational_status in {
            DriverProfile.OperationalStatus.OFFLINE,
            DriverProfile.OperationalStatus.SUSPENDED,
        }:
            raise serializers.ValidationError("Off-duty driver location tracking is prohibited by policy.")
        if not serializer.validated_data.get("is_on_duty", True):
            raise serializers.ValidationError("Off-duty driver location tracking is prohibited by policy.")
        loc = serializer.save(driver=driver, company=driver.company)
        broadcast_driver_location(loc)
