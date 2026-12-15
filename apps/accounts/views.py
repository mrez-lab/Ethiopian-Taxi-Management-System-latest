from __future__ import annotations

import re
import uuid
from pathlib import Path

from django.contrib.auth import logout as django_logout
from rest_framework import permissions, status, views
from rest_framework.authtoken.models import Token
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.serializers import (
    CustomerRegistrationSerializer,
    DriverRegistrationSerializer,
    LoginSerializer,
    UserSerializer,
)


class RegisterCustomerView(views.APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        serializer = CustomerRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        token, _ = Token.objects.get_or_create(user=user)
        return Response(
            {"user": UserSerializer(user, context={"request": request}).data, "token": token.key},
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
        token, _ = Token.objects.get_or_create(user=user)
        return Response(
            {
                "user": UserSerializer(user, context={"request": request}).data,
                "token": token.key,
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
        Token.objects.filter(user=user).delete()
        token = Token.objects.create(user=user)
        return Response({"user": UserSerializer(user, context={"request": request}).data, "token": token.key})


class LogoutView(views.APIView):
    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        if hasattr(request, "_request") and getattr(request._request, "user", None) and request._request.user.is_authenticated:
            django_logout(request._request)
        return Response({"detail": "Logged out."}, status=status.HTTP_200_OK)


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
