import base64
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts import ad
from apps.accounts.models import PlatformUser

AD_SETTINGS = {"AD_AUTH_URL": "https://ad.example.test/api/auth", "AD_AUTH_API_USER": "merry",
               "AD_AUTH_API_PASSWORD": "api-secret", "AD_AUTH_TIMEOUT": 10, "AD_AUTH_VERIFY": True,
               "PLATFORM_SUPERUSER_AD_USERS": [],
               "AD_LOGIN_MAX_FAILURES": 5}


def ad_response(payload, status=200):
    response = Mock(status_code=status, ok=status < 400)
    if isinstance(payload, Exception):
        response.json.side_effect = payload
    else:
        response.json.return_value = payload
    return response


@override_settings(**AD_SETTINGS)
class ADClientTests(TestCase):
    def test_request_format(self):
        with patch("requests.post", return_value=ad_response({"success": True})) as post:
            ad.verify_credentials("A123", "p@ss密碼")
        args, kwargs = post.call_args
        self.assertEqual(args, ("https://ad.example.test/api/auth",))
        self.assertEqual(kwargs["json"], {"username": base64.b64encode(b"A123").decode(),
                                          "password": base64.b64encode("p@ss密碼".encode("utf-8")).decode()})
        self.assertEqual(kwargs["auth"], ("merry", "api-secret"))
        self.assertEqual((kwargs["timeout"], kwargs["verify"], kwargs["allow_redirects"]), (10, True, False))
        # requests turns auth=(user, password) into exactly the Basic header the API expects.
        prepared = requests.Request("POST", "https://x.test/", auth=("merry", "!QAZ2wsx")).prepare()
        self.assertEqual(prepared.headers["Authorization"], "Basic bWVycnk6IVFBWjJ3c3g=")

    def test_rejection_shows_service_message(self):
        for status in (200, 401):
            with self.subTest(status=status), patch("requests.post", return_value=ad_response(
                    {"success": False, "message": "密碼錯誤"}, status)):
                with self.assertRaises(ad.ADAuthError) as caught:
                    ad.verify_credentials("a123", "bad")
                self.assertEqual((str(caught.exception), caught.exception.rejected), ("密碼錯誤", True))
        with patch("requests.post", return_value=ad_response({"success": False})):
            with self.assertRaisesMessage(ad.ADAuthError, "帳號或密碼錯誤"):
                ad.verify_credentials("a123", "bad")

    def test_only_strict_true_succeeds(self):
        for payload, status in (({"success": "true"}, 200), ({"success": 1}, 200), ({}, 200),
                                (["success"], 200), ({"success": True}, 500), (ValueError(), 200)):
            with self.subTest(payload=payload, status=status), \
                    patch("requests.post", return_value=ad_response(payload, status)):
                with self.assertRaises(ad.ADAuthError) as caught:
                    ad.verify_credentials("a123", "pw")
                self.assertFalse(caught.exception.rejected)

    def test_unreachable_service(self):
        with patch("requests.post", side_effect=requests.ConnectionError("down")):
            with self.assertRaisesMessage(ad.ADAuthError, "無法連線至 AD 認證服務"):
                ad.verify_credentials("a123", "pw")

    def test_normalize_username(self):
        for raw in ("A123", " a123 ", "MERRY\\A123", "a123@merry.example"):
            self.assertEqual(ad.normalize_username(raw), "a123")


@override_settings(**AD_SETTINGS)
class ADLoginViewTests(TestCase):
    url = reverse("accounts:ad-login")

    def setUp(self):
        cache.clear()

    def post(self, username="A123", password="pw", success=True, **extra):
        payload = success if isinstance(success, dict) else {"success": success}
        with patch("requests.post", return_value=ad_response(payload)) as post:
            response = self.client.post(self.url, {"username": username, "password": password, **extra})
        return response, post

    def test_login_page_is_the_ad_form(self):
        page = self.client.get(reverse("login"), {"next": "/ic/"})
        self.assertTemplateUsed(page, "registration/login.html")
        self.assertContains(page, f'action="{self.url}"')
        self.assertContains(page, 'name="next" value="/ic/"')
        self.assertContains(page, 'name="password"')
        self.assertNotContains(page, "Google")
        self.assertContains(self.client.get(self.url, {"next": "/ic/"}), 'name="next" value="/ic/"')
        with override_settings(AD_AUTH_URL=""):
            self.assertContains(self.client.get(reverse("login")), "尚未設定 AD 認證服務", status_code=503)
            self.assertContains(self.client.get(self.url), "尚未設定 AD 認證服務", status_code=503)
            self.assertEqual(self.post()[0].status_code, 503)

    def test_google_sign_in_is_gone(self):
        for url in ("/accounts/google/start/", "/accounts/google/callback/", "/admin/", "/admin/login/"):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_failure_stays_on_login_page(self):
        response, _ = self.post(username="A123", success={"success": False, "message": "密碼錯誤"}, next="/ic/")
        self.assertTemplateUsed(response, "registration/login.html")
        self.assertContains(response, "密碼錯誤", status_code=403)
        self.assertContains(response, 'value="A123"', status_code=403)
        self.assertContains(response, 'name="next" value="/ic/"', status_code=403)

    def test_any_verified_user_becomes_ordinary_user(self):
        response, _ = self.post(username="MERRY\\A123", next="/ic/")
        self.assertRedirects(response, "/ic/", fetch_redirect_response=False)
        account = PlatformUser.objects.get(ad_username="a123")
        self.assertEqual((account.username, account.email, account.google_sub, account.is_active),
                         ("a123", None, None, True))
        self.assertEqual((account.can_manage_ic, account.can_manage_history), (False, False))
        self.assertFalse(account.auth_user.is_staff or account.auth_user.is_superuser)
        self.assertFalse(account.auth_user.has_usable_password())
        self.assertEqual(int(self.client.session["_auth_user_id"]), account.auth_user_id)
        self.assertEqual(account.login_method, "AD")
        settings_page = self.client.get(reverse("main:account-settings"))
        self.assertContains(settings_page, "<dd>a123</dd>", html=False)
        self.assertContains(settings_page, "一般使用者")
        # Same account on the next sign-in, however it is spelled.
        self.client.logout()
        self.post(username="a123@merry.example")
        self.assertEqual(PlatformUser.objects.filter(ad_username="a123").count(), 1)
        self.assertEqual(self.post(username="c789")[0].status_code, 302)  # no allow list any more

    @override_settings(PLATFORM_SUPERUSER_AD_USERS=["Admin1"])
    def test_top_admin_list(self):
        response, _ = self.post(username="ADMIN1", next="/ic/")
        self.assertRedirects(response, reverse("accounts:permissions"), fetch_redirect_response=False)
        account = PlatformUser.objects.get(ad_username="admin1")
        self.assertTrue(account.auth_user.is_superuser and account.auth_user.is_staff)
        # Taken off the list: the next sign-in makes it an ordinary user again.
        self.client.logout()
        with override_settings(PLATFORM_SUPERUSER_AD_USERS=[]):
            self.assertEqual(self.post(username="admin1")[0].status_code, 302)
        account.auth_user.refresh_from_db()
        self.assertFalse(account.auth_user.is_superuser or account.auth_user.is_staff)

    def test_disabled_account_cannot_sign_in(self):
        self.post()
        self.client.logout()
        PlatformUser.objects.filter(ad_username="a123").update(is_active=False)
        self.assertContains(self.post()[0], "已被最高管理員停用", status_code=403)

    def test_wrong_password_and_lockout(self):
        for _ in range(5):
            response, _ = self.post(success={"success": False, "message": "帳號或密碼錯誤"})
            self.assertContains(response, "帳號或密碼錯誤", status_code=403)
            self.assertContains(response, 'value="A123"', status_code=403)
        response, post = self.post()
        self.assertEqual(response.status_code, 429)
        post.assert_not_called()
        self.assertFalse(PlatformUser.objects.exists())
        self.assertEqual(self.post(username="other", success={"success": False})[0].status_code, 403)

    def test_success_resets_failures(self):
        for _ in range(4):
            self.post(success={"success": False})
        self.post()
        self.client.logout()
        for _ in range(4):
            self.post(success={"success": False})
        self.assertEqual(self.post()[0].status_code, 302)

    def test_service_error_is_not_counted(self):
        with patch("requests.post", side_effect=requests.Timeout()):
            for _ in range(6):
                response = self.client.post(self.url, {"username": "a123", "password": "pw"})
        self.assertContains(response, "無法連線至 AD 認證服務", status_code=503)
        self.assertEqual(self.post()[0].status_code, 302)

    def test_input_validation_and_method(self):
        self.assertEqual(self.post(username="", password="pw")[0].status_code, 400)
        self.assertEqual(self.post(password="")[0].status_code, 400)
        self.assertEqual(self.post(username="MERRY\\")[0].status_code, 400)
        self.assertEqual(self.post(password="x" * 257)[0].status_code, 400)
        self.assertEqual(self.client.put(self.url).status_code, 405)

    def test_unsafe_next_is_ignored(self):
        response, _ = self.post(next="https://evil.example/")
        self.assertRedirects(response, reverse("main:index"), fetch_redirect_response=False)

    def test_bare_word_next_does_not_crash(self):
        for value in ("foo", "accounts:permissions", "() { "):
            with self.subTest(next=value):
                self.client.logout()
                response, _ = self.post(next=value)
                self.assertRedirects(response, reverse("main:index"), fetch_redirect_response=False)

    def test_password_is_never_rendered(self):
        response, _ = self.post(password="TopSecret!", success={"success": False})
        self.assertNotContains(response, "TopSecret!", status_code=403)

    def test_csrf_is_enforced(self):
        client = self.client_class(enforce_csrf_checks=True)
        self.assertEqual(client.post(self.url, {"username": "a123", "password": "pw"}).status_code, 403)

    def test_orphan_internal_user_is_reused_without_rights(self):
        get_user_model().objects.create(username="ad_a123", is_superuser=True)
        self.post()
        account = PlatformUser.objects.get(ad_username="a123")
        self.assertEqual(account.auth_user.username, "ad_a123")
        self.assertFalse(account.auth_user.is_superuser)

    def test_accounts_without_email_coexist(self):
        self.post(username="a123")
        self.client.logout()
        self.post(username="b456")  # email NULL: unique constraint must allow both
        self.assertEqual(PlatformUser.objects.filter(email__isnull=True).count(), 2)
