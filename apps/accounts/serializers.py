from __future__ import annotations

from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import serializers

from apps.accounts.models import User, UserRole
from apps.accounts.validators import normalize_ethiopian_phone
from apps.customers.models import CustomerProfile


class UserSerializer(serializers.ModelSerializer):
    profile_picture_url = serializers.SerializerMethodField()
    google_linked = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "phone_number",
            "full_name",
            "role",
            "company",
            "assigned_region",
            "assigned_branch",
            "preferred_language",
            "profile_picture",
            "profile_picture_url",
            "email_verified",
            "email_verified_at",
            "google_linked",
            "is_active",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "role",
            "company",
            "assigned_region",
            "assigned_branch",
            "email_verified",
            "email_verified_at",
            "google_linked",
            "is_active",
            "created_at",
            "profile_picture_url",
        ]

    def get_profile_picture_url(self, obj: User) -> str | None:
        if not obj.profile_picture:
            return None
        return obj.profile_picture.url

    def get_google_linked(self, obj: User) -> bool:
        return bool(obj.google_sub)


class CustomerRegistrationSerializer(serializers.Serializer):
    email = serializers.EmailField()
    phone_number = serializers.CharField(max_length=20)
    full_name = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=10)
    preferred_language = serializers.ChoiceField(choices=User.LanguageChoice.choices, default="en")

    def validate_email(self, value: str) -> str:
        email = value.strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return email

    def validate_phone_number(self, value: str) -> str:
        try:
            phone = normalize_ethiopian_phone(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        if User.objects.filter(phone_number=phone).exists():
            raise serializers.ValidationError("An account with this phone number already exists.")
        return phone

    def validate_password(self, value: str) -> str:
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        return value

    def create(self, validated_data):
        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    email=validated_data["email"],
                    phone_number=validated_data["phone_number"],
                    full_name=validated_data["full_name"].strip(),
                    password=validated_data["password"],
                    role=UserRole.CUSTOMER,
                    preferred_language=validated_data.get("preferred_language", "en"),
                )
                CustomerProfile.objects.create(user=user)
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {"detail": "An account with this email or phone number already exists."}
            ) from exc
        return user


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        user = authenticate(email=attrs["email"].strip().lower(), password=attrs["password"])
        if not user or not user.is_active:
            raise serializers.ValidationError("Invalid credentials or inactive account.")
        attrs["user"] = user
        return attrs


class DriverRegistrationSerializer(serializers.Serializer):
    email = serializers.EmailField()
    phone_number = serializers.CharField(max_length=20)
    full_name = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=10)
    branch = serializers.UUIDField()
    license_number = serializers.CharField(max_length=64)
    license_expiry_date = serializers.DateField(required=False, allow_null=True)
    preferred_language = serializers.ChoiceField(choices=User.LanguageChoice.choices, default="en")

    def validate_email(self, value: str) -> str:
        email = value.strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return email

    def validate_phone_number(self, value: str) -> str:
        try:
            phone = normalize_ethiopian_phone(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        if User.objects.filter(phone_number=phone).exists():
            raise serializers.ValidationError("An account with this phone number already exists.")
        return phone

    def validate_password(self, value: str) -> str:
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        return value

    def validate_license_expiry_date(self, value):
        if value is not None and value < timezone.localdate():
            raise serializers.ValidationError("Driver license expiry date cannot be in the past.")
        return value

    def validate(self, attrs):
        from apps.drivers.models import DriverProfile
        from apps.organizations.models import CompanyBranch

        branch = CompanyBranch.objects.select_related("company").filter(
            id=attrs["branch"], is_active=True, company__is_active=True
        ).first()
        if not branch:
            raise serializers.ValidationError({"branch": "Please select an active taxi company branch."})
        license_no = attrs["license_number"].strip()
        if not license_no:
            raise serializers.ValidationError({"license_number": "Driver license number is required."})
        if DriverProfile.objects.filter(company=branch.company, license_number__iexact=license_no).exists():
            raise serializers.ValidationError(
                {"license_number": "This license number is already registered with the selected company."}
            )
        attrs["branch_obj"] = branch
        attrs["license_number"] = license_no
        return attrs

    def create(self, validated_data):
        from apps.audit.services import log_audit_event
        from apps.drivers.models import DriverProfile

        branch = validated_data["branch_obj"]
        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    email=validated_data["email"],
                    phone_number=validated_data["phone_number"],
                    full_name=validated_data["full_name"].strip(),
                    password=validated_data["password"],
                    role=UserRole.DRIVER,
                    company=branch.company,
                    assigned_branch=branch,
                    preferred_language=validated_data.get("preferred_language", "en"),
                )
                profile = DriverProfile.objects.create(
                    user=user,
                    company=branch.company,
                    branch=branch,
                    license_number=validated_data["license_number"],
                    license_expiry_date=validated_data.get("license_expiry_date"),
                    approval_status=DriverProfile.ApprovalStatus.PENDING,
                    operational_status=DriverProfile.OperationalStatus.OFFLINE,
                )
                log_audit_event(
                    action="DRIVER_REGISTERED",
                    target_model="drivers.DriverProfile",
                    target_id=profile.id,
                    actor=user,
                    company=branch.company,
                    after_data={
                        "email": user.email,
                        "license_number": profile.license_number,
                        "approval_status": profile.approval_status,
                    },
                )
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {"detail": "Email, phone number, or license number is already registered."}
            ) from exc
        return user
