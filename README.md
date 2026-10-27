# Touchline — Premier League Predictor

Local React/TypeScript/Vite + FastAPI application using Supabase Auth/PostgreSQL and the existing Poisson models. Target season: **2026–27**. No model retraining is needed.

## Implemented

- Email/password signup, confirmation, login, persistent/refreshing sessions and logout.
- Database-backed fixtures by matchweek and local date, with persistent user status.
- Validated Home/Draw/Away percentages and official winner. Tied maxima require explicit selection.
- Edit before kickoff while hidden. Revealing locks an existing prediction; viewing first forfeits submission. Unavailable models do not change user state.
- Server/database deadline enforcement and serialized submit/reveal transactions. Rescheduling preserves the earliest recorded deadline rather than reopening a locked prediction.
- Matchweek-based fixture/result synchronization and individual immutable publication, with a GitHub Actions scheduler and read-only dry-run.
- Season/match performance calculated from current results, so corrected results recalculate automatically. Comparisons use the same completed submitted matches and exclude forfeits.
- Responsive Home, Performance, Competitions and Profile sections. **Competitions are not implemented**; the tab explains this without fake controls or standings.

## Windows setup — PowerShell from repository root

Use Python 3.12 and Node.js 22.13 or newer compatible with the frontend lockfile.

```powershell
python -m venv .venv   # only if there is no existing virtual environment
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B -m backend.history_archive --restore
.\.venv\Scripts\python.exe -B -m backend.check_assets
cd frontend
npm.cmd ci
cd ..
```

`requirements.txt` is UTF-8 and includes Requests. `frontend/package-lock.json` pins the frontend dependencies. `assets-manifest.json` records SHA-256 hashes for eleven raw seasons, one processed CSV and six saved model files. The asset check never trains or modifies them.

A fresh clone restores the twelve exact CSV files from `runtime-assets/history.zip` with the command above. The archive checksum and each manifest hash must match before extraction; differing local files are never overwritten. Extracted data remain Git-ignored. The six saved models are tracked directly. Never retrain to satisfy a hash check or load untrusted joblib files.

## Configuration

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

## Migration — approval required before live application

Migrations `001_mvp.sql` and `002_prediction_provenance.sql` are applied. Migration 002 was approved and applied on October 27, 2026, with all five model and two user-prediction records verified unchanged before commit. Automatic publication is not yet activated. See the [activation guide](backend/MATCHWEEK.md). Inspect without applying:

```powershell
.\.venv\Scripts\python.exe -B -m backend.migrate
```

**Only after explicit approval:**

```powershell
.\.venv\Scripts\python.exe -B -m backend.migrate --apply
```

Migration 002 adds immutable provenance for new predictions only. It does not backfill invented cutoffs or update existing model rows. The runner uses an advisory lock, migration checksums and before/after prediction comparison in one transaction; failures roll back. Applied migrations cannot silently change.

Browser roles cannot directly mutate application tables or access model rows. Their only direct state read is their own prediction under RLS. The existing privileged backend database credential stays server-only; use a dedicated least-privilege application/worker role before deployment.

## Run locally

Terminal 1, repository root:

```powershell
.\.venv\Scripts\python.exe -B -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Terminal 2:

```powershell
cd frontend
npm.cmd run dev
```

Open **http://localhost:5173** or the printed 127.0.0.1 URL. Vite proxies `/api` to FastAPI; no cross-origin configuration is needed locally. Backend docs: http://127.0.0.1:8000/docs.

Terminal 3, after migration:

```powershell
.\.venv\Scripts\python.exe -B -m backend.fixtures --dry-run
.\.venv\Scripts\python.exe -B -m backend.fixtures
.\.venv\Scripts\python.exe -B -m backend.batch --dry-run
.\.venv\Scripts\python.exe -B -m backend.batch --write
```

Fixture sync makes one season request and upserts fixtures/results transactionally. It preserves original matchweek and earliest deadline, records schedule changes, and never changes model predictions. Run before testing and after schedule/results updates.

The worker releases future scheduled/timed fixtures once the previous matchweek's normal fixtures are actually finished. It synchronizes current results, freezes the validated history, rebuilds the unchanged features/Elo, and uses the saved Poisson models without retraining. Published predictions are skipped. Each missing fixture is independent; missing history produces `unavailable`. Prediction and provenance insert atomically with conflict-do-nothing. A final provider refresh checks results, kickoff and eligibility before publication. There is no browser worker/sync endpoint.

The October 27, 2026 read-only verification found all ten matchweek 9 fixtures eligible and **nine feature-complete**. Coventry–Sunderland remains unavailable: training requires five prior PL home results and Coventry has four. Nothing was published during verification. See [investigation and release rules](backend/MATCHWEEK.md).

`.github/workflows/predictions.yml` runs every 15 minutes in UTC on the default branch, with non-overlapping execution and manual dry-run dispatch. It requires Actions secrets `DATABASE_URL` and `FOOTBALL_DATA_API_KEY`, the committed archive/models, and separately approved migration 002. Scheduled publication is disabled unless repository Actions variable `PREDICTIONS_SCHEDULE_ENABLED` is `true`; keep it `false` until a successful GitHub dry run. It is not activated by these local edits. Postponements and exceptional 48-hour fallback rules are documented in the [activation guide](backend/MATCHWEEK.md). Do not schedule the old single-fixture diagnostic.

## Complete user journey

1. Apply the approved migration, synchronize fixtures, and start both servers.
2. Sign up, confirm the email, and sign in.
3. Select a future scheduled/timed fixture. Save 50/25/25; refresh to verify persistence.
4. Edit to 45/10/45. A tie without an official winner is rejected. Choose Home or Away and save.
5. Once a stored model is available, select See model prediction and confirm the permanent-lock warning. Model probabilities appear and editing disappears.
6. Refresh: the model remains revealed and the prediction stays locked.
7. Reveal first on another fixture with a model: status becomes forfeited, and submission is impossible.
8. At kickoff, all submissions/edits close. After result sync, Performance shows completed predictions and same-match model comparisons.
9. Repeat the worker: existing predictions retain their values/version/timestamps.

Do not alter production fixture dates or backdate predictions for testing. Use isolated tests. New users have no historical performance until their own submitted matches finish; five existing model rows do not create retroactive user predictions.

## Safe tests

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B -m backend.check_assets
cd frontend
npm.cmd run test:database
npm.cmd run build
cd ..
```

Python tests mock external services and database writes. SQL tests use in-memory PGlite PostgreSQL with synthetic users/fixtures, never `.env` or Supabase. Six existing endpoint tests were updated for the intentionally secured contract; other original tests remain.

## API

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

## Remaining work

Configure/activate GitHub Actions as documented; migration 002 is already applied. Competitions, password recovery UI, application hosting, multi-season ML rollover and dedicated database roles remain separate work. Promoted teams can remain unavailable until form windows fill. Status/results update when the scheduled worker runs; scheduler/provider delays remain possible.
