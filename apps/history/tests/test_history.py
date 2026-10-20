import io
import json
import re
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from PIL import Image

from apps.accounts.models import PlatformUser
from apps.history.models import CoilImage, HistoryRecord
from apps.ICmanage.models import ICSetting


def png(name="coil.png", size=(20, 10), fmt="PNG"):
    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, fmt)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


def record(**kwargs):
    return HistoryRecord.objects.create(**{"model": "ACP212", "capacity_mah": 820, "voltage_v": 3.6, **kwargs})


class Users:
    def setUp(self):
        users = get_user_model().objects
        self.staff = users.create_user(username="manager", is_staff=True)
        self.staff_account = PlatformUser.objects.create(email="manager@example.com", username="manager",
                                                         google_sub="g-manager", auth_user=self.staff)
        self.viewer = users.create_user(username="viewer")
        self.rx = ICSetting.objects.create(kind="rx", name="TESTRX_3.8V", model_number="TESTRX", mode="fixed", efficiency=85)
        self.charger = ICSetting.objects.create(kind="charger", name="TESTCH_3.8V", model_number="TESTCH",
                                                mode="fixed", efficiency=92)


class PermissionTests(Users, TestCase):
    def test_old_management_pages_are_gone(self):
        self.client.force_login(self.staff)
        for url in ("/history/manage/", "/history/manage/new/", "/history/manage/1/edit/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_api_requires_active_staff(self):
        item = record()
        urls = [reverse("history:record-create"), reverse("history:record-update", args=[item.pk]),
                reverse("history:record-delete", args=[item.pk])]
        for user in (None, self.viewer):
            if user:
                self.client.force_login(user)
            for url in urls:
                with self.subTest(url=url, user=user):
                    response = self.client.post(url, {"model": "X", "capacity_mah": 1, "voltage_v": 1, "c_rate": 1})
                    self.assertEqual(response.status_code, 403)
                    self.assertIn("管理者", response.json()["message"])
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(urls[0]).status_code, 405)
        self.assertEqual(list(HistoryRecord.objects.values_list("model", flat=True)), ["ACP212"])

    def test_csrf_is_enforced(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.staff)
        response = client.post(reverse("history:record-create"), {"model": "X"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(HistoryRecord.objects.filter(model="X").exists())


class RecordApiTests(Users, TestCase):
    def payload(self, **kwargs):
        return {"model": "BHC2505", "group": "Breeze", "rx_ic": self.rx.code, "charger_ic": self.charger.code,
                "capacity_mah": 350, "voltage_v": 3.85, "c_rate": 1, "charge_time": "<1.5h", "ls_uh": 14, **kwargs}

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)

    def create(self, **kwargs):
        return self.client.post(reverse("history:record-create"), self.payload(**kwargs))

    def test_create_returns_row_with_images(self):
        response = self.create(images=[png("a.png"), png("b.jpg", fmt="JPEG")], coil_eff_pct="78.25")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        item = HistoryRecord.objects.get()
        row = data["record"]
        self.assertEqual((data["created"], data["added_images"]), (True, 2))
        self.assertEqual((row["id"], row["model"], row["rxKey"], row["coilEff"]), (item.pk, "BHC2505", self.rx.code, 78.25))
        self.assertEqual(row["measuredBy"], self.staff_account.public_id)
        self.assertEqual(len(row["images"]), 2)
        self.assertEqual(row["imageIds"], list(item.images.values_list("pk", flat=True)))
        self.assertEqual((item.measured_by, item.updated_by), (self.staff_account, self.staff_account))
        self.assertAlmostEqual(item.current_a, 0.35)
        images = list(item.images.all())
        self.assertEqual([(i.filename, i.content_type, i.width, i.order) for i in images],
                         [("a.png", "image/png", 20, 1), ("b.jpg", "image/jpeg", 20, 2)])
        served = self.client.get(row["images"][0])
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served["Content-Type"], "image/png")
        self.assertIn("private", served["Cache-Control"])

    def test_invalid_images_are_rejected_without_saving(self):
        fake = SimpleUploadedFile("evil.png", b"<script>alert(1)</script>", content_type="image/png")
        big = SimpleUploadedFile("big.png", b"0" * (3 * 1024 * 1024 + 1), content_type="image/png")
        bmp = png("x.bmp", fmt="BMP")
        for upload, message in ((fake, "不是有效的圖片"), (big, "超過 3 MB"), (bmp, "格式不支援")):
            with self.subTest(upload=upload.name):
                response = self.create(images=[upload])
                self.assertEqual(response.status_code, 400)
                self.assertIn(message, " ".join(response.json()["errors"]["images"]))
                self.assertFalse(HistoryRecord.objects.exists())

    def test_validation_errors_are_per_field(self):
        record(model="ACP212")
        cases = ({"model": "acp212"}, {"capacity_mah": 0}, {"voltage_v": ""}, {"c_rate": -1},
                 {"rx_ic": self.charger.code}, {"coil_eff_pct": "100.5"})
        for change in cases:
            with self.subTest(change=change):
                response = self.create(**change)
                self.assertEqual(response.status_code, 400)
                self.assertIn(next(iter(change)), response.json()["errors"])
        self.assertEqual(HistoryRecord.objects.count(), 1)

    def test_update_keeps_measurer_and_adds_images(self):
        item = HistoryRecord.objects.get(pk=self.create().json()["record"]["id"])
        other = get_user_model().objects.create_user(username="manager2", is_staff=True)
        PlatformUser.objects.create(email="m2@example.com", username="manager2", google_sub="g-m2", auth_user=other)
        self.client.force_login(other)
        url = reverse("history:record-update", args=[item.pk])
        response = self.client.post(url, self.payload(group="改", measured_by="someone-else", images=[png()]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.json()["created"], response.json()["record"]["group"]), (False, "改"))
        item.refresh_from_db()
        self.assertEqual((item.group, item.measured_by, item.updated_by.username, item.rx_ic),
                         ("改", self.staff_account, "manager2", self.rx))
        self.assertEqual(item.images.count(), 1)
        self.assertEqual(self.client.post(reverse("history:record-update", args=[item.pk + 99]),
                                          self.payload()).status_code, 404)

    def test_image_limit_and_delete(self):
        item = record()
        url = reverse("history:record-update", args=[item.pk])
        data = {"model": item.model, "capacity_mah": 820, "voltage_v": 3.6, "c_rate": 1}
        self.assertEqual(self.client.post(url, {**data, "images": [png(f"{i}.png") for i in range(8)]}).status_code, 200)
        response = self.client.post(url, {**data, "images": [png()]})
        self.assertIn("最多 8 張", " ".join(response.json()["errors"]["images"]))
        self.assertEqual(item.images.count(), 8)
        image = item.images.first()
        delete = reverse("history:image-delete", args=[item.pk, image.pk])
        self.assertEqual(self.client.get(delete).status_code, 405)
        response = self.client.post(delete)
        self.assertEqual(len(response.json()["record"]["imageIds"]), 7)
        other = record(model="OTHER")
        self.assertEqual(self.client.post(reverse("history:image-delete",
                                                  args=[other.pk, item.images.first().pk])).status_code, 404)

    def test_database_error_is_not_reported_as_duplicate(self):
        from unittest.mock import patch

        from django.db import IntegrityError
        error = IntegrityError(1364, "Field 'part_number' doesn't have a default value")
        with patch.object(HistoryRecord, "save", side_effect=error), self.assertLogs("apps.history.views", "ERROR"):
            response = self.create()
        message = response.json()["message"]
        self.assertEqual(response.status_code, 500)
        self.assertIn("資料庫錯誤 1364", message)
        self.assertIn("migrate", message)
        self.assertNotIn("model", response.json()["errors"])

    def test_delete_removes_images(self):
        item = record()
        CoilImage.objects.create(record=item, data=b"x", content_type="image/png", size=1, width=1, height=1)
        response = self.client.post(reverse("history:record-delete", args=[item.pk]))
        self.assertEqual(response.json(), {"deleted": item.pk, "model": item.model})
        self.assertFalse(HistoryRecord.objects.exists())
        self.assertFalse(CoilImage.objects.exists())

    def test_ic_delete_keeps_history(self):
        item = record(rx_ic=self.rx)
        self.rx.delete()
        item.refresh_from_db()
        self.assertIsNone(item.rx_ic)


class ImageAccessTests(Users, TestCase):
    def test_images_need_active_login(self):
        item = record()
        image = CoilImage.objects.create(record=item, data=b"\x89PNG", content_type="image/png", size=4, width=1, height=1)
        url = reverse("history:image", args=[image.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        inactive = get_user_model().objects.create_user(username="inactive", is_active=False)
        self.client.force_login(inactive)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse("history:image", args=[image.pk + 99])).status_code, 404)


class HistoryTabTests(Users, TestCase):
    def history(self):
        html = self.client.get(reverse("main:index")).content.decode()
        tab = re.search(r'<div id="view-history"[^>]*>', html).group(0)
        data = json.loads(re.search(r'<script id="qi-history" type="application/json">(.*?)</script>', html, re.S).group(1))
        return tab, data, html

    def setUp(self):
        super().setUp()
        self.item = record(model="<b>X</b>", rx_ic=self.rx, c_rate=2)
        CoilImage.objects.create(record=self.item, data=b"x", content_type="image/png", size=1, width=1, height=1)

    def test_guest_sees_specs_without_images(self):
        tab, data, html = self.history()
        self.assertIn('data-can-manage="0"', tab)
        self.assertIn('data-can-view-images="0"', tab)
        self.assertNotIn("<b>X</b>", html)  # json_script escapes HTML
        self.assertEqual(data[0]["model"], "<b>X</b>")
        self.assertEqual((data[0]["rxKey"], data[0]["rxName"], data[0]["currentA"]), (self.rx.code, "TESTRX", 1.64))
        self.assertEqual((data[0]["images"], data[0]["imageCount"]), ([], 1))
        self.assertIsNone(data[0]["coilEff"])
        HistoryRecord.objects.filter(pk=self.item.pk).update(coil_eff_pct=81.5)
        self.assertEqual(self.history()[1][0]["coilEff"], 81.5)
        self.assertNotContains(self.client.get(reverse("main:index")), 'id="histRecordBtn"')

    def test_viewer_gets_image_urls(self):
        self.client.force_login(self.viewer)
        tab, data, _ = self.history()
        self.assertIn('data-can-manage="0"', tab)
        self.assertEqual(data[0]["images"], [reverse("history:image", args=[self.item.images.get().pk])])

    def test_measurer_id_shown_to_everyone(self):
        HistoryRecord.objects.filter(pk=self.item.pk).update(measured_by=self.staff_account)
        _, data, html = self.history()
        self.assertEqual(data[0]["measuredBy"], self.staff_account.public_id)
        self.assertEqual(data[0]["images"], [])
        self.assertIn("Charger 效率", html)
        self.assertIn("量測人員 ID", html)
        self.client.force_login(self.viewer)
        _, data, _ = self.history()
        self.assertEqual(data[0]["measuredBy"], self.staff_account.public_id)

    def test_record_button_and_dialog_only_for_staff(self):
        tab, _, html = self.history()
        self.assertIn('data-api-url=""', tab)
        for absent in ('id="histRecordBtn"', 'id="histModal"'):
            self.assertNotIn(absent, html)
        self.client.force_login(self.viewer)
        self.assertNotIn('id="histRecordBtn"', self.history()[2])
        self.client.force_login(self.staff)
        tab, _, html = self.history()
        self.assertIn('data-can-manage="1"', tab)
        self.assertIn(f'data-api-url="{reverse("history:record-create")}"', tab)
        self.assertIn('id="histRecordBtn"', html)
        self.assertIn('id="hist_coil_eff_pct"', html)
        self.assertIn('name="images"', html)
        self.assertIn("qi-tool-history-record.js", html)
