from django.contrib import admin

from .models import FareRule


@admin.register(FareRule)
class FareRuleAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "company",
        "service_type",
        "vehicle_category",
        "version",
        "base_fare_etb",
        "per_km_rate_etb",
        "minimum_fare_etb",
        "effective_from",
        "is_demo_rate",
        "is_active",
    )
    list_filter = ("company", "service_type", "vehicle_category", "is_demo_rate", "is_active", "city", "branch")
    search_fields = ("name", "company__name")
    readonly_fields = ("created_at", "updated_at")
