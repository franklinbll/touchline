"""Temporary read-only startup diagnostic: python -B -m backend.diagnose_deployment.

No migrations, account creation, or prediction writes. Output is deliberately
limited to fixed labels, SQLSTATE, and HTTP status; never print raw exceptions.
"""
import json
import errno
import os
import re
import socket
import ssl

import psycopg
import requests
from dotenv import load_dotenv
from fastapi import HTTPException
from psycopg.conninfo import conninfo_to_dict

from backend.auth import public_config
from backend.database import ENV_PATH, DatabaseConfigurationError, get_connection


class ConnectionStringError(ValueError):
    """Diagnostic-only parse failure; never includes the connection string."""


def validate_connection_config():
    """Use the same environment precedence as get_connection; never normalize it.

    libpq parsing is offline. A successful parse does not validate credentials,
    hostname correctness, TLS files, or every connection option's value.
    """
    value = os.getenv("DATABASE_URL")
    if value is None:
        load_dotenv(ENV_PATH, override=False)
        value = os.getenv("DATABASE_URL")
    if not value or not value.strip():
        raise DatabaseConfigurationError()
    try:
        if "\x00" in value:
            raise ValueError()
        conninfo_to_dict(value)
    except (psycopg.ProgrammingError, ValueError):
        raise ConnectionStringError() from None


def exception_chain(error):
    """Bounded traversal; explicit causes win over incidental context."""
    seen = set()
    while error is not None and id(error) not in seen and len(seen) < 8:
        seen.add(id(error))
        yield error
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)


def sqlstate(error):
    for item in exception_chain(error):
        for state in (getattr(item, "sqlstate", None),
                      getattr(getattr(item, "diag", None), "sqlstate", None)):
            if isinstance(state, str) and re.fullmatch(r"[0-9A-Z]{5}", state):
                return state
    return None


def error_category(error):
    chain = list(exception_chain(error))
    for item in chain:
        if isinstance(item, DatabaseConfigurationError):
            return "database_url_missing"
        if isinstance(item, ConnectionStringError):
            return "database_url_format"
    # Server-provided SQLSTATE is stronger evidence than message fragments.
    state = sqlstate(error)
    category = {
        "28P01": "database_password_rejected", "28000": "database_authentication_rejected",
        "42501": "database_permission_denied", "42P01": "table_missing",
        "42703": "column_missing", "57014": "query_cancelled",
        "53300": "connection_capacity", "3D000": "database_not_found",
        "57P03": "database_not_ready",
    }.get(state)
    if category:
        return category
    for item in chain:
        if isinstance(item, socket.gaierror):
            return "dns_resolution_failed"
        if isinstance(item, ssl.SSLCertVerificationError):
            return "tls_certificate_failed"
        if isinstance(item, (ssl.SSLError, requests.exceptions.SSLError)):
            return "tls_failed"
        if isinstance(item, (TimeoutError, requests.Timeout, psycopg.errors.ConnectionTimeout)):
            return "network_timeout"
        if isinstance(item, OSError):
            code = getattr(item, "winerror", None) or item.errno
            if code in (errno.ETIMEDOUT, 10060):
                return "network_timeout"
            if code in (errno.ECONNREFUSED, 10061):
                return "connection_refused"
            if code in (errno.ENETUNREACH, errno.EHOSTUNREACH, 10051, 10065):
                return "network_unreachable"
            if code in (errno.ECONNRESET, errno.ECONNABORTED, 10054, 10053):
                return "connection_closed"
    # libpq often supplies only OperationalError + text, with no SQLSTATE or
    # underlying OSError. Match known phrases in memory; never output that text.
    message = "\n".join(str(item).lower() for item in chain)
    for fragments, category in (
        (("password authentication failed", "password authentication failure", "wrong password"), "database_password_rejected"),
        (("no password supplied",), "database_password_missing"),
        (("tenant or user not found",), "pooler_tenant_or_user_not_found"),
        (("authentication failed", "authentication method", "no pg_hba.conf entry", "sasl authentication", "scram authentication"), "database_authentication_rejected"),
        (("could not translate host name", "failed to resolve", "name or service not known", "temporary failure in name resolution", "nodename nor servname provided", "getaddrinfo failed", "no such host is known"), "dns_resolution_failed"),
        (("certificate verify failed", "root certificate file", "does not match host name", "could not read root certificate", "could not load root certificate"), "tls_certificate_failed"),
        (("invalid sslmode", "invalid sslnegotiation", "invalid connection option", 'missing "="', "invalid percent-encoded", "invalid uri query parameter", "extra key/value separator", "unterminated quoted string", "invalid integer value", "invalid connection string", "expected key/value separator"), "database_url_format"),
        (("ssl error", "ssl connection", "tls error", "tls handshake", "server does not support ssl", "could not establish ssl", "private key file", "certificate file"), "tls_failed"),
        (("timeout", "timed out"), "network_timeout"),
        (("connection refused",), "connection_refused"),
        (("network is unreachable", "no route to host"), "network_unreachable"),
        (("connection reset", "server closed the connection unexpectedly", "eof detected", "connection aborted"), "connection_closed"),
        (("maxclients", "too many clients", "remaining connection slots"), "connection_capacity"),
    ):
        if any(fragment in message for fragment in fragments):
            return category
    if state and state.startswith("08"):
        return "database_connection_failed"
    if isinstance(error, psycopg.OperationalError):
        return "connection_failed_unspecified"
    return "unclassified_failure"


def exception_family(error):
    # Fixed allowlist: do not log arbitrary exception class names or attributes.
    for kind, label in ((psycopg.OperationalError, "psycopg_operational"),
                        (psycopg.ProgrammingError, "psycopg_programming"),
                        (psycopg.Error, "psycopg_other"),
                        (requests.RequestException, "http_transport"),
                        (OSError, "os_transport"), (ValueError, "configuration")):
        if isinstance(error, kind):
            return label
    return "other"


def emit(stage, ok, **fields):
    print(json.dumps({"diagnostic": "touchline_deployment_v2", "stage": stage,
                      "ok": ok, **fields}), flush=True)


def failure(stage, error):
    emit(stage, False, category=error_category(error), sqlstate=sqlstate(error),
         exception_family=exception_family(error))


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

    stage = "database_config"
    try:
        validate_connection_config()
        emit(stage, True)
        stage = "database_connect"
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
    except (psycopg.Error, OSError, ValueError) as error:
        failure(stage, error)
        failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
