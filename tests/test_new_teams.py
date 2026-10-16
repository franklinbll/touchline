"""Regression coverage for a verified club with no CSV-era PL appearances."""

from dataclasses import replace
from datetime import datetime, timedelta
import unittest
from unittest.mock import Mock, patch

from backend.diagnose_live_features import run_diagnostic
from backend.feature_engineering import FEATURE_COLUMNS, generate_features
from backend.historical_data import (
    generate_hybrid_features, load_historical_matches, load_team_mapping,
    normalize_season_snapshot,
)
from ml.elo import update_elo_ratings
from test_historical_data import OBSERVED, CUTOFF, sample_payload


def coventry_payload(count=0, venue="home"):
    """Replace Villa with Coventry in a complete mock schedule, with dated results."""
    payload = sample_payload()
    for row in payload["matches"]:
        row["status"] = "SCHEDULED"
        row["utcDate"] = "2026-09-20T15:00:00Z"
        row["score"]["fullTime"] = {"home": None, "away": None}
        for side in ("homeTeam", "awayTeam"):
            if row[side]["id"] == 58:
                row[side]["id"] = 1076
    selected = [row for row in payload["matches"] if row[f"{venue}Team"]["id"] == 1076][:count]
    for i, row in enumerate(selected):
        row["status"] = "FINISHED"
        row["utcDate"] = f"2026-08-{15 + i:02d}T15:00:00Z"
        row["score"]["fullTime"] = {"home": 2, "away": 0} if venue == "home" else {"home": 0, "away": 2}
    names = {team_id: name for name, team_id in load_team_mapping().items()}
    for row in payload["matches"]:
        for side in ("homeTeam", "awayTeam"):
            row[side]["name"] = names[row[side]["id"]]
    return payload


class NewTeamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapping = load_team_mapping()
        cls.archive = load_historical_matches(observed_at=OBSERVED)

    def snapshot(self, count=0, venue="home"):
        return normalize_season_snapshot(coventry_payload(count, venue), observed_at=OBSERVED,
                                         team_ids=self.mapping)

    def test_arsenal_mapping_and_only_unknown_side_reported(self):
        self.assertEqual(self.mapping["Arsenal"], 57)
        self.assertEqual(self.mapping["Coventry"], 1076)
        historical_ids = {team for match in self.archive.matches for team in (match.home_id, match.away_id)}
        self.assertEqual(len(historical_ids), 34)
        self.assertIn(57, historical_ids)
        self.assertNotIn(1076, historical_ids)
        historical_mapping = {name: value for name, value in self.mapping.items() if value != 1076}
        with self.assertRaises(ValueError) as error:
            normalize_season_snapshot(coventry_payload(), observed_at=OBSERVED, team_ids=historical_mapping)
        self.assertEqual(str(error.exception), "Missing or unmapped API teams: away=1076")
        self.assertIn(57, self.snapshot().team_ids)
        self.assertIn(1076, self.snapshot().team_ids)

    def test_new_team_initial_elo_and_missing_form(self):
        result = generate_hybrid_features(self.archive, self.snapshot(), 57, 1076, CUTOFF)
        old = generate_features(self.archive.matches, 57, 1076, CUTOFF, history_verified=True)
        self.assertEqual(result, old)
        self.assertEqual(result["AwayElo"], 1500)
        self.assertNotEqual(result["HomeElo"], 1500)
        self.assertTrue(all(result[name] is None for name in FEATURE_COLUMNS if name.startswith("AwayLast5")))

    def test_first_result_uses_existing_opponent_elo(self):
        live = self.snapshot(1)
        match = live.completed[0]
        before = generate_features(self.archive.matches, 1076, match.away_id, CUTOFF, history_verified=True)
        expected, _ = update_elo_ratings(1500, before["AwayElo"], "H")
        result = generate_hybrid_features(self.archive, live, 1076, match.away_id, CUTOFF)
        self.assertAlmostEqual(result["HomeElo"], expected)

    def test_five_match_threshold_and_last_five_totals(self):
        for venue in ("home", "away"):
            for count in (4, 5, 6):
                with self.subTest(venue=venue, count=count):
                    live = self.snapshot(count, venue)
                    if count == 6:
                        first = live.completed[0]
                        first = replace(first, home_goals=9 if venue == "home" else 0,
                                        away_goals=9 if venue == "away" else 0)
                        live = replace(live, completed=(first,) + live.completed[1:])
                    home, away = (1076, 57) if venue == "home" else (57, 1076)
                    prefix = venue.title()
                    result = generate_hybrid_features(self.archive, live, home, away, CUTOFF)
                    self.assertEqual(tuple(result), FEATURE_COLUMNS)
                    self.assertEqual(result[f"{prefix}Last5Points"], 15 if count >= 5 else None)
                    self.assertEqual(result[f"{prefix}Last5{prefix}Points"], 15 if count >= 5 else None)
                    self.assertEqual(result[f"{prefix}Last5GoalsScored"], 10 if count >= 5 else None)
                    self.assertEqual(result[f"{prefix}Last5GoalsConceded"], 0 if count >= 5 else None)
        # Five home games do not invent five away games.
        result = generate_hybrid_features(self.archive, self.snapshot(5), 57, 1076, CUTOFF)
        self.assertEqual(result["AwayLast5Points"], 15)
        self.assertIsNone(result["AwayLast5AwayPoints"])

    def test_unavailable_and_future_result_excluded(self):
        live = self.snapshot(1)
        for match in (
            replace(live.completed[0], available_at=CUTOFF),
            replace(live.completed[0], kickoff=CUTOFF + timedelta(days=1), available_at=CUTOFF + timedelta(days=2)),
        ):
            result = generate_hybrid_features(self.archive, replace(live, completed=(match,)), 1076, 57, CUTOFF)
            self.assertEqual(result["HomeElo"], 1500)
            self.assertIsNone(result["HomeLast5Points"])

    def test_diagnostic_returns_explicit_insufficient_history(self):
        client = Mock()
        client.get.return_value.json.return_value = coventry_payload()
        with patch("os.getenv", return_value="offline-test-token"), \
                patch("backend.historical_data.datetime", wraps=datetime) as clock:
            clock.now.return_value = OBSERVED
            result = run_diagnostic(client, now=lambda: OBSERVED)
        self.assertEqual(result["status"], "insufficient_history", result["errors"])
        self.assertEqual(result["selected_fixture"]["away"]["id"], 1076)
        self.assertEqual(result["features"]["AwayElo"], 1500)
        self.assertIn("AwayLast5AwayPoints", result["missing_features"])
        self.assertIsNone(result["features"]["AwayLast5AwayPoints"])
        self.assertEqual(result["checks"]["elo_continuity"], "passed")
        coventry = next(team for team in result["team_mapping_review"] if team["id"] == 1076)
        self.assertFalse(coventry["has_historical_records"])


if __name__ == "__main__":
    unittest.main()
