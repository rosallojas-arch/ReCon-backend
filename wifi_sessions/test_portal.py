from datetime import timedelta
from hashlib import sha256
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from bins.models import Bin
from deposits.models import Deposit, GuestReservation
from .models import WiFiSession


class TimedPortalTests(TestCase):
    url = "/api/portal/sessions/"
    leases = "/api/gateway/leases/"

    def setUp(self):
        device = get_user_model().objects.create_user(username="gateway")
        device.user_permissions.add(Permission.objects.get(codename="add_deposit"))
        self.token = Token.objects.create(user=device)
        self.client = APIClient()
        self.bin = Bin.objects.create(bin_code="TEST", location_name="Kiosk")
        self.a = self.credit("a")
        self.b = self.credit("b")

    def credit(self, guest):
        now = timezone.now()
        deposit = Deposit.objects.create(deposit_code=guest, bin=self.bin, weight_grams=5,
                                         status="VALID", minutes_earned=10)
        GuestReservation.objects.create(bin=self.bin, guest_digest=sha256((guest * 32).encode()).hexdigest(),
                                        started_at=now, expires_at=now + timedelta(seconds=90),
                                        active=False, deposit=deposit)
        return WiFiSession.objects.create(session_code=guest, deposit=deposit, minutes_allocated=10,
                                          mac_address="00:00:00:00:00:00")

    def act(self, guest, session, action, number):
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.token.key}", HTTP_X_RECON_GUEST=guest * 32)
        return self.client.post(self.url, {
            "session_id": session.pk, "action": action,
            "ip": f"10.42.0.{number}", "mac": f"02:00:00:00:00:{number:02x}",
        }, format="json")

    def test_start_pause_resume_and_expiry_are_independent(self):
        self.assertEqual(self.act("a", self.a, "start", 11).status_code, 200)
        self.assertEqual(self.act("b", self.b, "start", 12).status_code, 200)
        self.assertEqual(len(self.client.get(self.leases).json()["leases"]), 2)
        self.assertEqual(self.act("a", self.a, "pause", 11).json()["session"]["status"], "PAUSED")
        self.assertEqual([x["ip"] for x in self.client.get(self.leases).json()["leases"]], ["10.42.0.12"])
        self.assertEqual(self.act("a", self.a, "start", 11).json()["session"]["status"], "ACTIVE")
        WiFiSession.objects.filter(pk=self.a.pk).update(session_start=timezone.now() - timedelta(minutes=11))
        self.assertEqual([x["ip"] for x in self.client.get(self.leases).json()["leases"]], ["10.42.0.12"])
        self.assertEqual(self.act("a", self.a, "start", 11).status_code, 410)

    def test_gateway_token_and_guest_ownership(self):
        self.assertEqual(self.client.get(self.leases).status_code, 403)
        self.assertEqual(self.act("a", self.b, "start", 11).status_code, 404)
        self.assertEqual([x["id"] for x in self.client.get(self.url).json()["sessions"]], [self.a.pk])

    def test_one_active_session_per_device(self):
        self.assertEqual(self.act("a", self.a, "start", 11).status_code, 200)
        self.assertEqual(self.act("b", self.b, "start", 11).status_code, 409)
        self.assertEqual(self.act("a", self.a, "pause", 12).status_code, 409)

    def test_unused_credit_expires_after_one_day(self):
        WiFiSession.objects.filter(pk=self.a.pk).update(created_at=timezone.now() - timedelta(hours=25))
        self.assertEqual(self.act("a", self.a, "start", 11).status_code, 410)
