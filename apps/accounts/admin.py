from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("email",)
    list_display = ("email", "full_name", "phone_number", "role", "company", "assigned_branch", "is_active")
    list_filter = ("role", "company", "is_active", "is_staff")
    search_fields = ("email", "full_name", "phone_number")
    readonly_fields = ("created_at", "updated_at", "last_login")

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal Info", {"fields": ("full_name", "phone_number", "preferred_language", "profile_picture")}),
        ("Role & Tenant Scope", {"fields": ("role", "company", "assigned_region", "assigned_branch")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Timestamps", {"fields": ("last_login", "created_at", "updated_at")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "full_name",
                    "phone_number",
                    "role",
                    "company",
                    "assigned_branch",
                    "password1",
                    "password2",
                ),
            },
        ),
    )
