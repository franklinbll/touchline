"""Offline tests of the explicit live diagnostic; no real HTTP or credentials."""

from datetime import datetime
import unittest
from unittest.mock import Mock, patch

import requests

from backend.diagnose_live_features import run_diagnostic
from backend.feature_engineering import FEATURE_COLUMNS
from test_historical_data import OBSERVED, TEST_IDS, sample_payload


class DiagnosticTests(unittest.TestCase):
    def run_sample(self, payload=None):
        payload = sample_payload() if payload is None else payload
        names = {team_id: name for name, team_id in TEST_IDS.items()}
        for row in payload["matches"]:
            for side in ("homeTeam", "awayTeam"):
                row[side]["name"] = names.get(row[side]["id"], "Unknown")
        client = Mock()
        client.get.return_value.json.return_value = payload
        with patch("os.getenv", return_value="offline-test-token"), \
                patch("backend.historical_data.datetime", wraps=datetime) as clock:
            clock.now.return_value = OBSERVED
            result = run_diagnostic(client, now=lambda: OBSERVED)
        return result, client

    def test_success_uses_one_request_and_preserves_elo(self):
        result, client = self.run_sample()
        self.assertEqual(result["status"], "passed", result["errors"])
        self.assertEqual(result["historical_match_count"], 4180)
        self.assertEqual(result["current_completed_match_count"], 1)
        self.assertEqual(result["combined_match_count"], 4181)
        self.assertEqual(result["selected_fixture"]["id"], 2)
        self.assertEqual(tuple(result["features"]), FEATURE_COLUMNS)
        self.assertEqual(result["checks"]["elo_continuity"], "passed")
        self.assertEqual(client.get.call_count, 1)

    def test_no_upcoming_fixture(self):
        payload = sample_payload()
        for row in payload["matches"][1:]:
            row["status"] = "POSTPONED"
        result, _ = self.run_sample(payload)
        self.assertEqual(result["status"], "error")
        self.assertIn("No future", result["errors"][0])

    def test_missing_key_does_not_make_request(self):
        client = Mock()
        with patch("os.getenv", return_value=None):
            result = run_diagnostic(client, now=lambda: OBSERVED)
        self.assertEqual(result["historical_match_count"], 4180)
        self.assertIn("not configured", result["errors"][0])
        client.get.assert_not_called()

    def test_http_failure_does_not_expose_error_text(self):
        client = Mock()
        response = requests.Response()
        response.status_code = 403
        client.get.side_effect = requests.HTTPError("secret response and token", response=response)
        with patch("os.getenv", return_value="offline-test-token"):
            result = run_diagnostic(client, now=lambda: OBSERVED)
        self.assertIn("HTTP 403", result["errors"][0])
        self.assertNotIn("secret response", str(result))

    def test_incomplete_schedule_reports_validation_error(self):
        payload = sample_payload()
        payload["matches"].pop()
        payload["resultSet"]["count"] = 379
        result, _ = self.run_sample(payload)
        self.assertEqual(result["status"], "error")
        self.assertIn("missing history/fixtures", result["errors"][0])
        self.assertIsNone(result["features"])


if __name__ == "__main__":
    unittest.main()
