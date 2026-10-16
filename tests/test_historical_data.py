"""Offline archive tests using the verified production team mapping."""

import ast
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import pandas as pd

from backend.feature_engineering import FEATURE_COLUMNS, generate_features
from backend.historical_data import (
    ROOT, TEAM_MAP_PATH, combine_history, fetch_current_season_snapshot,
    generate_hybrid_features, load_historical_matches, load_team_mapping,
    normalize_season_snapshot, validate_team_mapping,
)
from ml.elo import update_elo_ratings

OBSERVED = datetime(2026, 9, 1, tzinfo=timezone.utc)
CUTOFF = datetime(2026, 10, 1, tzinfo=timezone.utc)
ENTRIES = json.loads(TEAM_MAP_PATH.read_text())
TEST_IDS = load_team_mapping()


def sample_payload():
    teams = [team_id for team_id in TEST_IDS.values() if team_id != 1076][:20]
    rows = []
    for home in teams:
        for away in teams:
            if home == away:
                continue
            rows.append({"id": len(rows) + 1, "competition": {"code": "PL"},
                         "season": {"startDate": "2026-08-15"},
                         "utcDate": "2026-09-20T15:00:00Z", "status": "SCHEDULED",
                         "homeTeam": {"id": home}, "awayTeam": {"id": away},
                         "score": {"fullTime": {"home": None, "away": None}}})
    rows[0].update(utcDate="2026-08-15T15:00:00Z", status="FINISHED",
                   score={"fullTime": {"home": 2, "away": 0}})
    return {"matches": rows, "resultSet": {"count": 380}}


def snapshot(payload=None):
    return normalize_season_snapshot(sample_payload() if payload is None else payload,
                                     observed_at=OBSERVED, team_ids=TEST_IDS)


class ArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = load_historical_matches(observed_at=OBSERVED)

    def test_full_csv_normalization(self):
        rows = self.archive.matches
        self.assertEqual(len(rows), 4180)
        self.assertEqual(len({m.id for m in rows}), 4180)
        self.assertTrue(all(m.id < 0 for m in rows))
        self.assertEqual(rows[0].kickoff.date().isoformat(), "2015-08-08")
        self.assertEqual(rows[-1].kickoff.date().isoformat(), "2026-05-24")
        self.assertTrue(all(m.available_at == OBSERVED for m in rows))
        self.assertTrue(any(m.kickoff.year == 2020 and m.kickoff.month == 7 for m in rows))

    def test_mapping_status_is_not_silently_bypassed(self):
        unresolved = [name for name, entry in ENTRIES.items() if entry["status"] != "verified"]
        self.assertEqual(len(ENTRIES), 35)
        self.assertEqual(unresolved, [])
        self.assertEqual(len(set(TEST_IDS.values())), 35)
        self.assertEqual(load_team_mapping(), {name: entry["id"] for name, entry in ENTRIES.items()})
        with self.assertRaisesRegex(ValueError, "multiple CSV names"):
            validate_team_mapping({"one": 1, "two": 1})
        with self.assertRaisesRegex(ValueError, "positive integer"):
            validate_team_mapping({"one": None})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mapping.json"
            path.write_text(json.dumps({"Example": {"id": 123, "status": "verified", "source": "test fixture"}}))
            self.assertEqual(load_team_mapping(path), {"Example": 123})
            path.write_text(json.dumps({"Bournemouth": {"id": 1044, "status": "unverified", "source": None}}))
            with self.assertRaisesRegex(ValueError, "Unverified team IDs.*Bournemouth"):
                load_team_mapping(path)

    def test_missing_file_and_team(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "Missing historical file.*2015-2016"):
                load_historical_matches(Path(directory), team_ids=TEST_IDS, observed_at=OBSERVED)
        mapping = dict(TEST_IDS)
        del mapping["Arsenal"]
        with self.assertRaisesRegex(ValueError, "unmapped teams.*Arsenal"):
            load_historical_matches(team_ids=mapping, observed_at=OBSERVED)

    def test_bad_csv_history(self):
        original = pd.read_csv(ROOT / "data/raw/2015-2016.csv")
        cases = []
        missing = original.iloc[:-1].copy()
        cases.append((missing, "missing history"))
        duplicate = pd.concat([original, original.iloc[:1]], ignore_index=True)
        cases.append((duplicate, "duplicate fixture"))
        conflict = original.copy()
        conflict.loc[0, "FTR"] = "H"  # Bournemouth lost this fixture.
        cases.append((conflict, "conflicting FTR"))
        wrong_season = original.copy()
        wrong_season.loc[0, "Date"] = "01/09/2016"
        cases.append((wrong_season, "season boundary"))
        blank_score = original.copy()
        blank_score.loc[0, "FTHG"] = float("nan")
        cases.append((blank_score, "missing required"))
        for frame, message in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as directory:
                frame.to_csv(Path(directory) / "2015-2016.csv", index=False)
                with self.assertRaisesRegex(ValueError, message):
                    load_historical_matches(Path(directory), team_ids=TEST_IDS, observed_at=OBSERVED)

    def test_historical_comparison_with_real_csvs(self):
        # Execute only existing function definitions, never the script's writes.
        tree = ast.parse((ROOT / "ml/prepare_data.py").read_text())
        functions = ast.Module([n for n in tree.body if isinstance(n, ast.FunctionDef)], type_ignores=[])
        historical = {"update_elo_ratings": update_elo_ratings}
        exec(compile(functions, "historical_functions", "exec"), historical)
        frames = []
        for season in range(2015, 2026):
            frame = pd.read_csv(ROOT / f"data/raw/{season}-{season + 1}.csv")
            frame["Season"] = season
            frames.append(frame)
        frame = pd.concat(frames, ignore_index=True)
        frame["Date"] = pd.to_datetime(frame.Date, format="mixed", dayfirst=True)
        frame = frame.sort_values("Date").reset_index(drop=True)
        rated = historical["calculate_elo_features"](frame.copy())
        # Test-only observations encode training's previous-date convention.
        # They are not claims about the actual historic result publication times.
        replay = [replace(m, available_at=m.kickoff + timedelta(days=1, microseconds=-1))
                  for m in self.archive.matches]
        ratings = {}
        for m, row in zip(replay, rated.itertuples(index=False)):
            self.assertEqual(m.home_id, TEST_IDS[row.HomeTeam])
            self.assertEqual(m.away_id, TEST_IDS[row.AwayTeam])
            h, a = ratings.get(m.home_id, 1500), ratings.get(m.away_id, 1500)
            self.assertEqual((h, a), (row.HomeElo, row.AwayElo))
            ratings[m.home_id], ratings[m.away_id] = update_elo_ratings(h, a, m.result)
        # Include every team's first match each season: this exercises promoted
        # and returning clubs, as well as first/last season fixtures and rolling form.
        indices = set(range(0, len(frame), 97)) | {len(frame) - 1}
        for _, season_frame in frame.groupby("Season"):
            indices.add(season_frame.index[-1])
            seen = set()
            for i, row in season_frame.iterrows():
                if row.HomeTeam not in seen or row.AwayTeam not in seen:
                    indices.add(i)
                seen.update((row.HomeTeam, row.AwayTeam))
        for i in sorted(indices):
            row = rated.iloc[i]
            home, away, date = row.HomeTeam, row.AwayTeam, row.Date
            hg, hc = historical["get_last_5_goals"](frame, home, date)
            ag, ac = historical["get_last_5_goals"](frame, away, date)
            expected = [historical["get_last_5_points"](frame, home, date),
                        historical["get_last_5_points"](frame, away, date),
                        historical["get_last_5_home_points"](frame, home, date),
                        historical["get_last_5_away_points"](frame, away, date),
                        hg, ag, hc, ac, row.HomeElo, row.AwayElo]
            actual = generate_features(replay, TEST_IDS[home], TEST_IDS[away],
                                       date.to_pydatetime().replace(tzinfo=timezone.utc), history_verified=True)
            self.assertEqual(list(actual.values()), expected, f"historical row {i}")
            self.assertEqual(tuple(actual), FEATURE_COLUMNS)

    def test_join_and_elo_continuity(self):
        live = snapshot()
        combined = combine_history(self.archive, live)
        self.assertEqual(len(combined), 4181)
        last = live.completed[0]
        before = generate_features(self.archive.matches, last.home_id, last.away_id,
                                   CUTOFF, history_verified=True)
        expected = update_elo_ratings(before["HomeElo"], before["AwayElo"], "H")
        actual = generate_hybrid_features(self.archive, live, last.home_id, last.away_id, CUTOFF)
        self.assertEqual((actual["HomeElo"], actual["AwayElo"]), expected)
        self.assertEqual(tuple(actual), FEATURE_COLUMNS)

    def test_join_rejects_gaps_overlaps_and_unknown_fixture(self):
        live = snapshot()
        with self.assertRaisesRegex(ValueError, "Duplicate fixture"):
            combine_history(self.archive, replace(live, completed=(self.archive.matches[0],)))
        with self.assertRaisesRegex(ValueError, "season boundary"):
            combine_history(self.archive, replace(live, season=2027))
        with self.assertRaisesRegex(ValueError, "Missing historical data"):
            combine_history(replace(self.archive, matches=self.archive.matches[:-1]), live)
        with self.assertRaisesRegex(ValueError, "not in the validated"):
            generate_hybrid_features(self.archive, live, 999999, 57, CUTOFF)

    def test_observation_leakage(self):
        live = snapshot()
        home, away = live.completed[0].home_id, live.completed[0].away_id
        for cutoff in (OBSERVED, OBSERVED - timedelta(days=1)):
            with self.assertRaisesRegex(ValueError, "follow both source observations"):
                generate_hybrid_features(self.archive, live, home, away, cutoff)
        result = generate_features(self.archive.matches, home, away, OBSERVED, history_verified=True)
        self.assertEqual(result["HomeElo"], 1500)
        self.assertIsNone(result["HomeLast5Points"])


class SnapshotTests(unittest.TestCase):
    def test_only_finished_results(self):
        payload = sample_payload()
        for row, status in zip(payload["matches"][1:],
                               ["IN_PLAY", "POSTPONED", "CANCELLED", "PAUSED", "SUSPENDED", "AWARDED"]):
            row["status"] = status
        self.assertEqual(len(snapshot(payload).completed), 1)

    def test_duplicates_missing_games_and_conflicts(self):
        for mode, message in [("id", "duplicate API"), ("pair", "duplicate fixture"),
                              ("missing", "missing history"), ("count", "Incomplete")]:
            payload = sample_payload()
            if mode == "id":
                payload["matches"][1]["id"] = payload["matches"][0]["id"]
            elif mode == "pair":
                payload["matches"][1] = dict(payload["matches"][0], id=999, score={"fullTime": {"home": 7, "away": 3}})
            elif mode == "missing":
                payload["matches"].pop()
                payload["resultSet"]["count"] = 379
            else:
                payload["resultSet"]["count"] = 381
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, message):
                snapshot(payload)

    def test_wrong_boundary_teams_and_incomplete_score(self):
        for key, value, message in [("season", {"startDate": "2025-08-15"}, "season"),
                                    ("utcDate", "2025-08-15T15:00:00Z", "boundary"),
                                    ("homeTeam", {"id": 999999}, "unmapped API"),
                                    ("score", {"fullTime": {"home": None, "away": 0}}, "goals")]:
            payload = sample_payload()
            payload["matches"][0][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, message):
                snapshot(payload)

    def test_fetch_only_2026_with_mocked_credentials_and_http(self):
        client = Mock()
        client.get.return_value.json.return_value = sample_payload()
        with patch("backend.historical_data.os.getenv", return_value="offline-test-only"), \
                patch("dotenv.load_dotenv", side_effect=AssertionError("Do not read .env")):
            result = fetch_current_season_snapshot(team_ids=TEST_IDS, session=client)
        self.assertEqual(len(result.completed), 1)
        self.assertEqual(client.get.call_count, 1)
        self.assertEqual(client.get.call_args.kwargs["params"], {"season": 2026})
        self.assertEqual(client.get.call_args.kwargs["timeout"], 15)
        client.get.return_value.raise_for_status.side_effect = RuntimeError("mock 403")
        with patch("backend.historical_data.os.getenv", return_value="offline-test-only"):
            with self.assertRaisesRegex(RuntimeError, "mock 403"):
                fetch_current_season_snapshot(team_ids=TEST_IDS, session=client)


if __name__ == "__main__":
    unittest.main()
