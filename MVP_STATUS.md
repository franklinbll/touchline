# MVP implementation and migration review

## Live database migration: APPLIED — October 27, 2026

The user explicitly approved the migration and fixture sync. `backend.migrate --apply` succeeded and its before/after comparison confirmed all five original model predictions were unchanged. The subsequent fixture sync stored 380 real fixtures.

Before application, the live public schema contained only `model_predictions` with five rows. The migration was first exercised in isolated PostgreSQL.

### Intended changes

1. Add `fixtures`, indexed by season/matchweek/kickoff, with team IDs/names, status, results, original matchweek, sync timestamp and permanent earliest deadline.
2. Add `fixture_changes`, recording kickoff/status changes without editing model rows.
3. Add `user_predictions`, uniquely keyed by user/fixture, with probabilities, official pick, submit/edit/reveal timestamps, constraints and RLS.
4. Add `schema_migrations` through the runner, recording migration checksums.
5. Add triggers preventing model update/delete/truncation and user edits after reveal/deadline.
6. Revoke direct model access from browser roles and direct mutation of new tables. Authenticated users can directly read only their own state under RLS.

No existing table is dropped/truncated, and no model prediction is updated/deleted. Trusted backend SELECT/INSERT remain available. All original model rows are compared before/after migration in the same transaction; any failure rolls back.

## Verification

- Final Python regression suite: 101 tests passed (73 existing tests, including six intentionally updated endpoint tests, plus 28 new tests).
- Isolated PostgreSQL: 21 migration/constraint/RLS checks passed.
- TypeScript and Vite production build passed.
- All 18 historical/model assets retain recorded hashes.
- Python dependency check passed; frontend install reported zero known vulnerabilities.
- Supabase Auth settings reachable: email enabled, confirmation required.
- No mutation test has accessed production Supabase.

## Explicit limitations

Competitions deferred; UI states unavailable. Live end-to-end signup/submit/edit/reveal requires the approved migration, a confirmed account and an upcoming fixture with a stored model. No synthetic production fixtures or retroactive predictions are created for testing.

The old unauthenticated stored-model endpoint is replaced with authentication and reveal checks. Its six tests were updated to the secure contract rather than retaining a bypass.

## Files delivered

Created:
- `.env.example`, `assets-manifest.json`, `MVP_STATUS.md`
- `backend/api.py`, `backend/auth.py`, `backend/batch.py`, `backend/check_assets.py`
- `backend/domain.py`, `backend/fixtures.py`, `backend/migrate.py`, `backend/workflows.py`
- `migrations/001_mvp.sql`, `tests/test_mvp.py`
- `frontend/package.json`, `frontend/package-lock.json`, `frontend/tsconfig.json`, `frontend/vite.config.ts`
- `frontend/index.html`, `frontend/test-database.mjs`
- `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/client.ts`, `frontend/src/style.css`

Modified:
- `.gitignore`, `requirements.txt`, `README.md`
- `backend/main.py`, `backend/diagnose_prediction_storage.py`
- `backend/DATABASE.md`, `backend/FEATURE_ENGINEERING.md`
- `tests/test_prediction_endpoint.py`

The user added Auth configuration to their ignored `.env`; no credentials were written to tracked source. Existing model/data artifacts were not changed or retrained. No commits were made.

## Final live read verification

380 fixtures (80 FINISHED), matchweek 9 with ten open fixtures. Migration ledger contains `001_mvp.sql`. Both model immutability triggers are active. Original IDs remain 560602, 560603, 560607, 560610, 560611. Empty-account fixture/performance queries succeeded in a read-only transaction. Live unauthenticated model retrieval and submission/reveal calls returned 401; retired historical inference returned 410. Frontend and proxy returned 200. Login/signup screens rendered in the browser.

No fixture currently falls within 24 hours, so the live batch dry-run correctly reported zero eligible fixtures. Actual new model insertion/reveal and signup email completion remain unverified with a real account; offline workflow and isolated SQL tests cover those behaviors. Concurrent workflows were tested with two threads and a transactional database test double, not multiple live PostgreSQL connections.
