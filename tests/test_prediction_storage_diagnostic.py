from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import Mock, patch

from backend import diagnose_prediction_storage as diagnostic


class StorageDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 16, 18, tzinfo=timezone.utc)
        self.fixture = {"id": 560603, "status": "TIMED", "utcDate": (self.now + timedelta(hours=20)).isoformat(),
                        "homeTeam": {"name": "Everton"}, "awayTeam": {"name": "Chelsea"}}
        self.mocks = {}
        for name in ("fetch_fixtures", "model_version", "predict_fixture", "get_prediction", "insert_prediction", "endpoint_prediction"):
            patcher = patch.object(diagnostic, name)
            self.mocks[name] = patcher.start()
            self.addCleanup(patcher.stop)
        self.mocks["fetch_fixtures"].return_value = [self.fixture]
        self.mocks["model_version"].return_value = "test-model"
        self.mocks["get_prediction"].return_value = None
        self.mocks["predict_fixture"].return_value = {
            "selected_fixture": {"id": 560603, "status": "TIMED", "kickoff_utc": self.fixture["utcDate"]},
            "prediction_generated_at_utc": self.now.isoformat(),
            "prediction": {"expected_goals": {"home": 1.2, "away": 0.9},
                           "probabilities_percent": {"home_win": 40, "draw": 30, "away_win": 30}}}

    def run_diagnostic(self, **kwargs):
        return diagnostic.run(Mock(), now=lambda: self.now, **kwargs)

    def test_default_preview_never_inserts_and_preserves_timestamp(self):
        result = self.run_diagnostic()
        self.assertEqual(result["status"], "preview_awaiting_approval")
        self.assertEqual(result["record"]["generated_at"], self.now)
        self.assertEqual(result["record"]["home_win_probability"], 0.4)
        self.mocks["insert_prediction"].assert_not_called()

    def test_window_boundaries_and_status(self):
        for hours, status, expected in ((0, "TIMED", False), (-1, "TIMED", False),
                                        (24, "TIMED", True), (24.01, "TIMED", False),
                                        (1, "IN_PLAY", False), (1, "POSTPONED", False)):
            row = dict(self.fixture, utcDate=(self.now + timedelta(hours=hours)).isoformat(), status=status)
            self.assertEqual(diagnostic.eligible(row, self.now), expected)

    def test_no_eligible_fixture_skips_generation_and_storage(self):
        self.fixture["status"] = "IN_PLAY"
        self.assertEqual(self.run_diagnostic(write=True)["status"], "no_eligible_fixture")
        self.mocks["predict_fixture"].assert_not_called()
        self.mocks["insert_prediction"].assert_not_called()

    def test_write_verifies_repository_and_asgi_response(self):
        expected = self.run_diagnostic()["record"]
        self.mocks["predict_fixture"].reset_mock()
        self.mocks["predict_fixture"].side_effect = [self.mocks["predict_fixture"].return_value,
                                                    AssertionError("Verification must not regenerate")]
        self.mocks["get_prediction"].side_effect = [None, None, expected]
        self.mocks["insert_prediction"].return_value = True
        self.mocks["endpoint_prediction"].return_value = {**expected, "generated_at": self.now.isoformat(),
                                                         "kickoff_at": self.fixture["utcDate"]}
        result = self.run_diagnostic(write=True)
        self.assertEqual(result["status"], "inserted_and_verified")
        self.mocks["insert_prediction"].assert_called_once_with(expected)
        self.mocks["endpoint_prediction"].assert_awaited_once_with(560603)
        self.mocks["predict_fixture"].assert_called_once()

    def test_postgres_text_rounding_accepts_exact_submitted_prediction(self):
        expected = self.run_diagnostic()["record"]
        expected["home_expected_goals"] = 1.482367243218193
        returned = {key: float(format(value, ".15g")) if key in diagnostic.NUMERIC_FIELDS else value
                    for key, value in expected.items()}
        self.assertNotEqual(returned, expected)
        self.mocks["get_prediction"].return_value = returned
        self.mocks["endpoint_prediction"].return_value = returned.copy()
        self.mocks["predict_fixture"].reset_mock()
        diagnostic.verify_saved(560603, expected)
        self.mocks["predict_fixture"].assert_not_called()

    def test_material_difference_or_metadata_change_is_rejected(self):
        expected = self.run_diagnostic()["record"]
        for changes in ({"home_expected_goals": 1.231}, {"draw_probability": 0.301},
                        {"home_win_probability": float("nan")}, {"model_version": "other"},
                        {"generated_at": self.now + timedelta(microseconds=1)}):
            with self.subTest(changes=changes):
                self.mocks["get_prediction"].return_value = {**expected, **changes}
                with self.assertRaises(diagnostic.VerificationError) as caught:
                    diagnostic.verify_saved(560603, expected)
                self.assertEqual(caught.exception.expected, expected)

    def test_endpoint_mismatch_is_rejected_against_submitted_record(self):
        expected = self.run_diagnostic()["record"]
        self.mocks["get_prediction"].return_value = expected
        self.mocks["endpoint_prediction"].return_value = dict(expected, away_expected_goals=2.0)
        with self.assertRaises(diagnostic.VerificationError) as caught:
            diagnostic.verify_saved(560603, expected)
        self.assertEqual(caught.exception.stage, "endpoint_readback")

    def test_existing_record_skips_generation(self):
        expected = self.run_diagnostic()["record"]
        self.mocks["predict_fixture"].reset_mock()
        self.mocks["get_prediction"].return_value = expected
        self.mocks["endpoint_prediction"].return_value = expected.copy()
        self.assertEqual(self.run_diagnostic(write=True)["status"], "already_stored_verified")
        self.mocks["predict_fixture"].assert_not_called()
        self.mocks["insert_prediction"].assert_not_called()

    def test_fixture_change_before_insert_aborts(self):
        self.mocks["fetch_fixtures"].side_effect = [[self.fixture], [dict(self.fixture, status="IN_PLAY")]]
        with self.assertRaises(ValueError):
            self.run_diagnostic(write=True)
        self.mocks["insert_prediction"].assert_not_called()

    def test_mismatched_readback_fails(self):
        self.mocks["get_prediction"].side_effect = [None, None, {"wrong": "record"}]
        self.mocks["insert_prediction"].return_value = True
        with self.assertRaises(ValueError):
            self.run_diagnostic(write=True)

    def test_concurrent_writer_preserves_original(self):
        expected = self.run_diagnostic()["record"]
        original = dict(expected, model_version="original")
        self.mocks["get_prediction"].side_effect = [None, None, original, original]
        self.mocks["insert_prediction"].return_value = False
        self.mocks["endpoint_prediction"].return_value = original.copy()
        result = self.run_diagnostic(write=True)
        self.assertEqual(result["status"], "concurrent_original_preserved")
        self.assertFalse(result["inserted"])
