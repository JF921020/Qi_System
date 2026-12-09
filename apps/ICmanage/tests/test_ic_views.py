from io import BytesIO
from pathlib import Path
from subprocess import CalledProcessError, run
from urllib.parse import urljoin

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from apps.accounts.tests.helpers import manager_user
from django.test import Client, TestCase
from django.urls import reverse
from openpyxl import Workbook

from apps.main.tests import helpers as main_tests

from ..importer import read_curve
from ..models import ICSetting


class ICManagementTests(TestCase):
    def setUp(self):
        self.manager = manager_user("manager")
        self.client.force_login(self.manager)

    def test_live_search_and_sorting(self):
        run(["node", str(Path(__file__).parent / "js/ic_list.cjs")], check=True)
        for kind in ("rx", "charger"):
            response = self.client.get(reverse("ICmanage:ic-list", args=[kind]), {"q": "<missing>"})
            self.assertEqual(len(response.context["items"]), ICSetting.objects.filter(kind=kind).count())
            self.assertContains(response, 'value="&lt;missing&gt;"')
            self.assertContains(response, 'ICmanage/ic-list.js')
            self.assertContains(response, 'id="ic-sort"', count=1)
            self.assertContains(response, '最後修改時間：新到舊')
            self.assertContains(response, '<th scope="col">最後修改時間</th>', html=True)
            self.assertNotContains(response, 'class="sort-button"')

    def test_updated_time_changes_on_edit_and_is_displayed(self):
        from datetime import timedelta

        from django.utils import timezone

        item = ICSetting.objects.create(kind="rx", name="時間測試", model_number="TEST", mode="fixed", efficiency=80)
        previous = timezone.now() - timedelta(days=1)
        ICSetting.objects.filter(pk=item.pk).update(updated_at=previous)
        item.name = "時間測試更新"
        item.save()
        item.refresh_from_db()
        self.assertGreater(item.updated_at, previous)
        response = self.client.get(reverse("ICmanage:ic-list", args=["rx"]))
        self.assertContains(response, timezone.localtime(item.updated_at).strftime('%Y-%m-%d %H:%M:%S'))
        self.assertContains(response, f'data-updated="{int(item.updated_at.timestamp())}"')

    def test_import_is_the_only_creation_entry(self):
        before = ICSetting.objects.count()
        for kind in ("rx", "charger"):
            page = self.client.get(reverse("ICmanage:ic-list", args=[kind]))
            self.assertContains(page, reverse("ICmanage:ic-import", args=[kind]))
            self.assertNotContains(page, "新增命名設定")
            self.assertEqual(self.client.get(f"/ics/{kind}/new/").status_code, 404)
            self.assertEqual(self.client.post(f"/ics/{kind}/new/", self.data()).status_code, 404)
        self.assertNotContains(self.client.get(reverse("main:index")), "digDatabaseSave")
        self.assertEqual(ICSetting.objects.count(), before)

    def test_sample_workbook_download_links(self):
        from django.contrib.staticfiles import finders
        from django.templatetags.static import static
        for kind, filename in (("rx", "Rx_IC.xlsx"), ("charger", "Charger_IC.xlsx")):
            url = static(f"ICmanage/samples/{filename}")
            self.assertTrue(finders.find(f"ICmanage/samples/{filename}"), filename)
            for route in ("ic-list", "ic-import"):
                page = self.client.get(reverse("ICmanage:" + route, args=[kind]))
                self.assertContains(page, f'href="{url}"')
                self.assertContains(page, "下載範例資料")

    def test_fixed_efficiency_display_rounds_without_changing_stored_value(self):
        item = ICSetting.objects.get(code="cps4019")
        item.mode, item.efficiency, item.points = "fixed", 92.35, []
        item.save()
        self.assertContains(self.client.get(reverse("ICmanage:ic-list", args=["rx"])), "92.4%")
        item.refresh_from_db()
        self.assertEqual(item.efficiency, 92.35)

    def test_ic_status_is_not_exposed_in_management_or_catalog(self):
        for kind in ("rx", "charger"):
            for route in ("ic-list", "ic-import"):
                page = self.client.get(reverse("ICmanage:" + route, args=[kind]))
                self.assertNotContains(page, 'class="badge pending"')
                self.assertNotContains(page, 'name="provisional"')
                self.assertNotContains(page, "<th>狀態</th>")
        catalog = self.client.get(reverse("main:index")).context["curves"]
        self.assertNotIn("rxPending", catalog)
        self.assertNotIn("chargerPending", catalog)

    def test_crud_redirects_preserve_proxy_prefix(self):
        for kind in ("rx", "charger"):
            item = ICSetting.objects.filter(kind=kind).first()
            edit_url = reverse("ICmanage:ic-edit", args=[kind, item.pk])
            edited = self.client.post(edit_url, self.data())
            delete_url = reverse("ICmanage:ic-delete", args=[kind, item.pk])
            deleted = self.client.post(delete_url)
            for url, response in ((edit_url, edited), (delete_url, deleted)):
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith("../"))
                for prefix in ("", "/proxy/8000"):
                    self.assertEqual(
                        urljoin(prefix + url, response["Location"]),
                        prefix + reverse("ICmanage:ic-list", args=[kind]),
                    )

    def data(self, **overrides):
        return {
            "name": "測試設定", "model_number": "TEST-01", "mode": "curve",
            "axis": "power", "points": "[[0, 60], [2, 80], [4, 90]]",
            "efficiency": "", "source": "測試條件",
            **overrides,
        }

    def test_seed_and_separate_lists(self):
        self.assertEqual(ICSetting.objects.count(), 12)
        for kind, own, other in [("rx", "CPS4019", "MP2733GQC-C04L"), ("charger", "MP2733GQC-C04L", "CPS4019")]:
            response = self.client.get(reverse("ICmanage:ic-list", args=[kind]))
            self.assertContains(response, own)
            self.assertNotContains(response, other)
        self.assertEqual(self.client.get("/ics/unknown/").status_code, 404)

    def test_named_crud_and_database_lookup(self):
        for kind in ("rx", "charger"):
            existing = ICSetting.objects.create(kind=kind, name="待編輯", model_number="TEST",
                                                mode="fixed", efficiency=80)
            response = self.client.post(reverse("ICmanage:ic-edit", args=[kind, existing.pk]), self.data())
            self.assertEqual(response.status_code, 302)
            item = ICSetting.objects.get(kind=kind, name="TEST-01")
            self.assertEqual(item.points, [[0, 60], [2, 80], [4, 90]])
            self.assertContains(self.client.get(reverse("main:index")), item.code)
            field = "rxIc" if kind == "rx" else "chargerIc"
            payload = {"state": {**main_tests.BASE_STATE, field + "Select": item.code, "sysPower": 3}}
            result = main_tests.calculate_js(payload["state"], self.client.get(reverse("main:index")).context["curves"])
            self.assertEqual(result[field + "Eff"], 85)
            self.assertNotIn("暫定", result["rxTip" if kind == "rx" else "chargerTip"])
            edit_url = reverse("ICmanage:ic-edit", args=[kind, item.pk])
            self.assertEqual(self.client.post(edit_url, self.data(name="已改名", mode="fixed", efficiency="77", points="")).status_code, 302)
            item.refresh_from_db()
            self.assertEqual(item.name, "TEST-01")  # 送出的設定名稱一律忽略
            self.assertEqual(item.points, [])
            result = main_tests.calculate_js(payload["state"], self.client.get(reverse("main:index")).context["curves"])
            self.assertEqual(result[field + "Eff"], 77)
            self.assertNotIn("暫定", result["rxTip" if kind == "rx" else "chargerTip"])
            delete_url = reverse("ICmanage:ic-delete", args=[kind, item.pk])
            self.assertEqual(self.client.get(delete_url).status_code, 200)
            self.assertTrue(ICSetting.objects.filter(pk=item.pk).exists())
            self.assertEqual(self.client.post(delete_url).status_code, 302)
            self.assertNotIn(item.code, self.client.get(reverse("main:index")).context["curves"][kind + "Fixed"])

    def test_invalid_data_and_duplicate_names(self):
        item = ICSetting.objects.get(code="cps4019")
        url = reverse("ICmanage:ic-edit", args=["rx", item.pk])
        invalid = [
            {"points": "[[0,70],[0,80],[2,90]]"},
            {"points": "[[0,70],[1,101],[2,90]]"},
            {"points": "[[0,70],[1,80]]"},
            {"points": "null"}, {"points": "not json"},
            {"points": "[[false,70],[1,80],[2,90]]"},
            {"mode": "fixed", "efficiency": "NaN"},
            {"mode": "fixed", "efficiency": "101"},
            {"mode": "fixed", "efficiency": ""},
            {"model_number": ""}, {"axis": "unknown"},
        ]
        for values in invalid:
            with self.subTest(values=values):
                response = self.client.post(url, self.data(**values))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.assertEqual(ICSetting.objects.count(), 12)
        self.client.post(url, self.data())
        other = ICSetting.objects.filter(kind="rx").exclude(pk=item.pk).first()
        response = self.client.post(reverse("ICmanage:ic-edit", args=["rx", other.pk]), self.data())
        self.assertIn("model_number", response.context["form"].errors)
        self.assertContains(response, "已有名稱為「TEST-01」的設定")
        self.assertEqual(ICSetting.objects.filter(name="TEST-01").count(), 1)

    def test_manager_access_csrf_and_kind_isolation(self):
        item = ICSetting.objects.get(code="cps4019")
        urls = [reverse("ICmanage:ic-edit", args=["rx", item.pk]), reverse("ICmanage:ic-delete", args=["rx", item.pk])]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(reverse("ICmanage:ic-delete", args=["charger", item.pk])).status_code, 404)
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.manager)
        for url in urls:
            self.assertEqual(secure.post(url, self.data()).status_code, 403)
        self.assertEqual(ICSetting.objects.count(), 12)

    def test_setting_name_is_read_only_and_follows_model_and_voltage(self):
        run(["node", "-e", "const {settingName: f} = require(process.argv[1]); const a = require('assert');"
             "a.strictEqual(f(' CPS4019 ', '3.8'), 'CPS4019_3.8V'); a.strictEqual(f('A', '5.0'), 'A_5V');"
             "a.strictEqual(f('A', ''), 'A');",
             str(Path(__file__).parents[1] / "static/ICmanage/ic-form.js")], check=True)
        item = ICSetting.objects.create(kind="rx", name="舊名稱", model_number="OLD", voltage=3.8, mode="fixed", efficiency=80)
        url = reverse("ICmanage:ic-edit", args=["rx", item.pk])
        page = self.client.get(url)
        self.assertContains(page, 'name="name" value="舊名稱"')
        self.assertContains(page, "disabled")
        self.assertContains(page, "ICmanage/ic-form.js")
        response = self.client.post(url, self.data(name="竄改名稱", model_number="NEW-IC", voltage="5.0",
                                                   mode="fixed", efficiency="80", points=""))
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual((item.name, item.model_number, item.voltage), ("NEW-IC_5V", "NEW-IC", 5.0))
        ICSetting.objects.create(kind="rx", name="TAKEN_3.8V", model_number="X", mode="fixed", efficiency=80)
        response = self.client.post(url, self.data(model_number="taken", voltage="3.8", mode="fixed", efficiency="80", points=""))
        self.assertIn("model_number", response.context["form"].errors)
        item.refresh_from_db()
        self.assertEqual(item.name, "NEW-IC_5V")

    def test_database_overrides_original_catalog_and_zero_fixed(self):
        item = ICSetting.objects.get(code="cps4019")
        self.client.post(reverse("ICmanage:ic-edit", args=["rx", item.pk]), self.data(mode="fixed", efficiency="0", points=""))
        payload = {"state": {**main_tests.BASE_STATE, "rxIcSelect": "cps4019"}}
        response = main_tests.calculate_js(payload["state"], self.client.get(reverse("main:index")).context["curves"])
        self.assertEqual(response["rxIcEff"], 0)
        self.assertIsNone(response["pInTotal"])

    def test_ma_curve_matches_ampere_curve_after_save_and_reload(self):
        for kind in ("rx", "charger"):
            existing = ICSetting.objects.filter(kind=kind).first()
            url = reverse("ICmanage:ic-edit", args=[kind, existing.pk])
            response = self.client.post(url, self.data(axis="ma", points="[[100, 80], [500, 92], [1000, 95]]"))
            self.assertEqual(response.status_code, 302)
            item = ICSetting.objects.get(kind=kind, name="TEST-01")
            self.assertEqual(item.axis, "ma")
            self.assertEqual(item.points[1], [500, 92])
            catalog = self.client.get(reverse("main:index")).context["curves"]
            self.assertEqual(catalog[kind][item.code]["axis"], "current")
            field = "rxIc" if kind == "rx" else "chargerIc"
            for current_ma, expected in [(100, 80), (500, 92), (750, 93.5), (1000, 95)]:
                state = {**main_tests.BASE_STATE, "batCapacity": current_ma, "batMaxC": 1,
                         field + "Select": item.code}
                result = main_tests.calculate_js(state, catalog)
                self.assertAlmostEqual(result[field + "Eff"], expected)
            for current_ma in (99, 1001, 1500):
                state = {**main_tests.BASE_STATE, "batCapacity": current_ma, "batMaxC": 1,
                         field + "Select": item.code}
                with self.assertRaises(CalledProcessError) as error:
                    main_tests.calculate_js(state, catalog)
                self.assertIn("充電電流超出允許範圍", error.exception.stderr)
            edit = self.client.get(reverse("ICmanage:ic-edit", args=[kind, item.pk]))
            self.assertEqual(edit.context["form"].initial["axis"], "ma")
            item.refresh_from_db()
            self.assertEqual(item.points[1], [500, 92])


class ICImportTests(TestCase):
    def setUp(self):
        self.client.force_login(manager_user("manager"))

    def test_import_file_selection_in_browser(self):
        run(["node", str(Path(__file__).parent / "js/ic_import.cjs")], check=True)

    def test_worksheet_discovery_and_explicit_selection(self):
        url = reverse("ICmanage:ic-import", args=["rx"])
        workbook = Workbook()
        workbook.active.title = "摘要"
        for title, efficiency in [("Rx_First", 80), (" Rx_Second ", 90)]:
            sheet = workbook.create_sheet(title)
            sheet.append(["current_ma", "efficiency_percent"])
            for current in (100, 500, 1000):
                sheet.append([current, efficiency])
        content = BytesIO()
        workbook.save(content)

        def upload():
            return SimpleUploadedFile("資料.XLSX", content.getvalue())

        before = ICSetting.objects.count()
        response = self.client.post(url, {"action": "worksheets", "file": upload()})
        self.assertEqual(response.json(), {"worksheets": ["摘要", "Rx_First", " Rx_Second "]})
        self.assertEqual(ICSetting.objects.count(), before)
        for selection, error_field in [("", "worksheet"), ("missing", "file")]:
            response = self.client.post(url, self.payload("", file=upload(), worksheet=selection))
            self.assertIn(error_field, response.context["form"].errors)
        self.assertEqual(ICSetting.objects.count(), before)
        response = self.client.post(url, self.payload("", file=upload(), worksheet=" Rx_Second "))
        self.assertEqual(response.status_code, 302)
        item = ICSetting.objects.get(name="Second_5V")
        self.assertEqual(item.points, [[100, 90], [500, 90], [1000, 90]])

    def test_worksheet_discovery_rejects_invalid_uploads_and_requires_manager_and_csrf(self):
        url = reverse("ICmanage:ic-import", args=["rx"])
        before = ICSetting.objects.count()
        for upload in (None, SimpleUploadedFile("bad.xlsx", b"not zip"),
                       SimpleUploadedFile("bad.csv", b"x"),
                       SimpleUploadedFile("large.xlsx", b"x" * (5 * 1024 * 1024 + 1))):
            data = {"action": "worksheets"}
            if upload:
                data["file"] = upload
            response = self.client.post(url, data)
            self.assertEqual(response.status_code, 400)
            self.assertIn("error", response.json())
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(get_user_model().objects.get(username="ad_manager"))
        self.assertEqual(secure.post(url, {"action": "worksheets"}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(url, {"action": "worksheets"}).status_code, 302)
        self.client.force_login(get_user_model().objects.create_user(username="viewer"))
        self.assertEqual(self.client.post(url, {"action": "worksheets"}).status_code, 403)
        self.assertEqual(ICSetting.objects.count(), before)

    def test_excel_import_uses_displayed_efficiency(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Charger_CPS5201"
        sheet.append(["Iout (mA)", "效率（小數）"])
        for current, value, fmt in [(100, 0.943, "0.0000"), (101, 0.94309, "0.0000"),
                                    (102, 0.9431799999999999, "0.0000"), (103, 0.94325, "0.0000"),
                                    (104, 0.9435, "0.0%")]:
            sheet.append([current, value])
            sheet.cell(sheet.max_row, 2).number_format = fmt
        data = BytesIO()
        workbook.save(data)
        result = read_curve(SimpleUploadedFile("curve.xlsx", data.getvalue()), sheet.title, 5)
        self.assertEqual(result["curves"][0]["points"], [[100, 94.3], [101, 94.31], [102, 94.32], [103, 94.33], [104, 94.4]])
        response = self.client.post(reverse("ICmanage:ic-import", args=["charger"]), self.payload(
            "", worksheet=sheet.title, file=SimpleUploadedFile("curve.xlsx", data.getvalue())))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ICSetting.objects.get(name="CPS5201_5V").points, result["curves"][0]["points"])

    def test_names_are_generated_from_filename_and_voltage(self):
        url = reverse("ICmanage:ic-import", args=["charger"])
        self.assertNotContains(self.client.get(url), 'name="name"')
        self.assertNotContains(self.client.get(url), 'name="model_number"')
        csv = "current_ma,efficiency_percent\n100,80\n500,90\n1000,95"
        for voltage in (5, 12):
            response = self.client.post(url, self.payload(
                csv, filename=f"Charger_MP2733_{voltage}V.CSV", voltage=str(voltage),
                name="ignored", model_number="ignored", worksheet="ignored"))
            self.assertEqual(response.status_code, 302)
            item = ICSetting.objects.get(name=f"MP2733_{voltage}V")
            self.assertEqual(item.model_number, "MP2733")
            self.assertIn(f"Charger_MP2733_{voltage}V", item.source)
        before = ICSetting.objects.count()
        response = self.client.post(url, self.payload(csv, filename="MP2733.csv"))
        self.assertIn("voltage", response.context["form"].errors)
        response = self.client.post(url, self.payload(csv, filename="X" * 120 + ".csv"))
        self.assertIn("file", response.context["form"].errors)
        self.assertEqual(ICSetting.objects.count(), before)

    def upload(self, text, filename="TEST.csv"):
        return SimpleUploadedFile(filename, text.encode("utf-8-sig"))

    def payload(self, text, filename="TEST.csv", **kwargs):
        return {"voltage": "5", "source": "實測", "file": self.upload(text, filename), **kwargs}

    def test_csv_saved_and_available_without_overwriting(self):
        text = "voltage_v,current_ma,efficiency_fraction\n5,1000,0.9\n12,100,\n5,100,0\n5,300,\n5,500,0.8\n"
        for kind in ("rx", "charger"):
            url = reverse("ICmanage:ic-import", args=[kind])
            self.assertContains(self.client.get(reverse("ICmanage:ic-list", args=[kind])), url)
            self.assertContains(self.client.get(url), 'multipart/form-data')
            response = self.client.post(url, self.payload(text))
            self.assertEqual(response.status_code, 302)
            self.assertEqual(urljoin("/proxy/8000" + url, response["Location"]),
                             "/proxy/8000" + reverse("ICmanage:ic-list", args=[kind]))
            item = ICSetting.objects.get(kind=kind, name="TEST_5V")
            self.assertEqual(item.points, [[100, 0], [500, 80], [1000, 90]])
            self.assertEqual(item.axis, "ma")
            self.assertIn("5V", item.source)
            page = self.client.get(reverse("main:index"))
            self.assertEqual(page.context["curves"][kind][item.code]["data"], [[0.1, 0], [0.5, 80], [1, 90]])
            response = self.client.post(url, self.payload(text))
            self.assertIn("file", response.context["form"].errors)
            self.assertEqual(ICSetting.objects.filter(kind=kind, name=item.name).count(), 1)

    def test_preview_then_confirm_with_fixed_names(self):
        text = "voltage_v,current_ma,efficiency_percent\n" + "".join(
            f"{v},{x},{e}\n" for v in (3.8, 4.2) for x, e in ((100, 80), (500, 90), (1000, 92)))
        for kind in ("rx", "charger"):
            url = reverse("ICmanage:ic-import", args=[kind])
            prefix = "Rx" if kind == "rx" else "Charger"
            self.assertContains(self.client.get(url), 'id="import-confirm"')
            ICSetting.objects.create(kind=kind, name="OLD_4.2V", model_number="MP2733", voltage=4.2,
                                     points=[[0, 1], [1, 2], [2, 3]])
            before = ICSetting.objects.count()
            response = self.client.post(url, self.payload(text, f"{prefix}_MP2733.csv", action="preview"))
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertEqual(ICSetting.objects.count(), before, "preview must not write")
            self.assertEqual(data["model_number"], "MP2733")
            self.assertEqual(data["detected_model_number"], "MP2733")
            self.assertEqual([(row["key"], row["name"], row["rejected"], row["count"]) for row in data["settings"]],
                             [("confirm_name:3.8", "MP2733_3.8V", False, 3),
                              ("confirm_name:4.2", "MP2733_4.2V", True, 3)])
            self.assertEqual((data["settings"][0]["x_min"], data["settings"][0]["eta_max"]), (100, 92))

            # A different confirmed model re-checks duplicates against that model.
            response = self.client.post(url, self.payload(text, f"{prefix}_MP2733.csv", action="preview",
                                                          confirm_model="MP2733B"))
            self.assertEqual([row["rejected"] for row in response.json()["settings"]], [False, False])

            for bad, message in [({"confirm_model": " "}, "型號不可空白")]:
                with self.subTest(kind=kind, bad=bad):
                    response = self.client.post(url, self.payload(text, f"{prefix}_MP2733.csv",
                                                                  **{"confirm_model": "MP2733B", **bad}))
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(message, " ".join(response.context["form"].non_field_errors()))
                    response = self.client.post(url, self.payload(text, f"{prefix}_MP2733.csv", action="preview",
                                                                  **{"confirm_model": "MP2733B", **bad}))
                    self.assertEqual(response.status_code, 400)
                    self.assertTrue(any(message in error for error in response.json()["errors"]))
            self.assertEqual(ICSetting.objects.count(), before)

            response = self.client.post(url, self.payload(text, f"{prefix}_MP2733.csv", confirm_model=" MP2733B ",
                                                          **{"confirm_name:3.8": " MP2733B 實測 3.8V ",
                                                             "confirm_name:4.2": "MP2733B_4.2V"}))
            self.assertEqual(response.status_code, 302)
            saved = ICSetting.objects.filter(kind=kind, model_number="MP2733B").order_by("voltage")
            self.assertEqual([(item.name, item.voltage) for item in saved],
                             [("MP2733B_3.8V", 3.8), ("MP2733B_4.2V", 4.2)],
                             "setting names are fixed to model_voltage; submitted names are ignored")
            self.assertIn(f"{prefix}_MP2733.csv", saved[0].source)

    def test_bad_uploads_never_write_and_csrf_is_required(self):
        url = reverse("ICmanage:ic-import", args=["rx"])
        header = "current_a,efficiency_percent\n"
        invalid = ["0,80\n0,90\n1,95", "0,80\n1,NaN\n2,90", "0,80\n1,101\n2,90",
                   "0,80\n1,-1\n2,90", "0,80\n1,=80+1\n2,90", "0,80\n1,90",
                   "0,\n1,\n2,", "-1,80\n1,90\n2,95", "0,80\n1,Infinity\n2,90"]
        before = ICSetting.objects.count()
        for rows in invalid:
            with self.subTest(rows=rows):
                response = self.client.post(url, self.payload(header + rows))
                self.assertEqual(response.status_code, 200)
                self.assertIn("file", response.context["form"].errors)
        for upload in [SimpleUploadedFile("bad.xlsx", b"not zip"),
                       SimpleUploadedFile("bad.txt", b"x"),
                       SimpleUploadedFile("large.csv", b"x" * (5 * 1024 * 1024 + 1))]:
            response = self.client.post(url, self.payload("", file=upload, worksheet="Test"))
            self.assertIn("file", response.context["form"].errors)
        self.assertEqual(ICSetting.objects.count(), before)
        self.assertEqual(Client(enforce_csrf_checks=True).post(url, self.payload(header + "0,80\n1,85\n2,90")).status_code, 403)
        self.assertEqual(self.client.get("/ics/unknown/import/").status_code, 404)

    def test_excel_voltage_units_linear_model_and_dense_curve(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Charger_Test"
        sheet.append(["Charger test"])
        sheet.append(["理論值，非實測"])
        sheet.append(["VIN (V)", "Iout (mA)", "VBAT (V)", "效率（小數）", "Pout (W)"])
        for i in range(100, 1601):
            sheet.append([5, i, 3.8, 0.7 + min(i, 800) / 10000, i * 0.0038])
        sheet.append([12, 100, 3.8, None])
        data = BytesIO()
        workbook.save(data)
        def upload():
            return SimpleUploadedFile("curve.xlsx", data.getvalue())
        result = read_curve(upload(), "Charger_Test", 5)
        self.assertEqual(result["count"], 1501)
        self.assertEqual(len(result["curves"][0]["points"]), 1501)
        self.assertEqual(result["axis"], "ma")
        self.assertEqual([point[0] for point in result["curves"][0]["points"]], list(range(100, 1601)))
        self.assertNotIn("notes", result)
        for sheet_name, voltage in [("missing", 5)]:
            with self.assertRaises(ValueError):
                read_curve(upload(), sheet_name, voltage)
        url = reverse("ICmanage:ic-import", args=["charger"])
        response = self.client.post(url, self.payload("", file=upload(), worksheet="Charger_Test"))
        self.assertEqual(response.status_code, 302)
        item = ICSetting.objects.get(name="Test_3.8V")
        self.assertEqual(item.points, result["curves"][0]["points"])
        self.assertNotIn("理論值", item.source)
        self.assertIn("Charger_Test", item.source)
        self.assertEqual(item.model_number, "Test")

    def test_linear_charger_sheets_import_5v_and_explain_missing_12v_data(self):
        url = reverse("ICmanage:ic-import", args=["charger"])
        for model, currents in [("BQ25180", (5, 500, 1000)), ("MAX17330", (350, 700, 1129))]:
            workbook = Workbook()
            workbook.remove(workbook.active)
            for voltage in (5, 12):
                sheet = workbook.create_sheet(f"Charger_{model}_{voltage}V")
                sheet.append([f"Charger {model}：{voltage}V 每 1mA 效率表"])
                sheet.append(["線性充電簡化模型，VBAT=3.8V；12V 效率留空。"])
                sheet.append(["VIN (V)", "Iout (mA)", "VBAT (V)", "效率（小數）",
                              "Pout (W)", "Pin 估算 (W)", "是否支援", "備註"])
                for current in currents:
                    sheet.append([voltage, current, 3.8, 0.76 if voltage == 5 else None,
                                  current * 3.8 / 1000, current * voltage / 1000])
                    sheet.cell(sheet.max_row, 4).number_format = "0.0000"
            content = BytesIO()
            workbook.save(content)

            def payload(voltage, sheet_voltage, model=model, content=content):
                return self.payload("", voltage=str(voltage), worksheet=f"Charger_{model}_{sheet_voltage}V",
                                    file=SimpleUploadedFile("linear.xlsx", content.getvalue()))

            with self.subTest(model=model):
                response = self.client.post(url, payload(5, 5))
                self.assertEqual(response.status_code, 302)
                item = ICSetting.objects.get(name=f"{model}_3.8V")
                self.assertEqual(item.axis, "ma")
                self.assertEqual(item.points, [[current, 76] for current in currents])
                self.assertNotIn("線性充電簡化模型", item.source)
                before = ICSetting.objects.count()
                for voltage, sheet_voltage, message in [
                    (12, 12, "效率欄全部空白"),
                    (5, 12, "效率欄全部空白"),
                ]:
                    response = self.client.post(url, payload(voltage, sheet_voltage))
                    self.assertContains(response, message)
                    self.assertIn("file", response.context["form"].errors)
                self.assertEqual(ICSetting.objects.count(), before)

    def test_filename_strips_only_category_prefix(self):
        url = reverse("ICmanage:ic-import", args=["rx"])
        page = self.client.get(url)
        self.assertNotContains(page, 'name="model_number"')
        self.assertContains(page, 'name="worksheet"')
        csv = "current_ma,efficiency_percent\n100,80\n500,90\n1000,95"
        for entered, expected in [
            ("Rx_CV8045D", "CV8045D"), ("CHERGER_MP2733", "MP2733"),
            ("charger-Test", "Test"), ("rX Test", "Test"),
            ("MP2733", "MP2733"), ("RX123", "RX123"), ("TEST_RX_01", "TEST_RX_01"),
        ]:
            with self.subTest(entered=entered):
                response = self.client.post(url, self.payload(csv, filename=entered + ".csv"))
                self.assertEqual(response.status_code, 302)
                item = ICSetting.objects.get(name=f"{expected}_5V")
                self.assertEqual(item.model_number, expected)
                item.delete()
        before = ICSetting.objects.count()
        for entered in ("Rx", "cherger_", "Charger - ", "_5V"):
            response = self.client.post(url, self.payload(csv, filename=entered + ".csv"))
            self.assertIn("file", response.context["form"].errors)
        self.assertEqual(ICSetting.objects.count(), before)

    def test_power_csv_and_row_limit(self):
        result = read_curve(self.upload("power_w,efficiency_percent\n0,0.5\n1,0.7\n2,0.9"), "", 5)
        self.assertEqual(result["axis"], "power")
        self.assertEqual(result["curves"][0]["points"][0], [0, 0.5])
        with self.assertRaises(ValueError):
            read_curve(self.upload("current_a,efficiency_percent\n" + "1,80\n" * 10000), "", 5)

    def test_collinear_csv_points_are_all_saved(self):
        expected = [[i, 80] for i in range(1501)]
        csv = "current_ma,efficiency_percent\n" + "\n".join(f"{x},{eta}" for x, eta in reversed(expected))
        response = self.client.post(reverse("ICmanage:ic-import", args=["rx"]),
                                    self.payload(csv, filename="Collinear.csv"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ICSetting.objects.get(name="Collinear_5V").points, expected)

    def test_dense_non_collinear_curve_import_save_and_calculation(self):
        # 9999 data rows plus the header reach the existing upload row limit.
        csv = "current_ma,efficiency_percent\n" + "\n".join(
            f"{i},{80 + i % 2}" for i in range(9999)
        )
        response = self.client.post(
            reverse("ICmanage:ic-import", args=["charger"]),
            self.payload(csv, filename="Dense.csv"),
        )
        self.assertEqual(response.status_code, 302)
        item = ICSetting.objects.get(name="Dense_5V")
        self.assertEqual(len(item.points), 9999)
        catalog = self.client.get(reverse("main:index")).context["curves"]
        state = {**main_tests.BASE_STATE, "chargerIcSelect": item.code,
                 "batCapacity": 500.5, "batMaxC": 1}
        self.assertAlmostEqual(main_tests.calculate_js(state, catalog)["chargerIcEff"], 80.5)
        item.points.append([9999, 81])
        item.full_clean()  # Exactly 10000 points are also valid for manual editing.
        item.points.append([10000, 80])
        with self.assertRaises(ValidationError):
            item.full_clean()


class ICAuditTests(TestCase):
    def test_edit_and_delete_are_audited(self):
        self.client.force_login(manager_user("carol"))
        item = ICSetting.objects.create(kind="rx", name="RX-A", model_number="A1", mode="fixed", efficiency=80)
        with self.assertLogs("qi.audit", "INFO") as logs:
            self.client.post(reverse("ICmanage:ic-delete", args=["rx", item.pk]))
        self.assertFalse(ICSetting.objects.filter(pk=item.pk).exists())
        self.assertIn(f"IC 設定刪除：RX-A（id={item.pk}，型號 A1", "\n".join(logs.output))
        self.assertIn("carol", "\n".join(logs.output))
