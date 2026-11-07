"""Temporary read-only startup diagnostic: python -B -m backend.diagnose_deployment.

No migrations, account creation, or prediction writes. Output is deliberately
limited to fixed labels, SQLSTATE, and HTTP status; never print raw exceptions.
"""
import json
import re

import psycopg
import requests
from fastapi import HTTPException

from backend.auth import public_config
from backend.database import DatabaseConfigurationError, get_connection


def error_category(error):
    if isinstance(error, DatabaseConfigurationError):
        return "database_url_missing"
    # Inspect messages only in memory. Some connection errors have no SQLSTATE.
    message = str(error).lower()
    for fragments, category in (
        (("password authentication failed",), "database_password_rejected"),
        (("tenant or user not found",), "pooler_tenant_or_user_not_found"),
        (("could not translate host name", "failed to resolve", "name or service not known"), "dns_resolution_failed"),
        (("certificate verify failed",), "tls_certificate_failed"),
        (("timeout", "timed out"), "timeout"),
        (("connection refused",), "connection_refused"),
        (("network is unreachable", "no route to host"), "network_unreachable"),
        (("maxclients", "too many clients", "remaining connection slots"), "connection_capacity"),
        (("invalid connection option", "missing \"=\"", "invalid percent-encoded"), "database_url_format"),
    ):
        if any(fragment in message for fragment in fragments):
            return category
    return {
        "28P01": "database_password_rejected", "42501": "database_permission_denied",
        "42P01": "table_missing", "42703": "column_missing",
        "57014": "query_cancelled", "53300": "connection_capacity",
    }.get(getattr(error, "sqlstate", None), "unclassified_failure")


def emit(stage, ok, **fields):
    print(json.dumps({"diagnostic": "touchline_deployment_v1", "stage": stage,
                      "ok": ok, **fields}), flush=True)


def failure(stage, error):
    state = getattr(error, "sqlstate", None)
    if not isinstance(state, str) or not re.fullmatch(r"[0-9A-Z]{5}", state):
        state = None
    emit(stage, False, category=error_category(error), sqlstate=state)


def main():
    failed = False
    stage = "auth_config"
    try:
        config = public_config()
        emit(stage, True)
        stage = "auth_reachability"
        response = requests.get(config["supabase_url"] + "/auth/v1/user", headers={
            "apikey": config["supabase_key"],
            "Authorization": "Bearer touchline-invalid-diagnostic",
        }, timeout=10, allow_redirects=False)
        # This checks reachability/rejection only, NOT valid-user authentication.
        ok = response.status_code in (401, 403)
        emit(stage, ok, http_status=response.status_code,
             valid_user_verified=False)
        failed |= not ok
    except (HTTPException, requests.RequestException, ValueError) as error:
        failure(stage, error)
        failed = True

    stage = "database_connect"
    try:
        with get_connection() as connection:
            # Enforced by PostgreSQL before any diagnostic SQL is executed.
            connection.read_only = True
            emit(stage, True)
            with connection.cursor() as cursor:
                stage = "database_query"
                cursor.execute("SET LOCAL statement_timeout = '10s'")
                cursor.execute("SELECT 1")
                cursor.fetchone()
                emit(stage, True)
                stage = "application_schema_permissions"
                # Resolve all fields used by fixtures, performance and model reads.
                # LIMIT 0 checks names/types/SELECT permissions without reading rows.
                cursor.execute("""SELECT f.match_id,f.home_team_id,f.away_team_id,
                    f.home_team,f.away_team,f.kickoff_at,f.lock_at,f.season,
                    f.matchweek,f.original_matchweek,f.status,f.home_goals,
                    f.away_goals,f.synced_at,p.user_id,p.match_id,p.home,p.draw,
                    p.away,p.official_pick,p.revealed_at,p.submitted_at,p.updated_at,
                    m.match_id,m.home_win_probability,m.draw_probability,
                    m.away_win_probability,m.home_expected_goals,m.away_expected_goals,
                    m.model_version,m.generated_at,m.kickoff_at
                    FROM public.fixtures f
                    LEFT JOIN public.user_predictions p ON p.match_id=f.match_id
                    LEFT JOIN public.model_predictions m ON m.match_id=f.match_id
                    WHERE p.user_id='00000000-0000-0000-0000-000000000000'::uuid
                    LIMIT 0""")
                emit(stage, True)
            stage = "database_transaction_end"
        emit(stage, True)
    except (psycopg.Error, DatabaseConfigurationError, ValueError) as error:
        failure(stage, error)
        failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
