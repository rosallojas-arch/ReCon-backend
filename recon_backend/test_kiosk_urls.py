from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings


@override_settings(ROOT_URLCONF="recon_backend.kiosk_urls")
class KioskStaffRoutesTests(TestCase):
    def test_staff_login_and_api_through_the_built_frontend_prefix(self):
        get_user_model().objects.create_user(
            username="staff", password="fixture-password-937", is_staff=True,
        )
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.get("/RECon/api/bins/").status_code, 403)
        sign_in = "/RECon/api/staff-session/"
        csrf = client.get(sign_in).json()["csrf_token"]
        result = client.post(
            sign_in, {"username": "staff", "password": "fixture-password-937"},
            content_type="application/json", HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["user"]["username"], "staff")
        self.assertEqual(client.get("/RECon/api/bins/").json(), [])
        self.assertEqual(client.get("/RECon/api/settings/").json(), [])
        self.assertEqual(client.get("/RECon/api/gateway/leases/").status_code, 404)
        self.assertEqual(client.get("/api/gateway/leases/").status_code, 403)
