"""Ethiopian phone number validation and normalization utilities."""
from __future__ import annotations

import re

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

# Accepts +2519XXXXXXXX, +2517XXXXXXXX, 09XXXXXXXX, 07XXXXXXXX (with optional spaces/dashes)
ETHIOPIAN_PHONE_REGEX = re.compile(r"^(?:\+251|251|0)(?:9|7)\d{8}$")


def normalize_ethiopian_phone(value: str) -> str:
    """Normalize valid Ethiopian mobile numbers to E.164 (+251XXXXXXXXX)."""
    cleaned = re.sub(r"[\s\-()]+", "", value.strip())
    if not ETHIOPIAN_PHONE_REGEX.match(cleaned):
        raise ValidationError(
            _(
                "Enter a valid Ethiopian phone number (e.g. +251911223344, "
                "+251711223344, 0911223344, or 0711223344)."
            )
        )
    if cleaned.startswith("0"):
        return "+251" + cleaned[1:]
    if cleaned.startswith("251"):
        return "+" + cleaned
    return cleaned


def validate_ethiopian_phone(value: str) -> None:
    """Django field validator for Ethiopian phone numbers."""
    if not value:
        return
    normalize_ethiopian_phone(value)
