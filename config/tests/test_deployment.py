"""Run with: python manage.py test config"""
import os
import runpy
import unittest
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured


class DeploymentSettingsTests(unittest.TestCase):
    def settings(self, env):
        with patch.dict(os.environ, env, clear=True), patch("dotenv.load_dotenv"):
            return runpy.run_path(str(Path(__file__).resolve().parents[1] / "settings.py"))

    def test_production_requires_secret(self):
        with self.assertRaises(ImproperlyConfigured):
            self.settings({"DJANGO_DEBUG": "false"})

    def test_production_hosts_and_static_root(self):
        result = self.settings({
            "DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": "test-only-secret",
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
        self.assertFalse(self.settings({"DJANGO_SECRET_KEY": "test-only-secret"})["DEBUG"])

    def test_development_key_is_random_and_not_in_source(self):
        first = self.settings({"DJANGO_DEBUG": "true"})["SECRET_KEY"]
        second = self.settings({"DJANGO_DEBUG": "true"})["SECRET_KEY"]
        self.assertGreaterEqual(len(first), 50)
        self.assertNotEqual(first, second)
        source = (Path(__file__).resolve().parents[1] / "settings.py").read_text(encoding="utf-8")
        self.assertNotIn("django-insecure", source)

    def test_https_hardening(self):
        base = {"DJANGO_SECRET_KEY": "test-only-secret"}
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
        self.assertNotIn("MAILERS", self.settings({"DJANGO_SECRET_KEY": "test-only-secret"}))

    def test_database_defaults_to_sql_server(self):
        env = {"DJANGO_DEBUG": "true", "DB_NAME": "qi_platform", "DB_HOST": r"db01\SQLEXPRESS"}
        db = self.settings(env)["DATABASES"]["default"]
        self.assertEqual((db["ENGINE"], db["NAME"], db["HOST"]), ("mssql", "qi_platform", r"db01\SQLEXPRESS"))
        self.assertEqual(db["OPTIONS"], {"driver": "ODBC Driver 18 for SQL Server",
                                         "extra_params": "Encrypt=yes;TrustServerCertificate=no"})
        tuned = self.settings({**env, "DB_ENCRYPT": "false", "DB_TRUST_SERVER_CERTIFICATE": "true",
                               "DB_ODBC_DRIVER": "ODBC Driver 17 for SQL Server",
                               "DB_PYTHON_DRIVER": "mssql_python"})["DATABASES"]["default"]["OPTIONS"]
        self.assertEqual(tuned, {"driver": "ODBC Driver 17 for SQL Server", "python_driver": "mssql_python",
                                 "extra_params": "Encrypt=no;TrustServerCertificate=yes"})

    def test_database_engine_switch(self):
        mysql = self.settings({"DJANGO_DEBUG": "true", "DB_ENGINE": " MySQL "})["DATABASES"]["default"]
        self.assertEqual((mysql["ENGINE"], mysql["OPTIONS"]), ("django.db.backends.mysql", {"charset": "utf8mb4"}))
        with self.assertRaises(ImproperlyConfigured):
            self.settings({"DJANGO_DEBUG": "true", "DB_ENGINE": "sqlite"})
