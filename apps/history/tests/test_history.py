import io
import json
import re
import zipfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from PIL import Image

from apps.accounts.tests.helpers import platform_user
from apps.history.models import CoilImage, HistoryRecord
from apps.ICmanage.models import ICSetting


def png(name="coil.png", size=(20, 10), fmt="PNG"):
    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, fmt)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


PDF_BYTES = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def pdf(name="規格書.pdf"):
    return SimpleUploadedFile(name, PDF_BYTES, content_type="application/pdf")


def docx(name="測試報告.docx"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<w:document/>")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="application/octet-stream")


def record(**kwargs):
    return HistoryRecord.objects.create(**{"model": "ACP212", "capacity_mah": 820, "voltage_v": 3.6, **kwargs})


class Users:
    def setUp(self):
        self.staff = platform_user("manager")
        self.staff_account = self.staff.platform_user
        self.other = platform_user("manager2")
        self.other_account = self.other.platform_user
        self.viewer = platform_user("viewer", is_active=False)  # disabled account: may not view or change history
        self.rx = ICSetting.objects.create(kind="rx", name="TESTRX_3.8V", model_number="TESTRX", mode="fixed", efficiency=85)
        self.charger = ICSetting.objects.create(kind="charger", name="TESTCH_3.8V", model_number="TESTCH",
                                                mode="fixed", efficiency=92)


class PermissionTests(Users, TestCase):
    def test_old_management_pages_are_gone(self):
        self.client.force_login(self.staff)
        for url in ("/history/manage/", "/history/manage/new/", "/history/manage/1/edit/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_api_requires_signed_in_active_user(self):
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
                    self.assertIn("請先以 AD 帳號登入", response.json()["message"])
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
        return {"model": "BHC2505", "rx_ic": self.rx.code, "charger_ic": self.charger.code,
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
        disguised = png("disguised.png", fmt="BMP")  # BMP 內容配 .png 副檔名：不會進入 BMP 解碼器
        tiff = png("disguised.jpg", fmt="TIFF")
        cases = ((fake, "不是有效的圖片"), (big, "超過 3 MB"), (bmp, "格式不支援"),
                 (disguised, "格式不支援"), (tiff, "格式不支援"))
        for upload, message in cases:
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
        url = reverse("history:record-update", args=[item.pk])
        response = self.client.post(url, self.payload(charge_time="改", measured_by="someone-else", images=[png()]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.json()["created"], response.json()["record"]["chargeTime"]), (False, "改"))
        self.assertEqual(response.json()["record"]["measuredByName"], "manager")
        item.refresh_from_db()
        self.assertEqual((item.charge_time, item.measured_by, item.updated_by.username, item.rx_ic),
                         ("改", self.staff_account, "manager", self.rx))
        self.assertEqual(item.images.count(), 1)
        self.assertEqual(self.client.post(reverse("history:record-update", args=[item.pk + 99]),
                                          self.payload()).status_code, 404)

    def test_only_measurer_can_edit_or_delete(self):
        item = HistoryRecord.objects.get(pk=self.create(images=[png()]).json()["record"]["id"])
        image = item.images.get()
        self.client.force_login(self.other)
        for url, data in ((reverse("history:record-update", args=[item.pk]), self.payload(charge_time="改")),
                          (reverse("history:record-delete", args=[item.pk]), {}),
                          (reverse("history:image-delete", args=[item.pk, image.pk]), {})):
            with self.subTest(url=url):
                # Someone else's record looks exactly like a missing one.
                self.assertEqual(self.client.post(url, data).status_code, 404)
        item.refresh_from_db()
        self.assertEqual((item.charge_time, item.updated_by, item.images.count()), ("<1.5h", self.staff_account, 1))

    def test_record_without_measurer_stays_editable(self):
        item = record(charge_time="舊")
        response = self.client.post(reverse("history:record-update", args=[item.pk]),
                                    self.payload(model="ACP212", charge_time="新"))
        self.assertEqual(response.status_code, 200)
        item.refresh_from_db()
        self.assertEqual((item.charge_time, item.measured_by), ("新", None))

    def test_no_upload_limit_and_delete(self):
        item = record()
        url = reverse("history:record-update", args=[item.pk])
        data = {"model": item.model, "capacity_mah": 820, "voltage_v": 3.6, "c_rate": 1}
        self.assertEqual(self.client.post(url, {**data, "images": [png(f"{i}.png") for i in range(8)]}).status_code, 200)
        response = self.client.post(url, {**data, "images": [png(f"{i}.png") for i in range(8, 12)]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(item.images.count(), 12)
        image = item.images.first()
        delete = reverse("history:image-delete", args=[item.pk, image.pk])
        self.assertEqual(self.client.get(delete).status_code, 405)
        response = self.client.post(delete)
        self.assertEqual(len(response.json()["record"]["imageIds"]), 11)
        other = record(model="OTHER")
        self.assertEqual(self.client.post(reverse("history:image-delete",
                                                  args=[other.pk, item.images.first().pk])).status_code, 404)

    def test_documents_are_download_only(self):
        response = self.create(images=[png("a.png"), pdf(), docx()])
        self.assertEqual(response.status_code, 200)
        row = response.json()["record"]
        self.assertEqual((row["imageCount"], len(row["images"]), response.json()["added_images"]), (1, 1, 3))
        self.assertEqual([(f["name"], f["size"]) for f in row["files"]],
                         [("規格書.pdf", len(PDF_BYTES)), ("測試報告.docx", len(docx().read()))])
        served = self.client.get(row["files"][0]["url"])
        self.assertEqual(served["Content-Type"], "application/pdf")
        self.assertTrue(served["Content-Disposition"].startswith("attachment;"))
        self.assertIn("filename*=utf-8''", served["Content-Disposition"])
        word = self.client.get(row["files"][1]["url"])
        self.assertEqual(word["Content-Type"],
                         "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        self.assertTrue(word["Content-Disposition"].startswith("attachment;"))
        self.assertNotIn("Content-Disposition", self.client.get(row["images"][0]))
        item = HistoryRecord.objects.get(pk=row["id"])
        file = item.images.get(filename="規格書.pdf")
        self.assertEqual((file.width, file.height, file.is_image), (0, 0, False))
        response = self.client.post(reverse("history:image-delete", args=[item.pk, file.pk]))
        self.assertEqual([f["name"] for f in response.json()["record"]["files"]], ["測試報告.docx"])

    def test_fake_documents_are_rejected(self):
        cases = ((SimpleUploadedFile("x.pdf", b"<html>not pdf</html>"), "內容與副檔名 .pdf 不符"),
                 (SimpleUploadedFile("x.docx", b"PK\x03\x04garbage"), "內容與副檔名 .docx 不符"),
                 (SimpleUploadedFile("x.doc", PDF_BYTES), "內容與副檔名 .doc 不符"),
                 (SimpleUploadedFile("x.exe", b"MZ"), "格式不支援"),
                 (SimpleUploadedFile("big.pdf", PDF_BYTES + b"0" * (20 * 1024 * 1024)), "超過 20 MB"))
        for upload, message in cases:
            with self.subTest(name=upload.name):
                response = self.create(images=[upload])
                self.assertEqual(response.status_code, 400)
                self.assertIn(message, " ".join(response.json()["errors"]["images"]))
        self.assertFalse(HistoryRecord.objects.exists())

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
    def test_images_are_only_for_the_measurer(self):
        item = record(measured_by=self.staff_account)
        image = CoilImage.objects.create(record=item, data=b"\x89PNG", content_type="image/png", size=4, width=1, height=1)
        url = reverse("history:image", args=[image.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        for user in (self.viewer, self.other):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse("history:image", args=[image.pk + 99])).status_code, 404)

    def test_images_without_measurer_are_for_managers(self):
        image = CoilImage.objects.create(record=record(), data=b"\x89PNG", content_type="image/png",
                                         size=4, width=1, height=1)
        url = reverse("history:image", args=[image.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 200)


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

    def test_guest_and_viewer_see_no_records(self):
        tab, data, html = self.history()
        self.assertIn('data-can-manage="0"', tab)
        self.assertEqual(data, [])
        self.assertNotIn("X", "".join(re.findall(r'<script id="qi-history".*?</script>', html, re.S)))
        self.assertNotContains(self.client.get(reverse("main:index")), 'id="histRecordBtn"')
        self.client.force_login(self.viewer)
        tab, data, _ = self.history()
        self.assertIn('data-can-manage="0"', tab)
        self.assertEqual(data, [])

    def test_manager_sees_specs_and_images(self):
        self.client.force_login(self.staff)
        tab, data, html = self.history()
        self.assertIn('data-can-manage="1"', tab)
        self.assertNotIn("<b>X</b>", html)  # json_script escapes HTML
        self.assertEqual(data[0]["model"], "<b>X</b>")
        self.assertEqual((data[0]["rxKey"], data[0]["rxName"], data[0]["currentA"]), (self.rx.code, "TESTRX", 1.64))
        self.assertEqual(data[0]["images"], [reverse("history:image", args=[self.item.images.get().pk])])
        self.assertEqual(data[0]["imageCount"], 1)
        self.assertIsNone(data[0]["coilEff"])
        HistoryRecord.objects.filter(pk=self.item.pk).update(coil_eff_pct=81.5)
        self.assertEqual(self.history()[1][0]["coilEff"], 81.5)

    def test_only_measurer_sees_own_record(self):
        HistoryRecord.objects.filter(pk=self.item.pk).update(measured_by=self.staff_account)
        record(model="OTHER", measured_by=self.other_account)
        self.assertEqual(self.history()[1], [])
        self.client.force_login(self.staff)
        _, data, html = self.history()
        self.assertEqual([row["model"] for row in data], ["<b>X</b>"])
        self.assertEqual((data[0]["measuredBy"], data[0]["measuredByName"]), (self.staff_account.public_id, "manager"))
        self.assertIn("Charger 效率", html)
        self.assertIn(">名稱</th>", html)
        self.client.force_login(self.other)
        self.assertEqual([row["model"] for row in self.history()[1]], ["OTHER"])
        self.client.force_login(self.viewer)
        self.assertEqual(self.history()[1], [])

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
        self.assertIn('id="histMeasurer"', html)
        self.assertIn(f'data-user-id="{self.staff_account.public_id}"', tab)
        self.assertIn('data-user-name="manager"', tab)
        self.assertIn('name="images"', html)
        self.assertIn("qi-tool-history-record.js", html)


class ImageDecoderTests(TestCase):
    def test_only_allowed_formats_reach_pillow(self):
        from unittest.mock import patch

        from apps.history import images

        with patch.object(images.Image, "open", wraps=images.Image.open) as opened:
            images.read_image(png())
        self.assertEqual(set(opened.call_args.kwargs["formats"]), {"PNG", "JPEG", "WEBP", "GIF"})


class ExportTests(Users, TestCase):
    url = "/history/export/"

    def post(self, rows, client=None):
        return (client or self.client).post(self.url, {"rows": json.dumps(rows)})

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)

    def test_only_own_records_are_exported(self):
        mine = record(model="MINE", measured_by=self.staff_account)
        theirs = record(model="THEIRS", measured_by=self.other_account)
        rows = [{"id": theirs.pk}, {"id": mine.pk}]
        from openpyxl import load_workbook
        sheet = load_workbook(io.BytesIO(self.post(rows).content)).active
        self.assertEqual((sheet["A3"].value, sheet["A4"].value), ("MINE", None))
        self.assertEqual(self.post([{"id": theirs.pk}]).status_code, 400)
        for user in (None, self.viewer):
            client = Client()
            if user:
                client.force_login(user)
            self.assertEqual(self.post(rows, client).status_code, 400)

    def test_exports_rows_in_page_order(self):
        from openpyxl import load_workbook

        first = record(model="ACP212", rx_ic=self.rx, charger_ic=self.charger, c_rate=0.5, coil_type="dual copper wire",
                       coil_eff_pct=71.5, measured_by=self.staff_account)
        second = record(model="BBX100", capacity_mah=500, voltage_v=3.8)
        CoilImage.objects.create(record=first, data=PDF_BYTES, content_type="application/pdf", filename="規格書.pdf",
                                 size=len(PDF_BYTES), width=0, height=0)
        response = self.post([{"id": second.pk, "rxEff": None, "chEff": None},
                              {"id": first.pk, "rxEff": 85, "chEff": 92.25}])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"],
                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn(".xlsx", response["Content-Disposition"])
        sheet = load_workbook(io.BytesIO(response.content)).active
        self.assertEqual(sheet["A1"].value, "機型")
        self.assertEqual(sheet["B1"].value, "IC")
        self.assertEqual(sheet["D2"].value, "Rx 效率 (%)")
        self.assertEqual([sheet["A3"].value, sheet["A4"].value], ["BBX100", "ACP212"])
        self.assertIsNone(sheet["D3"].value)
        row = {sheet.cell(2, col).value: sheet.cell(4, col).value for col in range(2, sheet.max_column + 1)}
        self.assertEqual(row["Rx IC"], "TESTRX")
        self.assertEqual(row["Charger IC"], "TESTCH")
        self.assertEqual(row["Rx 效率 (%)"], 85)
        self.assertEqual(row["Charger 效率 (%)"], 92.25)
        self.assertAlmostEqual(row["電流 (A)"], 0.41)
        self.assertEqual(row["線圈效率 (%)"], 71.5)
        self.assertEqual(row["名稱"], "manager")
        self.assertEqual(row["文件"], "規格書.pdf")
        self.assertEqual(row["圖片數"], 0)

    def test_deleted_records_are_skipped(self):
        kept = record()
        response = self.post([{"id": kept.pk + 99}, {"id": kept.pk}])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.post([{"id": kept.pk + 99}]).status_code, 400)

    def test_rejects_bad_input(self):
        item = record()
        for rows in ([], {"id": 1}, [{"id": "1"}], [{"id": item.pk, "rxEff": 120}], [{"id": item.pk, "chEff": "x"}]):
            with self.subTest(rows=rows):
                self.assertEqual(self.post(rows).status_code, 400)
        self.assertEqual(self.client.post(self.url, {"rows": "not json"}).status_code, 400)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_requires_csrf(self):
        item = record()
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(self.post([{"id": item.pk}], client).status_code, 403)

    def test_main_page_has_export_button(self):
        page = self.client.get("/").content.decode()
        self.assertIn('id="histExportBtn"', page)
        self.assertIn('data-export-url="/history/export/"', page)
