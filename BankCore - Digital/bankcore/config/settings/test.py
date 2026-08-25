from .base import *  # noqa: F403

DEBUG = False
SECRET_KEY = "test-secret-key-not-for-production-32b!"
ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]
AUTH_REGISTER_RATE = (1000, 3600)
AUTH_LOGIN_RATE = (1000, 60)
AUTH_MONEY_RATE = (1000, 60)
AUTH_VPA_RATE = (1000, 60)
MONGO_URI = "mongodb://127.0.0.1:1"
MONGO_DB = "bankcore_events_test"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": str(BASE_DIR / "test.sqlite3"),
        "OPTIONS": {"timeout": 30},
    }
}

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "bankcore-test",
    }
}

STATICFILES_DIRS: list = []
STORAGES = {
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    }
}

LOGGING["handlers"]["console"]["level"] = "CRITICAL"  # noqa: F405
