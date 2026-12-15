from __future__ import annotations

import re
import uuid
from pathlib import Path

from django.contrib.auth import logout as django_logout
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import permissions, status, views
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.models import EmailVerificationCode, User, UserAuthToken, UserRole
from apps.accounts.serializers import (
    CustomerRegistrationSerializer,
    DriverRegistrationSerializer,
    LoginSerializer,
    UserSerializer,
)
from apps.accounts.services import (
    confirm_email_verification,
    confirm_password_reset,
    issue_auth_token,
    issue_email_code,
    revoke_user_tokens,
    verify_google_id_token,
)
from apps.accounts.validators import normalize_ethiopian_phone
from apps.audit.services import log_audit_event
from apps.customers.models import CustomerProfile


def _device_label(request) -> str:
    label = str(request.data.get("device_label") or "").strip()
    if label:
        return label[:120]
    ua = (request.META.get("HTTP_USER_AGENT") or "").strip()
    return ua[:120]


class RegisterCustomerView(views.APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        serializer = CustomerRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        issue_email_code(user=user, purpose=EmailVerificationCode.Purpose.EMAIL_VERIFY)
        raw_token, _tok = issue_auth_token(user=user, device_label=_device_label(request))
        return Response(
            {"user": UserSerializer(user, context={"request": request}).data, "token": raw_token},
            status=status.HTTP_201_CREATED,
        )


class RegisterDriverView(views.APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        serializer = DriverRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        issue_email_code(user=user, purpose=EmailVerificationCode.Purpose.EMAIL_VERIFY)
        raw_token, _tok = issue_auth_token(user=user, device_label=_device_label(request))
        return Response(
            {
                "user": UserSerializer(user, context={"request": request}).data,
                "token": raw_token,
                "approval_status": user.driver_profile.approval_status,
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(views.APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        raw_token, _tok = issue_auth_token(user=user, device_label=_device_label(request))
        return Response({"user": UserSerializer(user, context={"request": request}).data, "token": raw_token})


class LogoutView(views.APIView):
    def post(self, request):
        all_devices = bool(request.data.get("all_devices", False))
        current_tok = request.auth if isinstance(request.auth, UserAuthToken) else None
        revoke_user_tokens(user=request.user, current_token=current_tok, all_devices=all_devices)
        if (
            hasattr(request, "_request")
            and getattr(request._request, "user", None)
            and request._request.user.is_authenticated
        ):
            django_logout(request._request)
        return Response({"detail": "Logged out."}, status=status.HTTP_200_OK)


class AuthSessionListView(views.APIView):
    """List active multi-device tokens for the current user (secrets never returned)."""

    def get(self, request):
        current_id = request.auth.id if isinstance(request.auth, UserAuthToken) else None
        now = timezone.now()
        tokens = UserAuthToken.objects.filter(
            user=request.user, is_revoked=False, expires_at__gt=now
        ).order_by("-created_at")
        results = [
            {
                "id": str(t.id),
                "device_label": t.device_label or "Unknown device",
                "created_at": t.created_at,
                "last_used_at": t.last_used_at,
                "expires_at": t.expires_at,
                "is_current": t.id == current_id,
            }
            for t in tokens
        ]
        return Response({"results": results})


class AuthSessionRevokeView(views.APIView):
    """Revoke one active device token belonging to the current user."""

    def delete(self, request, pk):
        updated = UserAuthToken.objects.filter(id=pk, user=request.user, is_revoked=False).update(is_revoked=True)
        if not updated:
            return Response({"detail": "Session not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"detail": "Session revoked."}, status=status.HTTP_200_OK)


class RequestEmailVerificationView(views.APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        email = str(request.data.get("email") or "").strip().lower()
        if not email:
            return Response({"detail": "email is required."}, status=status.HTTP_400_BAD_REQUEST)
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user and not user.email_verified:
            issue_email_code(user=user, purpose=EmailVerificationCode.Purpose.EMAIL_VERIFY)
        # Always return generic 200 to prevent account enumeration
        return Response({"detail": "If the account exists and is unverified, a verification code has been sent."})


class ConfirmEmailVerificationView(views.APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        try:
            user = confirm_email_verification(
                email=request.data.get("email"),
                code=request.data.get("code"),
                token=request.data.get("token"),
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"detail": "Email verified successfully.", "user": UserSerializer(user, context={"request": request}).data}
        )


class RequestPasswordResetView(views.APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        email = str(request.data.get("email") or "").strip().lower()
        if not email:
            return Response({"detail": "email is required."}, status=status.HTTP_400_BAD_REQUEST)
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            issue_email_code(user=user, purpose=EmailVerificationCode.Purpose.PASSWORD_RESET)
        return Response({"detail": "If an account exists for that email, a password reset code has been sent."})


class ConfirmPasswordResetView(views.APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        new_password = request.data.get("new_password") or ""
        try:
            confirm_password_reset(
                email=request.data.get("email"),
                code=request.data.get("code"),
                token=request.data.get("token"),
                new_password=new_password,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"detail": "Password updated. Please sign in with your new password."})


class GoogleSignInView(views.APIView):
    """Sign in or register a CUSTOMER using a verified Google Sign-In ID token."""

    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        id_token = request.data.get("id_token") or ""
        try:
            claims = verify_google_id_token(id_token)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)

        user = User.objects.filter(google_sub=claims["sub"]).first()
        if user is None:
            user = User.objects.filter(email__iexact=claims["email"]).first()
            if user is not None:
                if user.google_sub and user.google_sub != claims["sub"]:
                    return Response(
                        {"detail": "This email is already linked to a different Google account."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                user.google_sub = claims["sub"]
                user.email_verified = True
                user.email_verified_at = user.email_verified_at or timezone.now()
                user.save(update_fields=["google_sub", "email_verified", "email_verified_at", "updated_at"])
            else:
                raw_phone = str(request.data.get("phone_number") or "").strip()
                if not raw_phone:
                    return Response(
                        {
                            "needs_phone": True,
                            "email": claims["email"],
                            "full_name": claims["full_name"],
                            "detail": "Please provide an Ethiopian phone number (+251...) to finish creating your account.",
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                try:
                    phone = normalize_ethiopian_phone(raw_phone)
                except DjangoValidationError as exc:
                    return Response({"phone_number": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
                if User.objects.filter(phone_number=phone).exists():
                    return Response(
                        {"phone_number": ["An account with this phone number already exists."]},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                lang = str(request.data.get("preferred_language") or "en")
                if lang not in ("en", "am"):
                    lang = "en"
                try:
                    with transaction.atomic():
                        user = User(
                            email=claims["email"],
                            phone_number=phone,
                            full_name=claims["full_name"],
                            role=UserRole.CUSTOMER,
                            preferred_language=lang,
                            email_verified=True,
                            email_verified_at=timezone.now(),
                            google_sub=claims["sub"],
                        )
                        user.set_unusable_password()
                        user.full_clean()
                        user.save()
                        CustomerProfile.objects.create(user=user)
                        log_audit_event(
                            action="GOOGLE_ACCOUNT_CREATED",
                            target_model="accounts.User",
                            target_id=user.id,
                            actor=user,
                            after_data={"email": user.email, "email_verified": True},
                        )
                except IntegrityError:
                    return Response(
                        {"detail": "An account with this email or phone number already exists."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        if not user.is_active:
            return Response({"detail": "This account is inactive."}, status=status.HTTP_403_FORBIDDEN)
        raw_token, _tok = issue_auth_token(user=user, device_label=_device_label(request) or "Google Sign-In")
        return Response({"user": UserSerializer(user, context={"request": request}).data, "token": raw_token})


ALLOWED_PROFILE_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".heic", ".heif", ".jfif"}
ALLOWED_IMAGE_CONTENT_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/gif",
    "image/bmp",
    "image/x-ms-bmp",
    "image/heic",
    "image/heif",
}
MAX_PROFILE_IMAGE_BYTES = 5 * 1024 * 1024


def _has_valid_image_signature(head: bytes, ext: str) -> bool:
    if ext == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in {".jpg", ".jpeg", ".jfif"}:
        return head.startswith(b"\xff\xd8\xff")
    if ext == ".gif":
        return head.startswith((b"GIF87a", b"GIF89a"))
    if ext == ".webp":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext == ".bmp":
        return head.startswith(b"BM")
    if ext in {".heic", ".heif"}:
        return len(head) >= 12 and head[4:8] == b"ftyp"
    return False


class MeView(views.APIView):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        return Response(UserSerializer(request.user, context={"request": request}).data)

    def patch(self, request):
        return self._update_profile(request)

    def post(self, request):
        return self._update_profile(request)

    def _update_profile(self, request):
        user = request.user
        old_picture = user.profile_picture.name if user.profile_picture else None
        if "profile_picture" in request.FILES:
            upload = request.FILES["profile_picture"]
            raw_path = Path(upload.name)
            ext = raw_path.suffix.lower()
            content_type = (getattr(upload, "content_type", "") or "").split(";", 1)[0].strip().lower()
            if ext not in ALLOWED_PROFILE_IMAGE_EXTS or (content_type and content_type not in ALLOWED_IMAGE_CONTENT_TYPES):
                return Response(
                    {"detail": "Please upload a valid image file (JPG, PNG, WEBP, or GIF)."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if upload.size > MAX_PROFILE_IMAGE_BYTES:
                return Response(
                    {"detail": "Profile picture must be 5 MB or smaller."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            head = upload.read(16)
            upload.seek(0)
            if not _has_valid_image_signature(head, ext):
                return Response(
                    {"detail": "Please upload a valid image file (JPG, PNG, WEBP, or GIF)."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            safe_stem = re.sub(r"[^a-zA-Z0-9_-]", "", raw_path.stem)[:32] or "avatar"
            upload.name = f"{safe_stem}_{uuid.uuid4().hex[:8]}{ext}"
            user.profile_picture = upload
        if "full_name" in request.data:
            name = str(request.data["full_name"]).strip()
            if not name or len(name) > 150:
                return Response(
                    {"full_name": ["Full name must be between 1 and 150 characters."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user.full_name = name
        if "preferred_language" in request.data:
            lang = str(request.data["preferred_language"]).strip()
            if lang not in ("en", "am"):
                return Response(
                    {"preferred_language": ["Preferred language must be 'en' or 'am'."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user.preferred_language = lang
        user.save()
        if "profile_picture" in request.FILES and old_picture and old_picture != user.profile_picture.name:
            user.profile_picture.storage.delete(old_picture)
        return Response(UserSerializer(user, context={"request": request}).data)
