"""Run with: python manage.py test config"""
import os
import runpy
import unittest
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured


PROD = {"DJANGO_SECRET_KEY": "test-only-secret"}


class DeploymentSettingsTests(unittest.TestCase):
    def settings(self, env):
        with patch.dict(os.environ, env, clear=True), patch("dotenv.load_dotenv"):
            return runpy.run_path(str(Path(__file__).resolve().parents[1] / "settings.py"))

    def test_session_limits(self):
        defaults = self.settings(PROD)
        self.assertEqual(defaults["SESSION_COOKIE_AGE"], 8 * 3600)
        self.assertIs(defaults["SESSION_EXPIRE_AT_BROWSER_CLOSE"], True)
        tuned = self.settings({**PROD, "DJANGO_SESSION_HOURS": "2", "DJANGO_SESSION_EXPIRE_AT_BROWSER_CLOSE": "false"})
        self.assertEqual((tuned["SESSION_COOKIE_AGE"], tuned["SESSION_EXPIRE_AT_BROWSER_CLOSE"]), (7200, False))
        for bad in ("0", "abc"):
            with self.subTest(hours=bad), self.assertRaises(ImproperlyConfigured):
                self.settings({**PROD, "DJANGO_SESSION_HOURS": bad})

    def test_audit_log_file(self):
        folder = Path(__file__).parent / "_tmp_logs"
        result = self.settings({**PROD, "DJANGO_AUDIT_LOG_FILE": str(folder / "a.log")})
        self.assertEqual(result["LOGGING"]["handlers"]["audit_file"]["filename"], str(folder / "a.log"))
        self.assertEqual(result["LOGGING"]["loggers"]["qi.audit"]["handlers"], ["audit_file"])
        folder.rmdir()

    def test_production_requires_secret(self):
        with self.assertRaises(ImproperlyConfigured):
            self.settings({"DJANGO_DEBUG": "false"})

    def test_production_hosts_and_static_root(self):
        result = self.settings({
            **PROD, "DJANGO_DEBUG": "false",
            "DJANGO_ALLOWED_HOSTS": " qi.example.test,127.0.0.1, ",
        })
        self.assertFalse(result["DEBUG"])
        self.assertEqual(result["SECRET_KEY"], "test-only-secret")
        self.assertEqual(result["ALLOWED_HOSTS"], ["qi.example.test", "127.0.0.1"])
        self.assertEqual(result["STATIC_URL"], "/static/")

    def test_local_development_and_existing_proxy(self):
        result = self.settings({"DJANGO_DEBUG": "true", "FORCE_SCRIPT_NAME": "/proxy/8000"})
        self.assertTrue(result["DEBUG"])
        self.assertEqual(result["STATIC_URL"], "/proxy/8000/static/")

    def test_debug_is_off_unless_requested(self):
        with self.assertRaises(ImproperlyConfigured):
            self.settings({})  # no DJANGO_DEBUG: production mode, so a secret key is required
        self.assertFalse(self.settings(PROD)["DEBUG"])

    def test_development_key_is_random_and_not_in_source(self):
        first = self.settings({"DJANGO_DEBUG": "true"})["SECRET_KEY"]
        second = self.settings({"DJANGO_DEBUG": "true"})["SECRET_KEY"]
        self.assertGreaterEqual(len(first), 50)
        self.assertNotEqual(first, second)
        source = (Path(__file__).resolve().parents[1] / "settings.py").read_text(encoding="utf-8")
        self.assertNotIn("django-insecure", source)

    def test_https_hardening(self):
        base = PROD
        plain = self.settings(base)
        self.assertEqual((plain["SESSION_COOKIE_SECURE"], plain["CSRF_COOKIE_SECURE"],
                          plain["SECURE_SSL_REDIRECT"], plain["SECURE_HSTS_SECONDS"]), (False, False, False, 0))
        https = self.settings({**base, "DJANGO_HTTPS": "true"})
        self.assertEqual((https["SESSION_COOKIE_SECURE"], https["CSRF_COOKIE_SECURE"],
                          https["SECURE_SSL_REDIRECT"], https["SECURE_HSTS_SECONDS"]), (True, True, True, 3600))
        tuned = self.settings({**base, "DJANGO_HTTPS": "true", "DJANGO_SSL_REDIRECT": "false",
                               "DJANGO_HSTS_SECONDS": "31536000"})
        self.assertEqual((tuned["SECURE_SSL_REDIRECT"], tuned["SECURE_HSTS_SECONDS"]), (False, 31536000))
        with self.assertRaises(ImproperlyConfigured):
            self.settings({**base, "DJANGO_HTTPS": "true", "DJANGO_HSTS_SECONDS": "-1"})

    def test_console_mail_only_in_development(self):
        self.assertIn("MAILERS", self.settings({"DJANGO_DEBUG": "true"}))
        self.assertNotIn("MAILERS", self.settings(PROD))

    def test_ad_settings_and_no_google(self):
        plain = self.settings({**PROD, "GOOGLE_OAUTH_CLIENT_ID": "stale"})  # a stale .env must not break startup
        self.assertFalse([name for name in plain if name.startswith("GOOGLE_")])
        self.assertFalse([name for name in plain["MIDDLEWARE"] if name.startswith("apps.accounts")])
        self.assertEqual((plain["AD_AUTH_URL"], plain["AD_AUTH_VERIFY"], plain["AD_LOGIN_MAX_FAILURES"]), ("", True, 5))
        tuned = self.settings({**PROD, "AD_AUTH_URL": " https://ad.example.test/x ", "AD_AUTH_VERIFY": "false",
                               "AD_AUTH_TIMEOUT": "3", "AD_LOGIN_LOCK_SECONDS": "60"})
        self.assertEqual((tuned["AD_AUTH_URL"], tuned["AD_AUTH_VERIFY"], tuned["AD_AUTH_TIMEOUT"],
                          tuned["AD_LOGIN_LOCK_SECONDS"]), ("https://ad.example.test/x", False, 3.0, 60))
        self.assertEqual(self.settings({**PROD, "AD_AUTH_VERIFY": "/certs/ca.pem"})["AD_AUTH_VERIFY"], "/certs/ca.pem")
        with self.assertRaises(ImproperlyConfigured):
            self.settings({**PROD, "AD_LOGIN_MAX_FAILURES": "x"})

    def test_site_wide_login_is_opt_in(self):
        required = "django.contrib.auth.middleware.LoginRequiredMiddleware"
        self.assertNotIn(required, self.settings(PROD)["MIDDLEWARE"])
        middleware = self.settings({**PROD, "DJANGO_REQUIRE_LOGIN": "true"})["MIDDLEWARE"]
        self.assertEqual(middleware.index(required),
                         middleware.index("django.contrib.auth.middleware.AuthenticationMiddleware") + 1)

    def test_static_files_are_not_shared_cross_origin(self):
        self.assertIs(self.settings(PROD)["WHITENOISE_ALLOW_ALL_ORIGINS"], False)

    def test_database_defaults_to_mariadb(self):
        env = {"DJANGO_DEBUG": "true", "DB_NAME": "qi_platform", "DB_HOST": "db01", "DB_PORT": "3306"}
        db = self.settings(env)["DATABASES"]["default"]
        self.assertEqual((db["ENGINE"], db["NAME"], db["HOST"], db["PORT"], db["OPTIONS"]),
                         ("django.db.backends.mysql", "qi_platform", "db01", "3306", {"charset": "utf8mb4"}))

    def test_database_engine_switch(self):
        mssql = self.settings({"DJANGO_DEBUG": "true", "DB_ENGINE": " MSSQL "})["DATABASES"]["default"]
        self.assertEqual((mssql["ENGINE"], mssql["OPTIONS"]["driver"]), ("mssql", "ODBC Driver 18 for SQL Server"))
        with self.assertRaises(ImproperlyConfigured):
            self.settings({"DJANGO_DEBUG": "true", "DB_ENGINE": "sqlite"})
