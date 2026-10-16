"""Shared uncached pre-match prediction service for FastAPI and the CLI."""
from datetime import datetime, timezone
import math
import os
from pathlib import Path
import joblib
import pandas as pd
import requests
from backend.feature_engineering import FEATURE_COLUMNS, utc
from backend.historical_data import (
    ROOT, CaptureSession, load_team_mapping, load_historical_matches, fetch_current_season_snapshot,
    combine_history, generate_hybrid_features,
)
from ml.poisson_utils import calculate_match_probabilities

MODEL_DIR = ROOT / "ml" / "saved_models"

class PredictionError(Exception):
    def __init__(self, status_code: int, code: str, message: str, report=None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.report = report or {}

def load_models(model_dir: Path = MODEL_DIR):
    """Load only the existing local artifacts; never fit or save a model."""
    columns = joblib.load(model_dir / "feature_columns_simple.joblib")
    home = joblib.load(model_dir / "home_poisson_simple.joblib")
    away = joblib.load(model_dir / "away_poisson_simple.joblib")
    if list(columns) != list(FEATURE_COLUMNS):
        raise ValueError("Saved feature columns do not exactly match the ten-feature contract")
    for label, model in (("home", home), ("away", away)):
        if list(getattr(model, "feature_names_in_", [])) != list(columns):
            raise ValueError(f"{label} model input names/order differ from the saved feature columns")
    return home, away, list(columns)


def predict_features(features: dict, home_model, away_model, columns: list[str]) -> dict:
    """Validate order before DataFrame construction; never repair/reorder inputs."""
    if list(features) != columns or columns != list(FEATURE_COLUMNS):
        raise ValueError("Calculated feature names/order do not exactly match saved columns")
    for model in (home_model, away_model):
        if list(getattr(model, "feature_names_in_", [])) != columns:
            raise ValueError("Model input names/order differ from the saved feature columns")
    if any(value is None or not math.isfinite(value) for value in features.values()):
        raise ValueError("Missing or non-finite features; prediction unavailable")
    inputs = pd.DataFrame([features])
    expected = []
    for model in (home_model, away_model):
        prediction = model.predict(inputs)
        if len(prediction) != 1:
            raise ValueError("Model must return exactly one expected-goals prediction")
        value = float(prediction[0])
        if not math.isfinite(value) or value < 0:
            raise ValueError("Model returned invalid expected goals")
        expected.append(value)
    probabilities = [float(p) for p in calculate_match_probabilities(*expected)]
    total = sum(probabilities)
    if (not all(math.isfinite(p) and 0 <= p <= 1 for p in probabilities)
            or not math.isclose(total, 1.0, abs_tol=1e-9, rel_tol=0)):
        raise ValueError("Invalid match probabilities or probability sum")
    return {
        "expected_goals": {"home": expected[0], "away": expected[1]},
        "probabilities_percent": dict(zip(("home_win", "draw", "away_win"),
                                           [100 * p for p in probabilities])),
        "probability_sum_percent": 100 * total,
        "probability_sum_approximately_100_percent": True,
    }


def predict_fixture(match_id: int, *, session=None, now=None, model_dir: Path = MODEL_DIR) -> dict:
    """Load fresh data/models per call. Errors contain safe messages, never API bodies."""
    if type(match_id) is not int or match_id <= 0:
        raise PredictionError(422, "invalid_match_id", "Fixture ID must be a positive integer")
    now = now or (lambda: datetime.now(timezone.utc))
    report = {"requested_fixture_id": match_id, "prediction": None, "checks": {}}
    stage = "models"
    try:
        home, away, columns = load_models(model_dir)
        report["models_validated"] = True
        stage = "history"
        mapping = load_team_mapping()
        archive = load_historical_matches(team_ids=mapping, observed_at=now())
        report["historical_match_count"] = len(archive.matches)
        stage = "api"
        if not os.getenv("FOOTBALL_DATA_API_KEY"):
            raise PredictionError(503, "api_not_configured", "Football API key is not configured in the environment")
        captured = CaptureSession(session or requests)
        snapshot = fetch_current_season_snapshot(team_ids=mapping, session=captured)
        report["current_completed_match_count"] = len(snapshot.completed)
        report["snapshot_observed_at"] = snapshot.observed_at.isoformat()
        fixture = next((row for row in captured.payload["matches"] if row["id"] == match_id), None)
        if fixture is None:
            raise PredictionError(404, "fixture_not_found", "Requested fixture not found in the current PL season; no alternative selected")
        kickoff = utc(fixture["utcDate"])
        report["selected_fixture"] = {
            "id": match_id, "kickoff_utc": fixture["utcDate"], "status": fixture["status"],
            "home": {"id": fixture["homeTeam"]["id"], "name": fixture["homeTeam"]["name"]},
            "away": {"id": fixture["awayTeam"]["id"], "name": fixture["awayTeam"]["name"]},
        }
        if kickoff <= max(utc(now()), archive.observed_at, snapshot.observed_at):
            raise PredictionError(409, "fixture_started", "Fixture is no longer upcoming; pre-match prediction refused")
        if fixture["status"] not in {"SCHEDULED", "TIMED"}:
            raise PredictionError(409, "fixture_unavailable", "Fixture is not SCHEDULED or TIMED")
        stage = "features"
        report["combined_match_count"] = len(combine_history(archive, snapshot))
        features = generate_hybrid_features(archive, snapshot, fixture["homeTeam"]["id"],
                                            fixture["awayTeam"]["id"], kickoff)
        report["features"] = features
        missing = [name for name, value in features.items() if value is None]
        if missing:
            report["missing_features"] = missing
            raise PredictionError(422, "insufficient_history", "Insufficient form history: " + ", ".join(missing))
        stage = "inference"
        if utc(now()) >= kickoff:
            raise PredictionError(409, "fixture_started", "Kickoff has passed; pre-match prediction refused")
        prediction = predict_features(features, home, away, columns)
        generated = utc(now())
        if generated >= kickoff:
            raise PredictionError(409, "fixture_started", "Kickoff passed during inference; prediction discarded")
        report.update(status="passed", prediction=prediction, prediction_generated_at_utc=generated.isoformat(), errors=[])
        report["checks"]["exact_model_feature_order"] = "passed"
        return report
    except PredictionError as error:
        error.report = report
        raise
    except requests.RequestException:
        raise PredictionError(502, "api_unavailable", "Could not retrieve valid Premier League API data", report) from None
    except Exception:
        # Never return raw model exceptions, request headers, API bodies, or keys.
        messages = {
            "models": (503, "models_unavailable", "Error loading simplified models: files missing, unreadable, or incompatible"),
            "history": (503, "history_unavailable", "Historical data or team mapping is unavailable or invalid"),
            "api": (502, "api_unavailable", "Current-season API data is invalid or incomplete"),
            "features": (503, "history_unavailable", "Historical/live feature validation failed"),
            "inference": (503, "model_inference_failed", "Model inputs or inference output failed validation"),
        }
        status, code, message = messages[stage]
        raise PredictionError(status, code, message, report) from None
