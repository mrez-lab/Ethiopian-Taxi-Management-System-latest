from django.contrib import admin

from .models import DispatchAssignment


@admin.register(DispatchAssignment)
class DispatchAssignmentAdmin(admin.ModelAdmin):
    list_display = ("booking", "driver", "vehicle", "assignment_mode", "status", "offered_at", "expires_at")
    list_filter = ("company", "assignment_mode", "status")
    search_fields = ("booking__reference_code", "driver__user__full_name", "vehicle__plate_number")
    readonly_fields = ("offered_at", "responded_at")
