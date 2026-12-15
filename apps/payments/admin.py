from django.contrib import admin

from .models import Payment, Refund


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("booking", "company", "method", "amount_etb", "status", "reconciliation_status", "processed_at")
    list_filter = ("company", "method", "status", "reconciliation_status")
    search_fields = ("booking__reference_code", "idempotency_key", "external_reference")
    readonly_fields = ("idempotency_key", "created_at", "updated_at", "processed_at")


@admin.register(Refund)
class RefundAdmin(admin.ModelAdmin):
    list_display = ("payment", "company", "amount_etb", "status", "initiated_by", "processed_at")
    list_filter = ("company", "status")
    readonly_fields = ("idempotency_key", "created_at", "processed_at")
