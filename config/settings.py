"""
Django settings for Ethiopian National Hybrid Taxi Management System (ETTMS).

Security & compliance note:
- All secrets must be supplied via environment variables (.env in local dev).
- Default database engine is PostgreSQL.
- Default timezone is Africa/Addis_Ababa and currency is ETB.
- Simulated meter and mock payment provider flags are strictly for development/testing.
"""
from __future__ import annotations

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


DEBUG = _env_bool("DJANGO_DEBUG", default=False)
_DEFAULT_DEV_SECRET_KEY = "dev-only-insecure-secret-key-change-before-any-deployment-ettms-2026"
_env_secret_key = os.environ.get("DJANGO_SECRET_KEY", "").strip()
if not DEBUG and (not _env_secret_key or _env_secret_key == _DEFAULT_DEV_SECRET_KEY):
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be set to a strong unique value when DJANGO_DEBUG=False."
    )
SECRET_KEY = _env_secret_key or _DEFAULT_DEV_SECRET_KEY

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "rest_framework",
    "rest_framework.authtoken",
    "django_filters",
    "drf_spectacular",
    "channels",
    # Local domain apps (ordered by dependency)
    "apps.locations",
    "apps.organizations",
    "apps.accounts",
    "apps.customers",
    "apps.drivers",
    "apps.vehicles",
    "apps.pricing",
    "apps.bookings",
    "apps.dispatch",
    "apps.trips",
    "apps.payments",
    "apps.reporting",
    "apps.audit",
]

USE_POSTGIS = _env_bool("USE_POSTGIS", default=False)
if USE_POSTGIS:
    INSTALLED_APPS.insert(6, "django.contrib.gis")

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Database configuration — PostgreSQL by default
DB_ENGINE = os.environ.get(
    "DB_ENGINE",
    "django.contrib.gis.db.backends.postgis" if USE_POSTGIS else "django.db.backends.postgresql",
)

if DB_ENGINE == "django.db.backends.sqlite3":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("DB_NAME", str(BASE_DIR / "db.sqlite3")),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": DB_ENGINE,
            "NAME": os.environ.get("DB_NAME", "ettms_db"),
            "USER": os.environ.get("DB_USER", "ettms_user"),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
            "PORT": os.environ.get("DB_PORT", "5432"),
            "CONN_MAX_AGE": int(os.environ.get("DB_CONN_MAX_AGE", "60")),
        }
    }

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Localization — English default, Amharic ready
LANGUAGE_CODE = os.environ.get("DJANGO_LANGUAGE_CODE", "en")
LANGUAGES = [
    ("en", "English"),
    ("am", "Amharic"),
]
_LOCALE_DIR = BASE_DIR / "locale"
LOCALE_PATHS = [_LOCALE_DIR] if _LOCALE_DIR.exists() else []

TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "Africa/Addis_Ababa")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Operational settings (configurable; verify with Ethiopian authorities before production)
DEFAULT_CURRENCY = os.environ.get("DEFAULT_CURRENCY", "ETB")
DISPATCH_OFFER_TIMEOUT_SECONDS = int(os.environ.get("DISPATCH_OFFER_TIMEOUT_SECONDS", "120"))
RIDE_HAILING_DEFAULT_QUOTE_VALIDITY_MINUTES = int(
    os.environ.get("RIDE_HAILING_DEFAULT_QUOTE_VALIDITY_MINUTES", "15")
)
ENABLE_SIMULATED_METER_DEV_ONLY = _env_bool("ENABLE_SIMULATED_METER_DEV_ONLY", default=DEBUG)
ENABLE_MOCK_PAYMENT_PROVIDER_DEV_ONLY = _env_bool("ENABLE_MOCK_PAYMENT_PROVIDER_DEV_ONLY", default=DEBUG)
SERVE_STATIC_AND_MEDIA = _env_bool("SERVE_STATIC_AND_MEDIA", default=DEBUG)
ALLOW_WS_QUERY_TOKEN = _env_bool("ALLOW_WS_QUERY_TOKEN", default=DEBUG)
DRIVER_LOCATION_MIN_INTERVAL_SECONDS = int(os.environ.get("DRIVER_LOCATION_MIN_INTERVAL_SECONDS", "5"))
FARE_RULE_CACHE_TTL_SECONDS = int(os.environ.get("FARE_RULE_CACHE_TTL_SECONDS", "60"))
ROUTING_CACHE_TTL_SECONDS = int(os.environ.get("ROUTING_CACHE_TTL_SECONDS", "300"))

# Security hardening (controlled via env for HTTPS deployments)
CSRF_COOKIE_SECURE = _env_bool("CSRF_COOKIE_SECURE", default=not DEBUG)
CSRF_COOKIE_SAMESITE = "Lax"
_default_csrf_origins = "http://localhost:8000,http://127.0.0.1:8000" if DEBUG else ""
CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in os.environ.get("CSRF_TRUSTED_ORIGINS", _default_csrf_origins).split(",")
    if o.strip()
]
SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", default=not DEBUG)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SECURE_SSL_REDIRECT = _env_bool("SECURE_SSL_REDIRECT", default=False)
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0" if DEBUG else "31536000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", default=not DEBUG)
SECURE_HSTS_PRELOAD = _env_bool("SECURE_HSTS_PRELOAD", default=False)
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
if _env_bool("USE_X_FORWARDED_PROTO", default=False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# Django REST Framework
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "apps.accounts.authentication.TokenAwareSessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "60/hour",
        "user": "1000/hour",
        "auth": os.environ.get("DRF_AUTH_THROTTLE_RATE", "20/hour"),
        "payments": "60/hour",
        "gps": os.environ.get("DRF_GPS_THROTTLE_RATE", "120/minute"),
    },
    "COERCE_DECIMAL_TO_STRING": True,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Ethiopian National Hybrid Taxi Management System (ETTMS) API",
    "DESCRIPTION": (
        "Multi-company, national hybrid taxi management API supporting meter taxi, "
        "contract taxi, and app-based ride-hailing across Ethiopia (ETB, kilometers, Africa/Addis_Ababa). "
        "Simulated meter and mock payment features are for development/testing only."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "[%(asctime)s] %(levelname)s %(name)s: %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO"),
    },
}

# Real-time WebSocket Channel Layers (Redis in production, InMemory fallback for local/tests)
REDIS_URL = os.environ.get("REDIS_URL", "").strip()
if REDIS_URL:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [REDIS_URL]},
        }
    }
else:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer",
        }
    }

# Routing & Distance Estimation (OSRM / Google Maps / Haversine fallback)
ROUTING_PROVIDER = os.environ.get("ROUTING_PROVIDER", "osrm")
OSRM_BASE_URL = os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org")
GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")
ROUTING_TIMEOUT_SECONDS = float(os.environ.get("ROUTING_TIMEOUT_SECONDS", "5.0"))
ROUTING_ALLOW_HAVERSINE_FALLBACK = _env_bool("ROUTING_ALLOW_HAVERSINE_FALLBACK", default=True)
