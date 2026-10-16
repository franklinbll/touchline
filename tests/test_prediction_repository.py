"""Offline repository tests; no real database connections or writes."""
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

import psycopg

from backend.database import DatabaseConfigurationError
from backend.prediction_repository import (
    COLUMNS, PredictionStorageError, get_prediction, insert_prediction,
)


def record():
    return dict(zip(COLUMNS, (
        560603, 0.4, 0.3, 0.3, 1.2, 0.9, "poisson-simple-v1",
        datetime(2020, 1, 1, tzinfo=timezone.utc),
        datetime(2020, 1, 2, tzinfo=timezone.utc),
    )))


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("backend.prediction_repository.get_connection")
        self.factory = patcher.start()
        self.addCleanup(patcher.stop)
        self.connection = self.factory.return_value.__enter__.return_value
        self.cursor = self.connection.cursor.return_value.__enter__.return_value

    def test_read_original_or_missing(self):
        for result in (record(), None):
            self.cursor.fetchone.return_value = result
            self.assertEqual(get_prediction(560603), result)
            sql, params = self.cursor.execute.call_args.args
            self.assertIn("WHERE match_id = %s", sql)
            self.assertEqual(params, (560603,))
        self.assertEqual(self.factory.return_value.__exit__.call_count, 2)

    def test_insert_commits_and_duplicate_never_updates(self):
        self.cursor.fetchone.side_effect = [(560603,), None]
        original = record()
        self.assertTrue(insert_prediction(original))
        changed = {**original, "model_version": "replacement", "home_expected_goals": 2.0}
        self.assertFalse(insert_prediction(changed))
        for call, expected in zip(self.cursor.execute.call_args_list, (original, changed)):
            sql, params = call.args
            self.assertIn("ON CONFLICT (match_id) DO NOTHING", sql)
            self.assertNotIn("DO UPDATE", sql)
            self.assertEqual(params, tuple(expected[key] for key in COLUMNS))
            self.assertNotIn(expected["model_version"], sql)
        self.assertEqual(self.factory.return_value.__exit__.call_count, 2)
        self.assertEqual(self.factory.return_value.__exit__.call_args.args, (None, None, None))

    def test_validation_before_connecting(self):
        for changes in (
            {"match_id": 0}, {"match_id": True}, {"match_id": 2**63},
            {"home_win_probability": 40}, {"draw_probability": float("nan")},
            {"away_win_probability": 0.2}, {"home_expected_goals": -1},
            {"away_expected_goals": float("inf")}, {"model_version": " "},
            {"generated_at": datetime(2020, 1, 1)},
            {"generated_at": record()["kickoff_at"]}, {"extra": 1},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                insert_prediction({**record(), **changes})
        self.factory.assert_not_called()

    def test_query_failure_rolls_back_and_is_sanitized(self):
        self.cursor.execute.side_effect = psycopg.OperationalError("secret")
        for operation in (lambda: get_prediction(560603), lambda: insert_prediction(record())):
            with self.assertRaises(PredictionStorageError) as caught:
                operation()
            self.assertNotIn("secret", str(caught.exception))
            self.assertIs(self.factory.return_value.__exit__.call_args.args[0], psycopg.OperationalError)

    def test_configuration_and_connect_failures_are_sanitized(self):
        for error in (DatabaseConfigurationError("secret"), psycopg.OperationalError("secret"), ValueError("secret")):
            self.factory.side_effect = error
            for operation in (lambda: get_prediction(560603), lambda: insert_prediction(record())):
                with self.assertRaises(PredictionStorageError) as caught:
                    operation()
                self.assertNotIn("secret", str(caught.exception))

    def test_commit_failure_does_not_report_success(self):
        self.cursor.fetchone.return_value = (560603,)
        self.factory.return_value.__exit__.side_effect = psycopg.OperationalError("secret")
        with self.assertRaises(PredictionStorageError):
            insert_prediction(record())
