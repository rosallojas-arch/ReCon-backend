from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings


@override_settings(
    ROOT_URLCONF="recon_backend.kiosk_urls",
    ALLOWED_HOSTS=["127.0.0.1", "192.168.8.104"],
    SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
    SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False,
    MIDDLEWARE=[
        "recon_backend.staff_lan_cookies.secure_proxy_cookies",
        *settings.MIDDLEWARE,
    ],
)
class StaffLanTests(TestCase):
    path = "/RECon/api/staff-session/"

    def test_https_staff_login_enforces_csrf_and_sets_secure_cookies(self):
        get_user_model().objects.create_user(
            username="staff", password="fixture-password-882", is_staff=True,
        )
        staff = Client(
            enforce_csrf_checks=True,
            HTTP_HOST="192.168.8.104:8443",
            HTTP_X_FORWARDED_PROTO="https",
            HTTP_ORIGIN="https://192.168.8.104:8443",
        )
        before = staff.get(self.path)
        self.assertTrue(before.cookies[settings.CSRF_COOKIE_NAME]["secure"])
        self.assertEqual(staff.get("/RECon/api/bins/").status_code, 403)
        credentials = {"username": "staff", "password": "fixture-password-882"}
        invalid = staff.post(self.path, credentials, content_type="application/json")
        self.assertEqual(invalid.status_code, 403)
        login = staff.post(
            self.path, credentials, content_type="application/json",
            HTTP_X_CSRFTOKEN=before.json()["csrf_token"],
        )
        self.assertEqual(login.status_code, 200)
        self.assertTrue(login.cookies[settings.SESSION_COOKIE_NAME]["secure"])
        self.assertTrue(login.cookies[settings.CSRF_COOKIE_NAME]["secure"])
        self.assertEqual(staff.get("/RECon/api/bins/").json(), [])

    def test_loopback_staff_tunnel_and_kiosk_api_keep_existing_behavior(self):
        local = Client(HTTP_HOST="127.0.0.1:18000")
        response = local.get(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.cookies[settings.CSRF_COOKIE_NAME]["secure"])
        self.assertEqual(local.get("/api/gateway/leases/").status_code, 403)
