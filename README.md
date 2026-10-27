# Touchline — Premier League Predictor

Local React/TypeScript/Vite + FastAPI application using Supabase Auth/PostgreSQL and the existing Poisson models. Target season: **2026–27**. No model retraining is needed.

## Implemented

- Email/password signup, confirmation, login, persistent/refreshing sessions and logout.
- Database-backed fixtures by matchweek and local date, with persistent user status.
- Validated Home/Draw/Away percentages and official winner. Tied maxima require explicit selection.
- Edit before kickoff while hidden. Revealing locks an existing prediction; viewing first forfeits submission. Unavailable models do not change user state.
- Server/database deadline enforcement and serialized submit/reveal transactions. Rescheduling preserves the earliest recorded deadline rather than reopening a locked prediction.
- Manual fixture/result synchronization; idempotent batch generation with dry-run.
- Season/match performance calculated from current results, so corrected results recalculate automatically. Comparisons use the same completed submitted matches and exclude forfeits.
- Responsive Home, Performance, Competitions and Profile sections. **Competitions are not implemented**; the tab explains this without fake controls or standings.

## Windows setup — PowerShell from repository root

Use Python 3.12 and Node.js 22.13 or newer compatible with the frontend lockfile.

```powershell
python -m venv .venv   # only if there is no existing virtual environment
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B -m backend.check_assets
cd frontend
npm.cmd ci
cd ..
```

`requirements.txt` is UTF-8 and includes Requests. `frontend/package-lock.json` pins the frontend dependencies. `assets-manifest.json` records SHA-256 hashes for eleven raw seasons, one processed CSV and six saved model files. The asset check never trains or modifies them.

A fresh clone must restore the exact `data/raw`, `data/processed` and `ml/saved_models` copies from a trusted project backup/artifact source. Data remain Git-ignored. The small saved models are not ignored, but were already untracked when this work began. Never retrain just to satisfy a hash check, or load untrusted joblib files.

## Configuration

Keep the existing root `.env`; add missing entries using `.env.example` as documentation. Do not replace existing credentials with blanks.

| Variable | Use |
| --- | --- |
| `DATABASE_URL` | Backend PostgreSQL only; retain required TLS options |
| `FOOTBALL_DATA_API_KEY` | Local fixture and batch commands only |
| `SUPABASE_URL` | HTTPS URL of the same project as the database |
| `SUPABASE_PUBLISHABLE_KEY` | Public browser-safe Supabase key |
| `SUPABASE_ANON_KEY` | Optional alternative legacy public anon key |

Never use a service-role/secret key as the public key. `/api/config` returns only the project URL/public key; no database or football credentials reach the browser. FastAPI verifies access tokens with Supabase `/auth/v1/user`, never trusting client-supplied IDs or locally decoded JWT claims. See [Supabase JWT guidance](https://supabase.com/docs/guides/auth/jwts).

Supabase Authentication → URL Configuration must allow `http://localhost:5173` and `http://127.0.0.1:5173`, with one as Site URL. Email confirmation is supported. Use the same hostname consistently so browser session storage is shared.

## Migration — approval required before live application

Review `migrations/001_mvp.sql` and `MVP_STATUS.md`. Inspect without applying:

```powershell
.\.venv\Scripts\python.exe -B -m backend.migrate
```

**Only after explicit approval:**

```powershell
.\.venv\Scripts\python.exe -B -m backend.migrate --apply
```

This adds fixtures, schedule history, user predictions, indexes, RLS, locking/immutability triggers and a migration ledger. It never updates/deletes existing model rows. The runner uses an advisory lock, migration checksums and before/after prediction comparison in one transaction; failures roll back. Applied migrations cannot silently change.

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

The worker processes **all** scheduled/timed fixtures in `(now, now + 24 hours]`, skipping existing predictions without stopping the batch. It shares one generation snapshot and uses one final schedule refresh before writes. Each insert uses conflict-do-nothing. Missing history produces `unavailable`, not fabricated probabilities. Uncertain commits can be retried safely. There is no browser worker/sync endpoint.

No eligible fixtures is a valid result. On October 27, 2026 the next matches are October 31: new models cannot be revealed until the 24-hour window opens and the worker runs. Existing October 17 predictions can be revealed in matchweek 7, but retroactive user submissions remain forbidden.

Later, Windows Task Scheduler can invoke the absolute Python executable with `-B -m backend.batch --write` every 10–15 minutes and repository root as **Start in**. Schedule fixture sync separately, e.g. every 30 minutes and after matches. Avoid overlap to conserve provider requests. Inspect exit codes/summaries. Do not schedule the old single-fixture diagnostic as a batch worker.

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

Competitions, password recovery UI, deployment automation, multi-season ML rollover, dedicated database roles and persisted feature provenance. Promoted teams can remain unavailable until form windows fill. Deadlines/status depend on the latest manual sync; no continuous worker is required or automatically started.
