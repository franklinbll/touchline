"""Offline tests: never load credentials or contact production."""
from contextlib import redirect_stdout
import io
import json
import errno
import socket
import ssl
import unittest
from unittest.mock import Mock, patch

import psycopg
import requests

from backend import diagnose_deployment as diagnostic


class DeploymentDiagnosticTests(unittest.TestCase):
    def run_diagnostic(self, database_error=None, auth_error=None, query_error=None, config_error=None):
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
                patch.object(diagnostic, 'validate_connection_config', side_effect=config_error), \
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

    def test_structured_errors_and_wrapped_causes(self):
        cases = [
            (socket.gaierror(socket.EAI_NONAME, 'secret-host'), 'dns_resolution_failed'),
            (TimeoutError('secret-host'), 'network_timeout'),
            (psycopg.errors.ConnectionTimeout('secret'), 'network_timeout'),
            (OSError(errno.ECONNREFUSED, 'secret'), 'connection_refused'),
            (OSError(errno.ENETUNREACH, 'secret'), 'network_unreachable'),
            (OSError(errno.ECONNRESET, 'secret'), 'connection_closed'),
            (ssl.SSLCertVerificationError('secret'), 'tls_certificate_failed'),
            (ssl.SSLError('secret'), 'tls_failed'),
            (psycopg.errors.InvalidPassword('timeout secret'), 'database_password_rejected'),
            (psycopg.errors.InvalidAuthorizationSpecification('secret'), 'database_authentication_rejected'),
            (psycopg.errors.ConnectionFailure('secret'), 'database_connection_failed'),
            (psycopg.OperationalError('secret'), 'connection_failed_unspecified'),
        ]
        for error, expected in cases:
            for wrapped in (False, True):
                with self.subTest(expected=expected, wrapped=wrapped):
                    outer = psycopg.OperationalError('secret-wrapper') if wrapped else error
                    if wrapped:
                        outer.__cause__ = error
                    self.assertEqual(diagnostic.error_category(outer), expected)
                    with redirect_stdout(io.StringIO()) as output:
                        diagnostic.failure('database_connect', outer)
                    self.assertNotIn('secret', output.getvalue())

    def test_libpq_message_fallbacks_are_fixed_labels_only(self):
        cases = {
            'Temporary failure in name resolution': 'dns_resolution_failed',
            'getaddrinfo failed': 'dns_resolution_failed',
            'No such host is known': 'dns_resolution_failed',
            'connection timeout expired': 'network_timeout',
            'Tenant or user not found': 'pooler_tenant_or_user_not_found',
            'no password supplied': 'database_password_missing',
            'SASL authentication failed': 'database_authentication_rejected',
            'SSL error: certificate verify failed': 'tls_certificate_failed',
            'root certificate file does not exist': 'tls_certificate_failed',
            'SSL connection is required': 'tls_failed',
            'server does not support SSL, but SSL was required': 'tls_failed',
            'invalid sslmode value': 'database_url_format',
            'invalid integer value for connection option port': 'database_url_format',
            'server closed the connection unexpectedly': 'connection_closed',
            'MaxClientsInSessionMode: max clients reached': 'connection_capacity',
        }
        for message, expected in cases.items():
            with self.subTest(expected=expected, message=message):
                error = psycopg.OperationalError(message + ' postgresql://secret:secret@secret-host/db')
                with redirect_stdout(io.StringIO()) as output:
                    diagnostic.failure('database_connect', error)
                event = json.loads(output.getvalue())
                self.assertEqual(event['category'], expected)
                self.assertEqual(event['diagnostic'], 'touchline_deployment_v2')
                self.assertNotIn('secret', output.getvalue())
                self.assertNotIn(message, output.getvalue())

    def test_diag_sqlstate_and_cyclic_exception_chain(self):
        error = ValueError('secret')
        error.diag = Mock(sqlstate='28P01')
        error.__cause__ = error
        self.assertEqual(diagnostic.sqlstate(error), '28P01')
        self.assertEqual(diagnostic.error_category(error), 'database_password_rejected')
        self.assertEqual(len(list(diagnostic.exception_chain(error))), 1)

    def test_offline_connection_string_validation(self):
        valid = 'postgresql://user:secret%40password@example.invalid:5432/postgres?sslmode=require'
        for value in (valid, "host=example.invalid user=test password='secret password'"):
            with patch.dict('os.environ', {'DATABASE_URL': value}, clear=True), \
                    patch.object(diagnostic, 'load_dotenv') as load, \
                    patch.object(diagnostic, 'get_connection') as connect:
                diagnostic.validate_connection_config()
                load.assert_not_called()
                connect.assert_not_called()
        for value in ('"' + valid + '"', 'DATABASE_URL=' + valid,
                      'postgresql://user:secret%ZZ@example.invalid/db', valid + '\x00'):
            with self.subTest(value='malformed'), \
                    patch.object(diagnostic.os, 'getenv', return_value=value):
                with self.assertRaises(diagnostic.ConnectionStringError) as ctx:
                    diagnostic.validate_connection_config()
                self.assertEqual(str(ctx.exception), '')

    def test_config_environment_precedence(self):
        for value in ('', '   '):
            with patch.dict('os.environ', {'DATABASE_URL': value}, clear=True), \
                    patch.object(diagnostic, 'load_dotenv') as load:
                with self.assertRaises(diagnostic.DatabaseConfigurationError):
                    diagnostic.validate_connection_config()
                load.assert_not_called()
        with patch.dict('os.environ', {}, clear=True), \
                patch.object(diagnostic, 'load_dotenv') as load:
            with self.assertRaises(diagnostic.DatabaseConfigurationError):
                diagnostic.validate_connection_config()
            load.assert_called_once_with(diagnostic.ENV_PATH, override=False)

    def test_config_failure_stops_before_connection(self):
        result, events, connection, cursor = self.run_diagnostic(
            config_error=diagnostic.ConnectionStringError())
        self.assertEqual(result, 1)
        self.assertEqual(events[-1]['stage'], 'database_config')
        self.assertEqual(events[-1]['category'], 'database_url_format')
        connection.__enter__.assert_not_called()
        cursor.execute.assert_not_called()


if __name__ == '__main__':
    unittest.main()
