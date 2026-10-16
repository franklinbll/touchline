"""Leakage-safe inputs for the simplified Poisson models; see FEATURE_ENGINEERING.md."""

from dataclasses import dataclass
from datetime import datetime, timezone
import os
from typing import Iterable

from ml.elo import update_elo_ratings

FEATURE_COLUMNS = (
    "HomeLast5Points", "AwayLast5Points",
    "HomeLast5HomePoints", "AwayLast5AwayPoints",
    "HomeLast5GoalsScored", "AwayLast5GoalsScored",
    "HomeLast5GoalsConceded", "AwayLast5GoalsConceded", "HomeElo", "AwayElo",
)


def utc(value: str | datetime) -> datetime:
    value = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timestamps must include a timezone")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class CompletedMatch:
    id: int
    kickoff: datetime
    available_at: datetime
    home_id: int
    away_id: int
    home_goals: int
    away_goals: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "kickoff", utc(self.kickoff))
        object.__setattr__(self, "available_at", utc(self.available_at))
        if self.available_at <= self.kickoff:
            raise ValueError("Result must become available after kickoff")
        if self.home_id == self.away_id:
            raise ValueError("Teams must be distinct")
        if any(type(x) is not int or x < 0 for x in (self.home_goals, self.away_goals)):
            raise ValueError("Full-time goals must be nonnegative integers")

    @property
    def result(self) -> str:
        return "H" if self.home_goals > self.away_goals else "A" if self.home_goals < self.away_goals else "D"

    def points(self, team_id: int) -> int:
        if team_id not in (self.home_id, self.away_id):
            raise ValueError("Team did not play this match")
        return 1 if self.result == "D" else 3 if (self.result == "H") == (team_id == self.home_id) else 0


def normalize_matches(records: Iterable[dict], *, observed_at: datetime) -> list[CompletedMatch]:
    """Use the time FINISHED was observed, never kickoff or lastUpdated as completion."""
    observed_at = utc(observed_at)
    matches = {}
    for record in records:
        if record.get("status") != "FINISHED" or record.get("competition", {}).get("code") != "PL":
            continue
        score = record["score"]["fullTime"]
        match = CompletedMatch(record["id"], utc(record["utcDate"]), observed_at,
                               record["homeTeam"]["id"], record["awayTeam"]["id"],
                               score["home"], score["away"])
        if match.id in matches and matches[match.id] != match:
            raise ValueError(f"Conflicting duplicate match {match.id}")
        matches[match.id] = match
    return sorted(matches.values(), key=lambda m: (m.kickoff, m.id))


def fetch_completed_matches(start_season: int, end_season: int, *, session=None) -> list[CompletedMatch]:
    """Fetch every requested season explicitly; fail on missing/truncated responses.

    Season is its starting year. This does not certify equivalence to the training CSVs.
    """
    import requests
    from dotenv import load_dotenv

    if start_season < 2015 or end_season < start_season:
        raise ValueError("Request a season range starting in 2015 or later")
    load_dotenv()
    key = os.getenv("FOOTBALL_DATA_API_KEY")
    if not key:
        raise ValueError("Football API key is not configured")
    client = session or requests
    records = []
    for season in range(start_season, end_season + 1):
        response = client.get("https://api.football-data.org/v4/competitions/PL/matches",
                              headers={"X-Auth-Token": key},
                              params={"season": season, "status": "FINISHED"}, timeout=15)
        response.raise_for_status()
        data = response.json()
        rows = data["matches"]
        if data["resultSet"]["count"] != len(rows):
            raise ValueError(f"Incomplete response for season {season}")
        for row in rows:
            if (row["competition"]["code"] != "PL" or row["status"] != "FINISHED"
                    or int(row["season"]["startDate"][:4]) != season):
                raise ValueError(f"Unexpected match in season {season}")
        # Completed past PL seasons from 2015 have 380 unique league matches.
        if season < end_season and len({row["id"] for row in rows}) != 380:
            raise ValueError(f"Missing historical matches for season {season}")
        records.extend(rows)
    return normalize_matches(records, observed_at=datetime.now(timezone.utc))


def generate_features(matches: Iterable[CompletedMatch], home_id: int, away_id: int,
                      kickoff: str | datetime, *, history_verified: bool = False
                      ) -> dict[str, int | float | None]:
    """Return ordered features; None means fewer than five prior matches.

    history_verified asserts complete, reconciled PL history from August 2015
    through the prediction cutoff. Never set it just because fetching succeeded.
    """
    if not history_verified:
        raise ValueError("Verify complete history from 2015 before initializing Elo")
    if home_id == away_id:
        raise ValueError("Teams must be distinct")
    cutoff = utc(kickoff)
    unique = {}
    for match in matches:
        if match.id in unique and unique[match.id] != match:
            raise ValueError(f"Conflicting duplicate match {match.id}")
        unique[match.id] = match
    eligible = sorted((m for m in unique.values() if m.available_at < cutoff and m.kickoff < cutoff),
                      key=lambda m: (m.kickoff, m.id))
    ratings = {}
    for match in eligible:
        # Read both pre-match ratings before applying either update.
        home_elo = ratings.get(match.home_id, 1500.0)
        away_elo = ratings.get(match.away_id, 1500.0)
        ratings[match.home_id], ratings[match.away_id] = update_elo_ratings(home_elo, away_elo, match.result)

    def recent(team_id: int, venue: str | None = None) -> list[CompletedMatch]:
        return [m for m in eligible if (m.home_id == team_id if venue == "home" else
                m.away_id == team_id if venue == "away" else team_id in (m.home_id, m.away_id))][-5:]

    def points(rows: list[CompletedMatch], team_id: int) -> int | None:
        return sum(m.points(team_id) for m in rows) if len(rows) == 5 else None

    def goals(rows: list[CompletedMatch], team_id: int, conceded: bool = False) -> int | None:
        return sum(m.home_goals if (m.home_id == team_id) != conceded else m.away_goals
                   for m in rows) if len(rows) == 5 else None

    home, away = recent(home_id), recent(away_id)
    values = (points(home, home_id), points(away, away_id),
              points(recent(home_id, "home"), home_id), points(recent(away_id, "away"), away_id),
              goals(home, home_id), goals(away, away_id),
              goals(home, home_id, True), goals(away, away_id, True),
              ratings.get(home_id, 1500.0), ratings.get(away_id, 1500.0))
    return dict(zip(FEATURE_COLUMNS, values))
