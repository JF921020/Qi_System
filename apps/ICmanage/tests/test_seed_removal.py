from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

from django.apps import apps
from django.test import TestCase
from django.urls import reverse

from apps.history.models import HistoryRecord

from ..models import ICSetting

migration = import_module("apps.ICmanage.migrations.0012_delete_seed_ic_settings")
STATIC = Path(__file__).resolve().parents[2] / "main/static/main/qi-tool-core.js"


class SeedRemovalTests(TestCase):
    def test_migration_deletes_only_former_built_in_settings(self):
        kept = ICSetting.objects.create(kind="rx", name="Own_5V", model_number="OWN", mode="fixed", efficiency=80)
        linked = HistoryRecord.objects.create(model="ACP212", capacity_mah=820, voltage_v=3.6,
                                              rx_ic=ICSetting.objects.get(code="cps4019"))
        migration.delete_seed_settings(apps, SimpleNamespace(connection=SimpleNamespace(alias="default")))
        self.assertFalse(ICSetting.objects.filter(code__in=migration.SEED_CODES).exists())
        self.assertTrue(ICSetting.objects.filter(pk=kept.pk).exists())
        linked.refresh_from_db()
        self.assertIsNone(linked.rx_ic_id)

    def test_page_has_no_hard_coded_ic_defaults(self):
        ICSetting.objects.all().delete()
        page = self.client.get(reverse("main:index")).content.decode()
        for code in ("cps4019", "mp2733", "CPS4019", "MP2733"):
            self.assertNotIn(code, page)
        self.assertNotIn("cps4019", STATIC.read_text(encoding="utf-8"))
