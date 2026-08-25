"""Shared Django settings. All environment-specific values come from env vars."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parents[2]  # bankcore/
REPO_ROOT = BASE_DIR.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "unsafe-dev-only-change-me")
DEBUG = os.environ.get("DEBUG", "0") in {"1", "true", "True", "yes"}

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        "ALLOWED_HOSTS", "localhost,127.0.0.1,web,nginx,gateway"
    ).split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "corsheaders",
    "apps.common",
    "apps.identity",
    "apps.customers",
    "apps.banking",
    "apps.transactions",
    "apps.payments",
    "apps.ledger",
    "apps.notifications",
    "apps.risk",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.common.middleware.CorrelationIdMiddleware",
    "apps.common.middleware.ApiLogMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
AUTH_USER_MODEL = "identity.User"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [REPO_ROOT / "frontend"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

_mysql = {
    "ENGINE": "django.db.backends.mysql",
    "NAME": os.environ.get("MYSQL_DATABASE", "bankcore"),
    "USER": os.environ.get("MYSQL_USER", "bankcore"),
    "PASSWORD": os.environ.get("MYSQL_PASSWORD", "bankcore"),
    "HOST": os.environ.get("MYSQL_HOST", "127.0.0.1"),
    "PORT": os.environ.get("MYSQL_PORT", "3306"),
    "OPTIONS": {
        "charset": "utf8mb4",
        "init_command": "SET sql_mode='STRICT_TRANS_TABLES', time_zone='+00:00'",
    },
    "CONN_MAX_AGE": 60,
}

DATABASES = {"default": _mysql}

# Mongo is not a Django DATABASES entry. Events only (Phase 9).
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://127.0.0.1:27017")
MONGO_DB = os.environ.get("MONGO_DB", "bankcore_events")
MONGO_TIMEOUT_MS = int(os.environ.get("MONGO_TIMEOUT_MS", "1500"))
MONGO_TTL_API_LOGS_SECONDS = int(os.environ.get("MONGO_TTL_API_LOGS_SECONDS", str(7 * 24 * 3600)))
MONGO_TTL_EVENTS_SECONDS = int(os.environ.get("MONGO_TTL_EVENTS_SECONDS", str(30 * 24 * 3600)))

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "bankcore_cache",
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [REPO_ROOT / "frontend" / "assets"]
STORAGES = {
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "CORS_ALLOWED_ORIGINS", "http://localhost:8080,http://127.0.0.1:8080"
    ).split(",")
    if origin.strip()
]
CORS_ALLOW_CREDENTIALS = False

ACCESS_TOKEN_TTL_SECONDS = int(os.environ.get("ACCESS_TOKEN_TTL_SECONDS", "900"))
REFRESH_TOKEN_TTL_SECONDS = int(os.environ.get("REFRESH_TOKEN_TTL_SECONDS", str(7 * 24 * 3600)))
JWT_SECRET = os.environ.get("JWT_SECRET") or None
AUTH_LOCKOUT_FAILURES = int(os.environ.get("AUTH_LOCKOUT_FAILURES", "5"))
AUTH_LOCKOUT_MINUTES = int(os.environ.get("AUTH_LOCKOUT_MINUTES", "15"))
AUTH_LOGIN_RATE = (int(os.environ.get("AUTH_LOGIN_RATE_LIMIT", "10")), 15 * 60)
AUTH_REGISTER_RATE = (int(os.environ.get("AUTH_REGISTER_RATE_LIMIT", "5")), 3600)
AUTH_MONEY_RATE = (int(os.environ.get("AUTH_MONEY_RATE_LIMIT", "30")), 60)
AUTH_VPA_RATE = (int(os.environ.get("AUTH_VPA_RATE_LIMIT", "20")), 60)
QR_HMAC_SECRET = os.environ.get("QR_HMAC_SECRET") or None
COLLECT_TTL_SECONDS = int(os.environ.get("COLLECT_TTL_SECONDS", str(15 * 60)))
QR_TTL_SECONDS = int(os.environ.get("QR_TTL_SECONDS", str(15 * 60)))
RISK_LARGE_MEDIUM = os.environ.get("RISK_LARGE_MEDIUM", "10000.00")
RISK_LARGE_HIGH = os.environ.get("RISK_LARGE_HIGH", "25000.00")
RISK_VELOCITY_COUNT = int(os.environ.get("RISK_VELOCITY_COUNT", "5"))
RISK_VELOCITY_MINUTES = int(os.environ.get("RISK_VELOCITY_MINUTES", "10"))
RISK_TRANSFER_COUNT = int(os.environ.get("RISK_TRANSFER_COUNT", "8"))
RISK_TRANSFER_HOURS = int(os.environ.get("RISK_TRANSFER_HOURS", "24"))
RISK_FAILED_PAY_COUNT = int(os.environ.get("RISK_FAILED_PAY_COUNT", "3"))
RISK_FAILED_PAY_MINUTES = int(os.environ.get("RISK_FAILED_PAY_MINUTES", "60"))
RISK_AUTH_FAIL_COUNT = int(os.environ.get("RISK_AUTH_FAIL_COUNT", "4"))
RISK_AUTH_FAIL_MINUTES = int(os.environ.get("RISK_AUTH_FAIL_MINUTES", "15"))
RISK_BENEFICIARY_COUNT = int(os.environ.get("RISK_BENEFICIARY_COUNT", "3"))
RISK_BENEFICIARY_MINUTES = int(os.environ.get("RISK_BENEFICIARY_MINUTES", "60"))

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.identity.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "EXCEPTION_HANDLER": "apps.common.exceptions.api_exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.LimitOffsetPager",
    "PAGE_SIZE": 20,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}

SPECTACULAR_SETTINGS = {
    "TITLE": "BankCore Core API",
    "DESCRIPTION": "Educational digital-banking simulation. Not a real bank or UPI network.",
    "VERSION": "v1",
    "SERVE_INCLUDE_SCHEMA": False,
    "SECURITY": [{"bearerAuth": []}],
    "APPEND_COMPONENTS": {
        "securitySchemes": {
            "bearerAuth": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "JWT",
            }
        }
    },
}

BANKCORE_SIMULATION = os.environ.get("BANKCORE_SIMULATION", "true").lower() in {
    "1",
    "true",
    "yes",
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "correlation": {"()": "apps.common.logging.CorrelationIdFilter"},
    },
    "formatters": {
        "json": {"()": "apps.common.logging.JsonFormatter"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["correlation"],
        }
    },
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
    "loggers": {
        "django.request": {"level": "WARNING", "propagate": True},
        "bankcore": {"level": "INFO", "propagate": True},
    },
}

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
# APIs are Bearer-only. Cookie session is for Django Admin only.
