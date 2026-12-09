"""Django settings for the ops-desk core.

Infrastructure values and secrets come from environment variables. `compose.yaml` sets them
for local development, and the deployment sets them in production.
"""

from __future__ import annotations

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from ops_desk.core_url import browser_origin

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = os.environ.get("DJANGO_DEBUG", "false").lower() == "true"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    # Must come before any app that defines jobs. See ops_desk/jobs.py.
    "procrastinate.contrib.django",
    "ops_desk",
    "ops_desk.tenancy",
    "ops_desk.audit",
    "ops_desk.settings_store",
    # Holds only the migrations that built the case tables of release 0.1.0. Other apps'
    # migrations depend on them, so the app stays installed (ADR 0024).
    "ops_desk.cases",
    "ops_desk.tickets",
    "ops_desk.alerts",
    "ops_desk.runners",
    "ops_desk.evidence",
    "ops_desk.agents",
    "ops_desk.runbooks",
    "ops_desk.messaging",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Every view needs login unless it opts out with `login_not_required`.
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "ops_desk.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "NAME": os.environ.get("POSTGRES_DB", "ops_desk"),
        "USER": os.environ.get("POSTGRES_USER", "ops_desk"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
    }
}

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "audit"
LOGOUT_REDIRECT_URL = "login"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# The pin file fixes settings by key (ops_desk/settings_store/pins.py). Unset means no pins.
SETTINGS_PIN_FILE = os.environ.get("OPS_DESK_PIN_FILE") or None

# The Telegram bot (ops_desk/messaging/telegram.py). Leave it unset to turn messaging off.
# The token is a secret: the deployment sets it, and nothing logs it. Each environment names
# its own supergroup in the `telegram_chat_id` setting (ADR 0015).
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")

# The core's public URL, as people and runners reach it through the reverse proxy. Links the
# core prints or writes start with it, and Django trusts its origin for CSRF. Behind a TLS
# proxy the core sees plain HTTP, so without this a browser's `https` origin fails the check.
CORE_URL = os.environ.get("OPS_DESK_CORE_URL", "http://localhost:8000").rstrip("/")
CSRF_TRUSTED_ORIGINS = [browser_origin(CORE_URL)]
# Browsers reach the core at CORE_URL, so the cookies are HTTPS-only exactly when it is HTTPS.
# The core itself may see plain HTTP from the proxy, so its own scheme cannot decide this.
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = CORE_URL.startswith("https://")

# Agent sessions (ops_desk/agents/). The worker starts headless Claude Code, which reaches the
# core's MCP endpoint at CORE_INTERNAL_URL: inside Compose that is `http://core:8000`, not the
# public URL. Each environment's Anthropic API key comes from its own
# `ANTHROPIC_API_KEY_<ORGANIZATION>__<ENVIRONMENT>` variable, read when a session starts
# (ops_desk/agents/api_keys.py, ADR 0022). The keys are secrets: the deployment sets them,
# and nothing logs them.
CORE_INTERNAL_URL = (os.environ.get("OPS_DESK_INTERNAL_URL") or CORE_URL).rstrip("/")
CLAUDE_CODE_BINARY = os.environ.get("CLAUDE_CODE_BINARY", "claude")

# Agent sessions that may run at once in the whole deployment, across every environment
# (issue #12, ADR 0021). A triage that finds every slot taken waits for one to free.
MAX_CONCURRENT_AGENT_SESSIONS = int(os.environ.get("OPS_DESK_MAX_CONCURRENT_AGENT_SESSIONS", "2"))
if MAX_CONCURRENT_AGENT_SESSIONS < 1:
    raise ImproperlyConfigured("OPS_DESK_MAX_CONCURRENT_AGENT_SESSIONS must be at least 1")

# The email fallback (ops_desk/messaging/email_fallback.py): when the chat app cannot be
# reached, notifications that would ring the operator go to FALLBACK_EMAIL_TO through SMTP.
# Leave FALLBACK_EMAIL_TO empty to turn the fallback off. The SMTP password is a secret.
EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "true").lower() == "true"
EMAIL_TIMEOUT = 30
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "ops-desk@localhost")
FALLBACK_EMAIL_TO = [
    address.strip()
    for address in os.environ.get("FALLBACK_EMAIL_TO", "").split(",")
    if address.strip()
]

# The bearer token Prometheus sends to scrape `/metrics/` (ops_desk/metrics.py). A secret.
# Leave it unset to turn the endpoint off.
METRICS_TOKEN = os.environ.get("METRICS_TOKEN", "")

# Procrastinate finds jobs in a module with this name in each installed app.
# Every job lives in ops_desk/jobs.py (ADR 0006).
PROCRASTINATE_AUTODISCOVER_MODULE_NAME = "jobs"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s"},
    },
    "handlers": {
        "stderr": {"class": "logging.StreamHandler", "formatter": "standard"},
    },
    "root": {"handlers": ["stderr"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
    # Procrastinate logs one INFO line per periodic task each time Django starts. In a setup
    # command those lines bury the command's own output, so these two loggers keep only
    # warnings and errors. The worker's job lines come from other Procrastinate loggers.
    "loggers": {
        "procrastinate.periodic": {"level": "WARNING"},
        "procrastinate.blueprints": {"level": "WARNING"},
    },
}
