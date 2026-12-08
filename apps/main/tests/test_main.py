import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.staticfiles import finders
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

APP_DIR = Path(__file__).resolve().parents[1]
JS_DIR = Path(__file__).parent / "js"


class StaticDeploymentTests(SimpleTestCase):
    def test_collected_assets_are_served_without_debug(self):
        with TemporaryDirectory() as static_root:
            with self.settings(DEBUG=False, STATIC_ROOT=static_root):
                call_command("collectstatic", interactive=False, verbosity=0)
                client = Client()
                assets = [
                    path.relative_to(app / "static").as_posix()
                    for app in (APP_DIR, APP_DIR.parent / "ICmanage")
                    for path in (app / "static").rglob("*")
                    if path.suffix in (".css", ".js")
                ]
                self.assertTrue(assets)
                for asset in [*assets, "admin/css/base.css"]:
                    with self.subTest(asset=asset):
                        response = client.get(f"/static/{asset}")
                        try:
                            self.assertEqual(response.status_code, 200)
                            self.assertTrue(b"".join(response.streaming_content))
                        finally:
                            response.close()


class MainPageTests(TestCase):
    def test_page_and_static_assets(self):
        response = self.client.get(reverse("main:index"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "main/index.html")
        for tab in ("calc", "layout", "qi2", "history", "advisor"):
            with self.subTest(tab=tab):
                self.assertTemplateUsed(response, f"main/tabs/{tab}.html")
        self.assertContains(response, "Qi無線充電預測工具")
        assets = (
            "qi-tool.css", "qi-tool-core.js", "qi-tool-layout.js",
            "qi-tool-calculation.js", "qi-tool-events.js",
            "qi-tool-history-data.js", "qi-tool-history.js",
            "qi-tool-advisor.js", "qi-tool-digitizer.js", "qi-tool-app.js",
        )
        for asset in assets:
            self.assertContains(response, f'/static/main/{asset}')
            self.assertIsNotNone(finders.find(f"main/{asset}"))
        self.assertIsNone(re.search(r'<input(?=[^>]*type="number")(?![^>]*min="0")[^>]*>', response.content.decode()))
        self.assertIsNone(re.search(r'on\w+="[^"]*\bevent\b', response.content.decode()))
        self.assertNotContains(response, "{%")
        for ic in response.context["ic_settings"]:
            self.assertContains(response, f'data-ic-name="{ic.name}"')
        # 線圈四項輸入的上下限（前端比照充電電流顯示紅字並停止計算）
        self.assertContains(response, 'id="qi-coil-limits"')
        self.assertTrue(response.context["coil_limits"]["ACP925"]["coilT"]["fixed"])
        for warning in ("coilSizeWarning", "rxLWarning"):
            self.assertContains(response, f'id="{warning}"')
        self.assertNotContains(response, "readonly")

    def test_stylesheets_are_cache_busted(self):
        # A stale cached qi-tool.css leaves new markup (e.g. the history table) unstyled.
        for url in (reverse("main:index"), reverse("ICmanage:ic-list", args=["rx"])):
            with self.subTest(url=url):
                self.assertRegex(self.client.get(url).content.decode(), r"/static/main/qi-tool\.css\?v=[1-9]\d+")

    def test_form_controls_have_accessible_labels(self):
        html = self.client.get(reverse("main:index")).content.decode()
        for tag in re.findall(r"<(?:input|select|textarea)\b[^>]*>", html):
            if re.search(r'\btype=["\']hidden["\']', tag):
                continue
            control_id = re.search(r'\bid=["\']([^"\']+)["\']', tag)
            self.assertIsNotNone(control_id, tag)
            if re.search(r'\baria-label(?:ledby)?=["\'][^"\']+["\']', tag):
                continue
            self.assertRegex(
                html, rf'<label\b[^>]*\bfor=["\']{re.escape(control_id.group(1))}["\']'
            )


class CalculationTests(TestCase):
    def test_browser_calculation(self):
        subprocess.run(["node", str(JS_DIR / "calculation.cjs")], check=True)
        subprocess.run(["node", str(JS_DIR / "request_flow.cjs")], check=True)
        subprocess.run(["node", str(JS_DIR / "coil_model_flow.cjs")], check=True)

    def test_no_calculation_api(self):
        self.assertEqual(self.client.get("/api/main/").status_code, 404)
        self.assertNotContains(self.client.get(reverse("main:index")), "data-calculate-url")
