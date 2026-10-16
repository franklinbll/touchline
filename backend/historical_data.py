"""Validate the CSV archive and the current-season snapshot before joining them."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Mapping

import pandas as pd

from backend.feature_engineering import CompletedMatch, generate_features, normalize_matches, utc

ROOT = Path(__file__).resolve().parents[1]
TEAM_MAP_PATH = Path(__file__).with_name("team_ids.json")
CURRENT_SEASON = 2026


def load_team_mapping(path: Path = TEAM_MAP_PATH) -> dict[str, int]:
    """Require reviewed IDs with evidence; never infer an ID from a name."""
    entries = json.loads(Path(path).read_text(encoding="utf-8"))
    unresolved = [name for name, entry in entries.items()
                  if entry.get("status") != "verified" or not entry.get("source")
                  or type(entry.get("id")) is not int or entry["id"] <= 0]
    if unresolved:
        raise ValueError("Unverified team IDs: " + ", ".join(sorted(unresolved)))
    mapping = {name: entry["id"] for name, entry in entries.items()}
    validate_team_mapping(mapping)
    return mapping


def validate_team_mapping(mapping: Mapping[str, int]) -> None:
    if not mapping or any(not isinstance(name, str) or not name.strip()
                          or type(team_id) is not int or team_id <= 0
                          for name, team_id in mapping.items()):
        raise ValueError("Team mapping requires nonempty names and positive integer IDs")
    if len(set(mapping.values())) != len(mapping):
        raise ValueError("Team mapping assigns one ID to multiple CSV names")


def season_bounds(season: int) -> tuple[datetime, datetime]:
    # August-to-August also includes the July 2020 pandemic-delayed fixtures.
    return (datetime(season, 8, 1, tzinfo=timezone.utc),
            datetime(season + 1, 8, 1, tzinfo=timezone.utc))


def validate_schedule(pairs: list[tuple[int, int]], label: str) -> None:
    teams = {team for pair in pairs for team in pair}
    if len(pairs) != len(set(pairs)):
        raise ValueError(f"{label}: duplicate fixture (possibly conflicting results)")
    expected = {(home, away) for home in teams for away in teams if home != away}
    if len(teams) != 20 or len(pairs) != 380 or set(pairs) != expected:
        raise ValueError(f"{label}: missing history/fixtures; require 20 teams and all 380 ordered pairs")


@dataclass(frozen=True)
class HistoricalArchive:
    matches: tuple[CompletedMatch, ...]
    observed_at: datetime
    end_season: int


def load_historical_matches(raw_dir: Path = ROOT / "data" / "raw", *,
                            team_ids: Mapping[str, int] | None = None,
                            observed_at: datetime | None = None) -> HistoricalArchive:
    """Load and validate all eleven seasons; CSV dates are not completion times.

    A supplied mapping is an explicit caller-reviewed mapping (test mappings may
    be synthetic). Default mapping entries must all have verification evidence.
    """
    mapping = load_team_mapping() if team_ids is None else dict(team_ids)
    validate_team_mapping(mapping)
    observed = utc(observed_at or datetime.now(timezone.utc))
    frames = []
    required = ["Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR"]
    for season in range(2015, CURRENT_SEASON):
        path = Path(raw_dir) / f"{season}-{season + 1}.csv"
        if not path.is_file():
            raise ValueError(f"Missing historical file: {path.name}")
        frame = pd.read_csv(path)
        if not set(required).issubset(frame.columns) or frame[required].isna().any().any():
            raise ValueError(f"{path.name}: missing required columns or values")
        if "Div" in frame and not frame.Div.eq("E0").all():
            raise ValueError(f"{path.name}: unexpected competition")
        unknown = (set(frame.HomeTeam) | set(frame.AwayTeam)) - set(mapping)
        if unknown:
            raise ValueError(f"{path.name}: unmapped teams: {sorted(unknown)}")
        frame = frame[required].copy()
        frame["Date"] = pd.to_datetime(frame.Date, format="mixed", dayfirst=True, utc=True)
        start, end = season_bounds(season)
        if not ((frame.Date >= start) & (frame.Date < end)).all():
            raise ValueError(f"{path.name}: unexpected season boundary")
        for column in ("FTHG", "FTAG"):
            scores = pd.to_numeric(frame[column], errors="raise")
            if not ((scores >= 0) & (scores % 1 == 0)).all():
                raise ValueError(f"{path.name}: invalid full-time goals")
            frame[column] = scores.astype(int)
        expected_results = ["H" if h > a else "A" if h < a else "D"
                            for h, a in zip(frame.FTHG, frame.FTAG)]
        if list(frame.FTR) != expected_results:
            raise ValueError(f"{path.name}: conflicting FTR and score")
        frame["HomeTeam"] = frame.HomeTeam.map(mapping)
        frame["AwayTeam"] = frame.AwayTeam.map(mapping)
        validate_schedule(list(zip(frame.HomeTeam, frame.AwayTeam)), path.name)
        appearances = pd.concat([frame[["Date", "HomeTeam"]].rename(columns={"HomeTeam": "team"}),
                                 frame[["Date", "AwayTeam"]].rename(columns={"AwayTeam": "team"})])
        if appearances.duplicated().any():
            raise ValueError(f"{path.name}: a team plays twice on one date; ordering is ambiguous")
        frames.append(frame)
    # Match prepare_data.py: concatenate seasons, then pandas' default date sort.
    history = pd.concat(frames, ignore_index=True).sort_values("Date").reset_index(drop=True)
    if observed <= history.Date.max() + pd.Timedelta(days=1):
        raise ValueError("Archive observation must be after all historical match dates")
    matches = tuple(CompletedMatch(index - len(history), row.Date.to_pydatetime(), observed,
                                   int(row.HomeTeam), int(row.AwayTeam), int(row.FTHG), int(row.FTAG))
                    for index, row in enumerate(history.itertuples(index=False)))
    return HistoricalArchive(matches, observed, CURRENT_SEASON - 1)


@dataclass(frozen=True)
class SeasonSnapshot:
    season: int
    observed_at: datetime
    completed: tuple[CompletedMatch, ...]
    team_ids: frozenset[int]


def normalize_season_snapshot(payload: dict, *, observed_at: datetime,
                              team_ids: Mapping[str, int], season: int = CURRENT_SEASON) -> SeasonSnapshot:
    """Validate the complete schedule, then keep only confirmed finished results."""
    validate_team_mapping(team_ids)
    observed = utc(observed_at)
    start, end = season_bounds(season)
    records = payload.get("matches", [])
    if payload.get("resultSet", {}).get("count") != len(records):
        raise ValueError("Incomplete current-season response")
    pairs, ids = [], set()
    known = set(team_ids.values())
    allowed = {"SCHEDULED", "TIMED", "IN_PLAY", "PAUSED", "FINISHED", "SUSPENDED", "POSTPONED", "CANCELLED", "AWARDED"}
    for row in records:
        if (row.get("competition", {}).get("code") != "PL"
                or row.get("season", {}).get("startDate", "")[:4] != str(season)):
            raise ValueError("Unexpected competition or season in API snapshot")
        if type(row.get("id")) is not int or row["id"] <= 0 or row["id"] in ids:
            raise ValueError("Invalid or duplicate API match ID")
        ids.add(row["id"])
        home, away = row.get("homeTeam", {}).get("id"), row.get("awayTeam", {}).get("id")
        unmapped = [f"{side}={team_id!r}" for side, team_id in (("home", home), ("away", away))
                    if type(team_id) is not int or team_id not in known]
        if unmapped:
            raise ValueError("Missing or unmapped API teams: " + ", ".join(unmapped))
        if not start <= utc(row["utcDate"]) < end:
            raise ValueError("Unexpected current-season kickoff boundary")
        if row.get("status") not in allowed:
            raise ValueError(f"Unknown match status: {row.get('status')}")
        pairs.append((home, away))
    validate_schedule(pairs, f"API {season}")
    completed = normalize_matches(records, observed_at=observed)
    return SeasonSnapshot(season, observed, tuple(completed), frozenset(team for pair in pairs for team in pair))


class CaptureSession:
    """Retain the schedule from the existing fetcher's single HTTP response."""

    def __init__(self, session):
        self.session = session
        self.payload = None

    def get(self, *args, **kwargs):
        response = self.session.get(*args, **kwargs)
        response.raise_for_status()
        self.payload = response.json()
        return response


def fetch_current_season_snapshot(*, team_ids: Mapping[str, int], session=None) -> SeasonSnapshot:
    """Only call explicitly in deployment. Does not load or read a .env file."""
    import requests

    validate_team_mapping(team_ids)
    key = os.getenv("FOOTBALL_DATA_API_KEY")
    if not key:
        raise ValueError("Football API key is not configured in the environment")
    response = (session or requests).get(
        "https://api.football-data.org/v4/competitions/PL/matches",
        headers={"X-Auth-Token": key}, params={"season": CURRENT_SEASON}, timeout=15,
    )
    response.raise_for_status()
    return normalize_season_snapshot(response.json(), observed_at=datetime.now(timezone.utc), team_ids=team_ids)


def combine_history(archive: HistoricalArchive, snapshot: SeasonSnapshot) -> tuple[CompletedMatch, ...]:
    """Reject overlap rather than guessing which conflicting source to trust."""
    if archive.end_season != 2025 or snapshot.season != archive.end_season + 1:
        raise ValueError("Unexpected season boundary between CSV archive and API snapshot")
    boundary, end = season_bounds(snapshot.season)
    seen_ids, seen_fixtures = set(), set()
    for match in archive.matches + snapshot.completed:
        fixture = (match.kickoff.date(), match.home_id, match.away_id)
        if match.id in seen_ids or fixture in seen_fixtures:
            raise ValueError("Duplicate fixture or conflicting result across history sources")
        seen_ids.add(match.id)
        seen_fixtures.add(fixture)
    if any(m.kickoff >= boundary for m in archive.matches):
        raise ValueError("CSV archive overlaps the API season")
    if any(not boundary <= m.kickoff < end for m in snapshot.completed):
        raise ValueError("API results overlap historical seasons")
    if len(archive.matches) != 11 * 380:
        raise ValueError("Missing historical data: expected eleven complete seasons")
    return archive.matches + snapshot.completed


def generate_hybrid_features(archive: HistoricalArchive, snapshot: SeasonSnapshot,
                             home_id: int, away_id: int, kickoff: str | datetime
                             ) -> dict[str, int | float | None]:
    cutoff = utc(kickoff)
    start, end = season_bounds(snapshot.season)
    if not start <= cutoff < end:
        raise ValueError("Fixture must be in the current API season")
    if home_id not in snapshot.team_ids or away_id not in snapshot.team_ids:
        raise ValueError("Fixture team is not in the validated current-season schedule")
    if cutoff <= archive.observed_at or cutoff <= snapshot.observed_at:
        raise ValueError("Prediction cutoff must follow both source observations")
    combined = combine_history(archive, snapshot)
    return generate_features(combined, home_id, away_id, cutoff, history_verified=True)
