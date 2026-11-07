"""Offline tests: never load credentials or contact production."""
from contextlib import redirect_stdout
import io
import json
import unittest
from unittest.mock import Mock, patch

import psycopg
import requests

from backend import diagnose_deployment as diagnostic


class DeploymentDiagnosticTests(unittest.TestCase):
    def run_diagnostic(self, database_error=None, auth_error=None, query_error=None):
        output = io.StringIO()
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        cursor = Mock()
        connection.cursor.return_value.__enter__ = Mock(return_value=cursor)
        connection.cursor.return_value.__exit__ = Mock(return_value=False)
        cursor.execute.side_effect = query_error
        with patch.object(diagnostic, 'public_config', return_value={
                'supabase_url': 'https://example.invalid', 'supabase_key': 'secret-key'}), \
                patch.object(diagnostic.requests, 'get', return_value=Mock(status_code=401), side_effect=auth_error), \
                patch.object(diagnostic, 'get_connection', return_value=connection, side_effect=database_error), \
                redirect_stdout(output):
            result = diagnostic.main()
        self.assertNotIn('secret', output.getvalue())
        return result, [json.loads(line) for line in output.getvalue().splitlines()], connection, cursor

    def test_success_is_read_only_and_does_not_claim_valid_user_verified(self):
        result, events, connection, cursor = self.run_diagnostic()
        self.assertEqual(result, 0)
        self.assertTrue(connection.read_only)
        self.assertFalse(events[1]['valid_user_verified'])
        sql = [call.args[0].strip() for call in cursor.execute.call_args_list]
        self.assertTrue(all(statement.startswith(('SET LOCAL', 'SELECT')) for statement in sql))
        self.assertIn('LIMIT 0', sql[-1])
        connection.__exit__.assert_called_once()

    def test_connection_error_is_classified_without_printing_driver_message(self):
        result, events, _, _ = self.run_diagnostic(
            database_error=psycopg.OperationalError('password authentication failed secret-password'))
        self.assertEqual(result, 1)
        self.assertEqual(events[-1]['stage'], 'database_connect')
        self.assertEqual(events[-1]['category'], 'database_password_rejected')

    def test_auth_failure_does_not_skip_database_diagnostic(self):
        result, events, _, cursor = self.run_diagnostic(auth_error=requests.Timeout('secret-token'))
        self.assertEqual(result, 1)
        self.assertEqual(events[1]['stage'], 'auth_reachability')
        self.assertTrue(events[-1]['ok'])
        self.assertEqual(cursor.execute.call_count, 3)

    def test_schema_error_reports_sqlstate_and_stage_only(self):
        result, events, _, _ = self.run_diagnostic(query_error=[None, None,
            psycopg.errors.UndefinedColumn('secret-schema-details')])
        self.assertEqual(result, 1)
        self.assertEqual(events[-1]['stage'], 'application_schema_permissions')
        self.assertEqual(events[-1]['sqlstate'], '42703')
        self.assertEqual(events[-1]['category'], 'column_missing')

    def test_unknown_error_and_malformed_sqlstate_are_suppressed(self):
        error = ValueError('secret-arbitrary-message')
        error.sqlstate = 'secret-state'
        with redirect_stdout(io.StringIO()) as output:
            diagnostic.failure('database_connect', error)
        self.assertNotIn('secret', output.getvalue())
        self.assertIsNone(json.loads(output.getvalue())['sqlstate'])


if __name__ == '__main__':
    unittest.main()
