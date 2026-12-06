"""Django settings for the fuel route API.

Every setting that matters at runtime can be overridden with an environment
variable, so the same code runs locally, in tests and in production.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "routeplanner",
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
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# Route plans are cached so repeated requests make zero external API calls.
# LocMem works out of the box; point CACHE_URL-style settings at Redis in production.
CACHES = {
    "default": {
        "BACKEND": os.environ.get("CACHE_BACKEND", "django.core.cache.backends.locmem.LocMemCache"),
        "LOCATION": os.environ.get("CACHE_LOCATION", "fuel-route-api"),
        "TIMEOUT": int(os.environ.get("ROUTE_CACHE_SECONDS", 60 * 60 * 24)),
    }
}

AUTH_PASSWORD_VALIDATORS = []

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

# The map page loads OpenStreetMap tiles, whose servers require the page origin in the
# Referer header. Django's default ("same-origin") strips it and the tiles get blocked.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Fuel Route API",
    "DESCRIPTION": (
        "Route between two US locations with the cheapest fuel stops for a vehicle with a "
        "500-mile range at 10 mpg, plus the total fuel cost. One routing API call per new trip; "
        "repeated trips and map views are served from cache with zero external calls."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# ---------------------------------------------------------------------------
# Route planner configuration
# ---------------------------------------------------------------------------
ROUTE_PLANNER = {
    # "osrm" (no API key, default) or "ors" (OpenRouteService, needs ORS_API_KEY).
    "ROUTING_PROVIDER": os.environ.get("ROUTING_PROVIDER", "osrm"),
    "OSRM_BASE_URL": os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org"),
    "ORS_API_KEY": os.environ.get("ORS_API_KEY", ""),
    "ORS_BASE_URL": os.environ.get("ORS_BASE_URL", "https://api.openrouteservice.org"),
    "HTTP_TIMEOUT_SECONDS": float(os.environ.get("ROUTING_TIMEOUT_SECONDS", 20)),
    # Free-text addresses that are not "City, ST" or "lat,lng" can be resolved with
    # Nominatim (one extra call per unresolved location). Off = fully offline geocoding.
    "GEOCODER_FALLBACK": os.environ.get("GEOCODER_FALLBACK", "nominatim"),
    "NOMINATIM_URL": os.environ.get("NOMINATIM_URL", "https://nominatim.openstreetmap.org/search"),
    "USER_AGENT": os.environ.get("ROUTE_PLANNER_USER_AGENT", "fuel-route-api/1.0 (assessment project)"),
    # Vehicle and search defaults (all overridable per request).
    "VEHICLE_RANGE_MILES": 500.0,
    "VEHICLE_MPG": 10.0,
    "CORRIDOR_MILES": float(os.environ.get("CORRIDOR_MILES", 10)),
    "ORIGIN_RADIUS_MILES": float(os.environ.get("ORIGIN_RADIUS_MILES", 25)),
}
