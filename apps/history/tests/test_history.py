import io
import json
import re

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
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
    def test_management_pages_require_staff(self):
        item = record()
        pages = [reverse("history:list"), reverse("history:create"), reverse("history:edit", args=[item.pk]),
                 reverse("history:delete", args=[item.pk])]
        for url in pages:
            with self.subTest(url=url, user="guest"):
                self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.viewer)
        for url in pages:
            with self.subTest(url=url, user="viewer"):
                self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.staff)
        for url in pages:
            with self.subTest(url=url, user="staff"):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_viewer_cannot_post(self):
        self.client.force_login(self.viewer)
        response = self.client.post(reverse("history:create"), {"model": "X", "capacity_mah": 1, "voltage_v": 1})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(HistoryRecord.objects.exists())


class ManualEntryTests(Users, TestCase):
    def payload(self, **kwargs):
        return {"model": "BHC2505", "group": "Breeze", "rx_ic": self.rx.code, "charger_ic": self.charger.code,
                "capacity_mah": 350, "voltage_v": 3.85, "c_rate": 1, "charge_time": "<1.5h", "ls_uh": 14, **kwargs}

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)

    def test_create_with_images_and_serve_them(self):
        response = self.client.post(reverse("history:create"), self.payload(images=[png("a.png"), png("b.jpg", fmt="JPEG")]))
        self.assertRedirects(response, reverse("history:list"))
        item = HistoryRecord.objects.get()
        self.assertEqual(item.updated_by, self.staff.platform_user if hasattr(self.staff, "platform_user") else None)
        self.assertAlmostEqual(item.current_a, 0.35)
        images = list(item.images.all())
        self.assertEqual([(i.filename, i.content_type, i.width, i.order) for i in images],
                         [("a.png", "image/png", 20, 1), ("b.jpg", "image/jpeg", 20, 2)])
        served = self.client.get(reverse("history:image", args=[images[0].pk]))
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served["Content-Type"], "image/png")
        self.assertIn("private", served["Cache-Control"])
        self.assertTrue(served.content.startswith(b"\x89PNG"))

    def test_invalid_images_are_rejected_without_saving(self):
        fake = SimpleUploadedFile("evil.png", b"<script>alert(1)</script>", content_type="image/png")
        big = SimpleUploadedFile("big.png", b"0" * (3 * 1024 * 1024 + 1), content_type="image/png")
        bmp = png("x.bmp", fmt="BMP")
        for upload, message in ((fake, "不是有效的圖片"), (big, "超過 3 MB"), (bmp, "格式不支援")):
            with self.subTest(upload=upload.name):
                response = self.client.post(reverse("history:create"), self.payload(images=[upload]))
                self.assertContains(response, message)
                self.assertFalse(HistoryRecord.objects.exists())

    def test_image_limit_and_delete(self):
        item = record()
        url = reverse("history:edit", args=[item.pk])
        data = {"model": item.model, "capacity_mah": 820, "voltage_v": 3.6, "c_rate": 1}
        self.assertRedirects(self.client.post(url, {**data, "images": [png(f"{i}.png") for i in range(8)]}), url)
        self.assertContains(self.client.post(url, {**data, "images": [png()]}), "最多 8 張")
        self.assertEqual(item.images.count(), 8)
        image = item.images.first()
        self.assertEqual(self.client.get(reverse("history:image-delete", args=[item.pk, image.pk])).status_code, 405)
        self.assertRedirects(self.client.post(reverse("history:image-delete", args=[item.pk, image.pk])), url)
        self.assertEqual(item.images.count(), 7)
        other = record(model="OTHER")
        self.assertEqual(self.client.post(reverse("history:image-delete", args=[other.pk, item.images.first().pk])).status_code, 404)

    def test_new_form_follows_main_page_ic(self):
        html = self.client.get(reverse("history:create")).content.decode()
        self.assertIn('data-follow-main="rxIcSelect"', html)
        self.assertIn(f'<option value="{self.rx.code}">', html)
        self.assertIn("sessionStorage.getItem('qi-tool:'", html)
        self.assertIn("qi-tool:history-prefill", html)
        for removed in ("id_part_number", "id_rx_part", "id_charger_part"):
            self.assertNotIn(removed, html)
        self.assertNotIn("sessionStorage", self.client.get(reverse("history:edit", args=[record().pk])).content.decode())

    def test_import_feature_removed(self):
        self.assertEqual(self.client.get("/history/manage/import/").status_code, 404)
        self.assertNotContains(self.client.get(reverse("history:list")), "匯入")

    def test_edit_keeps_selected_ics(self):
        item = record(rx_ic=self.rx, charger_ic=self.charger)
        url = reverse("history:edit", args=[item.pk])
        html = self.client.get(url).content.decode()
        self.assertIn(f'<option value="{self.rx.code}" selected>', html)
        self.assertIn(f'<option value="{self.charger.code}" selected>', html)
        form = self.client.get(url).context["form"]
        data = {name: form[name].value() if form[name].value() is not None else "" for name in form.fields
                if name != "images"}
        data["group"] = "只改客戶"
        self.assertRedirects(self.client.post(url, data), url)
        item.refresh_from_db()
        self.assertEqual((item.group, item.rx_ic, item.charger_ic), ("只改客戶", self.rx, self.charger))

    def test_measurer_is_creator_and_not_editable(self):
        page = self.client.get(reverse("history:create")).content.decode()
        self.assertIn(self.staff_account.public_id, page)
        self.assertNotIn('name="measured_by"', page)
        self.client.post(reverse("history:create"), self.payload(measured_by="someone-else"))
        item = HistoryRecord.objects.get()
        self.assertEqual(item.measured_by, self.staff_account)
        other = get_user_model().objects.create_user(username="manager2", is_staff=True)
        PlatformUser.objects.create(email="m2@example.com", username="manager2", google_sub="g-m2", auth_user=other)
        self.client.force_login(other)
        url = reverse("history:edit", args=[item.pk])
        self.assertContains(self.client.get(url), self.staff_account.public_id)
        self.assertRedirects(self.client.post(url, self.payload(group="改")), url)
        item.refresh_from_db()
        self.assertEqual((item.group, item.measured_by, item.updated_by.username), ("改", self.staff_account, "manager2"))

    def test_validation(self):
        record(model="ACP212")
        cases = ({"model": "acp212"}, {"capacity_mah": 0}, {"voltage_v": ""}, {"c_rate": -1},
                 {"rx_ic": self.charger.code})
        for change in cases:
            with self.subTest(change=change):
                response = self.client.post(reverse("history:create"), self.payload(**change))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.assertEqual(HistoryRecord.objects.count(), 1)

    def test_database_error_is_not_reported_as_duplicate(self):
        from unittest.mock import patch

        from django.db import IntegrityError
        error = IntegrityError(1364, "Field 'part_number' doesn't have a default value")
        with patch.object(HistoryRecord, "save", side_effect=error):
            response = self.client.post(reverse("history:create"), self.payload())
        self.assertContains(response, "資料庫錯誤 1364")
        self.assertContains(response, "migrate")
        self.assertNotContains(response, "此機型已存在")

    def test_delete_removes_images(self):
        item = record()
        CoilImage.objects.create(record=item, data=b"x", content_type="image/png", size=1, width=1, height=1)
        self.assertRedirects(self.client.post(reverse("history:delete", args=[item.pk])), reverse("history:list"))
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
        self.assertNotContains(self.client.get(reverse("main:index")), reverse("history:list"))

    def test_viewer_gets_image_urls(self):
        self.client.force_login(self.viewer)
        tab, data, _ = self.history()
        self.assertIn('data-can-manage="0"', tab)
        self.assertEqual(data[0]["images"], [reverse("history:image", args=[self.item.images.get().pk])])

    def test_measurer_id_only_for_signed_in_users(self):
        HistoryRecord.objects.filter(pk=self.item.pk).update(measured_by=self.staff_account)
        _, data, html = self.history()
        self.assertIsNone(data[0]["measuredBy"])
        self.assertIn("Charger 效率", html)
        self.assertIn("量測人員 ID", html)
        self.client.force_login(self.viewer)
        _, data, _ = self.history()
        self.assertEqual(data[0]["measuredBy"], self.staff_account.public_id)

    def test_staff_gets_manage_link(self):
        self.client.force_login(self.staff)
        tab, _, _ = self.history()
        self.assertIn('data-can-manage="1"', tab)
        self.assertIn(f'data-manage-url="{reverse("history:list")}"', tab)
