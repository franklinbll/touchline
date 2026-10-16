"""Offline database tests; every connection is mocked."""
from contextlib import redirect_stdout
import io
import unittest
from unittest.mock import patch

import psycopg

from backend.database import DatabaseConfigurationError, get_connection
from backend.diagnose_database import main


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        # Offline tests must never load the real local credentials.
        loader = patch("backend.database.load_dotenv")
        self.load_dotenv = loader.start()
        self.addCleanup(loader.stop)

    def test_missing_configuration_does_not_connect(self):
        for value in (None, "", "  "):
            with self.subTest(value=value), patch("backend.database.os.getenv", return_value=value), \
                    patch("backend.database.psycopg.connect") as connect:
                with self.assertRaises(DatabaseConfigurationError):
                    get_connection()
                connect.assert_not_called()

    def test_connection_uses_environment_and_timeout(self):
        url = "postgresql://mock:fake-password@invalid/test?sslmode=require"
        with patch("backend.database.os.getenv", return_value=url) as getenv, \
                patch("backend.database.psycopg.connect") as connect:
            self.assertIs(get_connection(), connect.return_value)
            getenv.assert_called_once_with("DATABASE_URL")
            connect.assert_called_once_with(url, connect_timeout=10)
            self.load_dotenv.assert_not_called()

    def run_check(self, *, result=(1,), error=None):
        output = io.StringIO()
        with patch("backend.diagnose_database.get_connection") as factory, redirect_stdout(output):
            connection = factory.return_value.__enter__.return_value
            cursor = connection.cursor.return_value.__enter__.return_value
            cursor.fetchone.return_value = result
            cursor.execute.side_effect = error
            status = main()
            cursor.execute.assert_called_once_with("SELECT 1")
            connection.cursor.return_value.__exit__.assert_called_once()
            factory.return_value.__exit__.assert_called_once()
        return status, output.getvalue()

    def test_select_one_and_cleanup(self):
        status, output = self.run_check()
        self.assertEqual(status, 0)
        self.assertIn("PASS", output)

    def test_unexpected_result(self):
        status, output = self.run_check(result=(0,))
        self.assertEqual(status, 1)
        self.assertIn("unexpected result", output)

    def test_query_error_is_safe_and_cleans_up(self):
        status, output = self.run_check(error=psycopg.OperationalError("fake-secret"))
        self.assertEqual(status, 1)
        self.assertNotIn("fake-secret", output)

    def test_connection_errors_are_safe(self):
        for error in (DatabaseConfigurationError("fake-secret"),
                      psycopg.OperationalError("fake-secret"), ValueError("fake-secret")):
            with self.subTest(error=type(error)), \
                    patch("backend.diagnose_database.get_connection", side_effect=error), \
                    redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(), 1)
                self.assertIn("FAIL", output.getvalue())
                self.assertNotIn("fake-secret", output.getvalue())
