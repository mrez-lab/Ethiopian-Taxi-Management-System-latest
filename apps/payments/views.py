from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import decorators, serializers, status, viewsets
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.models import UserRole
from apps.accounts.permissions import IsFinanceOrAdmin, filter_queryset_by_scope
from apps.bookings.models import Booking
from apps.payments.models import Payment, Refund
from apps.payments.services import (
    cancel_pending_cash_payment,
    confirm_cash_payment,
    initiate_payment,
    process_refund,
)


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = [
            "id",
            "company",
            "booking",
            "trip",
            "customer",
            "method",
            "provider_name",
            "amount_etb",
            "currency",
            "status",
            "reconciliation_status",
            "idempotency_key",
            "external_reference",
            "failure_reason",
            "processed_at",
            "created_at",
        ]
        read_only_fields = fields


class RefundSerializer(serializers.ModelSerializer):
    class Meta:
        model = Refund
        fields = ["id", "payment", "amount_etb", "currency", "reason", "status", "idempotency_key", "external_reference", "processed_at"]
        read_only_fields = fields


class PaymentViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = PaymentSerializer
    filterset_fields = ["status", "method", "reconciliation_status", "booking"]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payments"

    def get_queryset(self):
        user = self.request.user
        qs = Payment.objects.select_related("company", "booking", "trip", "customer")
        if user.is_super_admin:
            return qs
        if user.role == UserRole.CUSTOMER:
            return qs.filter(customer__user=user)
        if user.role == UserRole.DRIVER:
            return qs.filter(trip__driver__user=user)
        return filter_queryset_by_scope(
            qs, user, company_field="company", branch_field="booking__branch", region_field="booking__branch__region"
        )

    @decorators.action(detail=False, methods=["post"])
    def initiate(self, request):
        user = request.user
        if user.role == UserRole.DRIVER:
            return Response({"detail": "Drivers cannot initiate customer payments."}, status=status.HTTP_403_FORBIDDEN)
        for req_field in ("booking", "method", "idempotency_key"):
            if not request.data.get(req_field):
                return Response({"detail": f"{req_field} is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            booking_id = request.data["booking"]
            if user.role == UserRole.CUSTOMER:
                booking = Booking.objects.select_related("customer", "trip").filter(
                    id=booking_id, customer__user=user
                ).first()
                if not booking:
                    return Response({"detail": "Booking not found."}, status=status.HTTP_404_NOT_FOUND)
            else:
                scoped_bookings = filter_queryset_by_scope(
                    Booking.objects.select_related("customer", "trip"),
                    user,
                    company_field="company",
                    branch_field="branch",
                    region_field="branch__region",
                )
                booking = scoped_bookings.get(id=booking_id)

            raw_amount = request.data.get("amount_etb")
            amount_arg = Decimal(str(raw_amount)) if raw_amount not in (None, "") else None
            # Never forward arbitrary client-supplied provider_metadata in production or from customers.
            safe_metadata = (
                request.data.get("provider_metadata")
                if settings.DEBUG and user.role != UserRole.CUSTOMER and isinstance(request.data.get("provider_metadata"), dict)
                else None
            )
            payment, created = initiate_payment(
                booking=booking,
                method=request.data["method"],
                amount_etb=amount_arg,
                idempotency_key=request.data["idempotency_key"],
                actor=user,
                provider_metadata=safe_metadata,
                require_completed_trip=True,
                require_cash_confirmation=True,
            )
        except Booking.DoesNotExist as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)
        except (ValueError, InvalidOperation, DjangoValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            self.get_serializer(payment).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @decorators.action(detail=True, methods=["post"], permission_classes=[IsFinanceOrAdmin])
    def refund(self, request, pk=None):
        payment = self.get_object()
        for req_field in ("amount_etb", "reason", "idempotency_key"):
            if req_field not in request.data or str(request.data[req_field]).strip() == "":
                return Response({"detail": f"{req_field} is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            refund_obj, created = process_refund(
                payment=payment,
                amount_etb=Decimal(str(request.data["amount_etb"])),
                reason=request.data["reason"],
                idempotency_key=request.data["idempotency_key"],
                actor=request.user,
            )
        except (ValueError, InvalidOperation, DjangoValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            RefundSerializer(refund_obj).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


    @decorators.action(detail=True, methods=["post"], url_path="confirm-cash")
    def confirm_cash(self, request, pk=None):
        payment = self.get_object()
        try:
            confirmed = confirm_cash_payment(payment=payment, actor=request.user)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(confirmed).data)

    @decorators.action(detail=True, methods=["post"], url_path="cancel")
    def cancel(self, request, pk=None):
        payment = self.get_object()
        try:
            cancelled = cancel_pending_cash_payment(
                payment=payment,
                actor=request.user,
                reason=request.data.get("reason", ""),
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(cancelled).data)
