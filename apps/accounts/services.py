"""Account auth services: multi-device expiring tokens, email OTP/link, password reset, Google Sign-In."""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

import requests
from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import EmailVerificationCode, User, UserAuthToken
from apps.audit.services import log_audit_event

logger = logging.getLogger(__name__)

MAX_OTP_ATTEMPTS = 5
GOOGLE_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
VALID_GOOGLE_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}


def hash_secret(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_auth_token(*, user: User, device_label: str = "") -> tuple[str, UserAuthToken]:
    """Create a new expiring multi-device token and return (raw_key, token_record)."""
    raw_key = f"et_{secrets.token_urlsafe(32)}"
    ttl_hours = max(1, int(getattr(settings, "AUTH_TOKEN_TTL_HOURS", 168)))
    token_obj = UserAuthToken.objects.create(
        user=user,
        key_hash=hash_secret(raw_key),
        device_label=(device_label or "")[:120],
        expires_at=timezone.now() + timedelta(hours=ttl_hours),
    )
    return raw_key, token_obj


def authenticate_raw_token(raw_key: str) -> tuple[User | None, UserAuthToken | None]:
    """Validate a raw API token against UserAuthToken first, then legacy DRF Token."""
    if not raw_key:
        return None, None
    now = timezone.now()
    key_h = hash_secret(raw_key)
    tok = (
        UserAuthToken.objects.select_related("user")
        .filter(key_hash=key_h, is_revoked=False)
        .first()
    )
    if tok is not None:
        if tok.expires_at <= now or not tok.user.is_active:
            return None, None
        if tok.last_used_at is None or (now - tok.last_used_at) > timedelta(minutes=5):
            tok.last_used_at = now
            UserAuthToken.objects.filter(pk=tok.pk).update(last_used_at=now)
        return tok.user, tok

    legacy = Token.objects.select_related("user").filter(key=raw_key).first()
    if legacy and legacy.user.is_active:
        return legacy.user, None
    return None, None


def revoke_user_tokens(*, user: User, current_token: UserAuthToken | None = None, all_devices: bool = False) -> int:
    """Revoke either the current device token or every token for the user."""
    if all_devices or current_token is None:
        count = UserAuthToken.objects.filter(user=user, is_revoked=False).update(is_revoked=True)
        Token.objects.filter(user=user).delete()
        return count
    UserAuthToken.objects.filter(pk=current_token.pk, user=user).update(is_revoked=True)
    return 1


def _send_code_email(*, user: User, purpose: str, otp_code: str, raw_link_token: str) -> bool:
    ttl_min = int(getattr(settings, "EMAIL_OTP_TTL_MINUTES", 15))
    base_url = getattr(settings, "FRONTEND_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    if purpose == EmailVerificationCode.Purpose.EMAIL_VERIFY:
        subject = "Verify your Ethiopian National Taxi (ETTMS) email"
        link = f"{base_url}/app/?verify_token={raw_link_token}"
        body = (
            f"Hello {user.full_name},\n\n"
            f"Your email verification code is: {otp_code}\n"
            f"This code expires in {ttl_min} minutes.\n\n"
            f"Or open this link to verify:\n{link}\n\n"
            "If you did not create this account, you can safely ignore this email."
        )
    else:
        subject = "Reset your Ethiopian National Taxi (ETTMS) password"
        link = f"{base_url}/app/?reset_token={raw_link_token}"
        body = (
            f"Hello {user.full_name},\n\n"
            f"Your password reset code is: {otp_code}\n"
            f"This code expires in {ttl_min} minutes.\n\n"
            f"Or open this link to reset your password:\n{link}\n\n"
            "If you did not request a password reset, you can safely ignore this email."
        )
    try:
        send_mail(
            subject=subject,
            message=body,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@ettms.local"),
            recipient_list=[user.email],
            fail_silently=False,
        )
        return True
    except Exception as exc:
        logger.warning("Failed sending %s email to %s: %s", purpose, user.email, exc)
        return False


def issue_email_code(*, user: User, purpose: str, send_email: bool = True) -> tuple[str, str, EmailVerificationCode]:
    """Create a fresh hashed 6-digit OTP + link token for email verification or password reset."""
    with transaction.atomic():
        now = timezone.now()
        ttl_min = max(1, int(getattr(settings, "EMAIL_OTP_TTL_MINUTES", 15)))
        EmailVerificationCode.objects.filter(user=user, purpose=purpose, used_at__isnull=True).update(used_at=now)

        otp_code = f"{secrets.randbelow(1_000_000):06d}"
        raw_link_token = secrets.token_urlsafe(32)
        record = EmailVerificationCode.objects.create(
            user=user,
            purpose=purpose,
            code_hash=hash_secret(otp_code),
            token_hash=hash_secret(raw_link_token),
            expires_at=now + timedelta(minutes=ttl_min),
        )
    if send_email:
        _send_code_email(user=user, purpose=purpose, otp_code=otp_code, raw_link_token=raw_link_token)
    return otp_code, raw_link_token, record


def _consume_email_code(
    *,
    purpose: str,
    email: str | None = None,
    code: str | None = None,
    token: str | None = None,
) -> User:
    now = timezone.now()
    if token:
        record = (
            EmailVerificationCode.objects.select_for_update()
            .select_related("user")
            .filter(token_hash=hash_secret(token.strip()), purpose=purpose, used_at__isnull=True)
            .first()
        )
        if not record or record.expires_at <= now:
            raise ValidationError("Verification/reset link is invalid or has expired.")
        record.used_at = now
        record.save(update_fields=["used_at"])
        return record.user

    if not email or not code:
        raise ValidationError("Provide either token or both email and 6-digit code.")
    user = User.objects.filter(email__iexact=email.strip().lower(), is_active=True).first()
    if not user:
        raise ValidationError("Invalid or expired verification code.")
    record = (
        EmailVerificationCode.objects.select_for_update()
        .filter(user=user, purpose=purpose, used_at__isnull=True)
        .order_by("-created_at")
        .first()
    )
    if not record or record.expires_at <= now:
        raise ValidationError("Invalid or expired verification code.")
    if record.attempts >= MAX_OTP_ATTEMPTS:
        raise ValidationError("Too many failed attempts. Please request a new code.")
    if not hmac.compare_digest(record.code_hash, hash_secret(str(code).strip())):
        record.attempts += 1
        record.save(update_fields=["attempts"])
        raise ValidationError("Invalid or expired verification code.")
    record.used_at = now
    record.save(update_fields=["used_at"])
    return user


def confirm_email_verification(*, email: str | None = None, code: str | None = None, token: str | None = None) -> User:
    # Commit attempt increment even on failure: handle attempt increment outside rollback if needed.
    record_failed = None
    with transaction.atomic():
        if not token and email and code:
            user_lookup = User.objects.filter(email__iexact=email.strip().lower(), is_active=True).first()
            if user_lookup:
                rec = (
                    EmailVerificationCode.objects.select_for_update()
                    .filter(
                        user=user_lookup,
                        purpose=EmailVerificationCode.Purpose.EMAIL_VERIFY,
                        used_at__isnull=True,
                    )
                    .order_by("-created_at")
                    .first()
                )
                if rec and rec.expires_at > timezone.now() and rec.attempts < MAX_OTP_ATTEMPTS:
                    if not hmac.compare_digest(rec.code_hash, hash_secret(str(code).strip())):
                        record_failed = rec.pk
        if record_failed is None:
            user = _consume_email_code(
                purpose=EmailVerificationCode.Purpose.EMAIL_VERIFY,
                email=email,
                code=code,
                token=token,
            )
            user.email_verified = True
            user.email_verified_at = timezone.now()
            user.save(update_fields=["email_verified", "email_verified_at", "updated_at"])
            log_audit_event(
                action="EMAIL_VERIFIED",
                target_model="accounts.User",
                target_id=user.id,
                actor=user,
                company=user.company,
                after_data={"email": user.email, "email_verified": True},
            )
            return user
    EmailVerificationCode.objects.filter(pk=record_failed).update(attempts=models_f_add_one())
    raise ValidationError("Invalid or expired verification code.")


def models_f_add_one():
    from django.db.models import F

    return F("attempts") + 1


def confirm_password_reset(
    *,
    new_password: str,
    email: str | None = None,
    code: str | None = None,
    token: str | None = None,
) -> User:
    if not new_password or len(new_password) < 10:
        raise ValidationError("New password must be at least 10 characters long.")
    record_failed = None
    with transaction.atomic():
        if not token and email and code:
            user_lookup = User.objects.filter(email__iexact=email.strip().lower(), is_active=True).first()
            if user_lookup:
                rec = (
                    EmailVerificationCode.objects.select_for_update()
                    .filter(
                        user=user_lookup,
                        purpose=EmailVerificationCode.Purpose.PASSWORD_RESET,
                        used_at__isnull=True,
                    )
                    .order_by("-created_at")
                    .first()
                )
                if rec and rec.expires_at > timezone.now() and rec.attempts < MAX_OTP_ATTEMPTS:
                    if not hmac.compare_digest(rec.code_hash, hash_secret(str(code).strip())):
                        record_failed = rec.pk
        if record_failed is None:
            user = _consume_email_code(
                purpose=EmailVerificationCode.Purpose.PASSWORD_RESET,
                email=email,
                code=code,
                token=token,
            )
            validate_password(new_password, user=user)
            user.set_password(new_password)
            user.save(update_fields=["password", "updated_at"])
            revoke_user_tokens(user=user, all_devices=True)
            log_audit_event(
                action="PASSWORD_RESET_COMPLETED",
                target_model="accounts.User",
                target_id=user.id,
                actor=user,
                company=user.company,
                after_data={"email": user.email, "tokens_revoked": True},
            )
            return user
    EmailVerificationCode.objects.filter(pk=record_failed).update(attempts=models_f_add_one())
    raise ValidationError("Invalid or expired verification code.")


def verify_google_id_token(id_token: str) -> dict:
    """Verify a Google Sign-In ID token via Google's tokeninfo endpoint."""
    client_id = getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "").strip()
    if not client_id:
        raise ValidationError("Google Sign-In is not configured (GOOGLE_OAUTH_CLIENT_ID missing).")
    if not id_token or not id_token.strip():
        raise ValidationError("id_token is required.")
    try:
        resp = requests.get(GOOGLE_TOKENINFO_URL, params={"id_token": id_token.strip()}, timeout=5.0)
    except requests.RequestException as exc:
        raise ValidationError("Unable to verify Google token right now. Please try again.") from exc
    if resp.status_code != 200:
        raise ValidationError("Invalid Google ID token.")
    data = resp.json()
    if data.get("aud") != client_id:
        raise ValidationError("Google token audience does not match this application.")
    if data.get("iss") not in VALID_GOOGLE_ISSUERS:
        raise ValidationError("Invalid Google token issuer.")
    if str(data.get("email_verified", "")).lower() != "true":
        raise ValidationError("Google account email is not verified.")
    exp_raw = data.get("exp")
    try:
        if not exp_raw or int(exp_raw) <= int(timezone.now().timestamp()):
            raise ValidationError("Google ID token has expired.")
    except (TypeError, ValueError) as exc:
        raise ValidationError("Invalid Google token expiry.") from exc
    if not data.get("email") or not data.get("sub"):
        raise ValidationError("Google token is missing required email/sub claims.")
    return {
        "sub": str(data["sub"]),
        "email": str(data["email"]).strip().lower(),
        "full_name": str(data.get("name") or data["email"].split("@")[0]).strip()[:150],
    }
