# Touchline

**Make your Premier League predictions, then compare them with a statistical model.**

Touchline is a full-stack football prediction app that gives fans a structured way to test their judgment. Users assign probabilities to a home win, draw and away win, then track how those predictions perform against actual results and a Poisson model.

The current MVP targets the **2026–27 Premier League season**. It runs locally with Supabase-backed authentication and storage; there is no publicly hosted app yet.

## The experience

- **Browse by matchweek:** see upcoming fixtures in your local time and track which matches you have predicted.
- **Make a prediction:** enter Home/Draw/Away probabilities totaling 100% and select an official outcome. Edit until kickoff, unless you reveal the model first.
- **Compare fairly:** revealing the model locks your prediction. Viewing it before submitting forfeits your entry for that match, preventing hindsight-based comparisons.
- **Track performance:** review outcome accuracy and Brier scores, which measure how closely your probabilities match results. Model comparisons use the same completed matches you predicted.
- **Keep your progress:** email/password authentication and persistent predictions let you return across sessions.

Published model predictions never change. When the model lacks enough history, the app shows it as unavailable instead of inventing an estimate.

## Stack and architecture

| Layer | Technology and role |
| --- | --- |
| Frontend | React, TypeScript and Vite for the responsive interface |
| Backend | Python and FastAPI for authenticated APIs and prediction rules |
| Authentication and storage | Supabase Auth and PostgreSQL |
| Modeling | pandas, scikit-learn and SciPy for features and Poisson inference |
| Automation and verification | GitHub Actions, Python tests and isolated PostgreSQL tests with PGlite |

The frontend calls FastAPI, which verifies Supabase sessions and enforces submission and reveal rules. PostgreSQL stores fixtures, user entries and immutable model predictions, with database constraints and triggers reinforcing the API rules. A separate Python worker retrieves football-data.org results and publishes predictions; browser requests do not run model inference.

## How the model works

Two trained Poisson regression models estimate the goals expected from the home and away teams. Their inputs summarize recent Premier League form, home/away performance, goals scored and conceded, and Elo ratings.

The expected goals produce a distribution of possible scorelines, which is combined into Home/Draw/Away probabilities. Features use eleven historical seasons plus eligible completed current-season matches, with chronological calculations to avoid future-result leakage.

Normal operation refreshes results and recalculates features—it **does not retrain the models**. Required five-match windows must be complete, so some promoted teams may initially have no prediction. These are statistical estimates, not guaranteed outcomes or a claim of superior forecasting accuracy.

## Matchweek prediction pipeline

1. Fetch and validate the latest fixtures and completed results.
2. Release the next matchweek when the previous round's normally scheduled fixtures have finished.
3. Rebuild features at a recorded data cutoff and generate each missing eligible prediction independently.
4. Recheck results and kickoff status, then save the prediction and its provenance together.

The worker handles postponements, missed runs and a documented 48-hour fallback for exceptional scheduling situations. It skips published predictions and never generates a prediction after kickoff.

**Automatic scheduling is enabled.** The workflow is deployed to GitHub with its required secrets configured and `PREDICTIONS_SCHEDULE_ENABLED=true`. GitHub Actions checks for eligible predictions approximately every 15 minutes; manual runs default to dry-run.

A successful manual GitHub Actions dry run reported nine already-stored predictions, one unavailable fixture and zero new publications. This validates the dry-run path; successful scheduled production execution has not yet been verified here. See the [pipeline and operations guide](backend/MATCHWEEK.md).

## Run locally

Requirements: **Python 3.12**, **Node.js 22.13+**, a configured Supabase project and a football-data.org API key. The commands below use Windows PowerShell.

1. Create a root `.env` using [`.env.example`](.env.example) as a template, keeping existing values if already configured. Follow the [database and authentication setup](backend/DATABASE.md#local-configuration-and-authentication) for credentials, redirect URLs and database prerequisites. The current project database is initialized; a new database needs the documented base schema and migrations.
2. Install dependencies and restore the verified historical data:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe -B -m backend.history_archive --restore
   .\.venv\Scripts\python.exe -B -m backend.check_assets
   npm.cmd --prefix frontend ci
   ```

3. Start the backend from the repository root:

   ```powershell
   .\.venv\Scripts\python.exe -B -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
   ```

4. In another terminal, start the frontend:

   ```powershell
   npm.cmd --prefix frontend run dev
   ```

Open [localhost:5173](http://localhost:5173). Vite forwards `/api` requests to FastAPI; interactive API documentation is available at [localhost:8000/docs](http://localhost:8000/docs). Fixtures and model availability depend on the configured database and worker; see the [sync and debugging commands](backend/MATCHWEEK.md#local-debugging-and-verification).

## Engineering documentation

- [Database, authentication and API reference](backend/DATABASE.md) — configuration, migrations, permissions and reveal rules.
- [Feature engineering and model inputs](backend/FEATURE_ENGINEERING.md) — data validation, Elo, rolling windows and asset restoration.
- [Matchweek pipeline and operations](backend/MATCHWEEK.md) — eligibility, postponements, provenance, GitHub setup and verification.
- [MVP implementation and testing](MVP_STATUS.md) — implementation history, acceptance checklist and regression commands.

## Limitations and next steps

- **Competitions are not implemented.** The interface contains a placeholder, not working leagues or leaderboards.
- **Public hosting is not implemented.** Application deployment and dedicated database roles remain future work.
- Automation is configured and enabled; the next operational check is to verify a scheduled production run in GitHub Actions.
- Limited Premier League history can prevent predictions; missing inputs are not imputed.
- Fixture freshness depends on the data provider and worker runs; schedule changes and delayed results can delay publication.
- Password recovery UI and support for rolling into future seasons remain planned work.
