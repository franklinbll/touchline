# Touchline Phase 1 — implementation and review

## Delivered

- Navy/teal surfaces, lime accents, desktop sidebar, account header, responsive navigation and fixture cards; consistent Performance/Profile styling.
- Existing club crests using numeric IDs already present in `/api/fixtures`. Missing/failed images display initials. No asset downloads or fixture API changes.
- Local card expansion for prediction editing; cancel discards edits, save collapses, and reveal permanently removes editing. Saved percentages remain visible without a slider.
- Reusable integer probability selector with mouse/touch pointer capture, two keyboard-accessible handles, numerical fields, and explicit tied-winner selection.
- Optional persistent display names, editable on Profile and shown in the header. Existing users get an email-local-part fallback (or Player). Registration remains unchanged.
- Competitions remains a placeholder. No model, scoring, worker, deployment, or existing prediction schema changes.

## Repository findings

React 19 / TypeScript / Vite frontend; local-state navigation in `App.tsx`, Supabase email/password sessions in `client.ts`, verified Supabase access tokens in `backend/auth.py`, synchronous psycopg database access, FastAPI prediction workflows, stored Poisson model output, and scheduled GitHub Actions are retained. `frontend/vercel.json` already forwards `/api` to Render; Vite forwards it to localhost:8000.

The brief calls the database Render PostgreSQL, but the inspected local DATABASE_URL selects **Supabase PostgreSQL**, and existing migrations reference `auth.users`, `anon`, and `authenticated`. No connection secrets were printed and no live database query was needed. Render hosts the API according to the existing Vercel rewrite; its deployed database settings were not inspected. Profiles use the same DATABASE_URL as application data, avoiding another service. The new migration itself also works on plain PostgreSQL without Supabase roles.

## Important files

| File | Purpose |
| --- | --- |
| `frontend/src/App.tsx` | Dashboard shell, crests, expandable cards, tied-winner UI, profile form and header name |
| `frontend/src/style.css` | Responsive navy/lime styling and selector focus/drag states |
| `frontend/src/ProbabilitySelector.tsx` | Pointer, keyboard and numerical probability controls |
| `frontend/src/probabilities.ts` | Small pure functions enforcing integer probabilities and total 100 |
| `backend/api.py` | Additive GET/PUT `/api/profile` endpoints |
| `backend/profiles.py` | Display-name validation, authenticated reads and parameterized upsert |
| `migrations/003_profiles.sql` | Profiles table and database access restrictions |
| `tests/test_profiles.py` | Validation, dependency/identity ownership and persistence queries |
| `frontend/test-probabilities.mjs` | Boundary and numerical synchronization invariants |
| `frontend/test-profiles-db.mjs` | Isolated SQL constraints and role access tests |
| `frontend/test-ui.mjs` | Optional real-browser smoke test with isolated API/Auth responses |

Pre-existing changes to `frontend/package-lock.json`, `DEPLOYMENT_AUDIT.md`, and `backend/DEPLOYMENT_DIAGNOSTIC.md` were left alone. No commits, pushes, deployments or production writes were performed.

## Database and authorization

`public.profiles` contains `user_id uuid PRIMARY KEY`, nullable `display_name text`, and creation/update timestamps. Names are not unique. Empty/whitespace input clears the name; the API trims names, limits them to 50 Unicode characters, and rejects control/formatting characters. SQL independently checks trimmed nonempty names, length and control characters. React renders names as text.

GET returns an empty optional profile for an existing account without inserting a row. PUT creates or updates one row using the **verified Supabase user ID**, never a body/path ID. Unknown body fields (including user_id) are rejected. Both endpoints use the existing authentication dependency and transaction/error handling. SQL is parameterized.

RLS is enabled with no browser policies, and PUBLIC/anon/authenticated table privileges are revoked. This intentionally denies all direct browser access, including on Supabase. The existing trusted backend connection must be the table owner or an appropriately configured server-only role that bypasses RLS; do not grant browser roles access. This follows the existing backend-mediated mutation architecture. There is no cross-database Auth foreign key or synchronization job. Future competition APIs can join membership IDs to profiles and authorize participant visibility; no such APIs are added now.

### Manual migration (not executed)

Use a disposable development database first. Confirm DATABASE_URL points to the intended application database and uses the existing trusted backend/migration owner. From the repository root:

```powershell
.\.venv\Scripts\python.exe -B -m backend.migrate
```

This inspects the migration ledger without applying SQL. Review `migrations/003_profiles.sql` and the pending migration list. On an initialized project, 001 and 002 should already be recorded and only 003 should be pending. If earlier migrations are unexpectedly pending or checksums differ, stop and reconcile that existing setup before applying.

When you choose to apply the reviewed migration:

```powershell
.\.venv\Scripts\python.exe -B -m backend.migrate --apply
```

The existing runner executes pending migrations transactionally, records their checksums, and checks preservation of prediction rows. It retains its historical Supabase-schema prerequisites; for a Render database copied from this application, verify those prerequisites first. Do not run this command against production until you have reviewed and approved the target. No existing accounts need backfilling: profiles are created on the first name save. No new environment variables or privileged frontend credentials are required.

## Code walkthrough

The selector stores `[home, draw, away]`. Its boundaries are `L=home` and `R=100-away`. Moving L clamps it between 0 and R; moving R clamps it between L and 100. The resulting probabilities are `[L, R-L, 100-R]`. All changes round to integer percentages. Arrow keys move 1%, Page Up/Down move 10%, and Home/End reach the permitted boundaries. Coincident handles are slightly offset so each remains targetable.

For numerical edits, the edited outcome takes the requested value. The next outcome in Home → Draw → Away → Home order is preserved as far as the remaining total allows; the third receives the remainder. For example 50/25/25 → Home 60 becomes 60/25/15. This rule is also explained beside the controls. Legacy fractional saved probabilities remain unchanged until the user edits and saves; opening the editor rounds them to an integer distribution totaling 100.

Each card owns its editing state and draft. Opening copies the saved values; Cancel hides the draft; the next opening copies saved values again. A successful PUT closes the editor and refreshes the board. Only tied highest outcomes can be selected; a unique maximum is automatic. API validation remains authoritative.

The fixture response contains only availability metadata, not model probabilities. Model data is fetched only for previously revealed/forfeited fixtures or after an explicit reveal confirmation. The original backend submission, reveal transactions, permanent-lock triggers, deadline rules and Brier calculations are unchanged. A returned model also locally disables editing immediately, even if the subsequent board refresh fails.

## Verification

Executed successfully:

- `npm.cmd --prefix frontend run build` — TypeScript (`tsc -b`) and production Vite build.
- `.\.venv\Scripts\python.exe -B -m unittest discover -s tests` — 134 tests passed outside the Windows sandbox.
- Focused `test_mvp.py` — 28 workflow/auth/scoring tests passed; `test_profiles.py` — 3 tests passed.
- `node frontend/test-probabilities.mjs` — 4,236 invariant checks, including 100/0/0, 0/100/0, 0/0/100, 50/25/25, 33/34/33, ties, boundaries, crossing prevention and numerical changes.
- `npm.cmd --prefix frontend run test:database` — 35 isolated PostgreSQL checks for migration preservation, locking and RLS.
- `node frontend/test-profiles-db.mjs` — migration with and without Supabase roles, duplicate display names, unique user IDs, invalid names, clearing names and denied browser access.
- `node frontend/test-ui.mjs` — real Edge browser with mocked API/Auth, covering expansion/collapse, numeric editing, mouse/touch dragging, keyboard, cancel, save/edit, tied winner, hidden model before reveal, locked controls after reveal, profile updates, loaded/missing/failed crests and responsive layouts at 1600, 768, 390 and 320 pixels.

Sandbox attempts could not create some temporary directories or start Edge; unrestricted reruns were used. An initial TestClient attempt found an absent optional httpx2 dependency, so profile tests use the existing unittest/mocking approach without adding Python dependencies. No live auth registration, production DB mutation or production deployment was tested.

## Run locally

Keep existing root `.env` settings: DATABASE_URL, SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY (or the supported anon-key fallback). Review/apply the profile migration to your chosen development database first. Then use two terminals from the repository root:

```powershell
.\.venv\Scripts\python.exe -B -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

```powershell
npm.cmd --prefix frontend run dev
```

Open http://localhost:5173, sign in, open Profile, save/clear a name and reload to check persistence. On an eligible development fixture, make a prediction, cancel a draft, save, edit, and reveal to confirm the permanent lock. Use development data for these mutations.

For repeatable offline UI testing, Edge must be installed. Playwright was installed locally with `npm.cmd --prefix frontend install --no-save --package-lock=false playwright`; it is optional test tooling, not an application dependency. Run `node frontend/test-ui.mjs`. The script starts/stops its own Vite server on 5179, blocks external requests, and keeps all fixtures/profiles/predictions in memory. It requires no real login. Optional TOUCHLINE_SCREENSHOTS sets a screenshot output directory. A fresh npm ci removes this unrecorded test tool, so reinstall it for browser tests when needed.

## Remaining manual work / limits

- Apply the reviewed profiles migration to the intended database. Until then profile calls show a recoverable error; fixture/prediction functionality remains independent.
- Confirm the deployed API's database provider/role before production rollout; the local repository and brief disagree about hosting.
- Real account registration/session flows and live persistence still need your development-account smoke test. Existing auth code is unchanged.
- No competition implementation, account synchronization, account-deletion cleanup, or public profile listing is included.
- Review the redesigned desktop/mobile screenshots and the local application. Screenshot fixtures are isolated test data, never injected into the application itself.
