"""Django settings; deployment values come from .env (see .env.example)."""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/6.1/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")

# SECURITY WARNING: don't run with debug turned on in production!
def env_bool(name, default=False):
    value = os.getenv(name, "").strip().lower()
    return value in ("true", "1", "yes", "on") if value else default


# Production by default; local development sets DJANGO_DEBUG=true in .env.
DEBUG = env_bool("DJANGO_DEBUG")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is required when DEBUG is false.")
    # Development only: a fresh key per start, so sessions reset when the server restarts.
    SECRET_KEY = get_random_secret_key()

ALLOWED_HOSTS = [host.strip() for host in os.getenv(
    "DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]"
).split(",") if host.strip()]

# External mount path when a reverse proxy strips the prefix before forwarding.
FORCE_SCRIPT_NAME = os.getenv("FORCE_SCRIPT_NAME") or None

# Site served over HTTPS (IIS terminates TLS, Waitress runs with --url-scheme=https).
DJANGO_HTTPS = env_bool("DJANGO_HTTPS")
SESSION_COOKIE_SECURE = DJANGO_HTTPS
CSRF_COOKIE_SECURE = DJANGO_HTTPS
SECURE_SSL_REDIRECT = DJANGO_HTTPS and env_bool("DJANGO_SSL_REDIRECT", True)
try:
    SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_HSTS_SECONDS") or 3600) if DJANGO_HTTPS else 0
except ValueError:
    raise ImproperlyConfigured("DJANGO_HSTS_SECONDS must be an integer.") from None
if SECURE_HSTS_SECONDS < 0:
    raise ImproperlyConfigured("DJANGO_HSTS_SECONDS must not be negative.")

# Sign-ins end when the browser closes and after DJANGO_SESSION_HOURS (default 8, one working day).
try:
    SESSION_COOKIE_AGE = int(float(os.getenv("DJANGO_SESSION_HOURS") or 8) * 3600)
except ValueError:
    raise ImproperlyConfigured("DJANGO_SESSION_HOURS must be a number.") from None
if SESSION_COOKIE_AGE <= 0:
    raise ImproperlyConfigured("DJANGO_SESSION_HOURS must be positive.")
SESSION_EXPIRE_AT_BROWSER_CLOSE = env_bool("DJANGO_SESSION_EXPIRE_AT_BROWSER_CLOSE", True)


# Whole site behind AD sign-in (curves, history records and coil files included).
# Off by default: the site is meant for the intranet; turn it on when it is reachable from outside.
REQUIRE_LOGIN = env_bool("DJANGO_REQUIRE_LOGIN")


# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.accounts.apps.AccountsConfig",
    "apps.main.apps.MainConfig",
    "apps.ICmanage.apps.ICManageConfig",
    "apps.history.apps.HistoryConfig",
    "apps.prediction.apps.PredictionConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "config.middleware.RelativeRedirectMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    *(["django.contrib.auth.middleware.LoginRequiredMiddleware"] if REQUIRE_LOGIN else []),
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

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
                "config.context_processors.asset_version",
                "apps.accounts.permissions.context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
# Tests seed the former built-in IC settings themselves (see config/test_runner.py).
TEST_RUNNER = "config.test_runner.SeededICRunner"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "main:index"
LOGOUT_REDIRECT_URL = "main:index"


def env_list(name):
    return [item.strip().lower() for item in os.getenv(name, "").split(",") if item.strip()]


# Sign-in is only through the AD account verification API (apps/accounts/ad.py). Any AD account the API
# accepts becomes a platform user who can use every feature. Test environments point AD_AUTH_URL at the
# drop-in test service (tools/ad_auth); production points it at the company AD API. Nothing else changes.
AD_AUTH_URL = os.getenv("AD_AUTH_URL", "").strip()
# Basic auth account of the API itself (not a user's AD account).
AD_AUTH_API_USER = os.getenv("AD_AUTH_API_USER", "").strip()
AD_AUTH_API_PASSWORD = os.getenv("AD_AUTH_API_PASSWORD", "")
try:
    AD_AUTH_TIMEOUT = float(os.getenv("AD_AUTH_TIMEOUT") or 10)
    AD_LOGIN_MAX_FAILURES = int(os.getenv("AD_LOGIN_MAX_FAILURES") or 5)
    AD_LOGIN_LOCK_SECONDS = int(os.getenv("AD_LOGIN_LOCK_SECONDS") or 900)
except ValueError:
    raise ImproperlyConfigured("AD_AUTH_TIMEOUT, AD_LOGIN_MAX_FAILURES and AD_LOGIN_LOCK_SECONDS must be numbers.") from None
# TLS check of the AD API: blank = verify with the system CA store, a file path = that CA bundle
# (internal CA), false = no check (test only).
_ad_verify = os.getenv("AD_AUTH_VERIFY", "").strip()
AD_AUTH_VERIFY = (True if not _ad_verify or _ad_verify.lower() in ("true", "1", "yes", "on")
                  else False if _ad_verify.lower() in ("false", "0", "no", "off") else _ad_verify)


# Database
# https://docs.djangoproject.com/en/6.1/ref/settings/#databases

# MariaDB (DB_ENGINE=mysql, the default). DB_ENGINE=mssql is still accepted but needs mssql-django installed.
DB_ENGINE = os.getenv("DB_ENGINE", "mysql").strip().lower() or "mysql"
DATABASES = {
    "default": {
        "NAME": os.getenv("DB_NAME"),
        "USER": os.getenv("DB_USER"),
        "PASSWORD": os.getenv("DB_PASSWORD"),
        "HOST": os.getenv("DB_HOST"),
        "PORT": os.getenv("DB_PORT"),
    }
}
if DB_ENGINE == "mssql":
    # ODBC Driver 18 encrypts by default; trust a self-signed certificate only when told to.
    encrypt = env_bool("DB_ENCRYPT", True)
    trust = env_bool("DB_TRUST_SERVER_CERTIFICATE")
    mssql_options = {
        "driver": os.getenv("DB_ODBC_DRIVER") or "ODBC Driver 18 for SQL Server",
        "extra_params": f"Encrypt={'yes' if encrypt else 'no'};TrustServerCertificate={'yes' if trust else 'no'}",
    }
    if os.getenv("DB_PYTHON_DRIVER"):
        mssql_options["python_driver"] = os.getenv("DB_PYTHON_DRIVER").strip()
    DATABASES["default"].update(ENGINE="mssql", OPTIONS=mssql_options)
elif DB_ENGINE == "mysql":
    DATABASES["default"].update(ENGINE="django.db.backends.mysql", OPTIONS={"charset": "utf8mb4"})
else:
    raise ImproperlyConfigured("DB_ENGINE must be mysql or mssql.")

# Accounts sign in only through the AD API and have unusable passwords, so no password validators.


# Internationalization
# https://docs.djangoproject.com/en/6.1/topics/i18n/

LANGUAGE_CODE = "zh-hant"

TIME_ZONE = "Asia/Taipei"
USE_I18N = True
USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.1/howto/static-files/

STATIC_URL = f"{(FORCE_SCRIPT_NAME or '').rstrip('/')}/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# WhiteNoise sends Access-Control-Allow-Origin: * by default; the site never serves its assets cross-origin.
WHITENOISE_ALLOW_ALL_ORIGINS = False


# Email
# https://docs.djangoproject.com/en/6.1/topics/email/#topic-email-configuration

if DEBUG:
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.console.EmailBackend",
        },
    }


# Audit log: IC import / edit / delete (who, when, which record).
# Written to DJANGO_AUDIT_LOG_FILE (default logs/audit.log beside manage.py), rotated at 5 MB, 10 files kept.
AUDIT_LOG_FILE = Path(os.getenv("DJANGO_AUDIT_LOG_FILE") or BASE_DIR / "logs" / "audit.log")
AUDIT_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"audit": {"format": "%(asctime)s %(levelname)s %(message)s"}},
    "handlers": {
        "audit_file": {
            "class": "logging.handlers.RotatingFileHandler", "filename": str(AUDIT_LOG_FILE),
            "maxBytes": 5 * 1024 * 1024, "backupCount": 10, "encoding": "utf-8", "delay": True,
            "formatter": "audit",
        },
    },
    "loggers": {"qi.audit": {"handlers": ["audit_file"], "level": "INFO", "propagate": False}},
}
