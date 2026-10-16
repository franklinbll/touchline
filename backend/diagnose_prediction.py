"""Explicit fixture 560603 diagnostic using the shared prediction service."""
import json
import os
from pathlib import Path
import requests
from backend.prediction_service import MODEL_DIR, PredictionError, load_models, predict_features, predict_fixture

FIXTURE_ID = 560603

def run_prediction(session, *, now=None, model_dir: Path = MODEL_DIR) -> dict:
    try:
        report = predict_fixture(FIXTURE_ID, session=session, now=now, model_dir=model_dir)
    except PredictionError as error:
        report = dict(error.report)
        report.update(status="insufficient_history" if error.code == "insufficient_history" else "error",
                      requested_fixture_id=FIXTURE_ID, prediction=None, errors=[str(error)], error_code=error.code)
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
