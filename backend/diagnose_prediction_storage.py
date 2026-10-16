"""Preview by default. --write requires explicit human approval before execution."""
import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os

from dotenv import load_dotenv
import requests

from backend.database import ENV_PATH
from backend.feature_engineering import utc
from backend.historical_data import CURRENT_SEASON
from backend.prediction_service import MODEL_DIR, predict_fixture
from backend.prediction_repository import get_prediction, insert_prediction

URL = "https://api.football-data.org/v4/competitions/PL/matches"
NUMERIC_FIELDS = ("home_win_probability", "draw_probability", "away_win_probability",
                  "home_expected_goals", "away_expected_goals")


class VerificationError(ValueError):
    """Fixed diagnostic message plus the exact expected record, never credentials."""
    def __init__(self, stage, expected):
        super().__init__("Prediction verification failed")
        self.stage = stage
        self.expected = dict(expected)


def records_match(actual, expected):
    if actual is None or set(actual) != set(expected):
        return False
    for key, value in expected.items():
        if key in NUMERIC_FIELDS:
            # PostgreSQL text output with extra_float_digits=0 rounds doubles.
            # Do not tolerate material differences or relax metadata equality.
            other = actual[key]
            if (type(other) not in (int, float) or type(value) not in (int, float)
                    or not math.isfinite(other) or not math.isfinite(value)
                    or not math.isclose(other, value, rel_tol=0, abs_tol=1e-12)):
                return False
        elif actual[key] != value:
            return False
    return True


def eligible(fixture, now):
    return (fixture["status"] in {"TIMED", "SCHEDULED"}
            and timedelta(0) < utc(fixture["utcDate"]) - now <= timedelta(hours=24))


def fetch_fixtures(session):
    key = os.getenv("FOOTBALL_DATA_API_KEY")
    if not key:
        raise ValueError("API configuration missing")
    response = session.get(URL, headers={"X-Auth-Token": key},
                           params={"season": CURRENT_SEASON}, timeout=15)
    response.raise_for_status()
    return response.json()["matches"]


def model_version():
    digest = hashlib.sha256()
    for name in ("home_poisson_simple.joblib", "away_poisson_simple.joblib", "feature_columns_simple.joblib"):
        digest.update(name.encode())
        digest.update((MODEL_DIR / name).read_bytes())
    return "poisson-simple-sha256:" + digest.hexdigest()


async def endpoint_prediction(match_id):
    """Exercise the actual ASGI GET route without requiring a running server."""
    from backend.main import app
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    path = f"/predictions/model/{match_id}"
    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
               "method": "GET", "scheme": "http", "path": path, "raw_path": path.encode(),
               "query_string": b"", "root_path": "", "headers": [],
               "server": ("diagnostic", 80), "client": ("diagnostic", 1)}, receive, send)
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")
    if status != 200:
        raise ValueError("Stored prediction endpoint did not return 200")
    return json.loads(b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body"))


def verify_saved(match_id, expected):
    saved = get_prediction(match_id)
    if not records_match(saved, expected):
        raise VerificationError("repository_readback", expected)
    body = asyncio.run(endpoint_prediction(match_id))
    for key in ("generated_at", "kickoff_at"):
        body[key] = utc(body[key])
    if not records_match(body, expected):
        raise VerificationError("endpoint_readback", expected)


def run(session, *, write=False, match_id=None, now=None):
    now = now or (lambda: datetime.now(timezone.utc))
    fixtures = fetch_fixtures(session)
    checked_at = now()
    candidates = sorted((f for f in fixtures if eligible(f, checked_at)
                         and (match_id is None or f["id"] == match_id)), key=lambda f: utc(f["utcDate"]))
    if not candidates:
        return {"status": "no_eligible_fixture", "checked_at": checked_at.isoformat(), "inserted": False}
    fixture = candidates[0]
    match_id = fixture["id"]
    summary = {"fixture_id": match_id, "home": fixture["homeTeam"]["name"],
               "away": fixture["awayTeam"]["name"], "kickoff": fixture["utcDate"], "inserted": False}
    existing = get_prediction(match_id)
    if existing is not None:
        verify_saved(match_id, existing)
        return dict(summary, status="already_stored_verified")
    version = model_version()
    report = predict_fixture(match_id, session=session, now=now)
    selected = report["selected_fixture"]
    current = {"status": selected["status"], "utcDate": selected["kickoff_utc"]}
    if not eligible(current, now()) or selected["id"] != match_id:
        raise ValueError("Fixture is no longer eligible")
    prediction = report["prediction"]
    probabilities = prediction["probabilities_percent"]
    record = dict(match_id=match_id,
                  home_win_probability=probabilities["home_win"] / 100,
                  draw_probability=probabilities["draw"] / 100,
                  away_win_probability=probabilities["away_win"] / 100,
                  home_expected_goals=prediction["expected_goals"]["home"],
                  away_expected_goals=prediction["expected_goals"]["away"],
                  model_version=version, generated_at=utc(report["prediction_generated_at_utc"]),
                  kickoff_at=utc(selected["kickoff_utc"]))
    if not record["generated_at"] < record["kickoff_at"] or model_version() != version:
        raise ValueError("Generation time or model artifacts changed")
    summary.update(kickoff=selected["kickoff_utc"], record=record)
    if not write:
        return dict(summary, status="preview_awaiting_approval")
    # Fetch again before writing to catch rescheduling and started/postponed fixtures.
    latest = next((f for f in fetch_fixtures(session) if f["id"] == match_id), None)
    if latest is None or not eligible(latest, now()) or utc(latest["utcDate"]) != record["kickoff_at"]:
        raise ValueError("Fixture eligibility changed before insertion")
    existing = get_prediction(match_id)
    if existing is not None:
        verify_saved(match_id, existing)
        return dict(summary, status="already_stored_verified", record=existing)
    if not eligible(latest, now()):
        raise ValueError("Kickoff window expired")
    if not insert_prediction(record):
        existing = get_prediction(match_id)
        if existing is None:
            raise ValueError("Conflicting record could not be retrieved")
        verify_saved(match_id, existing)
        return dict(summary, status="concurrent_original_preserved", record=existing)
    verify_saved(match_id, record)
    return dict(summary, status="inserted_and_verified", inserted=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--match-id", type=int)
    parser.add_argument("--write", action="store_true", help="Insert one prediction only after human approval")
    args = parser.parse_args()
    load_dotenv(ENV_PATH, override=False)
    try:
        with requests.Session() as session:
            report = run(session, write=args.write, match_id=args.match_id)
        print(json.dumps(report, default=str, indent=2))
        return 0
    except VerificationError as error:
        print(json.dumps({"status": "verification_failed", "stage": error.stage,
                          "expected_record": error.expected,
                          "message": "No retry performed. Inspect stored record before any further write."},
                         default=str, indent=2))
        return 1
    except Exception:
        print("Diagnostic failed; details suppressed to protect credentials. If writing was enabled, verify storage before retrying; a commit may have succeeded.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
