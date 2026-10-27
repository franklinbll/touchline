from fastapi import FastAPI, HTTPException, Depends, Query, Path as PathParameter
from backend.auth import current_user
from backend.api import router
from backend import workflows
import pandas as pd
from pathlib import Path


# Create our FastAPI application
app = FastAPI(title="Premier League Predictor")
app.include_router(router)

@app.get("/health")
def health_check():
    return {"status": "ok"}


DATA_PATH = (
    Path(__file__).resolve().parent.parent
    / "data/processed/premier_league_matches.csv"
)


@app.get("/matches")
def get_matches(team: str, limit: int = Query(5, ge=1, le=100)):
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
    raise HTTPException(410, "Historical inference is available through the local ML evaluation CLI only")


@app.get("/predictions/model/{match_id}")
def get_live_model_prediction(match_id: int = PathParameter(gt=0, le=9223372036854775807), user=Depends(current_user)):
    return workflows.read_model(user["id"], match_id)


@app.get("/fixtures")
def get_fixtures(user=Depends(current_user)):
    from backend.historical_data import CURRENT_SEASON
    return workflows.list_fixtures(user["id"], CURRENT_SEASON)
