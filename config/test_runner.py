"""Test runner that gives each test database the IC settings the tests were written against."""

import json
from pathlib import Path

from django.db import connections
from django.test.runner import DiscoverRunner

FIXTURE = Path(__file__).resolve().parents[1] / "apps/main/tests/fixtures/seed_ic_settings.json"


def seed_ic_settings(using="default"):
    """Insert the 12 former built-in IC settings; production databases no longer receive them."""
    from apps.ICmanage.models import ICSetting

    fields = {field.name for field in ICSetting._meta.concrete_fields}
    for row in json.loads(FIXTURE.read_text(encoding="utf-8")):
        values = {key: value for key, value in row.items() if key in fields}
        ICSetting.objects.using(using).get_or_create(code=values.pop("code"), defaults=values)


class SeededICRunner(DiscoverRunner):
    def setup_databases(self, **kwargs):
        old_config = super().setup_databases(**kwargs)
        for alias in connections:
            seed_ic_settings(alias)
        return old_config
