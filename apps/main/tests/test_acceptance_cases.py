"""補齊自動驗收報告（驗收結果摘要.md）中原本沒有單元測試的項目。

測試名稱以驗收案例編號開頭（test_tc_02_07_…），方便對照。原本已有測試涵蓋的案例不在此重複，
對照表見各類別的說明。畫面互動（分頁切換、檢視切換、篩選、放大圖片、匯出訊息、紀錄視窗預填等）
由 js/acceptance_cases.cjs 以 Node.js 執行瀏覽器端程式驗證。
"""

import json
import re
import subprocess
import time
from pathlib import Path

from django.test import TestCase
from django.urls import reverse

from apps.accounts.tests.helpers import platform_user
from apps.history.models import HistoryRecord
from apps.ICmanage.models import ICSetting
from apps.prediction.coil_defaults import DEFAULT_MODEL, MODELS

JS_DIR = Path(__file__).parent / "js"


def element(html, pattern):
    """回傳第一個符合 pattern 的片段；找不到時讓測試失敗並指出找的是什麼。"""
    match = re.search(pattern, html, re.S)
    assert match, f"頁面找不到：{pattern}"
    return match.group(0)


def select_block(html, select_id):
    return element(html, rf'<select id="{select_id}"[^>]*>.*?</select>')


class StartPageTests(TestCase):
    """TC-01 開始使用。已有測試：01-06 test_login_page_shows_the_ad_form、01-07 test_role_matrix…、
    01-09 test_record_button_and_dialog_only_for_staff、01-10 test_rejected_credentials。"""

    def index(self):
        return self.client.get(reverse("main:index")).content.decode()

    def test_tc_01_01_page_loads_with_all_scripts(self):
        response = self.client.get(reverse("main:index"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for name in ("core", "layout", "calculation", "coil-model", "events", "history-data",
                     "history", "history-record", "advisor", "digitizer", "app"):
            with self.subTest(script=name):
                self.assertIn(f"main/qi-tool-{name}.js", html)
        # 瀏覽器端模組可載入且初始化不拋錯，由 acceptance_cases.cjs 驗證

    def test_tc_01_02_five_tabs_and_their_views(self):
        html = self.index()
        for tab, label in (("calc", "效能計算"), ("layout", "空間架構"), ("qi2", "相容Qi 2定位"),
                           ("history", "歷史數據"), ("advisor", "智慧反推")):
            with self.subTest(tab=tab):
                button = element(html, rf'<li id="tab-{tab}"[^>]*>[^<]*</li>')
                self.assertIn(f"switchDisplayTab('{tab}')", button)
                self.assertIn(label, button)
        for view in ("calc", "layout", "history", "advisor"):  # 相容Qi2定位沿用空間架構的畫面
            with self.subTest(view=view):
                self.assertRegex(html, rf'<div id="view-{view}" class="view-content')

    def test_tc_01_03_calculate_button_and_account_menu(self):
        html = self.index()
        button = element(html, r'<button[^>]*onclick="triggerCalc\(\)"[^>]*>[^<]*</button>')
        self.assertIn("立即計算", button)
        menu = element(html, r'class="account-menu".*?</nav>|class="account-menu".*?</div>\s*</div>')
        self.assertIn(reverse("ICmanage:ic-home"), menu)
        self.assertIn(reverse("main:account-settings"), menu)

    def test_tc_01_04_guest_identity_and_no_record_button(self):
        html = self.index()
        self.assertIn("訪客", element(html, r'<span class="account-identity">.*?</span>'))
        self.assertNotIn('id="histRecordBtn"', html)

    def test_tc_01_05_account_settings_offers_login_when_signed_out(self):
        response = self.client.get(reverse("main:account-settings"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "目前尚未登入")
        self.assertContains(response, f'href="{reverse("login")}?next=')
        self.assertNotContains(response, f'action="{reverse("logout")}"')

    def test_tc_01_08_account_settings_shows_id_account_method_and_role(self):
        user = platform_user("alice")
        self.client.force_login(user)
        account = user.platform_user
        response = self.client.get(reverse("main:account-settings"))
        html = response.content.decode()
        for label, value in (("平台使用者 ID", account.public_id), ("AD 帳號", "alice"),
                             ("登入方式", account.login_method)):
            with self.subTest(label=label):
                self.assertRegex(html, rf"<dt>{label}</dt><dd[^>]*>{re.escape(str(value))}</dd>")
        self.assertContains(response, "身分：平台使用者（可使用所有平台功能）")
        self.assertContains(response, f'action="{reverse("logout")}"')


class CalculationPageTests(TestCase):
    """TC-02 效能計算。已有測試：02-01／02-09 coil_model_flow.cjs、02-02～04／02-06／02-11 request_flow.cjs。"""

    def setUp(self):
        self.rx = ICSetting.objects.create(kind="rx", name="ACCRX_5V", model_number="ACCRX", mode="fixed", efficiency=85)
        self.charger = ICSetting.objects.create(kind="charger", name="ACCCH_5V", model_number="ACCCH",
                                                mode="fixed", efficiency=92)
        self.html = self.client.get(reverse("main:index")).content.decode()

    def test_tc_02_05_ic_selects_list_database_models_and_custom_option(self):
        for select_id, item in (("rxIcSelect", self.rx), ("chargerIcSelect", self.charger)):
            with self.subTest(select=select_id):
                block = select_block(self.html, select_id)
                self.assertIn(f'value="{item.code}"', block)
                self.assertIn(item.name, block)
                self.assertIn('<option value="custom">⚙️ 自訂效率（本次計算）</option>', block)
                other = self.charger if item is self.rx else self.rx
                self.assertNotIn(f'value="{other.code}"', block, "Rx 與 Charger 選單不可混用")

    def test_tc_02_07_coil_model_select_in_coil_section(self):
        coil_section = element(self.html, r'<div id="pane-coil".*?<!-- e\.|<div id="pane-coil".*')
        self.assertIn('<label for="coilModel">線圈型號', coil_section)
        block = select_block(coil_section, "coilModel")
        values = re.findall(r'<option value="([^"]+)"', block)
        self.assertEqual(values, list(MODELS))
        self.assertRegex(block, rf'<option value="{DEFAULT_MODEL}"[^>]*\sselected>')
        for name in ("coil-x", "coil-y", "coil-t", "rx-l"):
            self.assertIn(f"data-{name}=", block)
        presets = json.loads(element(self.html, r'<script id="qi-coil-presets" type="application/json">(.*?)</script>')
                             .split(">", 1)[1].rsplit("</script>", 1)[0])
        self.assertEqual(set(presets), set(MODELS))
        self.assertEqual(presets[DEFAULT_MODEL]["kVal"], 0.75)

    def test_tc_02_08_four_coil_inputs_are_editable_numbers(self):
        for field in ("coilX", "coilY", "coilT", "rxL"):
            with self.subTest(field=field):
                tag = element(self.html, rf'<input[^>]*id="{field}"[^>]*>')
                self.assertIn('type="number"', tag)
                self.assertNotIn("disabled", tag)
                self.assertNotIn("readonly", tag)
        # 修改後即時重算由 acceptance_cases.cjs 驗證

    def test_tc_02_10_ic_tips_are_shown_next_to_efficiency(self):
        for tip in ("rxTip", "chargerTip"):
            with self.subTest(tip=tip):
                self.assertRegex(self.html, rf'<div id="{tip}" class="ic-tip"')
        # 查表依據文字（「依 0.40A 查表」）由 acceptance_cases.cjs 驗證

    def test_tc_02_12_calculate_now_button_runs_the_calculation(self):
        self.assertRegex(self.html, r'<button type="button" class="btn-calc" onclick="triggerCalc\(\)">▶ 立即計算</button>')
        # triggerCalc() 完成計算且無錯誤訊息由 acceptance_cases.cjs 驗證


class ICManagementPageTests(TestCase):
    """TC-03 IC 管理。已有測試：03-01 test_links_on_both_pages、03-03／03-04 test_live_search_and_sorting、
    03-05 curve_workbench.cjs、03-11 test_manual_and_auto_voltage_csv、03-12 test_csv_saved_and_available…、
    03-13 test_manual_duplicate_shows_field_error…、03-14 test_bad_uploads_never_write…、
    03-15 test_worksheet_discovery_and_explicit_selection、03-16 test_named_crud…。"""

    def setUp(self):
        self.item = ICSetting.objects.create(kind="rx", name="ACCLIST_5V", model_number="ACCLIST", mode="fixed",
                                             efficiency=88, source="驗收測試資料")

    def list_page(self):
        return self.client.get(reverse("ICmanage:ic-list", args=["rx"])).content.decode()

    def test_tc_03_02_list_columns(self):
        html = self.list_page()
        headers = re.findall(r"<th[^>]*>([^<]+)", element(html, r"<thead>.*?</thead>"))
        self.assertEqual([h.strip() for h in headers], ["設定名稱 / 型號", "效率來源", "資料來源 / 條件", "最後修改時間", "操作"])
        self.assertIn("ACCLIST_5V", html)

    def test_tc_03_06_guest_can_only_view(self):
        html = self.list_page()
        self.assertIn("僅供檢視", html)
        self.assertIn("此頁可瀏覽 IC 資料；匯入、編輯及刪除需先以 AD 帳號登入。", html)
        for url in (reverse("ICmanage:ic-import", args=["rx"]),
                    reverse("ICmanage:ic-edit", args=["rx", self.item.pk]),
                    reverse("ICmanage:ic-delete", args=["rx", self.item.pk])):
            with self.subTest(url=url):
                self.assertNotIn(f'href="{url}"', html)

    def test_tc_03_17_delete_needs_confirmation(self):
        self.client.force_login(platform_user("alice"))
        url = reverse("ICmanage:ic-delete", args=["rx", self.item.pk])
        confirm = self.client.get(url)
        self.assertContains(confirm, "確定刪除「<strong>ACCLIST_5V</strong>」")
        self.assertContains(confirm, "確認刪除")
        self.assertTrue(ICSetting.objects.filter(pk=self.item.pk).exists(), "開啟確認頁不可刪除")
        self.client.post(url)
        self.assertFalse(ICSetting.objects.filter(pk=self.item.pk).exists())
        self.assertNotIn("ACCLIST_5V", self.list_page())


class HistoryPageTests(TestCase):
    """TC-04 歷史數據。已有測試：04-05 test_guest_and_viewer_see_no_records、04-13 test_create_returns_row_with_images、
    04-14 test_validation_errors_are_per_field、04-16 test_exports_rows_in_page_order、
    04-17 test_update_keeps_measurer_and_adds_images、04-18 test_delete_removes_images。"""

    def setUp(self):
        self.user = platform_user("alice")
        self.client.force_login(self.user)
        self.html = self.client.get(reverse("main:index")).content.decode()
        self.tab = element(self.html, r'<div id="view-history".*?<div id="histCardView"')

    def test_tc_04_01_table_and_card_view_buttons(self):
        self.assertIn("switchHistView('table')", element(self.tab, r'<button[^>]*id="histViewTableBtn"[^>]*>[^<]*'))
        self.assertIn("switchHistView('card')", element(self.tab, r'<button[^>]*id="histViewCardBtn"[^>]*>[^<]*'))
        self.assertIn("表格檢視", self.tab)
        self.assertIn("卡片檢視", self.tab)

    def test_tc_04_02_filters_and_clear_button(self):
        for select_id, label in (("filterCoilType", "線圈 TYPE"), ("filterShield", "隔磁片材質"),
                                 ("filterRxIc", "Rx IC 選型"), ("filterSize", "尺寸 / 面積")):
            with self.subTest(filter=select_id):
                self.assertIn(f'<label for="{select_id}">{label}</label>', self.tab)
                self.assertIn('<option value="">全部</option>', select_block(self.tab, select_id))
        self.assertIn('onclick="resetHistFilters()"', self.tab)
        self.assertIn("清除篩選", self.tab)

    def test_tc_04_03_table_column_groups(self):
        head = element(self.tab, r"<thead>.*?</thead>")
        groups = [g.strip() for g in re.findall(r'<th scope="colgroup"[^>]*>([^<]+)', head)]
        self.assertIn("機型", head)
        self.assertEqual(groups, ["IC", "電池 / 充電", "線圈", "量測人員"])

    def test_tc_04_04_export_button(self):
        self.assertIn('onclick="exportHistory()"', element(self.tab, r'<button[^>]*id="histExportBtn"[^>]*>[^<]*'))
        self.assertRegex(self.html, r'<div id="view-history"[^>]*data-export-url="[^"]+"')
        self.assertRegex(self.tab, r'<p id="histNotice"[^>]*role="status"')

    def test_tc_04_11_record_dialog_measurer_is_read_only(self):
        account = self.user.platform_user
        self.assertIn(f'data-user-id="{account.public_id}"', self.html)
        self.assertIn('data-user-name="alice"', self.html)
        # 量測人員以 <output> 顯示目前登入者，不是可編輯的輸入欄位
        self.assertRegex(self.html, r'<output id="histMeasurer"[^>]*>')
        self.assertNotRegex(self.html, r'<(input|select|textarea)[^>]*id="histMeasurer"')
        for field in ("capacity_mah", "voltage_v", "c_rate", "ls_uh", "coil_eff_pct", "rx_ic", "charger_ic"):
            with self.subTest(field=field):
                self.assertIn(f'id="hist_{field}"', self.html)
        # 由目前計算結果預填電池、線圈與 IC 由 acceptance_cases.cjs 驗證

    def test_tc_04_12_blank_model_is_rejected_without_saving(self):
        rx = ICSetting.objects.create(kind="rx", name="HRX_5V", model_number="HRX", mode="fixed", efficiency=85)
        charger = ICSetting.objects.create(kind="charger", name="HCH_5V", model_number="HCH", mode="fixed", efficiency=92)
        for blank in ("", "   "):
            with self.subTest(model=repr(blank)):
                response = self.client.post(reverse("history:record-create"), {
                    "model": blank, "rx_ic": rx.code, "charger_ic": charger.code,
                    "capacity_mah": 350, "voltage_v": 3.85, "c_rate": 1, "charge_time": "<1.5h"})
                self.assertEqual(response.status_code, 400)
                self.assertIn("model", response.json()["errors"])
        self.assertEqual(HistoryRecord.objects.count(), 0)


class OperationTests(TestCase):
    """TC-05 維運。已有測試：05-02 test_collected_assets_are_served_without_debug、05-03 test_role_matrix…。"""

    def test_tc_05_01_home_page_responds_within_five_seconds(self):
        start = time.perf_counter()
        response = self.client.get(reverse("main:index"))
        elapsed = time.perf_counter() - start
        self.assertEqual(response.status_code, 200)
        self.assertLess(elapsed, 5)


class BrowserBehaviourTests(TestCase):
    """畫面互動：TC-01-01／01-02、02-08／02-10／02-12、04-01／04-02／04-04／04-11／04-15。"""

    def test_acceptance_cases_in_browser_code(self):
        subprocess.run(["node", str(JS_DIR / "acceptance_cases.cjs")], check=True)
