from django.contrib import admin
from django.urls import path, include
from rest_framework.routers import DefaultRouter

from accounts.views import staff_session
from bins.views import BinViewSet
from deposits.portal import guest_reservation
from deposits.views import DepositViewSet
from wifi_sessions.portal import gateway_leases, guest_sessions
from wifi_sessions.views import WiFiSessionViewSet
from system_settings.views import SystemSettingViewSet


router = DefaultRouter()

router.register(
    r'bins',
    BinViewSet,
    basename='bin'
)

router.register(
    r'deposits',
    DepositViewSet,
    basename='deposit'
)

router.register(
    r'wifi-sessions',
    WiFiSessionViewSet,
    basename='wifi-session'
)

router.register(
    r'settings',
    SystemSettingViewSet,
    basename='system-setting'
)


urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/staff-session/', staff_session, name='staff-session'),
    path('api/portal/sessions/', guest_sessions, name='guest-sessions'),
    path('api/gateway/leases/', gateway_leases, name='gateway-leases'),
    path('api/portal/reservation/', guest_reservation, name='guest-reservation'),

    path(
        'api/',
        include(router.urls)
    ),
]
