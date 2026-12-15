from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from bins.models import Bin
from deposits.models import Deposit
from deposits.views import calculate_minutes
from system_settings.models import SystemSetting
from wifi_sessions.models import WiFiSession


class RewardRateTests(TestCase):
    def setUp(self):
        self.settings = SystemSetting.objects.create()
        staff = get_user_model().objects.create_user(username="staff", is_staff=True)
        self.staff = APIClient()
        self.staff.force_login(staff)
        self.url = f"/api/settings/{self.settings.pk}/reward-rate/"

    def test_decimal_flat_rate_and_hardware_boundary(self):
        response = self.staff.patch(self.url, {"minutes_per_gram": "2.35"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["minutes_per_gram"], "2.35")
        self.settings.refresh_from_db()
        for weight, expected in [
            ("4.99", 0), ("5.00", 11), ("99.99", 234), ("100.00", 235),
            ("299.99", 704), ("300.00", 0),
        ]:
            with self.subTest(weight=weight):
                self.assertEqual(calculate_minutes(Decimal(weight), self.settings), expected)
        preview = self.staff.post("/api/deposits/preview/", {"weight_grams": "5"}, format="json")
        self.assertEqual(preview.json()["minutes_earned"], 11)

    def test_existing_credits_and_guest_display(self):
        bin_obj = Bin.objects.create(bin_code="TEST", location_name="ICT")
        deposit = Deposit.objects.create(
            deposit_code="OLD", bin=bin_obj, weight_grams=5, status="VALID", minutes_earned=10,
        )
        session = WiFiSession.objects.create(
            session_code="OLD", deposit=deposit, minutes_allocated=10,
            mac_address="00:00:00:00:00:00",
        )
        self.assertEqual(self.staff.patch(self.url, {"minutes_per_gram": "3"}, format="json").status_code, 200)
        deposit.refresh_from_db()
        session.refresh_from_db()
        self.assertEqual((deposit.minutes_earned, session.time_remaining_sec), (10, 600))
        device = get_user_model().objects.create_user(username="recon-pi")
        device.user_permissions.add(Permission.objects.get(codename="add_deposit"))
        token = Token.objects.create(user=device)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_RECON_GUEST="a" * 32)
        result = client.get("/api/portal/sessions/").json()
        self.assertEqual(result["reward_policy"]["minutes_per_gram"], "3.00")
        self.assertEqual(result["sessions"], [])

    def test_write_requires_staff_and_positive_rate(self):
        self.assertEqual(APIClient().patch(self.url, {"minutes_per_gram": "9"}, format="json").status_code, 403)
        self.assertEqual(self.staff.patch(self.url, {"minutes_per_gram": "0"}, format="json").status_code, 400)
