"""URLs for the Pi's SSH-only staff site and local kiosk services."""

from django.urls import include, path

from accounts.views import staff_session
from .urls import router, urlpatterns as service_urls

urlpatterns = [
    *service_urls,
    path("RECon/api/staff-session/", staff_session, name="spa-staff-session"),
    path("RECon/api/", include((router.urls, "staff-spa"), namespace="staff-spa")),
]
