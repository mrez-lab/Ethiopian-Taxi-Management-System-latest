from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import decorators, serializers, status, viewsets
from rest_framework.response import Response

from apps.accounts.models import UserRole
from apps.accounts.permissions import IsFinanceOrAdmin, filter_queryset_by_scope
from apps.bookings.models import Booking
from apps.trips.models import FareAdjustment, FareSnapshot, Trip
from apps.trips.services import (
    approve_fare_adjustment,
    complete_trip,
    record_simulated_meter_tick,
    reject_fare_adjustment,
    request_fare_adjustment,
    start_trip,
)


class FareSnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = FareSnapshot
        fields = [
            "id",
            "applied_rule_name",
            "applied_rule_version",
            "service_type",
            "currency",
            "base_fare_etb",
            "distance_charge_etb",
            "time_charge_etb",
            "waiting_charge_etb",
            "booking_fee_etb",
            "contract_price_etb",
            "subtotal_etb",
            "minimum_fare_applied",
            "total_fare_etb",
            "is_simulated_meter",
            "created_at",
        ]


class TripSerializer(serializers.ModelSerializer):
    fare_snapshot = FareSnapshotSerializer(read_only=True)

    class Meta:
        model = Trip
        fields = [
            "id",
            "company",
            "branch",
            "booking",
            "driver",
            "vehicle",
            "service_type",
            "status",
            "pickup_address",
            "destination_address",
            "started_at",
            "ended_at",
            "actual_distance_km",
            "actual_duration_minutes",
            "waiting_minutes",
            "meter_mode",
            "currency",
            "final_fare_etb",
            "incident_notes",
            "fare_snapshot",
        ]
        read_only_fields = fields


class FareAdjustmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = FareAdjustment
        fields = [
            "id",
            "company",
            "trip",
            "original_fare_etb",
            "adjusted_fare_etb",
            "delta_etb",
            "reason",
            "status",
            "requested_by",
            "approved_by",
            "created_at",
            "decided_at",
        ]
        read_only_fields = fields


class TripViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = TripSerializer
    filterset_fields = ["status", "service_type", "branch", "driver"]

    def get_queryset(self):
        user = self.request.user
        qs = Trip.objects.select_related("company", "branch", "booking", "driver", "vehicle", "fare_snapshot")
        if user.is_super_admin:
            return qs
        if user.role == UserRole.CUSTOMER:
            return qs.filter(booking__customer__user=user)
        if user.role == UserRole.DRIVER:
            return qs.filter(driver__user=user)
        return filter_queryset_by_scope(qs, user, company_field="company", branch_field="branch", region_field="branch__region")

    @decorators.action(detail=False, methods=["post"])
    def start(self, request):
        user = request.user
        if user.role in {UserRole.CUSTOMER, UserRole.FINANCE_STAFF}:
            return Response({"detail": "Only the assigned driver or operations staff can start a trip."}, status=status.HTTP_403_FORBIDDEN)
        if not request.data.get("booking"):
            return Response({"detail": "booking is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            booking_id = request.data["booking"]
            if user.role == UserRole.DRIVER:
                booking = Booking.objects.select_related("company", "branch").filter(
                    dispatch_assignments__driver__user=user
                ).distinct().get(id=booking_id)
            else:
                booking = filter_queryset_by_scope(
                    Booking.objects.select_related("company", "branch"),
                    user,
                    company_field="company",
                    branch_field="branch",
                    region_field="branch__region",
                ).get(id=booking_id)
            raw_odo = request.data.get("odometer_start_km")
            odo_start = Decimal(str(raw_odo)) if raw_odo not in (None, "") else None
            trip = start_trip(
                booking=booking,
                actor=request.user,
                odometer_start_km=odo_start,
                use_simulated_meter_dev_only=bool(request.data.get("use_simulated_meter_dev_only", False)),
            )
        except Booking.DoesNotExist as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (ValueError, InvalidOperation, DjangoValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(trip).data, status=status.HTTP_201_CREATED)

    @decorators.action(detail=True, methods=["post"], url_path="meter-tick")
    def meter_tick(self, request, pk=None):
        trip = self.get_object()
        if request.user.role in {UserRole.CUSTOMER, UserRole.FINANCE_STAFF}:
            return Response({"detail": "Only the assigned driver or operations staff can submit meter ticks."}, status=status.HTTP_403_FORBIDDEN)
        try:
            ev = record_simulated_meter_tick(
                trip=trip,
                distance_km_delta=Decimal(str(request.data["distance_km_delta"])),
                elapsed_seconds=int(request.data["elapsed_seconds"]),
                waiting_seconds=int(request.data.get("waiting_seconds", 0)),
            )
        except (KeyError, ValueError, InvalidOperation, DjangoValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"event_id": str(ev.id), "is_simulated_dev_only": ev.is_simulated_dev_only})

    @decorators.action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        trip = self.get_object()
        try:
            updated, _snapshot = complete_trip(
                trip=trip,
                actor=request.user,
                actual_distance_km=Decimal(str(request.data["actual_distance_km"])) if request.data.get("actual_distance_km") not in (None, "") else None,
                actual_duration_minutes=Decimal(str(request.data["actual_duration_minutes"])) if request.data.get("actual_duration_minutes") not in (None, "") else None,
                waiting_minutes=Decimal(str(request.data["waiting_minutes"])) if request.data.get("waiting_minutes") not in (None, "") else None,
                odometer_end_km=Decimal(str(request.data["odometer_end_km"])) if request.data.get("odometer_end_km") not in (None, "") else None,
                incident_notes=request.data.get("incident_notes", ""),
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (ValueError, InvalidOperation, DjangoValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(updated).data)


class FareAdjustmentViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = FareAdjustmentSerializer
    permission_classes = [IsFinanceOrAdmin]
    filterset_fields = ["status", "trip"]

    def get_queryset(self):
        return filter_queryset_by_scope(
            FareAdjustment.objects.select_related("company", "trip"),
            self.request.user,
            company_field="company",
            branch_field="trip__branch",
            region_field="trip__branch__region",
        )

    @decorators.action(detail=False, methods=["post"])
    def request_adjustment(self, request):
        for req_field in ("trip", "adjusted_fare_etb", "reason"):
            if req_field not in request.data or str(request.data[req_field]).strip() == "":
                return Response({"detail": f"{req_field} is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            trip = filter_queryset_by_scope(
                Trip.objects.all(),
                request.user,
                company_field="company",
                branch_field="branch",
                region_field="branch__region",
            ).get(id=request.data["trip"])
            adj = request_fare_adjustment(
                trip=trip,
                adjusted_fare_etb=Decimal(str(request.data["adjusted_fare_etb"])),
                reason=request.data["reason"],
                requested_by=request.user,
            )
        except Trip.DoesNotExist as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)
        except (ValueError, InvalidOperation, DjangoValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(adj).data, status=status.HTTP_201_CREATED)

    @decorators.action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        adj = self.get_object()
        try:
            approved = approve_fare_adjustment(adjustment=adj, approver=request.user)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(approved).data)

    @decorators.action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        adj = self.get_object()
        try:
            rejected = reject_fare_adjustment(
                adjustment=adj,
                approver=request.user,
                reason=request.data.get("reason", ""),
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(rejected).data)
