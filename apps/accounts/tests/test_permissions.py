from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.accounts.models import PlatformUser
from apps.accounts.permissions import can_manage_history, can_manage_ic, is_top_admin

from .helpers import AD_SETTINGS, ad_login, platform_user


class PermissionPageTests(TestCase):
    url = reverse("accounts:permissions")

    def setUp(self):
        self.boss = platform_user("boss", top_admin=True)
        self.alice = platform_user("alice")
        self.account = self.alice.platform_user

    def test_only_top_admin_may_open_it(self):
        self.assertRedirects(self.client.get(self.url), f"{reverse('login')}?next={self.url}")
        for user in (self.alice, platform_user("carol", can_manage_ic=True, can_manage_history=True)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.post(self.url, {"account": self.account.pk, "can_manage_ic": "on",
                                                         "is_active": "on"}).status_code, 403)
        self.assertFalse(PlatformUser.objects.get(pk=self.account.pk).can_manage_ic)

    def test_top_admin_grants_and_revokes(self):
        self.client.force_login(self.boss)
        page = self.client.get(self.url)
        self.assertContains(page, "alice")
        self.assertContains(page, "IC 資料管理")
        self.assertContains(page, "歷史數據管理")
        response = self.client.post(self.url, {"account": self.account.pk, "can_manage_ic": "on", "is_active": "on"})
        self.assertRedirects(response, self.url)
        self.account.refresh_from_db()
        self.assertEqual((self.account.can_manage_ic, self.account.can_manage_history, self.account.is_active),
                         (True, False, True))
        self.assertTrue(can_manage_ic(self.alice.__class__.objects.get(pk=self.alice.pk)))
        self.assertFalse(can_manage_history(self.alice.__class__.objects.get(pk=self.alice.pk)))
        # Unchecked boxes revoke; unchecking "啟用" disables the account.
        self.client.post(self.url, {"account": self.account.pk})
        self.account.refresh_from_db()
        self.assertEqual((self.account.can_manage_ic, self.account.is_active), (False, False))
        self.assertFalse(self.account.auth_user.is_active)

    def test_top_admin_rows_cannot_be_changed_here(self):
        self.client.force_login(self.boss)
        response = self.client.post(self.url, {"account": self.boss.platform_user.pk, "can_manage_ic": "on"}, follow=True)
        self.assertContains(response, "PLATFORM_SUPERUSER_AD_USERS")
        boss = PlatformUser.objects.get(pk=self.boss.platform_user.pk)
        self.assertTrue(boss.is_active and not boss.can_manage_ic)

    def test_search(self):
        platform_user("zed")
        self.client.force_login(self.boss)
        page = self.client.get(self.url, {"q": "ALI"})
        self.assertContains(page, "alice")
        self.assertNotContains(page, "<strong>zed</strong>", html=False)

    def test_top_admin_is_kept_out_of_platform_features(self):
        self.client.force_login(self.boss)
        self.assertTrue(is_top_admin(self.boss))
        PlatformUser.objects.filter(pk=self.boss.platform_user.pk).update(can_manage_ic=True, can_manage_history=True)
        self.assertFalse(can_manage_ic(self.boss) or can_manage_history(self.boss))
        for url in (reverse("main:index"), reverse("ICmanage:ic-list", args=["rx"])):
            self.assertRedirects(self.client.get(url), self.url)
        self.assertEqual(self.client.post(reverse("prediction:coil-efficiency"), {}).status_code, 403)
        self.assertEqual(self.client.post(reverse("history:record-create"), {}).status_code, 403)
        self.assertEqual(self.client.get(reverse("main:account-settings")).status_code, 200)
        self.assertRedirects(self.client.post(reverse("logout")), reverse("main:index"), fetch_redirect_response=False)

    @override_settings(**AD_SETTINGS)
    def test_disabled_user_cannot_sign_in_and_grants_apply_on_next_request(self):
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get(reverse("ICmanage:ic-import", args=["rx"])).status_code, 403)
        PlatformUser.objects.filter(pk=self.account.pk).update(can_manage_ic=True)
        self.assertEqual(self.client.get(reverse("ICmanage:ic-import", args=["rx"])).status_code, 200)
        self.client.logout()
        self.account.refresh_from_db()
        self.account.is_active = False
        self.account.save()
        self.assertContains(ad_login(self.client, "alice"), "已被最高管理員停用", status_code=403)


class PermissionMigrationTests(TransactionTestCase):
    def test_existing_managers_keep_their_abilities(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        old_target = [("accounts", "0005_platformuser_ad_username")]
        try:
            executor.migrate(old_target)
            old_apps = executor.loader.project_state(old_target).apps
            User = old_apps.get_model("auth", "User")
            Account = old_apps.get_model("accounts", "PlatformUser")
            ids = {}
            for number, (name, active, superuser) in enumerate(
                    (("manager", True, False), ("pending", False, False), ("root", True, True)), start=1):
                auth = User.objects.create(username=f"ad_{name}", is_active=active, is_staff=active,
                                           is_superuser=superuser)
                ids[name] = Account.objects.create(username=name, ad_username=name, auth_user_id=auth.pk,
                                                   public_id=f"2611270{number}ABCD", is_active=active).pk
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(latest)

        new_apps = executor.loader.project_state(latest).apps
        Account = new_apps.get_model("accounts", "PlatformUser")
        manager, pending, root = (Account.objects.select_related("auth_user").get(pk=ids[name])
                                  for name in ("manager", "pending", "root"))
        self.assertEqual((manager.can_manage_ic, manager.can_manage_history), (True, True))
        self.assertFalse(manager.auth_user.is_staff)
        self.assertEqual((pending.can_manage_ic, pending.is_active), (False, False))
        self.assertEqual((root.can_manage_ic, root.auth_user.is_staff), (False, True))
