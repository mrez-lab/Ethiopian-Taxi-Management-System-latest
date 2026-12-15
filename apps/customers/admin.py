from django.contrib import admin

from .models import CustomerProfile


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "primary_company", "account_status", "created_at")
    list_filter = ("account_status", "primary_company")
    search_fields = ("user__full_name", "user__email", "user__phone_number")
    readonly_fields = ("created_at", "updated_at")
