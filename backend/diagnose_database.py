"""Explicit connectivity check: python -m backend.diagnose_database."""
import psycopg

from backend.database import DatabaseConfigurationError, get_connection


def main() -> int:
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                result = cursor.fetchone()
        if result != (1,):
            print("FAIL: SELECT 1 returned an unexpected result.")
            return 1
    except DatabaseConfigurationError:
        print("FAIL: DATABASE_URL is not configured. Set it before running this check.")
        return 1
    except (psycopg.Error, ValueError):
        # Driver messages may contain credentials; do not display them.
        print("FAIL: PostgreSQL connection or query failed. Check DATABASE_URL, network access, and SSL settings locally.")
        return 1
    print("PASS: PostgreSQL connection succeeded; SELECT 1 returned 1.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
