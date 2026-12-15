from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import decorators, permissions, serializers, status, viewsets
from rest_framework.exceptions import PermissionDenied as DRFPermissionDenied
from rest_framework.response import Response

from apps.accounts.models import UserRole
from apps.accounts.permissions import IsOperationsStaff, filter_queryset_by_scope
from apps.bookings.models import Booking, BookingStatus
from apps.bookings.services import (
    accept_and_confirm_booking,
    propose_contract_price,
    quote_ride_hailing_booking,
    transition_booking_status,
)
from apps.dispatch.models import DispatchAssignment
from apps.dispatch.services import (
    auto_dispatch,
    driver_accept_assignment,
    expire_stale_dispatch_offers,
    manual_dispatch,
)
from apps.drivers.models import DriverProfile
from apps.locations.routing import calculate_route
from apps.vehicles.models import DriverVehicleAssignment, Vehicle


class BookingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Booking
        fields = [
            "id",
            "reference_code",
            "company",
            "branch",
            "service_zone",
            "customer",
            "service_type",
            "vehicle_category",
            "pickup_address",
            "pickup_latitude",
            "pickup_longitude",
            "destination_address",
            "destination_latitude",
            "destination_longitude",
            "requested_pickup_time",
            "passenger_count",
            "special_instructions",
            "status",
            "currency",
            "estimated_distance_km",
            "estimated_duration_minutes",
            "estimated_fare_etb",
            "quote_expires_at",
            "quote_is_guaranteed",
            "contract_agreed_price_etb",
            "contract_locked",
            "cancellation_reason",
            "created_at",
        ]
        extra_kwargs = {
            "customer": {"required": False},
            "company": {
                "error_messages": {
                    "null": "Please select a taxi company.",
                    "required": "Please select a taxi company.",
                    "does_not_exist": "Selected taxi company was not found.",
                }
            },
            "branch": {
                "error_messages": {
                    "null": "Please select a branch.",
                    "required": "Please select a branch.",
                    "does_not_exist": "Selected branch was not found.",
                }
            },
        }
        read_only_fields = [
            "id",
            "reference_code",
            "status",
            "currency",
            "estimated_distance_km",
            "estimated_duration_minutes",
            "estimated_fare_etb",
            "quote_expires_at",
            "quote_is_guaranteed",
            "contract_agreed_price_etb",
            "contract_locked",
            "cancellation_reason",
            "created_at",
        ]

    def validate(self, attrs):
        company = attrs.get("company", getattr(self.instance, "company", None))
        branch = attrs.get("branch", getattr(self.instance, "branch", None))
        service_zone = attrs.get("service_zone", getattr(self.instance, "service_zone", None))
        if company and not company.is_active:
            raise serializers.ValidationError({"company": "Selected taxi company is not active."})
        if branch and not branch.is_active:
            raise serializers.ValidationError({"branch": "Selected branch is not active."})
        if company and branch and branch.company_id != company.id:
            raise serializers.ValidationError("Selected branch does not belong to the selected company.")
        if service_zone and branch and service_zone.city_id != branch.city_id:
            raise serializers.ValidationError({"service_zone": "Selected service zone does not belong to the branch's city."})
        return attrs


class BookingViewSet(viewsets.ModelViewSet):
    serializer_class = BookingSerializer
    filterset_fields = ["service_type", "vehicle_category", "status", "branch", "service_zone"]
    search_fields = ["reference_code", "pickup_address", "destination_address"]

    def get_permissions(self):
        if self.action in {"update", "partial_update", "destroy"}:
            return [IsOperationsStaff()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        user = self.request.user
        qs = Booking.objects.select_related("company", "branch", "service_zone", "customer__user")
        if user.is_super_admin:
            return qs
        if user.role == UserRole.CUSTOMER:
            return qs.filter(customer__user=user)
        if user.role == UserRole.DRIVER:
            return qs.filter(dispatch_assignments__driver__user=user).distinct()
        return filter_queryset_by_scope(qs, user, company_field="company", branch_field="branch", region_field="branch__region")

    def perform_create(self, serializer):
        user = self.request.user
        if user.role == UserRole.CUSTOMER:
            if getattr(settings, "REQUIRE_EMAIL_VERIFICATION_FOR_BOOKING", False) and not user.email_verified:
                raise DRFPermissionDenied("Please verify your email address before requesting a ride.")
            serializer.save(customer=user.customer_profile, currency=serializer.validated_data["company"].default_currency)
            return
        if user.role in {UserRole.DRIVER, UserRole.FINANCE_STAFF}:
            raise DRFPermissionDenied("Only customers or authorized operations staff can create bookings.")
        company = serializer.validated_data["company"]
        branch = serializer.validated_data["branch"]
        if not user.is_super_admin:
            if company.id != user.company_id:
                raise DRFPermissionDenied("Cannot create bookings for another company.")
            if user.role == UserRole.REGIONAL_MANAGER and branch.region_id != user.assigned_region_id:
                raise DRFPermissionDenied("Cannot create bookings outside your assigned region.")
            if user.role in {UserRole.BRANCH_MANAGER, UserRole.DISPATCHER} and branch.id != user.assigned_branch_id:
                raise DRFPermissionDenied("Cannot create bookings outside your assigned branch.")
        if "customer" not in serializer.validated_data:
            raise serializers.ValidationError({"customer": "Customer profile is required for staff-created bookings."})
        serializer.save(currency=company.default_currency)

    def perform_destroy(self, instance):
        try:
            transition_booking_status(
                booking=instance,
                new_status=BookingStatus.CANCELLED,
                actor=self.request.user,
                reason="Cancelled via DELETE endpoint.",
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"detail": exc.messages}) from exc

    @decorators.action(detail=True, methods=["post"], url_path="quote-ride-hailing")
    def quote_ride_hailing(self, request, pk=None):
        booking = self.get_object()
        if request.user.role in {UserRole.DRIVER, UserRole.FINANCE_STAFF}:
            return Response({"detail": "You do not have permission to generate quotes."}, status=status.HTTP_403_FORBIDDEN)
        is_ops_staff = request.user.is_super_admin or request.user.role in {
            UserRole.COMPANY_ADMIN,
            UserRole.REGIONAL_MANAGER,
            UserRole.BRANCH_MANAGER,
            UserRole.DISPATCHER,
        }
        try:
            dist = request.data.get("estimated_distance_km") if is_ops_staff else None
            dur = request.data.get("estimated_duration_minutes") if is_ops_staff else None
            if dist is None or dur is None:
                if None in (
                    booking.pickup_latitude,
                    booking.pickup_longitude,
                    booking.destination_latitude,
                    booking.destination_longitude,
                ):
                    return Response(
                        {
                            "detail": (
                                "Set pickup/destination coordinates on the booking "
                                "(or provide estimated_distance_km and estimated_duration_minutes as operations staff)."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                route = calculate_route(
                    origin_lat=booking.pickup_latitude,
                    origin_lon=booking.pickup_longitude,
                    dest_lat=booking.destination_latitude,
                    dest_lon=booking.destination_longitude,
                )
                dist = route.distance_km
                dur = route.duration_minutes
            updated = quote_ride_hailing_booking(
                booking=booking,
                estimated_distance_km=Decimal(str(dist)),
                estimated_duration_minutes=int(dur),
                actor=request.user,
                quote_is_guaranteed=bool(request.data.get("quote_is_guaranteed", False)) if is_ops_staff else False,
            )
        except (KeyError, ValueError, InvalidOperation, DjangoValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(updated).data)

    @decorators.action(detail=True, methods=["post"], url_path="propose-contract")
    def propose_contract(self, request, pk=None):
        booking = self.get_object()
        if request.user.role in {UserRole.DRIVER, UserRole.FINANCE_STAFF}:
            return Response({"detail": "You do not have permission to propose contract prices."}, status=status.HTTP_403_FORBIDDEN)
        if "agreed_price_etb" not in request.data:
            return Response({"detail": "agreed_price_etb is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            updated = propose_contract_price(
                booking=booking,
                agreed_price_etb=Decimal(str(request.data["agreed_price_etb"])),
                proposed_by=request.user,
            )
        except (ValueError, InvalidOperation, DjangoValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(updated).data)

    @decorators.action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        if request.user.role in {UserRole.DRIVER, UserRole.FINANCE_STAFF}:
            return Response({"detail": "Drivers and finance staff cannot confirm bookings."}, status=status.HTTP_403_FORBIDDEN)
        booking = self.get_object()
        try:
            updated = accept_and_confirm_booking(booking=booking, actor=request.user)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        try:
            auto_dispatch(booking=updated, actor=request.user)
            updated.refresh_from_db()
        except DjangoValidationError:
            pass
        return Response(self.get_serializer(updated).data)

    @decorators.action(detail=False, methods=["get"], url_path="open-requests")
    def open_requests(self, request):
        """List confirmed, unassigned customer ride requests matching the driver's active vehicle."""
        if request.user.role != UserRole.DRIVER:
            return Response({"results": []})
        driver = DriverProfile.objects.filter(user=request.user, is_active=True).first()
        if not driver or not driver.is_dispatch_eligible:
            return Response({"results": []})
        expire_stale_dispatch_offers(company=driver.company)
        active_links = list(
            DriverVehicleAssignment.objects.filter(
                driver=driver,
                is_active=True,
                vehicle__branch=driver.branch,
                vehicle__is_active=True,
                vehicle__status=Vehicle.Status.ACTIVE,
            ).select_related("vehicle")
        )
        if not active_links:
            return Response({"results": []})
        categories = {link.vehicle.category for link in active_links}
        max_capacity = max(link.vehicle.passenger_capacity for link in active_links)
        qs = (
            Booking.objects.filter(
                company=driver.company,
                branch=driver.branch,
                status=BookingStatus.CONFIRMED,
                vehicle_category__in=categories,
                passenger_count__lte=max_capacity,
            )
            .exclude(dispatch_assignments__status__in=DispatchAssignment.ACTIVE_STATUSES)
            .order_by("-created_at")[:20]
        )
        return Response({"results": self.get_serializer(qs, many=True).data})

    @decorators.action(detail=True, methods=["post"])
    def claim(self, request, pk=None):
        """Allow an approved, available driver to accept an open CONFIRMED customer request."""
        if request.user.role != UserRole.DRIVER:
            return Response({"detail": "Only drivers can claim ride requests."}, status=status.HTTP_403_FORBIDDEN)
        driver = DriverProfile.objects.filter(user=request.user, is_active=True).first()
        if not driver or not driver.is_dispatch_eligible:
            return Response(
                {"detail": "You must be approved and online (AVAILABLE) to accept ride requests."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        expire_stale_dispatch_offers(company=driver.company)
        try:
            with transaction.atomic():
                booking = (
                    Booking.objects.select_for_update()
                    .filter(id=pk, company=driver.company, branch=driver.branch, status=BookingStatus.CONFIRMED)
                    .first()
                )
                if not booking:
                    return Response({"detail": "Ride request is no longer available."}, status=status.HTTP_404_NOT_FOUND)
                link = (
                    DriverVehicleAssignment.objects.filter(
                        driver=driver,
                        is_active=True,
                        vehicle__branch=driver.branch,
                        vehicle__is_active=True,
                        vehicle__status=Vehicle.Status.ACTIVE,
                        vehicle__category=booking.vehicle_category,
                        vehicle__passenger_capacity__gte=booking.passenger_count,
                    )
                    .select_related("vehicle")
                    .first()
                )
                if not link:
                    return Response(
                        {"detail": "No eligible active vehicle matching this booking category/capacity is assigned to you."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                assignment = manual_dispatch(
                    booking=booking,
                    driver=driver,
                    vehicle=link.vehicle,
                    dispatcher=request.user,
                    notes="Claimed directly by driver.",
                )
                driver_accept_assignment(assignment=assignment, actor=request.user)
                booking.refresh_from_db()
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(booking).data)

    @decorators.action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        booking = self.get_object()
        if request.user.role in {UserRole.DRIVER, UserRole.FINANCE_STAFF}:
            return Response(
                {"detail": "Only the customer or authorized operations staff can cancel a booking."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if request.user.role == UserRole.CUSTOMER and booking.status == BookingStatus.IN_PROGRESS:
            return Response(
                {"detail": "Cannot self-cancel a trip that is already in progress. Please contact support."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            updated = transition_booking_status(
                booking=booking,
                new_status=BookingStatus.CANCELLED,
                actor=request.user,
                reason=request.data.get("reason", "Cancelled via API."),
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(updated).data)
