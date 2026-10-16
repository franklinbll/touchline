"""No network: mocked API results, mock inference, and a real-artifact smoke test."""

from datetime import datetime
import hashlib
import unittest
from unittest.mock import Mock, patch

from backend.diagnose_prediction import (
    FIXTURE_ID, MODEL_DIR, load_models, predict_features, run_prediction,
)
from backend.feature_engineering import FEATURE_COLUMNS, utc
from test_historical_data import OBSERVED, TEST_IDS, sample_payload


def payload_for_target():
    payload = sample_payload()
    names = {value: name for name, value in TEST_IDS.items()}
    for row in payload["matches"]:
        for side in ("homeTeam", "awayTeam"):
            row[side]["name"] = names[row[side]["id"]]
        if (row["homeTeam"]["id"], row["awayTeam"]["id"]) == (62, 61):
            row["id"] = FIXTURE_ID
            row["utcDate"] = "2026-10-17T15:00:00Z"  # Synthetic kickoff, not an API claim.
    return payload


def fake_model(value):
    return Mock(feature_names_in_=list(FEATURE_COLUMNS), predict=Mock(return_value=[value]))


class PredictionTests(unittest.TestCase):
    def test_fixed_snapshot_is_repeatable_with_reloaded_real_models(self):
        from copy import deepcopy
        from datetime import timedelta
        payload = payload_for_target()
        first, _ = self.run_sample(payload)
        self.assertEqual(first["status"], "passed")
        reversed_payload = deepcopy(payload)
        reversed_payload["matches"].reverse()
        second, _ = self.run_sample(reversed_payload, now=lambda: OBSERVED + timedelta(minutes=1))
        self.assertEqual(second["status"], "passed")
        self.assertEqual(first["features"], second["features"])
        self.assertEqual(first["prediction"], second["prediction"])

    def run_sample(self, payload=None, models=None, now=None):
        client = Mock()
        client.get.return_value.json.return_value = payload_for_target() if payload is None else payload
        with patch("os.getenv", return_value="offline-test-token"), \
                patch("backend.historical_data.datetime", wraps=datetime) as clock:
            clock.now.return_value = OBSERVED
            if models is not None:
                with patch("backend.prediction_service.load_models", return_value=models):
                    return run_prediction(client, now=now or (lambda: OBSERVED)), client
            return run_prediction(client, now=now or (lambda: OBSERVED)), client

    def test_specific_fixture_and_mock_model_output(self):
        home, away = fake_model(0), fake_model(0)
        report, client = self.run_sample(models=(home, away, list(FEATURE_COLUMNS)))
        self.assertEqual(report["status"], "passed", report["errors"])
        self.assertEqual(report["selected_fixture"]["id"], FIXTURE_ID)
        self.assertEqual(report["selected_fixture"]["home"]["id"], 62)
        self.assertEqual(report["prediction"]["probabilities_percent"], {"home_win": 0, "draw": 100, "away_win": 0})
        self.assertEqual(report["prediction"]["probability_sum_percent"], 100)
        frame = home.predict.call_args.args[0]
        self.assertEqual(list(frame.columns), list(FEATURE_COLUMNS))
        self.assertEqual(frame.shape, (1, 10))
        client.get.assert_called_once()

    def test_real_saved_models_with_mock_api(self):
        paths = [MODEL_DIR / name for name in ("home_poisson_simple.joblib", "away_poisson_simple.joblib", "feature_columns_simple.joblib")]
        before = [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]
        report, _ = self.run_sample()
        self.assertEqual(report["status"], "passed", report["errors"])
        self.assertTrue(report["prediction"]["probability_sum_approximately_100_percent"])
        self.assertAlmostEqual(sum(report["prediction"]["probabilities_percent"].values()), 100)
        self.assertTrue(all(v > 0 for v in report["prediction"]["expected_goals"].values()))
        self.assertEqual(before, [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths])

    def test_past_or_non_upcoming_fixture_refused(self):
        for mode in ("past", "finished", "postponed"):
            payload = payload_for_target()
            target = next(row for row in payload["matches"] if row["id"] == FIXTURE_ID)
            if mode in ("past", "finished"):
                target["utcDate"] = "2026-08-20T15:00:00Z"
            if mode == "finished":
                target["status"] = "FINISHED"
                target["score"]["fullTime"] = {"home": 1, "away": 1}
            elif mode == "postponed":
                target["status"] = "POSTPONED"
            home, away = fake_model(1), fake_model(1)
            report, _ = self.run_sample(payload, (home, away, list(FEATURE_COLUMNS)))
            self.assertEqual(report["status"], "error")
            self.assertIsNone(report["prediction"])
            home.predict.assert_not_called()
            away.predict.assert_not_called()

    def test_missing_fixture_never_falls_back(self):
        payload = payload_for_target()
        next(row for row in payload["matches"] if row["id"] == FIXTURE_ID)["id"] = 999999
        report, _ = self.run_sample(payload)
        self.assertIn("no alternative selected", report["errors"][0])
        self.assertIsNone(report["prediction"])

    def test_kickoff_during_inference_discards_prediction(self):
        clock = Mock(side_effect=[OBSERVED, OBSERVED, OBSERVED, utc("2026-10-17T15:00:00Z")])
        report, _ = self.run_sample(now=clock)
        self.assertEqual(report["status"], "error")
        self.assertIsNone(report["prediction"])
        self.assertIn("prediction discarded", report["errors"][0])

    def test_feature_order_missing_values_and_invalid_outputs(self):
        valid = dict(zip(FEATURE_COLUMNS, [1.0] * 10))
        for features in (dict(reversed(list(valid.items()))), dict(valid, HomeElo=None), dict(valid, HomeElo=float("nan"))):
            home, away = fake_model(1), fake_model(1)
            with self.assertRaises(ValueError):
                predict_features(features, home, away, list(FEATURE_COLUMNS))
            home.predict.assert_not_called()
        for value in (-1, float("nan"), float("inf")):
            with self.assertRaisesRegex(ValueError, "invalid expected goals"):
                predict_features(valid, fake_model(value), fake_model(1), list(FEATURE_COLUMNS))

    def test_saved_columns_and_model_metadata_must_match(self):
        home, away = fake_model(1), fake_model(1)
        with patch("backend.prediction_service.joblib.load", side_effect=[list(reversed(FEATURE_COLUMNS)), home, away]):
            with self.assertRaisesRegex(ValueError, "Saved feature columns"):
                load_models()
        away.feature_names_in_ = list(reversed(FEATURE_COLUMNS))
        with patch("backend.prediction_service.joblib.load", side_effect=[list(FEATURE_COLUMNS), home, away]):
            with self.assertRaisesRegex(ValueError, "away model input"):
                load_models()

    def test_missing_key_or_model_reports_requirement(self):
        client = Mock()
        with patch("os.getenv", return_value=None):
            report = run_prediction(client, now=lambda: OBSERVED)
            self.assertTrue(report["models_validated"])
            self.assertIn("not configured", report["errors"][0])
            report = run_prediction(client, model_dir=MODEL_DIR / "missing-directory")
            self.assertIn("loading simplified models", report["errors"][0])
        client.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
