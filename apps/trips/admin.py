from django.contrib import admin

from .models import FareAdjustment, FareSnapshot, MeterEvent, Trip


@admin.register(Trip)
class TripAdmin(admin.ModelAdmin):
    list_display = ("booking", "company", "driver", "vehicle", "service_type", "status", "final_fare_etb", "started_at")
    list_filter = ("company", "service_type", "status", "meter_mode")
    search_fields = ("booking__reference_code", "driver__user__full_name", "vehicle__plate_number")
    readonly_fields = ("created_at", "updated_at")


@admin.register(MeterEvent)
class MeterEventAdmin(admin.ModelAdmin):
    list_display = ("trip", "event_type", "distance_km_delta", "elapsed_seconds", "is_simulated_dev_only", "recorded_at")
    list_filter = ("event_type", "is_simulated_dev_only")
    readonly_fields = ("trip", "event_type", "recorded_at", "distance_km_delta", "elapsed_seconds", "waiting_seconds", "is_simulated_dev_only", "metadata")


@admin.register(FareSnapshot)
class FareSnapshotAdmin(admin.ModelAdmin):
    list_display = ("trip", "company", "service_type", "total_fare_etb", "currency", "applied_rule_version", "created_at")
    list_filter = ("company", "service_type", "is_simulated_meter")
    readonly_fields = [f.name for f in FareSnapshot._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(FareAdjustment)
class FareAdjustmentAdmin(admin.ModelAdmin):
    list_display = ("trip", "company", "original_fare_etb", "adjusted_fare_etb", "delta_etb", "status", "requested_by", "approved_by")
    list_filter = ("company", "status")
    readonly_fields = ("original_fare_etb", "delta_etb", "created_at", "decided_at")
