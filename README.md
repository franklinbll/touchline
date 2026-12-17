# Touchline

**Predict Premier League matches, then see how your judgment compares with a statistical model.**

**[Try Touchline live →](https://touchline-ashen.vercel.app/)**

Touchline is a full-stack web application for the 2026–27 Premier League season. For each match, you assign probabilities to a home win, a draw and an away win. Touchline locks your prediction at kickoff. Once the results are in, it scores your predictions against the real outcomes and against a Poisson regression model's predictions for the same matches.

The model's prediction for a match stays hidden until you choose to reveal it. Revealing it locks your prediction. If you reveal it before you have predicted, you forfeit that match. This keeps the comparison fair.

## Features

- **Matchweek view:** fixtures for the selected matchweek, grouped by day and shown in your local time, with club crests, kickoff status and final scores. The app opens on the current matchweek, and you can move to any matchweek from 1 to 38. Data refreshes every 60 seconds.
- **Probability predictions:** set Home / Draw / Away percentages that total 100%. Use the draggable two-handle bar (it works with the keyboard too) or type the numbers directly. You also choose an official pick, which must be one of the outcomes with the highest probability. If two outcomes tie for highest, you have to pick between them.
- **Model reveal:** after a confirmation step, you see the model's Home / Draw / Away probabilities, its expected goals for each team and the time the prediction was generated.
- **Performance tracking:** your completed predictions, correct picks and average Brier score. A "You vs. the model" panel compares you on the matches you both predicted, and a match history table lists each result.
- **Profile:** email/password accounts via Supabase Auth, with an optional display name of up to 50 characters.
- **Competitions:** a placeholder page only. Friend competitions aren't implemented.

## Screenshots

### Matchweek dashboard

Locked predictions shown next to the revealed model probabilities and expected goals.

![Matchweek dashboard with locked predictions and revealed model probabilities](screenshots/matchweek-dashboard.png)

### Prediction interface

Set Home / Draw / Away probabilities with the draggable bar or number inputs, then choose an official pick.

![Prediction form with a three-way probability bar and predicted-winner selector](screenshots/prediction-interface.png)

### Upcoming fixtures

A future matchweek that's open for predictions. The model's predictions appear once that round is released.

![Upcoming matchweek fixtures open for predictions](screenshots/upcoming-fixtures.png)

### Performance dashboard

Season totals and a Brier-score comparison with the model on the same completed matches.

![Performance dashboard comparing user and model Brier scores](screenshots/performance-dashboard.png)

### Match history

Per-match results, your pick and both Brier scores.

![Match history table with results, picks and Brier scores](screenshots/match-history.png)

## How predictions work

### Submission and locking

- You can create or edit a prediction while the fixture is `SCHEDULED` or `TIMED`, the database clock is before the fixture's lock time, and you haven't revealed the model for that match.
- The lock time starts out as the kickoff time. When a fixture is rescheduled, the lock time becomes the earlier of the current lock time and the new kickoff, so a deadline can move earlier but never later.
- Two layers enforce these rules:
  - **The API.** Each submission runs in a transaction that locks the fixture row (`SELECT … FOR UPDATE`) and then reads the database clock. This serializes concurrent submissions and reveals for the same match.
  - **The database.** A trigger and CHECK constraints reject late, invalid or post-reveal changes, even if a write bypasses the API.

### Revealing the model

- You can reveal only after the model has a stored prediction for the match. If there isn't one, the request fails and your prediction is untouched.
- Revealing after you have predicted locks your prediction permanently.
- Revealing before you have predicted records a forfeit, and you can no longer submit for that match.
- Once a match has a final result, anyone can view the model's prediction, and viewing it doesn't record a reveal.

### Scoring

The app scores only finished matches with a final score where you made an official pick. Forfeits are excluded.

- **Correct pick:** your official pick matches the actual result (home win, draw or away win).
- **Brier score:** the sum of squared differences between your probabilities and the actual outcome across all three results. It runs from 0 (perfect) to 2 (worst), and lower is better.
- **Model comparison:** the model's pick is its highest-probability outcome. If two outcomes tie, home beats draw and draw beats away. You and the model are compared only on completed matches where both of you have a prediction.

## Architecture

```text
React + TypeScript (Vercel)
        │  /api/* (same-origin rewrite)
        ▼
FastAPI backend (Render) ───────► Supabase Auth  (verifies each access token)
        │
        ▼
PostgreSQL (Supabase) ◄────────── Prediction worker (GitHub Actions, scheduled)
                                     ├─ football-data.org fixtures and results
                                     └─ saved Poisson models + historical data
```

| Layer | Technology | Responsibility |
| --- | --- | --- |
| Frontend | React 19, TypeScript, Vite | User interface; sign-in through the Supabase JS client |
| Backend API | Python 3.12, FastAPI, Pydantic, psycopg 3 | Authenticated endpoints, prediction rules, scoring |
| Database | PostgreSQL (Supabase) | Fixtures, user predictions, model predictions, profiles |
| Authentication | Supabase Auth | Email/password accounts and access tokens |
| Modeling | pandas, scikit-learn, SciPy, NumPy | Feature calculation and Poisson inference |
| Automation and CI | GitHub Actions | Scheduled prediction publishing; test workflow |

Browser requests never run model inference. The API only reads model predictions that the scheduled worker has already stored.

### Backend API

All application endpoints except the public configuration endpoint require a Supabase access token (`Authorization: Bearer <token>`).

| Method and path | Purpose |
| --- | --- |
| `GET /api/config` | Public Supabase project URL and publishable key for the browser |
| `GET /api/me` | Verified identity of the current user |
| `GET /api/fixtures?season=&matchweek=` | One matchweek of fixtures, with your prediction state for each |
| `PUT /api/fixtures/{match_id}/prediction` | Create or update your prediction |
| `POST /api/fixtures/{match_id}/reveal` | Reveal the stored model prediction (locks or forfeits) |
| `GET /api/fixtures/{match_id}/model` | Read the model prediction after a reveal or a final result |
| `GET /api/performance?season=` | Your scored history and summary against the model |
| `GET /api/profile`, `PUT /api/profile` | Read or update your display name |
| `GET /health` | Health check |

### Authentication

- The frontend gets the Supabase URL and publishable key from `/api/config`. The backend refuses to serve a key unless it's a publishable or `anon` key, so a privileged key can't reach the browser.
- On every request, the backend verifies the access token with Supabase Auth (`/auth/v1/user`) and rejects anonymous users.
- The user ID always comes from that verified session, never from the request body.

### Database

SQL migrations live in [`migrations/`](migrations), and [`backend/migrate.py`](backend/migrate.py) applies them. The runner records each applied file and its SHA-256 checksum.

| Table | Contents |
| --- | --- |
| `fixtures` | Synchronized fixtures: teams, kickoff, lock time, matchweek, status, final score |
| `fixture_changes` | History of kickoff and status changes |
| `user_predictions` | One row per user and match: probabilities, official pick, submission and reveal times |
| `model_predictions` | One stored model prediction per match (pre-existing table; see [Local development](#local-development)) |
| `prediction_provenance` | Data cutoff, source snapshot hash, feature values and release reason for each published prediction |
| `profiles` | Optional display names |

The database protects the data in four ways:
- **Constraints:** CHECK constraints validate probabilities, picks and scores.
- **Immutability:** triggers stop anyone from changing or deleting model predictions and their provenance.
- **Row-level security:** it's enabled on every application table, and direct browser access is revoked. Signed-in users can read only their own prediction rows; all writes go through the backend.
- **Deadlines:** a trigger enforces prediction deadlines and permanent locks after a reveal.

## Machine learning pipeline

**Model.** Two scikit-learn `PoissonRegressor` pipelines (standardized inputs, `alpha=0.1`) predict expected home goals and expected away goals.

**From expected goals to probabilities.** The two expected-goals values define a grid of scoreline probabilities, from 0 to 10 goals per team. Summing the grid below the diagonal gives home win, the diagonal gives draw and above the diagonal gives away win. The three are then normalized to total 1.

**Features.** There are ten pre-match features, all computed only from matches completed before the data cutoff:

- Points from each team's last 5 league matches.
- Home-venue points for the home team, and away-venue points for the away team, over their last 5 such matches.
- Goals scored and conceded by each team over its last 5 matches.
- Each team's Elo rating: a team starts at 1500 when it first appears in the data (2015–16 onwards), and ratings update after each match with K = 20.

If a team has fewer than five qualifying prior matches, no prediction is generated for that fixture; missing values aren't filled in.

**Training.** The historical data covers eleven Premier League seasons (2015–16 to 2025–26) from Football-Data.co.uk, split by season to avoid look-ahead:

| Split | Seasons |
| --- | --- |
| Train | 2015–16 to 2023–24 |
| Validate | 2024–25 |
| Test | 2025–26 |

The training scripts are in [`ml/`](ml).

**In production.** The models are never retrained. Their saved files and the historical CSVs are checked against SHA-256 hashes in [`assets-manifest.json`](assets-manifest.json). Each stored prediction records a model version derived from those hashes. For live predictions, the worker combines the historical archive with this season's completed results from football-data.org.

These are statistical estimates, not guarantees.

## Scheduled prediction publishing

[`.github/workflows/predictions.yml`](.github/workflows/predictions.yml) runs [`backend/batch.py`](backend/batch.py).

**When it runs:**
- Hourly, at minute 7 (UTC), but only when the repository variable `PREDICTIONS_SCHEDULE_ENABLED` is `true`.
- On manual trigger. Manual runs are dry runs by default and write nothing to the database.
- Never more than one run at a time.

**Each write run does the following:**

1. Fetches the season's fixtures and results from football-data.org and validates the full schedule.
2. Decides which fixtures are ready for a prediction:
   - **Matchweek 1:** within 7 days of the season opener.
   - **Later matchweeks:** once the previous round's scheduled fixtures have finished.
   - **Postponed or long-delayed fixtures:** released individually within 48 hours of their new kickoff.
   - **Exceptional cases:** a 48-hour fallback covers suspended or overdue matches in the previous round. A team whose earlier result is at least 6 hours overdue is held back.
3. Synchronizes the `fixtures` table, including results and schedule changes.
4. Generates a prediction for each eligible fixture that doesn't have one, and never after kickoff.
5. Fetches the data again and confirms nothing has changed: completed results, model files, kickoff times and eligibility.
6. Saves each prediction with its provenance in a single transaction. Existing predictions are never overwritten, so it's safe to retry.

Each run uploads a JSON report as a workflow artifact.

## Deployment

| Component | Hosting | Source of configuration |
| --- | --- | --- |
| Frontend | Vercel ([touchline-ashen.vercel.app](https://touchline-ashen.vercel.app/)) | [`frontend/vercel.json`](frontend/vercel.json) rewrites `/api/*` to the Render backend, so the browser talks to one origin |
| Backend API | Render | Service settings aren't stored in this repository |
| Database and Auth | Supabase | Configured through environment variables |
| Prediction worker | GitHub Actions | Uses the `DATABASE_URL` and `FOOTBALL_DATA_API_KEY` repository secrets |

## Testing and CI

[`.github/workflows/tests.yml`](.github/workflows/tests.yml) runs on every push and pull request. It:

- restores and verifies the historical data and model files,
- runs the Python test suite,
- runs the PostgreSQL migration, constraint and row-level-security tests against an in-memory database ([PGlite](https://pglite.dev/)),
- builds the frontend.

The Python tests mock database and network access, so they never touch a live database or API. They cover:
- prediction validation, state rules and scoring,
- authentication handling,
- the publishing worker and matchweek eligibility,
- feature engineering and historical data validation,
- the migration runner.

```bash
python -B -m unittest discover -s tests -v   # backend tests
npm --prefix frontend run test:database      # SQL migrations, constraints and RLS (PGlite)
```

The CI workflow doesn't run these extra frontend checks, but you can run them by hand from `frontend/`:
- `node test-status.mjs` (prediction status logic)
- `node test-probabilities.mjs` (probability input rules)
- `node test-profiles-db.mjs` (profile migration)
- `node test-ui.mjs` (browser smoke test; needs Playwright and Microsoft Edge)

## Local development

**Prerequisites:**
- Python 3.12 and Node.js 22.
- A Supabase project. Its PostgreSQL database must use the `auth.users` table that the migrations reference.
- A [football-data.org](https://www.football-data.org/) API key. You need it for fixture syncing and prediction publishing, not for the API server itself.

1. **Install dependencies and restore the historical data.**

   ```bash
   python -m venv .venv
   source .venv/bin/activate          # Windows: .venv\Scripts\activate
   python -m pip install -r requirements.txt
   python -B -m backend.history_archive --restore
   python -B -m backend.check_assets
   npm --prefix frontend ci
   ```

2. **Configure the environment.** Copy [`.env.example`](.env.example) to `.env` in the repository root and fill in:

   | Variable | Value |
   | --- | --- |
   | `DATABASE_URL` | PostgreSQL connection string (backend only) |
   | `FOOTBALL_DATA_API_KEY` | football-data.org API key |
   | `SUPABASE_URL` | Your Supabase project URL |
   | `SUPABASE_PUBLISHABLE_KEY` | Public publishable key (or set `SUPABASE_ANON_KEY` to the legacy anon key); never a service-role key |

   In Supabase Auth's URL configuration, allow `http://localhost:5173`.

3. **Prepare the database.** The migration runner expects a `public.model_predictions` table to exist already, and no migration creates it. For a new database, create that table first; [`frontend/test-database.mjs`](frontend/test-database.mjs) contains the column definitions the tests use. Then:

   ```bash
   python -B -m backend.migrate           # inspect pending migrations
   python -B -m backend.migrate --apply   # apply them
   ```

4. **Load fixtures and (optionally) publish predictions.** Both write commands write to the configured database.

   ```bash
   python -B -m backend.fixtures            # sync fixtures and results
   python -B -m backend.batch --dry-run     # preview prediction eligibility
   python -B -m backend.batch --write       # sync and publish eligible predictions
   ```

5. **Run the app.**

   ```bash
   python -B -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
   npm --prefix frontend run dev            # in a second terminal
   ```

   Open http://localhost:5173. The Vite dev server forwards `/api` requests to the backend on port 8000. The interactive API docs are at http://127.0.0.1:8000/docs.

## Repository layout

```text
backend/      FastAPI app, prediction rules, worker, features, migrations runner, diagnostics
frontend/     React + TypeScript app and frontend/database test scripts
migrations/   PostgreSQL schema migrations
ml/           Data preparation, training and evaluation scripts; saved models
tests/        Python test suite
runtime-assets/  Compressed, checksummed historical match data
.github/      CI and scheduled prediction workflows
```

More detailed engineering notes are in [`backend/MATCHWEEK.md`](backend/MATCHWEEK.md), [`backend/DATABASE.md`](backend/DATABASE.md) and [`backend/FEATURE_ENGINEERING.md`](backend/FEATURE_ENGINEERING.md). Some sections of those notes predate the current code.

## Current limitations

- Touchline currently supports the 2026–27 Premier League season only.
- Friend competitions and leaderboards aren't available yet.
- The app doesn't offer password reset.
- A match gets no model prediction if either team has fewer than five qualifying prior Premier League matches. Earlier Premier League seasons count, so this mainly affects promoted clubs with little or no Premier League history since 2015–16.
- Fixtures, results and new model predictions update only when the hourly worker runs, and depend on football-data.org being available.
- Model probabilities are statistical estimates, not guarantees.

## Data and attribution

- **Live fixtures and results:** Football data provided by the [Football-Data.org API](https://www.football-data.org/).
- **Historical results:** Premier League results from 2015–16 to 2025–26 come from [Football-Data.co.uk](https://www.football-data.co.uk/). They're used to train the models and to calculate each team's form and Elo rating. Football-Data.co.uk provides this data free for private, non-commercial use.
- **Club names and crests** are trademarks of their respective owners and are shown for identification only. Touchline isn't affiliated with the Premier League or any club.

Touchline is a personal, non-commercial project for educational and portfolio purposes.
