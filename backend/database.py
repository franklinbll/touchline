"""Synchronous PostgreSQL connections with no import-time database access."""
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


class DatabaseConfigurationError(ValueError):
    """Required database configuration is absent."""


def get_connection() -> psycopg.Connection:
    """Use in a with block to close on exit and commit or roll back.

    Falls back to the project's .env when DATABASE_URL is absent from the process.
    Never log the URL or raw driver exceptions, which may contain credentials.
    """
    database_url = os.getenv("DATABASE_URL")
    if database_url is None:
        load_dotenv(ENV_PATH, override=False)
        database_url = os.getenv("DATABASE_URL")
    if not database_url or not database_url.strip():
        raise DatabaseConfigurationError("DATABASE_URL is not configured.")
    return psycopg.connect(database_url, connect_timeout=10)
