from django.contrib import admin

from .models import CompanyBranch, TaxiCompany


@admin.register(TaxiCompany)
class TaxiCompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "default_currency", "is_active", "created_at")
    list_filter = ("is_active", "default_currency")
    search_fields = ("name", "legal_name", "code")
    readonly_fields = ("created_at", "updated_at", "deactivated_at")


@admin.register(CompanyBranch)
class CompanyBranchAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "company", "city", "region", "is_active")
    list_filter = ("company", "region", "city", "is_active")
    search_fields = ("name", "code", "company__name")
    filter_horizontal = ("service_zones",)
    readonly_fields = ("created_at", "updated_at", "deactivated_at")
