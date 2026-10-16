import unittest
import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from backend.feature_engineering import (
    CompletedMatch, FEATURE_COLUMNS, fetch_completed_matches, generate_features,
    normalize_matches,
)
from ml.elo import update_elo_ratings

BASE = datetime(2020, 1, 1, 15, tzinfo=timezone.utc)


def match(index, home=1, away=2, hg=2, ag=0):
    kickoff = BASE + timedelta(days=index)
    return CompletedMatch(index, kickoff, kickoff + timedelta(hours=3), home, away, hg, ag)


def features(rows, home=1, away=2, cutoff=BASE + timedelta(days=100)):
    return generate_features(rows, home, away, cutoff, history_verified=True)


def api_match(index=1, season=2020):
    return {"id": index, "utcDate": "2020-01-01T15:00:00Z", "status": "FINISHED",
            "competition": {"code": "PL"}, "season": {"startDate": f"{season}-08-01"},
            "homeTeam": {"id": 1}, "awayTeam": {"id": 2},
            "score": {"fullTime": {"home": 2, "away": 0}}}


class FeatureTests(unittest.TestCase):
    def test_matches_historical_feature_functions(self):
        import pandas as pd

        # Load only function definitions: importing the training script would
        # regenerate the processed CSV as a side effect.
        source = Path(__file__).resolve().parents[1] / "ml" / "prepare_data.py"
        tree = ast.parse(source.read_text())
        functions = ast.Module(body=[node for node in tree.body if isinstance(node, ast.FunctionDef)],
                               type_ignores=[])
        historical = {"update_elo_ratings": update_elo_ratings}
        exec(compile(functions, str(source), "exec"), historical)
        rows = [match(i, home=1 if i % 2 == 0 else 2, away=2 if i % 2 == 0 else 1,
                      hg=i % 4, ag=i % 3) for i in range(14)]
        frame = pd.DataFrame([{"Date": pd.Timestamp(m.kickoff).normalize(),
                               "HomeTeam": m.home_id, "AwayTeam": m.away_id,
                               "FTHG": m.home_goals, "FTAG": m.away_goals, "FTR": m.result}
                              for m in rows])
        date = pd.Timestamp(BASE + timedelta(days=15)).normalize()
        home_goals = historical["get_last_5_goals"](frame, 1, date)
        away_goals = historical["get_last_5_goals"](frame, 2, date)
        expected = [historical["get_last_5_points"](frame, 1, date),
                    historical["get_last_5_points"](frame, 2, date),
                    historical["get_last_5_home_points"](frame, 1, date),
                    historical["get_last_5_away_points"](frame, 2, date),
                    home_goals[0], away_goals[0], home_goals[1], away_goals[1]]
        fixture = pd.DataFrame([{"Date": date, "HomeTeam": 1, "AwayTeam": 2,
                                 "FTHG": 0, "FTAG": 0, "FTR": "D"}])
        rated = historical["calculate_elo_features"](pd.concat([frame, fixture], ignore_index=True))
        expected.extend(rated.iloc[-1][["HomeElo", "AwayElo"]].tolist())
        self.assertEqual(list(features(rows).values()), expected)

    def test_points(self):
        for hg, ag, expected in [(2, 0, (3, 0)), (1, 1, (1, 1)), (0, 2, (0, 3))]:
            row = match(0, hg=hg, ag=ag)
            self.assertEqual((row.points(1), row.points(2)), expected)

    def test_totals_order_and_last_five(self):
        scores = [(9, 9), (2, 0), (1, 1), (0, 3), (4, 2), (0, 0)]
        rows = [match(i, hg=h, ag=a) for i, (h, a) in enumerate(scores)]
        result = features(reversed(rows))
        self.assertEqual(tuple(result), FEATURE_COLUMNS)
        self.assertEqual(list(result.values())[:8], [8, 5, 8, 5, 7, 6, 6, 7])
        self.assertEqual(features(rows + [rows[0]]), result)

    def test_venue_windows_are_independent(self):
        rows = [match(i, hg=2, ag=0) for i in range(5)]
        rows += [match(i, home=2, away=1, hg=1, ag=0) for i in range(5, 10)]
        result = features(rows)
        self.assertEqual(list(result.values())[:8], [0, 15, 15, 0, 0, 5, 5, 0])

    def test_elo_and_prematch_cutoff(self):
        self.assertEqual(update_elo_ratings(1500, 1500, "H"), (1510, 1490))
        self.assertEqual(update_elo_ratings(1500, 1500, "A"), (1490, 1510))
        self.assertEqual(update_elo_ratings(1500, 1500, "D"), (1500, 1500))
        first, second = match(0), match(1)
        result = features([second, first], cutoff=second.kickoff)
        self.assertEqual((result["HomeElo"], result["AwayElo"]), (1510, 1490))
        expected = 1510 + 20 * (1 - 1 / (1 + 10 ** (-20 / 400)))
        self.assertAlmostEqual(features([first, second])["HomeElo"], expected)

    def test_unavailable_and_future_results(self):
        first = match(0)
        for cutoff in (first.kickoff, first.kickoff + timedelta(hours=1), first.available_at):
            self.assertEqual(features([first, match(2)], cutoff=cutoff)["HomeElo"], 1500)
        self.assertEqual(features([first], cutoff=first.available_at + timedelta(seconds=1))["HomeElo"], 1510)
        late = CompletedMatch(3, BASE - timedelta(days=2), BASE + timedelta(days=4), 1, 2, 9, 0)
        self.assertEqual(features([late, first], cutoff=BASE + timedelta(days=1)),
                         features([first], cutoff=BASE + timedelta(days=1)))

    def test_missing_history_and_promoted_teams(self):
        with self.assertRaisesRegex(ValueError, "Verify complete history"):
            generate_features([], 1, 2, BASE)
        result = features([match(i) for i in range(4)])
        self.assertEqual(list(result.values())[:8], [None] * 8)
        result = features([match(0)], home=3)
        self.assertEqual(result["HomeElo"], 1500)
        self.assertIsNone(result["HomeLast5Points"])
        # Returning teams retain ratings through long absences and season boundaries.
        self.assertEqual(features([match(0)], cutoff=BASE + timedelta(days=800))["HomeElo"], 1510)

    def test_validation(self):
        with self.assertRaises(ValueError):
            features([], cutoff=datetime(2020, 1, 1))
        with self.assertRaises(ValueError):
            features([match(1), match(1, hg=8)])
        with self.assertRaises(ValueError):
            match(1, hg=None)

    def test_normalization(self):
        rows = [api_match()]
        for status in ("SCHEDULED", "TIMED", "IN_PLAY", "PAUSED", "POSTPONED", "CANCELLED"):
            rows.append(dict(api_match(), status=status))
        rows.append(dict(api_match(), competition={"code": "CL"}))
        observed = BASE + timedelta(days=5)
        normalized = normalize_matches(rows, observed_at=observed)
        self.assertEqual(len(normalized), 1)
        self.assertEqual(normalized[0].available_at, observed)
        self.assertEqual(features(normalized, cutoff=observed)["HomeElo"], 1500)
        self.assertEqual(features(normalized, cutoff=observed + timedelta(seconds=1))["HomeElo"], 1510)


class RetrievalTests(unittest.TestCase):
    def fetch(self, payloads, start=2020, end=2021):
        client = Mock()
        client.get.side_effect = [Mock(json=Mock(return_value=p)) for p in payloads]
        # Do not load .env or inspect real environment credentials.
        with patch("dotenv.load_dotenv"), patch("os.getenv", return_value="mock-only"):
            result = fetch_completed_matches(start, end, session=client)
        return result, client

    def test_explicit_seasons(self):
        old = [api_match(i) for i in range(380)]
        current = [api_match(400, season=2021)]
        result, client = self.fetch([{"matches": old, "resultSet": {"count": 380}},
                                     {"matches": current, "resultSet": {"count": 1}}])
        self.assertEqual(len(result), 381)
        self.assertEqual([c.kwargs["params"] for c in client.get.call_args_list],
                         [{"season": 2020, "status": "FINISHED"},
                          {"season": 2021, "status": "FINISHED"}])

    def test_incomplete_and_wrong_season(self):
        for payload in (
            {"matches": [], "resultSet": {"count": 1}},
            {"matches": [], "resultSet": {"count": 0}},
            {"matches": [api_match(season=2019)], "resultSet": {"count": 1}},
        ):
            with self.assertRaises(ValueError):
                self.fetch([payload])

    def test_http_failure_propagates(self):
        client = Mock()
        client.get.return_value.raise_for_status.side_effect = RuntimeError("mock failure")
        with patch("dotenv.load_dotenv"), patch("os.getenv", return_value="mock-only"):
            with self.assertRaisesRegex(RuntimeError, "mock failure"):
                fetch_completed_matches(2020, 2021, session=client)


if __name__ == "__main__":
    unittest.main()
