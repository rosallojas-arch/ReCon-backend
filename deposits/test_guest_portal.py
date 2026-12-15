from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from bins.models import Bin
from system_settings.models import SystemSetting
from wifi_sessions.models import WiFiSession
from .models import Deposit, GuestReservation


class GuestDepositTests(TestCase):
    portal = "/api/portal/reservation/"
    deposits = "/api/deposits/"

    def setUp(self):
        self.bin = Bin.objects.create(bin_code="RECON-TEST-01", location_name="Test kiosk")
        SystemSetting.objects.create(
            tier_one_multiplier=2, tier_two_base_minutes=40,
            tier_two_max_grams=300, maximum_minutes_per_transaction=600,
        )
        user = get_user_model().objects.create_user(username="recon-pi")
        user.user_permissions.add(Permission.objects.get(codename="add_deposit"))
        self.device = APIClient()
        self.device.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=user).key}")
        self.a, self.b = APIClient(), APIClient()
        self.a.credentials(HTTP_X_RECON_GUEST="a" * 32)
        self.b.credentials(HTTP_X_RECON_GUEST="b" * 32)

    def reserve(self, client):
        return client.post(self.portal, {"bin_code": self.bin.bin_code}, format="json")

    def event(self, captured_at=None, weight="5.00", validated=True):
        return {
            "event_id": str(uuid4()), "bin": self.bin.pk, "weight_grams": weight,
            "material_validated": validated,
            "captured_at": (captured_at or timezone.now()).isoformat(),
        }

    def submit(self, payload):
        return self.device.post(self.deposits, payload, format="json")

    def test_two_guests_get_only_their_deposits_and_retries_do_not_duplicate(self):
        self.assertEqual(self.reserve(self.a).status_code, 201)
        self.assertEqual(self.reserve(self.a).status_code, 200)
        self.assertEqual(self.reserve(self.b).status_code, 409)
        first = self.event()
        self.assertEqual(self.submit(first).status_code, 201)
        self.assertEqual(self.submit(first).status_code, 200)
        a_result = self.a.get(self.portal).json()
        self.assertEqual(a_result["deposit"]["minutes_earned"], 10)
        self.assertEqual(self.b.get(self.portal).json()["state"], "idle")
        self.assertEqual(self.reserve(self.b).status_code, 201)
        self.assertEqual(self.submit(self.event(weight="7.50")).status_code, 201)
        self.assertEqual(self.b.get(self.portal).json()["deposit"]["minutes_earned"], 15)
        self.assertEqual(self.a.get(self.portal).json(), a_result)
        self.assertEqual(Deposit.objects.count(), 2)
        self.assertEqual(WiFiSession.objects.filter(status="PAUSED").count(), 2)

    def test_event_observed_before_reservation_is_unclaimed(self):
        event = self.event(timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.reserve(self.a).status_code, 201)
        response = self.submit(event)
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.json()["session"])
        self.assertEqual(response.json()["deposit"]["minutes_earned"], 0)
        self.assertEqual(self.a.get(self.portal).json()["state"], "waiting")

    def test_late_event_returns_to_original_guest_after_expiry(self):
        now = timezone.now()
        self.assertEqual(self.reserve(self.a).status_code, 201)
        GuestReservation.objects.update(started_at=now - timedelta(minutes=2),
                                        expires_at=now - timedelta(seconds=30))
        self.assertEqual(self.a.get(self.portal).json()["state"], "expired")
        self.assertEqual(self.reserve(self.b).status_code, 201)
        self.assertEqual(self.submit(self.event(now - timedelta(minutes=1))).status_code, 201)
        self.assertEqual(self.a.get(self.portal).json()["state"], "completed")
        self.assertEqual(self.b.get(self.portal).json()["state"], "waiting")

    def test_rejected_deposit_releases_tray_without_wifi_session(self):
        self.assertEqual(self.reserve(self.a).status_code, 201)
        response = self.submit(self.event(validated=False))
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.json()["session"])
        self.assertEqual(self.a.get(self.portal).json()["deposit"]["status"], "INVALID")
        self.assertEqual(self.reserve(self.b).status_code, 201)

    def test_existing_bench_client_still_receives_a_session(self):
        event = self.event()
        del event["captured_at"]
        response = self.submit(event)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["session"]["minutes_allocated"], 10)

    def test_guest_cannot_use_device_or_staff_api(self):
        self.assertEqual(self.a.get(self.deposits).status_code, 403)
        self.assertEqual(self.a.post(self.deposits, self.event(), format="json").status_code, 403)
        self.assertEqual(APIClient().get(self.portal).status_code, 400)
