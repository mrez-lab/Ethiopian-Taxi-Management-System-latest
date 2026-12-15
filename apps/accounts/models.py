"""Custom Django User model with national RBAC and tenant scoping."""
from __future__ import annotations

import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.accounts.validators import normalize_ethiopian_phone, validate_ethiopian_phone


class UserRole(models.TextChoices):
    SUPER_ADMIN = "SUPER_ADMIN", _("Super Administrator")
    COMPANY_ADMIN = "COMPANY_ADMIN", _("Company Administrator")
    REGIONAL_MANAGER = "REGIONAL_MANAGER", _("Regional / City Manager")
    BRANCH_MANAGER = "BRANCH_MANAGER", _("Branch Manager")
    DISPATCHER = "DISPATCHER", _("Dispatcher")
    DRIVER = "DRIVER", _("Driver")
    CUSTOMER = "CUSTOMER", _("Customer")
    FINANCE_STAFF = "FINANCE_STAFF", _("Finance / Reporting Staff")


class UserManager(BaseUserManager):
    """Manager for email-authenticated custom User model."""

    def create_user(
        self,
        email: str,
        password: str | None = None,
        phone_number: str = "",
        **extra_fields,
    ) -> "User":
        if not email:
            raise ValueError("Users must have an email address.")
        email = self.normalize_email(email).lower()
        if phone_number:
            phone_number = normalize_ethiopian_phone(phone_number)
        user = self.model(email=email, phone_number=phone_number, **extra_fields)
        user.set_password(password)
        user.full_clean()
        user.save(using=self._db)
        return user

    def create_superuser(
        self,
        email: str,
        password: str | None = None,
        phone_number: str = "+251900000000",
        **extra_fields,
    ) -> "User":
        extra_fields.setdefault("role", UserRole.SUPER_ADMIN)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self.create_user(email=email, password=password, phone_number=phone_number, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """
    Custom user model configured before initial migrations.
    Supports multi-company tenant isolation and regional/branch scoping.
    """

    class LanguageChoice(models.TextChoices):
        ENGLISH = "en", _("English")
        AMHARIC = "am", _("Amharic")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True, db_index=True)
    phone_number = models.CharField(
        max_length=20,
        unique=True,
        validators=[validate_ethiopian_phone],
        db_index=True,
    )
    full_name = models.CharField(max_length=150)
    role = models.CharField(
        max_length=32,
        choices=UserRole.choices,
        default=UserRole.CUSTOMER,
        db_index=True,
    )
    company = models.ForeignKey(
        "organizations.TaxiCompany",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="users",
    )
    assigned_region = models.ForeignKey(
        "locations.AdministrativeRegion",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="assigned_users",
    )
    assigned_branch = models.ForeignKey(
        "organizations.CompanyBranch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="assigned_users",
    )
    preferred_language = models.CharField(
        max_length=8,
        choices=LanguageChoice.choices,
        default=LanguageChoice.ENGLISH,
    )
    profile_picture = models.FileField(upload_to="profile_pictures/", null=True, blank=True)
    email_verified = models.BooleanField(default=False, db_index=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    google_sub = models.CharField(max_length=128, null=True, blank=True, unique=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    is_staff = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name", "phone_number"]

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["company", "role"]),
        ]

    def save(self, *args, **kwargs):
        if self.phone_number:
            self.phone_number = normalize_ethiopian_phone(self.phone_number)
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    @property
    def is_super_admin(self) -> bool:
        return self.is_superuser or self.role == UserRole.SUPER_ADMIN

    def __str__(self) -> str:
        return f"{self.full_name} <{self.email}> ({self.role})"


class UserAuthToken(models.Model):
    """Multi-device expiring API token stored strictly as a SHA-256 hash."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="auth_tokens")
    key_hash = models.CharField(max_length=64, unique=True, db_index=True)
    device_label = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(db_index=True)
    is_revoked = models.BooleanField(default=False, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "is_revoked", "expires_at"]),
        ]

    def __str__(self) -> str:
        return f"Token({self.user.email}, label={self.device_label or 'default'}, revoked={self.is_revoked})"


class EmailVerificationCode(models.Model):
    """One-time hashed email verification / password reset OTP and link token."""

    class Purpose(models.TextChoices):
        EMAIL_VERIFY = "EMAIL_VERIFY", _("Email Verification")
        PASSWORD_RESET = "PASSWORD_RESET", _("Password Reset")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="verification_codes")
    purpose = models.CharField(max_length=24, choices=Purpose.choices, db_index=True)
    code_hash = models.CharField(max_length=64, db_index=True)
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "purpose", "used_at"]),
        ]

    def __str__(self) -> str:
        return f"EmailCode({self.user.email}, {self.purpose}, used={self.used_at is not None})"
