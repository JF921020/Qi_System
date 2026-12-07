"""AD sign-in: the API contract, account mapping, throttling and error messages."""

import base64
from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from .. import ad
from ..models import PlatformUser
from .helpers import AD_SETTINGS, ad_login, ad_response


def decoded(post_mock):
    body = post_mock.call_args.kwargs["json"]
    return {key: base64.b64decode(value).decode("utf-8") for key, value in body.items()}


@override_settings(**AD_SETTINGS)
class ADLoginTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_login_page_shows_the_ad_form(self):
        page = self.client.get(reverse("login"))
        self.assertContains(page, 'class="ad-login"')
        self.assertContains(page, 'name="username"')
        self.assertContains(page, 'type="password"')
        self.assertNotContains(page, "Google")

    def test_request_follows_the_api_contract(self):
        response, post = ad_login(self.client, "MERRY\\Alice", "pässword")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(post.call_args.args[0], AD_SETTINGS["AD_AUTH_URL"])
        self.assertEqual(post.call_args.kwargs["auth"], ("merry", "api-secret"))
        self.assertEqual(decoded(post), {"username": "alice", "password": "pässword"})
        self.assertIs(post.call_args.kwargs["verify"], True)
        self.assertIs(post.call_args.kwargs["allow_redirects"], False)

    def test_first_login_creates_an_ordinary_user_and_later_logins_reuse_it(self):
        response, _ = ad_login(self.client, "alice@merry.com.tw", next_url="/ics/rx/")
        self.assertRedirects(response, "/ics/rx/")
        account = PlatformUser.objects.get()
        self.assertEqual((account.ad_username, account.username, account.login_method), ("alice", "alice", "AD"))
        self.assertFalse(account.auth_user.is_superuser)
        self.assertFalse(account.auth_user.has_usable_password())
        self.client.logout()
        ad_login(self.client, "ALICE")
        self.assertEqual(PlatformUser.objects.count(), 1)
        self.assertEqual(int(self.client.session["_auth_user_id"]), account.auth_user_id)

    def test_rejected_credentials(self):
        for answer in (ad_response(200, {"success": False}), ad_response(401, {"success": False, "message": "x"})):
            with self.subTest(status=answer.status_code):
                response, _ = ad_login(self.client, "alice", "wrong", response=answer)
                self.assertEqual(response.status_code, 403)
                self.assertContains(response, "AD 帳號或密碼錯誤", status_code=403)
                self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(PlatformUser.objects.exists())

    def test_service_problems_are_reported_without_signing_in(self):
        cases = [
            (ad_response(401, {"message": "bad api account"}), "拒絕本系統的連線帳號"),
            (ad_response(500, {"success": False}), "回應異常"),
            (ad_response(200, json_error=True), "回應異常"),
            (ad_response(200, {"result": "ok"}), "回應異常"),
        ]
        for answer, message in cases:
            with self.subTest(message=message, status=answer.status_code):
                response, _ = ad_login(self.client, "alice", response=answer)
                self.assertEqual(response.status_code, 503)
                self.assertContains(response, message, status_code=503)
        with patch("requests.post", side_effect=requests.ConnectionError("down")):
            response = self.client.post(reverse("login"), {"username": "alice", "password": "pw"})
        self.assertContains(response, "無法連線至 AD 驗證服務", status_code=503)
        self.assertFalse(PlatformUser.objects.exists())

    def test_disabled_account_cannot_sign_in(self):
        ad_login(self.client, "alice")
        PlatformUser.objects.filter(ad_username="alice").update(is_active=False)
        self.client.logout()
        response, _ = ad_login(self.client, "alice")
        self.assertContains(response, "此帳號已停用", status_code=403)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_invalid_input_never_reaches_the_service(self):
        for username, password in (("", "pw"), ("alice", ""), ("bad name!", "pw"), ("alice", "x" * 300)):
            with self.subTest(username=username):
                response, post = ad_login(self.client, username, password)
                self.assertEqual(response.status_code, 400)
                post.assert_not_called()

    def test_repeated_failures_lock_the_account_name(self):
        wrong = ad_response(200, {"success": False})
        for _ in range(AD_SETTINGS["AD_LOGIN_MAX_FAILURES"]):
            ad_login(self.client, "alice", "wrong", response=wrong)
        response, post = ad_login(self.client, "alice", "correct-password")
        self.assertContains(response, "登入失敗次數過多", status_code=429)
        post.assert_not_called()
        other, _ = ad_login(self.client, "bob")
        self.assertEqual(other.status_code, 302)

    @override_settings(AD_AUTH_URL="")
    def test_not_configured(self):
        page = self.client.get(reverse("login"))
        self.assertContains(page, "尚未設定 AD 驗證服務")
        self.assertNotContains(page, 'class="ad-login"')
        response, post = ad_login(self.client, "alice")
        self.assertEqual(response.status_code, 503)
        post.assert_not_called()

    def test_csrf_is_required(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        with patch("requests.post", return_value=ad_response()) as post:
            response = client.post(reverse("login"), {"username": "alice", "password": "pw"})
        self.assertEqual(response.status_code, 403)
        post.assert_not_called()


class NormalizeTests(TestCase):
    def test_spellings_map_to_one_account(self):
        for raw in ("joseph", "JOSEPH", " MERRY\\joseph ", "joseph@merry.com.tw"):
            self.assertEqual(ad.normalize_username(raw), "joseph")
        for raw in ("", "a b", "x" * 65, "名字"):
            self.assertEqual(ad.normalize_username(raw), "")
