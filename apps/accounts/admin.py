from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import EmailVerificationCode, User, UserAuthToken


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("email",)
    list_display = ("email", "full_name", "phone_number", "role", "email_verified", "company", "is_active")
    list_filter = ("role", "company", "email_verified", "is_active", "is_staff")
    search_fields = ("email", "full_name", "phone_number")
    readonly_fields = ("created_at", "updated_at", "last_login", "email_verified_at", "google_sub")

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (
            "Personal Info",
            {
                "fields": (
                    "full_name",
                    "phone_number",
                    "preferred_language",
                    "profile_picture",
                    "email_verified",
                    "email_verified_at",
                    "google_sub",
                )
            },
        ),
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


@admin.register(UserAuthToken)
class UserAuthTokenAdmin(admin.ModelAdmin):
    list_display = ("user", "device_label", "is_revoked", "created_at", "last_used_at", "expires_at")
    list_filter = ("is_revoked",)
    search_fields = ("user__email", "device_label")
    readonly_fields = ("key_hash", "created_at", "last_used_at")


@admin.register(EmailVerificationCode)
class EmailVerificationCodeAdmin(admin.ModelAdmin):
    list_display = ("user", "purpose", "attempts", "used_at", "expires_at", "created_at")
    list_filter = ("purpose",)
    search_fields = ("user__email",)
    readonly_fields = ("code_hash", "token_hash", "created_at")
