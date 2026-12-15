from django.contrib import admin

from .models import AdministrativeRegion, City, ServiceZone


@admin.register(AdministrativeRegion)
class AdministrativeRegionAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "region_type", "is_active", "is_demo_data")
    list_filter = ("region_type", "is_active", "is_demo_data")
    search_fields = ("name", "name_am", "code")


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "region", "is_active", "coordinates_verified", "is_demo_data")
    list_filter = ("region", "is_active", "is_demo_data")
    search_fields = ("name", "name_am", "code")


@admin.register(ServiceZone)
class ServiceZoneAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "city", "radius_km", "is_active", "is_demo_data")
    list_filter = ("city", "is_active", "is_demo_data")
    search_fields = ("name", "name_am", "code")
