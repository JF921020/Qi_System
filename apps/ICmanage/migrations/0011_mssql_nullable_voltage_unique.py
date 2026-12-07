# ruff: noqa: RUF012

from django.db import migrations

TABLE = "main_icsetting"
NAME = "unique_ic_model_voltage"


def unique_kind(schema_editor):
    """Return None, 'constraint' or 'filtered' for the model/voltage uniqueness on SQL Server."""
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "SELECT is_unique_constraint, has_filter FROM sys.indexes WHERE name = %s AND object_id = OBJECT_ID(%s)",
            [NAME, TABLE],
        )
        row = cursor.fetchone()
    if row is None:
        return None
    return "filtered" if row[1] else "constraint"


def nulls_distinct(apps, schema_editor):
    """SQL Server treats NULLs as equal in UNIQUE constraints, unlike MySQL/MariaDB.

    Several settings of one model may leave the voltage blank, so on SQL Server the
    constraint becomes a unique index filtered to rows that have a voltage. The name
    stays the same; other databases are left untouched.
    """
    if schema_editor.connection.vendor != "microsoft" or unique_kind(schema_editor) != "constraint":
        return
    table, name = schema_editor.quote_name(TABLE), schema_editor.quote_name(NAME)
    schema_editor.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
    schema_editor.execute(
        f"CREATE UNIQUE INDEX {name} ON {table} ([kind], [model_number], [voltage]) WHERE [voltage] IS NOT NULL")


def nulls_equal(apps, schema_editor):
    if schema_editor.connection.vendor != "microsoft" or unique_kind(schema_editor) != "filtered":
        return
    table, name = schema_editor.quote_name(TABLE), schema_editor.quote_name(NAME)
    schema_editor.execute(f"DROP INDEX {name} ON {table}")
    schema_editor.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} UNIQUE ([kind], [model_number], [voltage])")


class Migration(migrations.Migration):
    dependencies = [("ICmanage", "0010_remove_icsetting_provisional")]

    operations = [migrations.RunPython(nulls_distinct, nulls_equal)]
