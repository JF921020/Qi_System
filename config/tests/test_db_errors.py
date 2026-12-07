import unittest

from django.db import IntegrityError

from config.db_errors import describe


class DescribeDatabaseErrorTests(unittest.TestCase):
    def test_mysql_code_and_message(self):
        self.assertEqual(describe(IntegrityError(1364, "Field 'x' doesn't have a default value")),
                         (1364, "Field 'x' doesn't have a default value"))

    def test_sql_server_pyodbc_message(self):
        error = IntegrityError("23000", "[23000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]"
                               "Cannot insert duplicate key row in object 'dbo.history_historyrecord' with unique "
                               "index 'x'. The duplicate key value is (123). (2601) (SQLExecDirectW); "
                               "[01000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]"
                               "The statement has been terminated. (3621)")
        code, message = describe(error)
        self.assertEqual(code, 2601)
        self.assertTrue(message.startswith("Cannot insert duplicate key row"))
        self.assertTrue(message.endswith("(123)."))

    def test_unknown_shapes(self):
        self.assertEqual(describe(IntegrityError("boom")), (None, "boom"))
        self.assertEqual(describe(IntegrityError()), (None, ""))
