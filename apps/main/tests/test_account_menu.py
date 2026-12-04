from pathlib import Path
from subprocess import run

from django.test import TestCase
from django.urls import reverse

from apps.accounts.tests.helpers import manager_user, platform_user


class AccountMenuTests(TestCase):
    def test_role_links_on_both_pages(self):
        accounts = [None, platform_user("reader"), manager_user("manager"), platform_user("boss", top_admin=True)]
        for user in accounts:
            top_admin = bool(user and user.is_superuser)
            self.client.logout()
            if user:
                self.client.force_login(user)
            for url in (reverse("main:index"), reverse("ICmanage:ic-home"), reverse("main:account-settings"),
                        reverse("ICmanage:ic-list", args=["rx"]), reverse("ICmanage:ic-list", args=["charger"])):
                response = self.client.get(url, follow=True)
                self.assertContains(response, 'class="account-menu"', count=1)
                panel = response.content.decode().split('<nav class="account-panel"', 1)[1].split('</nav>', 1)[0]
                self.assertEqual(panel.count('<a '), 2)
                self.assertNotIn("歷史數據管理", panel)
                if top_admin:
                    self.assertIn(reverse("accounts:permissions"), panel)
                    self.assertNotIn(reverse("ICmanage:ic-home"), panel)
                    if url != reverse("main:account-settings"):
                        self.assertEqual(response.redirect_chain[-1][0], reverse("accounts:permissions"))
                else:
                    self.assertIn(reverse("ICmanage:ic-home"), panel)
                self.assertIn(reverse("main:account-settings"), panel)
                self.assertNotIn("登出", panel)
                self.assertNotIn("RX IC", panel)
            if not top_admin:
                home = self.client.get(reverse("ICmanage:ic-home"), follow=True)
                self.assertRedirects(home, "rx/")
                self.assertEqual(home.context["kind"], "rx")
                self.assertContains(home, 'aria-current="page">🔌 RX IC')
                self.assertContains(home, reverse("ICmanage:ic-list", args=["rx"]))
                self.assertContains(home, reverse("ICmanage:ic-list", args=["charger"]))
            settings = self.client.get(reverse("main:account-settings"))
            if top_admin:
                self.assertContains(settings, reverse("accounts:permissions"))
                self.assertContains(settings, "最高管理員")
            else:
                self.assertNotContains(settings, reverse("accounts:permissions"))
            if user:
                self.assertContains(settings, f'action="{reverse("logout")}"')
                self.assertContains(settings, 'name="csrfmiddlewaretoken"')
            else:
                self.assertContains(settings, "目前尚未登入")
                self.assertNotContains(settings, "登出")
        self.client.force_login(accounts[2])
        self.assertContains(self.client.get(reverse("main:account-settings")), "IC 資料管理、歷史數據管理")

    def test_keyboard_and_outside_click(self):
        run(["node", str(Path(__file__).parent / "js/account_menu.cjs")], check=True)
