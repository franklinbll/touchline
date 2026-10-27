"""Inspect by default. Apply reviewed SQL only with --apply after human approval."""
import argparse
import hashlib
from pathlib import Path
from backend.database import get_connection

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Apply only after approving the displayed migration')
    args = parser.parse_args()
    migrations = sorted((ROOT/'migrations').glob('*.sql'))
    try:
        with get_connection() as connection:
            if not args.apply:
                connection.read_only = True
            with connection.cursor() as q:
                q.execute("SELECT to_regclass('public.model_predictions'),to_regclass('public.schema_migrations')")
                model_table, ledger = q.fetchone()
                if model_table is None:
                    raise ValueError('Existing model_predictions table required')
                q.execute("SELECT to_regclass('public.user_predictions')")
                user_table = q.fetchone()[0]
                if args.apply:
                    q.execute('SELECT pg_advisory_xact_lock(72261027)')
                    # Hold writes briefly so the before/after comparisons cannot race submissions.
                    q.execute('LOCK TABLE public.model_predictions IN SHARE MODE')
                    if user_table:
                        q.execute('LOCK TABLE public.user_predictions IN SHARE MODE')
                q.execute('SELECT * FROM public.model_predictions ORDER BY match_id')
                before = q.fetchall()
                print(f'Existing model predictions: {len(before)}; values will be preserved.')
                users_before = None
                if user_table:
                    q.execute('SELECT * FROM public.user_predictions ORDER BY user_id,match_id')
                    users_before = q.fetchall()
                    print(f'Existing user predictions: {len(users_before)}; values will be preserved.')
                if args.apply:
                    q.execute('CREATE TABLE IF NOT EXISTS public.schema_migrations (name text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())')
                    q.execute('ALTER TABLE public.schema_migrations ENABLE ROW LEVEL SECURITY')
                    q.execute('REVOKE ALL ON public.schema_migrations FROM anon, authenticated')
                    ledger = True
                applied = {}
                if ledger:
                    q.execute('SELECT name,sha256 FROM public.schema_migrations')
                    applied = dict(q.fetchall())
                for path in migrations:
                    sql = path.read_text(encoding='utf-8')
                    digest = hashlib.sha256(sql.encode()).hexdigest()
                    if path.name in applied:
                        if applied[path.name] != digest:
                            raise ValueError('Applied migration checksum differs')
                        print(path.name + ': already applied')
                        continue
                    print(path.name + ': ' + ('applying' if args.apply else 'pending (not applied)'))
                    if args.apply:
                        q.execute(sql)
                        q.execute('INSERT INTO public.schema_migrations(name,sha256) VALUES (%s,%s)', (path.name,digest))
                q.execute('SELECT * FROM public.model_predictions ORDER BY match_id')
                if q.fetchall() != before:
                    raise ValueError('Prediction preservation check failed; rolling back')
                print('Prediction preservation check passed.')
                if users_before is not None:
                    q.execute('SELECT * FROM public.user_predictions ORDER BY user_id,match_id')
                    if q.fetchall() != users_before:
                        raise ValueError('User prediction preservation check failed; rolling back')
                    print('User prediction preservation check passed.')
        return 0
    except Exception:
        print('Migration check/apply failed; transaction rolled back. Check schema and permissions. Credentials suppressed.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
