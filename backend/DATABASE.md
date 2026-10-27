> MVP update (2026-10-27): See [current README](../README.md) for the supported API and commands. The historical implementation notes below describe earlier stages. Match-ID model HTTP reads now require Supabase authentication and prior user reveal; generation uses `backend.batch`. The legacy index-based HTTP inference route is retired.

# PostgreSQL connectivity

## Current publication schema (2026-10-27)

The additive `002_prediction_provenance.sql` was approved and applied to live Supabase on October 27, 2026. All five model and two user-prediction records were verified unchanged before commit; post-commit schema, trigger, RLS and ledger checks passed. No new predictions were published during that migration. Nine predictions were subsequently published with provenance; see [current publication status](MATCHWEEK.md). Migration 001 is unchanged. `publish_prediction(record, provenance)` atomically inserts an immutable model row and its private provenance. Conflict-do-nothing preserves the original model row and never invents metadata for legacy predictions. Metadata stores the actual cutoff, source observation time, generation time, snapshot hash, feature values and release reason. Database triggers forbid changing/deleting/truncating metadata; RLS/revoked grants prevent direct browser access.

`backend.batch --dry-run` performs no writes. `--write` requires the new table before any fixture synchronization, refreshes results, and publishes each eligible missing fixture independently. Use the [matchweek guide](MATCHWEEK.md) for activation and read-only verification SQL. The older single-fixture diagnostic below retains its legacy 24-hour selection and is not the scheduled publication path. Older endpoint descriptions below are superseded by the authenticated reveal contract in the root README.

Psycopg 3 synchronous connections match the existing backend. Use
`with get_connection() as connection:` from `backend.database` to close the
connection on exit and commit on success or roll back on failure.
`DATABASE_URL` is read from the process environment on each call. If absent,
the connection module loads the project-root `.env` without overriding existing
environment variables. The path is independent of the working directory. SSL options
in the URL are passed through. There is no pooling or startup database access.

From the project root in PowerShell, install the driver:

```powershell
.\.venv\Scripts\python.exe -m pip install "psycopg[binary]==3.3.6"
```

Explicitly load your local `.env` without modifying it and run the check:

```powershell
.\.venv\Scripts\python.exe -c "from dotenv import load_dotenv; load_dotenv('.env', override=False); from backend.diagnose_database import main; raise SystemExit(main())"
```

If `DATABASE_URL` is already in the process environment:

```powershell
.\.venv\Scripts\python.exe -m backend.diagnose_database
```

The diagnostic executes only `SELECT 1`, prints PASS or a sanitized FAIL, and
exits with code 0 or 1. It never prints the URL or raw driver errors. A pass
verifies connectivity and query execution, not the schema or permissions of
`public.model_predictions`. No table is read or written.

Run all offline tests without a database or API key:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Stored predictions

`backend.prediction_repository.get_prediction(match_id)` returns a stored record
or None. `insert_prediction(record)` accepts exactly these existing table fields:
`match_id`, `home_win_probability`, `draw_probability`, `away_win_probability`,
`home_expected_goals`, `away_expected_goals`, `model_version`, `generated_at`,
and `kickoff_at`. It returns True when inserted and False on an existing match ID.
The primary key and `ON CONFLICT (match_id) DO NOTHING` preserve the original
record even when writers race. No update or delete operation is provided.

Use probabilities as fractions (0–1), not percentages. Use timezone-aware Python
datetimes for both timestamps. Supply the actual generation timestamp from the
ML report, never a fabricated pre-kickoff timestamp. The table and repository
require generation before kickoff. A future scheduler must also use the existing
pipeline's pre-kickoff checks and supply an explicit model version.

`GET /predictions/model/{match_id}` now only reads stored predictions, including
after kickoff. It returns the nine fields above, with ISO timestamp strings.
The table has no team names/IDs; the response uses `match_id`, `kickoff_at`, and
`home_expected_goals`/`away_expected_goals` in place of the old field names.
No football API or model call is made. Missing records return HTTP 404 with code
`prediction_not_available`; storage failures return a sanitized HTTP 503;
invalid IDs return HTTP 422. An empty table therefore returns 404 until a future
generator stores a prediction. The legacy `/predictions/model?match_index=...`
route and ML diagnostics are unchanged.

Run the backend from the project root (database configuration loads automatically):

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

In another PowerShell terminal:

```powershell
curl.exe -i http://127.0.0.1:8000/predictions/model/560603
```

Schema inspection was read-only. Database inserts, conflict handling, rollback,
and endpoint behavior are tested with mocks; no live insert was performed.

## One-fixture storage diagnostic

Preview an upcoming fixture within 24 hours without inserting anything:

```powershell
.\.venv\Scripts\python.exe -m backend.diagnose_prediction_storage
```

The diagnostic loads configuration without displaying credentials, selects the
earliest eligible fixture, checks existing storage, and calls the unchanged
prediction service. Model version is a SHA-256 fingerprint of the three saved
artifacts. Generation time comes directly from the service; kickoff comes from
the API. No timestamps are backdated.

Only after explicitly approving a real database write, run:

```powershell
.\.venv\Scripts\python.exe -m backend.diagnose_prediction_storage --match-id 560603 --write
```

This generates a fresh prediction, rechecks the live kickoff/status and existing
record before insertion, and preserves an existing record on conflict. It then
compares all stored fields with the generated record and exercises the actual
FastAPI GET route through ASGI in-process (no running web server required).
Concurrent inserts are reported separately, without claiming the competing
record matches the new prediction. If no eligible fixture exists, it does nothing.
The script does not implement a scheduler or change the service/repository.

## Local configuration and authentication

Keep the existing root `.env`; add missing entries using `.env.example` as documentation. Do not replace existing credentials with blanks.

| Variable | Use |
| --- | --- |
| `DATABASE_URL` | Backend PostgreSQL only; retain required TLS options |
| `FOOTBALL_DATA_API_KEY` | Backend fixture/batch commands and scheduled worker |
| `SUPABASE_URL` | HTTPS URL of the same project as the database |
| `SUPABASE_PUBLISHABLE_KEY` | Public browser-safe Supabase key |
| `SUPABASE_ANON_KEY` | Optional alternative legacy public anon key |

Never use a service-role/secret key as the public key. `/api/config` returns only the project URL/public key; no database or football credentials reach the browser. FastAPI verifies access tokens with Supabase `/auth/v1/user`, never trusting client-supplied IDs or locally decoded JWT claims. See [Supabase JWT guidance](https://supabase.com/docs/guides/auth/jwts).

Supabase Authentication → URL Configuration must allow `http://localhost:5173` and `http://127.0.0.1:5173`, with one as Site URL. Email confirmation is supported. Use the same hostname consistently so browser session storage is shared.

## Migration commands and preservation safeguards

Migrations `001_mvp.sql` and `002_prediction_provenance.sql` are applied. Migration 002 was approved and applied on October 27, 2026, with all five model and two user-prediction records verified unchanged before commit. Automatic publication is not yet activated. See the [activation guide](MATCHWEEK.md). Inspect without applying:

```powershell
.\.venv\Scripts\python.exe -B -m backend.migrate
```

**Only after explicit approval:**

```powershell
.\.venv\Scripts\python.exe -B -m backend.migrate --apply
```

Migration 002 adds immutable provenance for new predictions only. It does not backfill invented cutoffs or update existing model rows. The runner uses an advisory lock, migration checksums and before/after prediction comparison in one transaction; failures roll back. Applied migrations cannot silently change.

Browser roles cannot directly mutate application tables or access model rows. Their only direct state read is their own prediction under RLS. The existing privileged backend database credential stays server-only; use a dedicated least-privilege application/worker role before deployment.

For a new database, the runner expects the existing `model_predictions` base table; migration 001 does not create it. Inspect the prerequisites above before applying migrations. The current project database is already initialized. A fresh clone alone is not a complete database bootstrap.

## Supported application API

- `GET /health`: process health only.
- `GET /api/config`: public Auth configuration.
- `GET /api/me`: verified identity.
- `GET /api/fixtures?matchweek=9&season=2026`: fixtures and current user's state, never hidden model probabilities.
- `PUT /api/fixtures/{id}/prediction`: `{home, draw, away, official_pick?}` in percentages; unknown fields/user IDs rejected.
- `POST /api/fixtures/{id}/reveal`: transactional lock/forfeit and model fractions.
- `GET /api/fixtures/{id}/model`: only after this user's reveal.
- `GET /api/performance?season=2026`: finished submitted matches and scores.
- Legacy `/predictions/model/{id}` uses the same authentication/reveal guard. Historical `/predictions/model` returns 410; use the local ML evaluation CLI. `/matches` remains bounded historical results.

All `/api` routes except config require bearer authentication. Final-result performance metrics are explicitly permitted after completion without revealing pre-match probabilities. Model ties use Home → Draw → Away priority. Missing-model matches are excluded from paired comparisons; overall user totals remain separate.
