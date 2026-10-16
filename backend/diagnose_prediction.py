"""Explicit Everton/Chelsea diagnostic: python -m backend.diagnose_prediction."""

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path

import joblib
import pandas as pd
import requests

from backend.diagnose_live_features import run_diagnostic
from backend.feature_engineering import FEATURE_COLUMNS, utc
from backend.historical_data import ROOT
from ml.poisson_utils import calculate_match_probabilities

FIXTURE_ID = 560603
MODEL_DIR = ROOT / "ml" / "saved_models"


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
        "expected_goals": {"Everton_home": expected[0], "Chelsea_away": expected[1]},
        "probabilities_percent": dict(zip(("home_win", "draw", "away_win"),
                                           [100 * p for p in probabilities])),
        "probability_sum_percent": 100 * total,
        "probability_sum_approximately_100_percent": True,
    }


def run_prediction(session, *, now=None, model_dir: Path = MODEL_DIR) -> dict:
    now = now or (lambda: datetime.now(timezone.utc))
    report = {"status": "error", "requested_fixture_id": FIXTURE_ID, "prediction": None, "errors": []}
    stage = "loading simplified models"
    try:
        home, away, columns = load_models(model_dir)
        report["models_validated"] = True
        stage = "hybrid features"
        diagnostic = run_diagnostic(session, now=now, fixture_id=FIXTURE_ID)
        report.update(diagnostic)
        if diagnostic["status"] == "passed":
            stage = "prediction"
            fixture = report["selected_fixture"]
            if (fixture["home"]["id"], fixture["away"]["id"]) != (62, 61):
                raise ValueError("Fixture ID does not identify Everton (62) at home to Chelsea (61)")
            kickoff = utc(fixture["kickoff_utc"])
            if utc(now()) >= kickoff:
                raise ValueError("Kickoff has passed; refusing a retrospective pre-match prediction")
            prediction = predict_features(report["features"], home, away, columns)
            finished_at = utc(now())
            if finished_at >= kickoff:
                raise ValueError("Kickoff passed during inference; prediction discarded")
            report["prediction"] = prediction
            report["prediction_generated_at_utc"] = finished_at.isoformat()
            report["checks"]["exact_model_feature_order"] = "passed"
    except Exception as error:
        # Loading/predicting local artifacts can raise library-specific exceptions.
        # Keep the CLI diagnostic controlled and never print a traceback/headers.
        report["status"] = "error"
        report["prediction"] = None
        report["errors"].append(f"{stage}: {type(error).__name__}: {error}")
    token = os.getenv("FOOTBALL_DATA_API_KEY")
    if token:
        report = json.loads(json.dumps(report).replace(json.dumps(token)[1:-1], "[REDACTED]"))
    return report


def main() -> int:
    with requests.Session() as session:
        report = run_prediction(session)
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return 0 if report["status"] == "passed" and report["prediction"] is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
