"""DJANGO_REQUIRE_LOGIN=true puts the whole site behind sign-in, while the Google sign-in flow itself stays reachable."""

from django.test import TestCase, modify_settings, override_settings
from django.urls import reverse

from apps.history.models import CoilImage, HistoryRecord

from .helpers import GOOGLE_SETTINGS, claims, google_login

REQUIRED = "django.contrib.auth.middleware.LoginRequiredMiddleware"


@override_settings(**GOOGLE_SETTINGS)
@modify_settings(MIDDLEWARE={"append": REQUIRED})
class SiteWideLoginTests(TestCase):
    def test_pages_data_and_coil_files_require_login(self):
        item = HistoryRecord.objects.create(model="ACP212", capacity_mah=820, voltage_v=3.6)
        image = CoilImage.objects.create(record=item, data=b"GIF89a", content_type="image/gif", size=6, width=1, height=1)
        for url in ("/", "/ics/rx/", f"/history/images/{image.pk}"):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith(reverse("login")))

    def test_sign_in_flow_stays_public(self):
        self.assertEqual(self.client.get(reverse("login")).status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:google-start")).status_code, 302)
        _, response, _ = google_login(self.client, claims(), "/ics/rx/")
        self.assertEqual((response.status_code, response.get("Location")), (302, "/ics/rx/"), response.content[:400])
        self.client.logout()
        self.assertEqual(self.client.get("/favicon.ico").status_code, 200)
