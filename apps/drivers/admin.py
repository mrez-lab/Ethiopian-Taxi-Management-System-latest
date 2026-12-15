from django.contrib import admin

from .models import DriverLocation, DriverProfile


@admin.register(DriverProfile)
class DriverProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "company", "branch", "license_number", "approval_status", "operational_status", "is_active")
    list_filter = ("company", "branch", "approval_status", "operational_status", "is_active")
    search_fields = ("user__full_name", "user__phone_number", "license_number")
    readonly_fields = ("approved_by", "approved_at", "created_at", "updated_at")


@admin.register(DriverLocation)
class DriverLocationAdmin(admin.ModelAdmin):
    list_display = ("driver", "company", "latitude", "longitude", "source", "is_on_duty", "recorded_at")
    list_filter = ("company", "source", "is_on_duty")
    readonly_fields = ("created_at",)
