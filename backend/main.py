from fastapi import FastAPI, HTTPException, Path as PathParameter
from backend.prediction_service import PredictionError, predict_fixture
import pandas as pd
from pathlib import Path

import joblib

from ml.poisson_utils import calculate_match_probabilities

import os
import requests
from dotenv import load_dotenv


# Create our FastAPI application
app = FastAPI()

MODEL_DIR = Path(__file__).resolve().parent.parent / "ml" / "saved_models"

# Load the legacy models only when their endpoint is called, so absent artifacts
# do not prevent FastAPI from starting and returning a useful HTTP error.


@app.get("/health")
def health_check():
    return {"status": "ok"}


DATA_PATH = (
    Path(__file__).resolve().parent.parent
    / "data/processed/premier_league_matches.csv"
)


@app.get("/matches")
def get_matches(team: str, limit: int = 5):
    df = pd.read_csv(DATA_PATH)

    matches = df[
        (df["HomeTeam"] == team) |
        (df["AwayTeam"] == team)
    ]

    matches = matches.sort_values("Date", ascending=False)

    return matches.head(limit)[
        ["Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR"]
    ].to_dict(orient="records")

@app.get("/predictions/model")
def get_model_prediction(match_index: int = 0):
    try:
        home_model = joblib.load(MODEL_DIR / "home_poisson.joblib")
        away_model = joblib.load(MODEL_DIR / "away_poisson.joblib")
        feature_columns = joblib.load(MODEL_DIR / "feature_columns.joblib")
    except Exception:
        raise HTTPException(status_code=503, detail="Legacy prediction models unavailable") from None
    df = pd.read_csv(DATA_PATH)

    clean_df = df.dropna(subset=feature_columns)

    if match_index < 0 or match_index >= len(clean_df):
        raise HTTPException(
            status_code=404,
            detail="Match not found"
        )

    match = clean_df.iloc[match_index]

    X = pd.DataFrame([match[feature_columns]])

    home_goals = home_model.predict(X)[0]
    away_goals = away_model.predict(X)[0]

    home_prob, draw_prob, away_prob = calculate_match_probabilities(
        home_goals,
        away_goals
    )

    return {
        "home_team": match["HomeTeam"],
        "away_team": match["AwayTeam"],
        "expected_home_goals": float(home_goals),
        "expected_away_goals": float(away_goals),
        "home_win_probability": float(home_prob),
        "draw_probability": float(draw_prob),
        "away_win_probability": float(away_prob)
    }

@app.get("/predictions/model/{match_id}")
def get_live_model_prediction(match_id: int = PathParameter(gt=0)):
    try:
        report = predict_fixture(match_id)
    except PredictionError as error:
        raise HTTPException(status_code=error.status_code,
                            detail={"code": error.code, "message": str(error)}) from None
    fixture, prediction = report["selected_fixture"], report["prediction"]
    probabilities = prediction["probabilities_percent"]
    return {
        "fixture_id": fixture["id"],
        "home_team": fixture["home"]["name"], "home_team_id": fixture["home"]["id"],
        "away_team": fixture["away"]["name"], "away_team_id": fixture["away"]["id"],
        "kickoff": fixture["kickoff_utc"],
        "expected_home_goals": prediction["expected_goals"]["home"],
        "expected_away_goals": prediction["expected_goals"]["away"],
        "home_win_probability": probabilities["home_win"] / 100,
        "draw_probability": probabilities["draw"] / 100,
        "away_win_probability": probabilities["away_win"] / 100,
    }


@app.get("/fixtures")
def get_fixtures():
    load_dotenv()

    api_key = os.getenv("FOOTBALL_DATA_API_KEY")

    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="Football API key is not configured"
        )

    headers = {"X-Auth-Token": api_key}

    try:
        # First request: find the current matchweek
        competition_url = (
            "https://api.football-data.org/v4/competitions/PL"
        )

        competition_response = requests.get(
            competition_url,
            headers=headers,
            timeout=15
        )
        competition_response.raise_for_status()

        competition_data = competition_response.json()

        current_matchweek = (
            competition_data["currentSeason"]["currentMatchday"]
        )

        if current_matchweek is None:
            raise HTTPException(
                status_code=503,
                detail="Current matchweek is unavailable"
            )

        # Second request: retrieve matches for that matchweek
        matches_url = (
            "https://api.football-data.org/v4/competitions/PL/matches"
        )

        matches_response = requests.get(
            matches_url,
            headers=headers,
            params={"matchday": current_matchweek},
            timeout=15
        )
        matches_response.raise_for_status()

    except requests.RequestException:
        raise HTTPException(
            status_code=502,
            detail="Could not retrieve Premier League fixtures"
        )

    data = matches_response.json()

    fixtures = []

    for match in data["matches"]:
        fixtures.append({
            "id": match["id"],
            "matchweek": match["matchday"],
            "kickoff": match["utcDate"],
            "home_team": match["homeTeam"]["name"],
            "away_team": match["awayTeam"]["name"],
            "status": match["status"]
        })

    return fixtures
