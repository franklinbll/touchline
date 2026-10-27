"""Freeze validated inputs; rebuild existing features, never fit models."""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from backend.feature_engineering import generate_features, utc
from backend.historical_data import load_team_mapping, load_historical_matches, normalize_season_snapshot, combine_history
from backend.prediction_service import load_models, predict_features, PredictionError


def snapshot_fingerprint(payload):
    rows = [{k:m[k] for k in ('id','utcDate','status','matchday','homeTeam','awayTeam','score')}
            for m in sorted(payload['matches'],key=lambda m:m['id'])]
    return hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def results_fingerprint(payload):
    rows = [(m['id'],m['utcDate'],m['homeTeam']['id'],m['awayTeam']['id'],m['score']['fullTime'])
            for m in sorted(payload['matches'],key=lambda m:m['id']) if m['status']=='FINISHED']
    return hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()


@dataclass
class GenerationContext:
    matches: tuple
    home_model: object
    away_model: object
    columns: list
    cutoff: datetime
    observed_at: datetime
    snapshot_sha256: str

    def predict(self, fixture, now):
        kickoff = utc(fixture['utcDate'])
        if fixture['status'] not in {'TIMED','SCHEDULED'} or min(kickoff-utc(now()),kickoff-self.cutoff).total_seconds() <= 0:
            raise PredictionError(409,'fixture_started','Fixture unavailable or started')
        features = generate_features(self.matches,fixture['homeTeam']['id'],fixture['awayTeam']['id'],self.cutoff,history_verified=True)
        missing = [key for key,value in features.items() if value is None]
        if missing:
            raise PredictionError(422,'insufficient_history','Insufficient history',{'missing_features':missing})
        prediction = predict_features(features,self.home_model,self.away_model,self.columns)
        generated = utc(now())
        if generated >= kickoff:
            raise PredictionError(409,'fixture_started','Kickoff passed during inference')
        return {'prediction':prediction,'prediction_generated_at_utc':generated.isoformat(),
                'selected_fixture':{'kickoff_utc':fixture['utcDate']},'features':features}


def prepare_generation(payload, *, now=None):
    now = now or (lambda:datetime.now(timezone.utc))
    observed = utc(payload['_observed_at'])
    mapping = load_team_mapping()
    archive = load_historical_matches(team_ids=mapping,observed_at=utc(now()))
    snapshot = normalize_season_snapshot(payload,observed_at=observed,team_ids=mapping)
    combined = combine_history(archive,snapshot)
    home,away,columns = load_models()
    cutoff = utc(now())
    if cutoff <= max(archive.observed_at,observed):
        raise ValueError('Cutoff must follow actual source observations')
    return GenerationContext(combined,home,away,columns,cutoff,observed,snapshot_fingerprint(payload))
