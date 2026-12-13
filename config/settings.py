"""إعدادات منصة الدواء الوطنية (نموذج تجريبي).

تعمل افتراضيًا على SQLite حتى تُشغَّل بأمر واحد. لتشغيلها على PostgreSQL
كما في وثيقة التقنيات، اضبط المتغير POSTGRES_DB (انظر docker-compose.yml).
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "demo-only-not-for-production-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
# رقم نسخة التطبيق (يُضبط عند بناء نسخة الهاتف)
APP_BUILD = os.environ.get("NMDP_BUILD", "")
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,0.0.0.0,testserver").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "rest_framework",
    "rest_framework.authtoken",
    "apps.core",
    "apps.controls.apps.ControlsConfig",
    "apps.registry",
    "apps.workflow",
    "apps.supply",
    "apps.compliance",
    "apps.portal",
    "apps.api",
    "apps.control",
    "apps.docs",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.controls.policy.PortalPolicy",
    "apps.controls.policy.FreshPages",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.control.middleware.AccessMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [Path(os.environ.get("NMDP_TEMPLATES_DIR") or BASE_DIR / "templates")],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.portal.context.portal_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

if os.environ.get("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["POSTGRES_DB"],
            "USER": os.environ.get("POSTGRES_USER", "nmdp"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "nmdp"),
            "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        }
    }
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": os.environ.get("NMDP_DB") or BASE_DIR / "db.sqlite3"}}

AUTH_PASSWORD_VALIDATORS = []

LANGUAGE_CODE = "ar"
TIME_ZONE = "Asia/Aden"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [Path(os.environ.get("NMDP_STATIC_DIR") or BASE_DIR / "static")]
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "portal:login"
LOGIN_REDIRECT_URL = "portal:home"
LOGOUT_REDIRECT_URL = "portal:public"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "EXCEPTION_HANDLER": "apps.api.errors.exception_handler",
}

# قواعد قابلة للإعداد (NFR-14)
NMDP = {
    "MIN_SHELF_LIFE_FRACTION": 2 / 3,  # BR-03
    "REPLY_DEADLINE_DAYS": 30,  # BR-10
    "LICENSE_ALERT_DAYS": [90, 30, 7],  # EST-07
    # من لائحة صناعة وتجارة الأدوية 333/2004
    "PRODUCT_REGISTRATION_YEARS": 5,  # م23
    "COMPANY_REGISTRATION_YEARS": 5,  # م16
    "IMPORTER_REGISTRATION_YEARS": 3,  # م44
    "RENEWAL_WINDOW_DAYS": 60,  # م16 وم23 وم44
    "NOT_MARKETED_CANCEL_YEARS": 2,  # م25
    "MAX_DISTRIBUTORS_PER_GOVERNORATE": 5,  # م51
    # من اللائحة الضبطية للرقابة والتفتيش 3/2014
    "MAX_CLOSURE_DAYS": 3,  # م19
    "COMPLAINT_DECISION_DAYS": 5,  # م17
    "STRATEGIC_STOCK_MONTHS": 3,  # م4
    "INSPECTOR_INCENTIVE_PCT": 10,  # م23
}
