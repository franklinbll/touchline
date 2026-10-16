"""Run explicitly with: python -m backend.diagnose_live_features (never on import)."""

from datetime import datetime, timezone
import json
import math
import os

import requests

from backend.feature_engineering import FEATURE_COLUMNS, utc
from backend.historical_data import (
    CURRENT_SEASON, combine_history, fetch_current_season_snapshot,
    generate_hybrid_features, load_historical_matches, load_team_mapping,
)
from ml.elo import update_elo_ratings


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


def run_diagnostic(session, *, now=None, fixture_id: int | None = None) -> dict:
    """Return a safe summary; dependencies can be mocked for offline tests.

    API names are shown beside reviewed CSV names for identity inspection. Numeric
    ID membership is checked by the pipeline; this is not fuzzy name matching.
    """
    now = now or (lambda: datetime.now(timezone.utc))
    report = {
        "status": "error", "season": f"{CURRENT_SEASON}-{CURRENT_SEASON + 1}",
        "historical_match_count": None, "current_completed_match_count": None,
        "combined_match_count": None, "selected_fixture": None, "features": None,
        "checks": {}, "errors": [], "missing_features": [],
    }
    stage = "historical archive"
    try:
        mapping = load_team_mapping()
        archive = load_historical_matches(team_ids=mapping, observed_at=now())
        report["historical_match_count"] = len(archive.matches)
        report["checks"]["historical_archive"] = "passed"
        stage = "API retrieval and season validation"
        captured = CaptureSession(session)
        snapshot = fetch_current_season_snapshot(team_ids=mapping, session=captured)
        report["current_completed_match_count"] = len(snapshot.completed)
        report["snapshot_observed_at"] = snapshot.observed_at.isoformat()
        report["checks"]["full_season_schedule_and_known_team_ids"] = "passed"
        records = captured.payload["matches"]
        by_id = {team_id: name for name, team_id in mapping.items()}
        api_names = {}
        for record in records:
            for side in ("homeTeam", "awayTeam"):
                team = record[side]
                name = team.get("name")
                if not isinstance(name, str) or not name.strip():
                    raise ValueError("API team name missing; cannot inspect team identity")
                previous = api_names.setdefault(team["id"], name)
                if previous != name:
                    raise ValueError("Inconsistent API names for one team ID")
        historical_ids = {team for match in archive.matches for team in (match.home_id, match.away_id)}
        report["team_mapping_review"] = [
            {"id": team_id, "mapped_name": by_id[team_id], "api_name": name,
             "has_historical_records": team_id in historical_ids}
            for team_id, name in sorted(api_names.items())
        ]
        report["mapping_note"] = "Known IDs validated; compare CSV/API names below for identity review."
        stage = "combining sources"
        combined = combine_history(archive, snapshot)
        report["combined_match_count"] = len(combined)
        report["checks"]["duplicates_and_season_boundaries"] = "passed"
        stage = "upcoming fixture selection"
        selection_time = max(utc(now()), archive.observed_at, snapshot.observed_at)
        if fixture_id is not None:
            fixture = next((row for row in records if row["id"] == fixture_id), None)
            if fixture is None:
                raise ValueError(f"Requested fixture {fixture_id} not found; no alternative selected")
        else:
            upcoming = [row for row in records if row["status"] in {"SCHEDULED", "TIMED"}
                        and utc(row["utcDate"]) > selection_time]
            if not upcoming:
                raise ValueError("No future SCHEDULED or TIMED fixture in this season snapshot")
            fixture = min(upcoming, key=lambda row: (utc(row["utcDate"]), row["id"]))
        home_id, away_id = fixture["homeTeam"]["id"], fixture["awayTeam"]["id"]
        report["selected_fixture"] = {
            "id": fixture["id"], "kickoff_utc": fixture["utcDate"], "status": fixture["status"],
            "home": {"id": home_id, "name": api_names[home_id]},
            "away": {"id": away_id, "name": api_names[away_id]},
        }
        if utc(fixture["utcDate"]) <= selection_time:
            raise ValueError("Selected fixture is no longer upcoming; refusing a retrospective pre-match prediction")
        if fixture["status"] not in {"SCHEDULED", "TIMED"}:
            raise ValueError("Selected fixture is not SCHEDULED or TIMED; prediction unavailable")
        stage = "feature generation"
        features = generate_hybrid_features(archive, snapshot, home_id, away_id, fixture["utcDate"])
        report["features"] = features
        if tuple(features) != FEATURE_COLUMNS:
            raise ValueError("Feature order differs from the simplified model contract")
        report["checks"]["feature_order"] = "passed"
        # Independently replay the archive, then extend that same rating state
        # with live results. Compare to the combined-history generator's output.
        ratings = {}
        for matches in (archive.matches, sorted(snapshot.completed, key=lambda m: (m.kickoff, m.id))):
            for match in matches:
                h, a = ratings.get(match.home_id, 1500.0), ratings.get(match.away_id, 1500.0)
                ratings[match.home_id], ratings[match.away_id] = update_elo_ratings(h, a, match.result)
        for team_id, column in ((home_id, "HomeElo"), (away_id, "AwayElo")):
            if not math.isclose(features[column], ratings.get(team_id, 1500.0), abs_tol=1e-10, rel_tol=0):
                raise ValueError("Elo continuity failed across the historical/live boundary")
        report["checks"]["elo_continuity"] = "passed"
        missing = [name for name, value in features.items() if value is None]
        report["missing_features"] = missing
        if missing:
            report["status"] = "insufficient_history"
            report["checks"]["ten_finite_model_inputs"] = "insufficient_history"
            report["errors"].append("Insufficient form history: " + ", ".join(missing))
        else:
            if not all(math.isfinite(value) for value in features.values()):
                raise ValueError("Non-finite model input")
            report["checks"]["ten_finite_model_inputs"] = "passed"
            report["status"] = "passed"
    except requests.HTTPError as error:
        status = error.response.status_code if error.response is not None else "unknown"
        report["errors"].append(f"{stage}: HTTP {status}; check API access, season availability or rate limits.")
    except requests.RequestException:
        report["errors"].append(f"{stage}: network request failed (timeout, connection, or TLS error).")
    except (ValueError, KeyError, TypeError, OSError) as error:
        # Validation errors help identify missing teams or fixtures. Transport
        # errors above never expose raw responses, request objects, or headers.
        if isinstance(error, ValueError) and str(error) == "Football API key is not configured in the environment":
            detail = "FOOTBALL_DATA_API_KEY is not configured in this process; no API request made."
        else:
            detail = f"{type(error).__name__}: {error}"
        report["errors"].append(f"{stage}: {detail}")
    token = os.getenv("FOOTBALL_DATA_API_KEY")
    if token:
        # Redact even unexpected upstream strings before returning the summary.
        report = json.loads(json.dumps(report).replace(json.dumps(token)[1:-1], "[REDACTED]"))
    return report


def main() -> int:
    with requests.Session() as session:
        report = run_diagnostic(session)
    output = json.dumps(report, indent=2, ensure_ascii=True)
    # Defense in depth if a remote name field unexpectedly contains the token.
    token = os.getenv("FOOTBALL_DATA_API_KEY")
    if token:
        output = output.replace(json.dumps(token)[1:-1], "[REDACTED]")
    print(output)
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
