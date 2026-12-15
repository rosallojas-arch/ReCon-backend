"""Django settings for a backend bound to the Pi loopback address."""

from .settings import *  # noqa: F403

DEBUG = False
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
# Flask and the gateway reach this service through loopback HTTP.
# Admin access is tunneled over SSH.
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
STATIC_ROOT = BASE_DIR / "staticfiles"  # noqa: F405
MIDDLEWARE = [*MIDDLEWARE[:1], "whitenoise.middleware.WhiteNoiseMiddleware", *MIDDLEWARE[1:]]  # noqa: F405
ROOT_URLCONF = "recon_backend.kiosk_urls"
WHITENOISE_ROOT = BASE_DIR / "staff_static"  # noqa: F405
WHITENOISE_INDEX_FILE = True
