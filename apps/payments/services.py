"""Payment initiation, idempotency protection, refunds, and reconciliation."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit.services import log_audit_event
from apps.bookings.models import Booking
from apps.payments.models import Payment, Refund
from apps.payments.providers import get_payment_provider
from apps.pricing.services import quantize_etb


@transaction.atomic
def initiate_payment(
    *,
    booking: Booking,
    method: str,
    amount_etb: Decimal | None,
    idempotency_key: str,
    actor=None,
    trip=None,
    provider_metadata: dict | None = None,
    require_completed_trip: bool = False,
    require_cash_confirmation: bool = False,
) -> tuple[Payment, bool]:
    """
    Process a payment with strict idempotency and transaction locking.
    """
    if not idempotency_key or not idempotency_key.strip():
        raise ValidationError("idempotency_key is required.")
    idempotency_key = idempotency_key.strip()

    booking = Booking.objects.select_for_update().select_related("company", "customer").get(pk=booking.pk)

    existing = Payment.objects.select_for_update().filter(idempotency_key=idempotency_key).first()
    if existing:
        if existing.booking_id != booking.id or existing.method != method:
            raise ValidationError("Idempotency key already used for a different booking or payment method.")
        if amount_etb is not None:
            try:
                req_amt = Decimal(str(amount_etb))
            except (InvalidOperation, ValueError, TypeError) as exc:
                raise ValidationError("Invalid payment amount.") from exc
            if not req_amt.is_finite() or existing.amount_etb != quantize_etb(req_amt):
                raise ValidationError("Idempotency key already used with a different payment amount.")
        return existing, False

    trip_obj = trip or getattr(booking, "trip", None)
    if require_completed_trip:
        if not trip_obj or trip_obj.status != "COMPLETED":
            raise ValidationError("Payment can only be initiated after the trip is COMPLETED.")
        if Payment.objects.filter(
            booking=booking,
            status__in=[
                Payment.Status.PENDING,
                Payment.Status.SUCCEEDED,
                Payment.Status.PARTIALLY_REFUNDED,
                Payment.Status.REFUNDED,
            ],
        ).exists():
            raise ValidationError("This booking has already been paid.")

    if trip_obj and trip_obj.status == "COMPLETED":
        expected_amount = quantize_etb(trip_obj.final_fare_etb)
        if expected_amount <= Decimal("0.00"):
            raise ValidationError("Completed trip has no valid final fare.")
        if amount_etb is not None:
            try:
                raw_amt = Decimal(str(amount_etb))
            except (InvalidOperation, ValueError, TypeError) as exc:
                raise ValidationError("Invalid payment amount.") from exc
            if not raw_amt.is_finite():
                raise ValidationError("Payment amount must be a finite number.")
            amount = quantize_etb(raw_amt)
        else:
            amount = expected_amount
        if amount != expected_amount:
            raise ValidationError(
                f"Payment amount ({amount} ETB) must match the server-calculated final fare ({expected_amount} ETB)."
            )
    else:
        if amount_etb is None:
            raise ValidationError("Payment amount is required when trip is not yet completed.")
        try:
            raw_amt = Decimal(str(amount_etb))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValidationError("Invalid payment amount.") from exc
        if not raw_amt.is_finite():
            raise ValidationError("Payment amount must be a finite number.")
        amount = quantize_etb(raw_amt)

    if amount <= Decimal("0.00"):
        raise ValidationError("Payment amount must be greater than 0 ETB.")

    provider = get_payment_provider(method)
    result = provider.charge(
        amount_etb=amount,
        idempotency_key=idempotency_key,
        metadata=provider_metadata,
    )

    pay_status = (
        Payment.Status.PENDING
        if (result.succeeded and require_cash_confirmation and method == Payment.Method.CASH)
        else (Payment.Status.SUCCEEDED if result.succeeded else Payment.Status.FAILED)
    )
    now = timezone.now()
    payment = Payment.objects.create(
        company=booking.company,
        booking=booking,
        trip=trip or getattr(booking, "trip", None),
        customer=booking.customer,
        method=method,
        provider_name=provider.provider_name,
        amount_etb=amount,
        currency=booking.currency,
        status=pay_status,
        idempotency_key=idempotency_key,
        external_reference=result.external_reference,
        failure_reason=result.failure_reason,
        processed_at=None if pay_status == Payment.Status.PENDING else now,
        created_by=actor if (actor and getattr(actor, "is_authenticated", False)) else None,
    )

    log_audit_event(
        action="PAYMENT_PROCESSED",
        target_model="payments.Payment",
        target_id=payment.id,
        actor=actor,
        company=booking.company,
        after_data={
            "method": method,
            "amount_etb": str(amount),
            "status": payment.status,
            "external_reference": payment.external_reference,
        },
    )
    return payment, True


@transaction.atomic
def process_refund(
    *,
    payment: Payment,
    amount_etb: Decimal,
    reason: str,
    idempotency_key: str,
    actor,
) -> tuple[Refund, bool]:
    """Process a full or partial refund with idempotency and over-refund protection."""
    if not idempotency_key or not idempotency_key.strip():
        raise ValidationError("idempotency_key is required.")
    if not reason or not reason.strip():
        raise ValidationError("Refund reason is required.")
    idempotency_key = idempotency_key.strip()
    try:
        raw_amount = Decimal(str(amount_etb))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError("Invalid refund amount.") from exc
    if not raw_amount.is_finite():
        raise ValidationError("Refund amount must be a finite number.")
    amount = quantize_etb(raw_amount)

    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    existing = Refund.objects.select_for_update().filter(idempotency_key=idempotency_key).first()
    if existing:
        if existing.payment_id != payment.id or existing.amount_etb != amount:
            raise ValidationError("Idempotency key already used for a different refund transaction.")
        return existing, False
    if payment.status not in {Payment.Status.SUCCEEDED, Payment.Status.PARTIALLY_REFUNDED}:
        raise ValidationError("Only SUCCEEDED or PARTIALLY_REFUNDED payments can be refunded.")

    already_refunded = (
        payment.refunds.filter(status=Refund.Status.SUCCEEDED).aggregate(total=Sum("amount_etb"))["total"]
        or Decimal("0.00")
    )
    remaining = quantize_etb(payment.amount_etb - already_refunded)
    if amount <= Decimal("0.00") or amount > remaining:
        raise ValidationError(f"Refund amount {amount} ETB exceeds refundable balance ({remaining} ETB).")

    provider = get_payment_provider(payment.method)
    result = provider.refund(
        original_reference=payment.external_reference,
        amount_etb=amount,
        idempotency_key=idempotency_key,
    )

    now = timezone.now()
    refund = Refund.objects.create(
        company=payment.company,
        payment=payment,
        amount_etb=amount,
        currency=payment.currency,
        reason=reason,
        status=Refund.Status.SUCCEEDED if result.succeeded else Refund.Status.FAILED,
        idempotency_key=idempotency_key,
        external_reference=result.external_reference,
        initiated_by=actor,
        processed_at=now,
    )

    if result.succeeded:
        new_total_refunded = quantize_etb(already_refunded + amount)
        payment.status = (
            Payment.Status.REFUNDED
            if new_total_refunded >= payment.amount_etb
            else Payment.Status.PARTIALLY_REFUNDED
        )
        payment.save(update_fields=["status", "updated_at"])

    log_audit_event(
        action="PAYMENT_REFUNDED",
        target_model="payments.Refund",
        target_id=refund.id,
        actor=actor,
        company=payment.company,
        after_data={"payment_id": str(payment.id), "amount_etb": str(amount), "status": refund.status},
    )
    return refund, True



@transaction.atomic
def confirm_cash_payment(*, payment: Payment, actor) -> Payment:
    """Confirm physical cash collection by the assigned driver or authorized finance/admin staff."""
    from django.core.exceptions import PermissionDenied

    from apps.accounts.models import UserRole

    payment = Payment.objects.select_for_update().select_related("trip__driver", "booking__branch").get(pk=payment.pk)
    if payment.method != Payment.Method.CASH:
        raise ValidationError("Only CASH payments require cash collection confirmation.")
    if payment.status == Payment.Status.SUCCEEDED:
        return payment
    if payment.status != Payment.Status.PENDING:
        raise ValidationError("Only PENDING cash payments can be confirmed.")

    allowed = False
    if getattr(actor, "is_super_admin", False):
        allowed = True
    elif actor.role == UserRole.DRIVER and payment.trip and payment.trip.driver.user_id == actor.id:
        allowed = True
    elif actor.role in {UserRole.COMPANY_ADMIN, UserRole.FINANCE_STAFF} and actor.company_id == payment.company_id:
        allowed = True
    elif (
        actor.role == UserRole.REGIONAL_MANAGER
        and actor.company_id == payment.company_id
        and actor.assigned_region_id
        and actor.assigned_region_id == payment.booking.branch.region_id
    ):
        allowed = True
    elif (
        actor.role == UserRole.BRANCH_MANAGER
        and actor.company_id == payment.company_id
        and actor.assigned_branch_id
        and actor.assigned_branch_id == payment.booking.branch_id
    ):
        allowed = True

    if not allowed:
        raise PermissionDenied("Only the assigned driver or authorized finance/admin staff can confirm cash collection.")

    payment.status = Payment.Status.SUCCEEDED
    payment.reconciliation_status = Payment.ReconciliationStatus.RECONCILED
    payment.processed_at = timezone.now()
    payment.save(update_fields=["status", "reconciliation_status", "processed_at", "updated_at"])

    log_audit_event(
        action="CASH_PAYMENT_CONFIRMED",
        target_model="payments.Payment",
        target_id=payment.id,
        actor=actor,
        company=payment.company,
        after_data={"status": payment.status, "reconciliation_status": payment.reconciliation_status},
    )
    return payment


@transaction.atomic
def cancel_pending_cash_payment(*, payment: Payment, actor, reason: str = "") -> Payment:
    """Cancel a PENDING cash payment so the customer can retry with another method."""
    from django.core.exceptions import PermissionDenied

    from apps.accounts.models import UserRole

    payment = Payment.objects.select_for_update().select_related("customer", "booking__branch").get(pk=payment.pk)
    if payment.method != Payment.Method.CASH or payment.status != Payment.Status.PENDING:
        raise ValidationError("Only PENDING cash payments can be cancelled.")

    allowed = False
    if getattr(actor, "is_super_admin", False):
        allowed = True
    elif actor.role == UserRole.CUSTOMER and payment.customer.user_id == actor.id:
        allowed = True
    elif actor.role in {UserRole.COMPANY_ADMIN, UserRole.FINANCE_STAFF} and actor.company_id == payment.company_id:
        allowed = True
    elif (
        actor.role == UserRole.BRANCH_MANAGER
        and actor.company_id == payment.company_id
        and actor.assigned_branch_id == payment.booking.branch_id
    ):
        allowed = True
    elif (
        actor.role == UserRole.REGIONAL_MANAGER
        and actor.company_id == payment.company_id
        and actor.assigned_region_id == payment.booking.branch.region_id
    ):
        allowed = True
    if not allowed:
        raise PermissionDenied("You do not have permission to cancel this pending cash payment.")

    payment.status = Payment.Status.FAILED
    payment.failure_reason = (reason or "Cancelled before cash collection.")[:500]
    payment.processed_at = timezone.now()
    payment.save(update_fields=["status", "failure_reason", "processed_at", "updated_at"])

    log_audit_event(
        action="CASH_PAYMENT_CANCELLED",
        target_model="payments.Payment",
        target_id=payment.id,
        actor=actor,
        company=payment.company,
        after_data={"status": payment.status, "failure_reason": payment.failure_reason},
    )
    return payment
