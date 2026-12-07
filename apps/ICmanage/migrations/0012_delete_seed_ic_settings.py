# ruff: noqa: RUF012

from django.db import migrations

# Codes of the 12 IC settings that main 0002 used to insert from hard-coded data.
SEED_CODES = (
    "cps4019", "p9225", "cv8045d", "ip6831",
    "cps5201", "ssp707a", "mp2733", "sgm41518", "max17330", "bq25180", "ip5528", "fan54063",
)


def delete_seed_settings(apps, schema_editor):
    """Remove the formerly hard-coded IC settings; history links to them become unlinked (SET_NULL)."""
    settings = apps.get_model("ICmanage", "ICSetting")
    settings.objects.using(schema_editor.connection.alias).filter(code__in=SEED_CODES).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("ICmanage", "0011_mssql_nullable_voltage_unique"),
        # History must be in the migration state so deleting clears its foreign keys first.
        ("history", "0003_historyrecord_measured_by"),
    ]

    operations = [migrations.RunPython(delete_seed_settings, migrations.RunPython.noop)]
