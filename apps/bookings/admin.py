from django.contrib import admin

from .models import Booking, BookingStatusHistory


class BookingStatusHistoryInline(admin.TabularInline):
    model = BookingStatusHistory
    extra = 0
    readonly_fields = ("from_status", "to_status", "changed_by", "reason", "changed_at")
    can_delete = False


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = (
        "reference_code",
        "company",
        "branch",
        "customer",
        "service_type",
        "vehicle_category",
        "status",
        "estimated_fare_etb",
        "contract_agreed_price_etb",
        "requested_pickup_time",
    )
    list_filter = ("company", "branch", "service_type", "vehicle_category", "status")
    search_fields = ("reference_code", "pickup_address", "destination_address", "customer__user__full_name")
    readonly_fields = ("reference_code", "contract_locked", "contract_accepted_at", "created_at", "updated_at")
    inlines = [BookingStatusHistoryInline]


@admin.register(BookingStatusHistory)
class BookingStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ("booking", "from_status", "to_status", "changed_by", "changed_at")
    readonly_fields = ("booking", "from_status", "to_status", "changed_by", "reason", "changed_at")
