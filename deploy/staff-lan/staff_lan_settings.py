"""Kiosk settings when the DITO-side HTTPS staff proxy is installed."""

from os import environ

from .kiosk_settings import *  # noqa: F403

ALLOWED_HOSTS = [*ALLOWED_HOSTS, environ["RECON_STAFF_LAN_HOST"]]  # noqa: F405
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
MIDDLEWARE = [  # noqa: F405
    "recon_backend.staff_lan_cookies.secure_proxy_cookies",
    *MIDDLEWARE,
]
