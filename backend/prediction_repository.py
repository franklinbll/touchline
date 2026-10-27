"""Immutable prediction storage using the existing public.model_predictions schema."""
from datetime import datetime
import math

import psycopg
from psycopg.rows import dict_row

from backend.database import DatabaseConfigurationError, get_connection


COLUMNS = (
    "match_id", "home_win_probability", "draw_probability", "away_win_probability",
    "home_expected_goals", "away_expected_goals", "model_version", "generated_at", "kickoff_at",
)
SELECT_SQL = "SELECT " + ", ".join(COLUMNS) + " FROM public.model_predictions WHERE match_id = %s"
INSERT_SQL = (
    "INSERT INTO public.model_predictions (" + ", ".join(COLUMNS) + ") VALUES ("
    + ", ".join(["%s"] * len(COLUMNS))
    + ") ON CONFLICT (match_id) DO NOTHING RETURNING match_id"
)


class PredictionStorageError(Exception):
    """Safe error for callers; never includes connection details."""


def validate_match_id(match_id):
    if type(match_id) is not int or not 0 < match_id <= 9223372036854775807:
        raise ValueError("match_id must be a positive PostgreSQL bigint")


def get_prediction(match_id: int) -> dict | None:
    """Return the original record, regardless of kickoff, or None if absent."""
    validate_match_id(match_id)
    try:
        with get_connection() as connection:
            with connection.cursor(row_factory=dict_row) as cursor:
                cursor.execute(SELECT_SQL, (match_id,))
                return cursor.fetchone()
    except (psycopg.Error, DatabaseConfigurationError, ValueError):
        raise PredictionStorageError("Prediction storage is unavailable") from None


def validate_prediction(record: dict) -> None:
    """Validate immutable publication fields. Caller supplies model version/time.

    Probabilities are fractions, not percentages. Timestamps must be aware
    datetimes and generated_at must reflect actual pre-kickoff inference time.
    """
    if set(record) != set(COLUMNS):
        raise ValueError("Prediction fields must exactly match the storage schema")
    validate_match_id(record["match_id"])
    probabilities = [record[key] for key in COLUMNS[1:4]]
    goals = [record[key] for key in COLUMNS[4:6]]
    if any(type(value) not in (int, float) or not math.isfinite(value) for value in probabilities + goals):
        raise ValueError("Probabilities and expected goals must be finite numbers")
    if any(not 0 <= value <= 1 for value in probabilities) or abs(sum(probabilities) - 1) >= 1e-6:
        raise ValueError("Probabilities must be fractions summing to one")
    if any(value < 0 for value in goals):
        raise ValueError("Expected goals must be nonnegative")
    if not isinstance(record["model_version"], str) or not record["model_version"].strip():
        raise ValueError("model_version is required")
    for key in ("generated_at", "kickoff_at"):
        value = record[key]
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise ValueError("Prediction timestamps must be timezone-aware datetimes")
    if record["generated_at"] >= record["kickoff_at"]:
        raise ValueError("Prediction must have been generated before kickoff")


def insert_prediction(record: dict) -> bool:
    """Legacy trusted CLI insert; preserve the original row on conflicts."""
    validate_prediction(record)
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(INSERT_SQL, tuple(record[key] for key in COLUMNS))
                return cursor.fetchone() is not None
    except (psycopg.Error, DatabaseConfigurationError, ValueError):
        raise PredictionStorageError("Prediction storage is unavailable") from None


def require_provenance_schema():
    """Fail before syncing/writing if the separately approved migration is absent."""
    try:
        with get_connection() as connection:
            connection.read_only = True
            with connection.cursor() as cursor:
                cursor.execute("SELECT to_regclass('public.prediction_provenance')")
                if cursor.fetchone()[0] is None:
                    raise PredictionStorageError('Migration 002 is required before publication')
    except (psycopg.Error, DatabaseConfigurationError):
        raise PredictionStorageError('Prediction storage is unavailable') from None


def publish_prediction(record: dict, provenance: dict) -> bool:
    """Atomic insert-only publication: both rows commit, or neither does."""
    from psycopg.types.json import Jsonb
    from backend.feature_engineering import FEATURE_COLUMNS
    import re
    validate_prediction(record)
    keys = {'data_cutoff_at','snapshot_observed_at','snapshot_sha256','features','release_reason'}
    if set(provenance) != keys:
        raise ValueError('Invalid provenance fields')
    for key in ('data_cutoff_at','snapshot_observed_at'):
        if not isinstance(provenance[key],datetime) or provenance[key].utcoffset() is None:
            raise ValueError('Provenance timestamps must be aware')
    if not provenance['snapshot_observed_at'] < provenance['data_cutoff_at'] <= record['generated_at']:
        raise ValueError('Invalid cutoff chronology')
    if not re.fullmatch('[0-9a-f]{64}',provenance['snapshot_sha256']):
        raise ValueError('Invalid snapshot hash')
    features = provenance['features']
    if list(features) != list(FEATURE_COLUMNS) or any(type(v) not in (float,int) or not math.isfinite(v) for v in features.values()):
        raise ValueError('Invalid provenance features')
    if not isinstance(provenance['release_reason'],str) or not provenance['release_reason'].strip():
        raise ValueError('Release reason required')
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(INSERT_SQL,tuple(record[key] for key in COLUMNS))
                if cursor.fetchone() is None:
                    return False
                cursor.execute('''INSERT INTO public.prediction_provenance
                    (match_id,data_cutoff_at,snapshot_observed_at,generated_at,snapshot_sha256,features,release_reason)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)''',
                    (record['match_id'],provenance['data_cutoff_at'],provenance['snapshot_observed_at'],
                     record['generated_at'],provenance['snapshot_sha256'],Jsonb(features),provenance['release_reason']))
                return True
    except (psycopg.Error,DatabaseConfigurationError,ValueError):
        raise PredictionStorageError('Publication failed; safe to retry') from None
