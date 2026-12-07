from importlib import import_module
from unittest import TestCase
from unittest.mock import MagicMock

migration = import_module("apps.ICmanage.migrations.0011_mssql_nullable_voltage_unique")


def schema_editor(vendor, existing):
    editor = MagicMock()
    editor.connection.vendor = vendor
    cursor = editor.connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = existing
    editor.quote_name.side_effect = lambda name: f"[{name}]"
    return editor


class NullableVoltageUniqueTests(TestCase):
    def test_sql_server_constraint_becomes_filtered_index(self):
        editor = schema_editor("microsoft", (True, False))
        migration.nulls_distinct(None, editor)
        statements = [call.args[0] for call in editor.execute.call_args_list]
        self.assertEqual(statements[0], "ALTER TABLE [main_icsetting] DROP CONSTRAINT [unique_ic_model_voltage]")
        self.assertIn("WHERE [voltage] IS NOT NULL", statements[1])

    def test_reverse_restores_plain_constraint(self):
        editor = schema_editor("microsoft", (False, True))
        migration.nulls_equal(None, editor)
        self.assertIn("ADD CONSTRAINT [unique_ic_model_voltage] UNIQUE", editor.execute.call_args_list[1].args[0])

    def test_other_databases_and_finished_state_untouched(self):
        for editor in (schema_editor("mysql", (True, False)), schema_editor("microsoft", (False, True)),
                       schema_editor("microsoft", None)):
            migration.nulls_distinct(None, editor)
            editor.execute.assert_not_called()
