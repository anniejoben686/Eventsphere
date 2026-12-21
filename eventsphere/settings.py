import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError("Set DJANGO_SECRET_KEY in the environment or .env file.")

DEBUG = os.getenv("DJANGO_DEBUG", "False").lower() == "true"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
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
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "accounts",
    "institutions",
    "admin_panel",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "eventsphere.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "eventsphere.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("DB_NAME", "eventsphere"),
        "USER": os.getenv("DB_USER", "postgres"),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "5432"),
    }
}

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.ScopedRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "invitation_validation": os.getenv(
            "INVITATION_VALIDATION_RATE",
            "10/hour",
        ),
        "invitation_acceptance": os.getenv(
            "INVITATION_ACCEPTANCE_RATE",
            "5/hour",
        ),
    },
}

EMAIL_BACKEND_ENV = os.getenv("EMAIL_BACKEND", "").strip()
CONSOLE_EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
SMTP_EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_BACKEND = EMAIL_BACKEND_ENV or CONSOLE_EMAIL_BACKEND
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT") or "587")
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() == "true"
EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL", "False").lower() == "true"
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "webmaster@localhost")

if not DEBUG:
    if not EMAIL_BACKEND_ENV:
        raise ImproperlyConfigured(
            "Set EMAIL_BACKEND explicitly when DJANGO_DEBUG=False."
        )
    if EMAIL_BACKEND == CONSOLE_EMAIL_BACKEND:
        raise ImproperlyConfigured(
            "The console email backend is only allowed when DJANGO_DEBUG=True."
        )
    if not os.getenv("DEFAULT_FROM_EMAIL", "").strip():
        raise ImproperlyConfigured(
            "Set DEFAULT_FROM_EMAIL when DJANGO_DEBUG=False."
        )
    if EMAIL_BACKEND == SMTP_EMAIL_BACKEND:
        required_smtp_settings = (
            "EMAIL_HOST",
            "EMAIL_PORT",
            "EMAIL_HOST_USER",
            "EMAIL_HOST_PASSWORD",
        )
        missing_smtp_settings = [
            setting
            for setting in required_smtp_settings
            if not os.getenv(setting, "").strip()
        ]
        if missing_smtp_settings:
            raise ImproperlyConfigured(
                "Set the following SMTP settings when DJANGO_DEBUG=False: "
                + ", ".join(missing_smtp_settings)
                + "."
            )
        if EMAIL_USE_TLS == EMAIL_USE_SSL:
            raise ImproperlyConfigured(
                "Enable exactly one of EMAIL_USE_TLS or EMAIL_USE_SSL "
                "for production SMTP."
            )

COORDINATOR_INVITE_EXPIRY_HOURS = int(
    os.getenv("COORDINATOR_INVITE_EXPIRY_HOURS", "72")
)
COORDINATOR_INVITE_BASE_URL = os.getenv(
    "COORDINATOR_INVITE_BASE_URL",
    "http://127.0.0.1:8000",
).rstrip("/")

SIMPLE_JWT = {
    "AUTH_HEADER_TYPES": ("Bearer",),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "EventSphere API",
    "DESCRIPTION": (
        "EventSphere authentication, institution registration, and "
        "institution/platform administration APIs."
    ),
    "VERSION": "2.0.0",
    "ENUM_NAME_OVERRIDES": {
        "InstitutionApprovalStatusEnum": [
            ("PENDING", "Pending"),
            ("APPROVED", "Approved"),
            ("REJECTED", "Rejected"),
            ("SUSPENDED", "Suspended"),
        ],
        "InstitutionMembershipStatusEnum": [
            ("PENDING", "Pending"),
            ("ACTIVE", "Active"),
            ("SUSPENDED", "Suspended"),
        ],
    },
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
