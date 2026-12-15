from __future__ import annotations

from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import decorators, serializers, status, viewsets
from rest_framework.response import Response

from apps.accounts.models import UserRole
from apps.accounts.permissions import IsOperationsStaff, filter_queryset_by_scope
from apps.bookings.models import Booking
from apps.dispatch.models import DispatchAssignment
from apps.dispatch.services import (
    auto_dispatch,
    driver_accept_assignment,
    driver_reject_assignment,
    manual_dispatch,
)
from apps.drivers.models import DriverProfile
from apps.vehicles.models import Vehicle


class DispatchAssignmentSerializer(serializers.ModelSerializer):
    booking_reference = serializers.CharField(source="booking.reference_code", read_only=True)
    pickup_address = serializers.CharField(source="booking.pickup_address", read_only=True)
    destination_address = serializers.CharField(source="booking.destination_address", read_only=True)
    pickup_latitude = serializers.DecimalField(
        source="booking.pickup_latitude", max_digits=9, decimal_places=6, read_only=True
    )
    pickup_longitude = serializers.DecimalField(
        source="booking.pickup_longitude", max_digits=9, decimal_places=6, read_only=True
    )
    destination_latitude = serializers.DecimalField(
        source="booking.destination_latitude", max_digits=9, decimal_places=6, read_only=True
    )
    destination_longitude = serializers.DecimalField(
        source="booking.destination_longitude", max_digits=9, decimal_places=6, read_only=True
    )
    vehicle_category = serializers.CharField(source="booking.vehicle_category", read_only=True)
    estimated_fare_etb = serializers.DecimalField(
        source="booking.estimated_fare_etb", max_digits=12, decimal_places=2, read_only=True
    )
    booking_status = serializers.CharField(source="booking.status", read_only=True)
    vehicle_plate = serializers.CharField(source="vehicle.plate_number", read_only=True)

    class Meta:
        model = DispatchAssignment
        fields = [
            "id",
            "company",
            "booking",
            "booking_reference",
            "booking_status",
            "pickup_address",
            "destination_address",
            "pickup_latitude",
            "pickup_longitude",
            "destination_latitude",
            "destination_longitude",
            "vehicle_category",
            "estimated_fare_etb",
            "driver",
            "vehicle",
            "vehicle_plate",
            "assignment_mode",
            "status",
            "offered_at",
            "expires_at",
            "responded_at",
            "rejection_reason",
            "notes",
        ]
        read_only_fields = ["id", "company", "status", "offered_at", "responded_at"]


class DispatchAssignmentViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = DispatchAssignmentSerializer
    filterset_fields = ["status", "assignment_mode", "driver", "vehicle"]

    def get_queryset(self):
        user = self.request.user
        qs = DispatchAssignment.objects.select_related("company", "booking__branch", "driver", "vehicle")
        if user.role == UserRole.DRIVER:
            return qs.filter(driver__user=user)
        if user.role in {UserRole.CUSTOMER, UserRole.FINANCE_STAFF}:
            return qs.none()
        return filter_queryset_by_scope(
            qs, user, company_field="company", branch_field="booking__branch", region_field="booking__branch__region"
        )

    @decorators.action(detail=False, methods=["post"], permission_classes=[IsOperationsStaff])
    def manual(self, request):
        for req_field in ("booking", "driver", "vehicle"):
            if not request.data.get(req_field):
                return Response({"detail": f"{req_field} is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            booking = filter_queryset_by_scope(
                Booking.objects.all(),
                request.user,
                company_field="company",
                branch_field="branch",
                region_field="branch__region",
            ).get(id=request.data["booking"])
            driver = filter_queryset_by_scope(
                DriverProfile.objects.all(),
                request.user,
                company_field="company",
                branch_field="branch",
                region_field="branch__region",
            ).get(id=request.data["driver"])
            vehicle = filter_queryset_by_scope(
                Vehicle.objects.all(),
                request.user,
                company_field="company",
                branch_field="branch",
                region_field="branch__region",
            ).get(id=request.data["vehicle"])
            assignment = manual_dispatch(
                booking=booking,
                driver=driver,
                vehicle=vehicle,
                dispatcher=request.user,
                notes=request.data.get("notes", ""),
            )
        except (Booking.DoesNotExist, DriverProfile.DoesNotExist, Vehicle.DoesNotExist) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(assignment).data, status=status.HTTP_201_CREATED)

    @decorators.action(detail=False, methods=["post"], permission_classes=[IsOperationsStaff])
    def auto(self, request):
        if not request.data.get("booking"):
            return Response({"detail": "booking is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            booking = filter_queryset_by_scope(
                Booking.objects.all(),
                request.user,
                company_field="company",
                branch_field="branch",
                region_field="branch__region",
            ).get(id=request.data["booking"])
            assignment = auto_dispatch(booking=booking, actor=request.user)
        except Booking.DoesNotExist as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(assignment).data, status=status.HTTP_201_CREATED)

    @decorators.action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        assignment = self.get_object()
        try:
            updated = driver_accept_assignment(assignment=assignment, actor=request.user)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(updated).data)

    @decorators.action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        assignment = self.get_object()
        try:
            updated = driver_reject_assignment(
                assignment=assignment,
                actor=request.user,
                reason=request.data.get("reason", ""),
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(updated).data)
