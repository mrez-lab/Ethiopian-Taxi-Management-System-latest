from django.contrib import admin

from .models import DriverVehicleAssignment, Vehicle


@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    list_display = ("plate_number", "category", "make", "model_name", "company", "branch", "passenger_capacity", "status", "is_active")
    list_filter = ("company", "branch", "category", "status", "is_active")
    search_fields = ("plate_number", "make", "model_name")
    readonly_fields = ("created_at", "updated_at")


@admin.register(DriverVehicleAssignment)
class DriverVehicleAssignmentAdmin(admin.ModelAdmin):
    list_display = ("driver", "vehicle", "company", "is_active", "assigned_at", "unassigned_at")
    list_filter = ("company", "is_active")
    readonly_fields = ("assigned_at",)
