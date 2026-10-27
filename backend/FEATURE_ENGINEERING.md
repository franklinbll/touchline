> MVP update (2026-10-27): See [current README](../README.md) for the supported API and commands. The historical implementation notes below describe earlier stages. Match-ID model HTTP reads now require Supabase authentication and prior user reveal; generation uses `backend.batch`. The legacy index-based HTTP inference route is retired.

# Hybrid Premier League feature engineering

## Current matchweek worker (2026-10-27)

See [matchweek implementation and Coventry investigation](MATCHWEEK.md) for the current release rules. `backend.generation` freezes one validated archive/API snapshot per run, rebuilds the unchanged ten features and Elo at an actual observation-aware cutoff, and calls the saved Poisson models. No retraining or missing-value imputation occurs. The live dry-run validated 380 scheduled fixtures, 80 completed current-season results and nine of ten upcoming predictions. Coventry has only four prior PL home results, while the original training helper requires five and training drops incomplete rows; that fixture remains unavailable.

The following older implementation notes retain their historical context. Their earlier statements about live validation and endpoint inference are superseded by the current README and matchweek guide. The checksum-verified CSV archive now supports clean-clone restoration.

## Status

The CSV-to-feature and current-season integration code is implemented and tested
offline. **All 34 historical clubs now have unique, verified team IDs.**
The mapping blocker is resolved. Live 2026-27 snapshot retrieval has not been
validated here; the complete-schedule and result-availability checks still apply.

No authenticated API calls were made during implementation. No `.env`, credentials,
saved models, endpoints, raw data, or processed training data were modified.

## Files and entry points

- `historical_data.py`: mapping validation, archive loading, full-season API snapshot
  validation, joining sources, and `generate_hybrid_features`.
- `team_ids.json`: explicit CSV name -> API ID mapping with verification status/source.
- `feature_engineering.py`: existing ten-feature calculation and match normalization.
- `ml/elo.py`: shared training/live Elo formula, initial rating 1500 and K=20.
- `tests/test_historical_data.py`: archive, mocked integration, and parity tests.

## Historical CSV archive

`load_historical_matches()` reads the eleven exact filenames from
`data/raw/2015-2016.csv` through `data/raw/2025-2026.csv`. Paths are relative to the
repository location, not the process working directory. Each file must have:

- Required dates, team names, full-time scores, and FTR values without missing data.
- E0 competition when the Div column is present.
- A reviewed mapping for every club, with distinct positive integer IDs.
- Exactly 20 teams and all 380 distinct ordered home/away pairings.
- Integer nonnegative scores agreeing with FTR.
- Dates inside that season's August 1 to following August 1 boundary.
- No club playing twice on one date (date-only ordering would be ambiguous).

The August boundary includes the delayed July 2020 fixtures. Unexpected future
formats or dates outside these bounds fail rather than being silently reassigned.

The loader matches `prepare_data.py`: concatenate seasons in ascending order, parse
mixed day-first dates, then use pandas' default date sort. Optional CSV Time columns
are deliberately ignored because training ignored them. Negative internal match IDs
are assigned in sorted order; they cannot collide with positive API match IDs.
These are internal record IDs, not invented API team IDs.

All 4,180 results contribute to Elo. Ratings and last-five windows carry across
seasons, including periods of relegation. Returning teams retain their earlier PL
rating and history; a genuinely first-seen club starts at 1500. Championship results
are never included. The model features remain totals, with `None` when the relevant
five-match window does not exist.

## Team mapping and verification

`team_ids.json` contains all 34 historical CSV names plus Coventry (1076), for
35 unique verified IDs. Twenty historical IDs were checked against
numeric ID/name pairs in the public
[football-data.org v4 quickstart examples](https://www.football-data.org/documentation/quickstart)
on October 15, 2026. Each verified entry records that source. This verifies the
provider's documented identity, not the account's current live API response.

The other 14 IDs were supplied by the user after successful authenticated
football-data.org responses from `/v4/competitions/PL/teams`,
`/v4/competitions/ELC/teams`, and `/v4/teams`:

| CSV name | API ID |
| --- | ---: |
| Bournemouth | 1044 |
| Cardiff | 715 |
| Fulham | 63 |
| Huddersfield | 394 |
| Hull | 322 |
| Ipswich | 349 |
| Luton | 389 |
| Middlesbrough | 343 |
| Nott'm Forest | 351 |
| Sheffield United | 356 |
| Stoke | 70 |
| Sunderland | 71 |
| Swansea | 72 |
| West Brom | 74 |

Their source fields explicitly record user-confirmed API evidence. The user did
not specify which endpoint returned each club, so no per-club endpoint attribution
is invented. No new authenticated requests were made to update this mapping.
There are no unresolved historical entries and no fuzzy matching or synthetic
fallback IDs. Tests now load the production mapping and also test rejection of
unverified entries using a temporary fixture.

Add reviewed mappings for any future club absent from this historical list before
using it. Duplicate IDs assigned to different CSV names still fail. Passing
`team_ids=` directly remains an explicit caller-reviewed mapping; it does not
independently verify identity.

Coventry City FC's ID 1076 was confirmed by the user from an authenticated
football-data.org response. It is stored under the canonical name `Coventry`;
there are no Coventry records in the CSV archive, and none are fabricated.
The registry can contain verified current-season clubs without historical rows.
All 34 existing historical mappings are preserved. Snapshot validation now reports
only the unknown side/ID: the old error printed both IDs when either was unknown,
which incorrectly appeared to flag Arsenal (57) alongside Coventry.

New teams start at Elo 1500 before their first eligible PL result. Their ratings
then update against opponents' existing ratings using the unchanged K=20 formula.
Recent form comes only from eligible completed PL matches; each general/home/away
five-match window is independent. The feature dictionary retains `None` for
insufficient windows. The diagnostic returns `status: insufficient_history`, lists
`missing_features`, and retains the computed features (JSON null for missing values).
Such inputs must not be sent to the models. Once the required windows exist, normal
feature generation succeeds. Unverified IDs remain errors; no auto-assignment occurs.

## Current-season retrieval and completeness

`fetch_current_season_snapshot()` requests only
`/v4/competitions/PL/matches?season=2026`, using the existing
`FOOTBALL_DATA_API_KEY` environment variable. It does not load a `.env` file. It
performs network/credential access only when explicitly called; importing the module
does neither. The old multi-season retriever is not used by this hybrid path.

The request includes the complete schedule instead of filtering to FINISHED on the
server. This lets validation check all 380 ordered fixtures, the response count,
unique positive match IDs, known team IDs, competition, season, date boundaries,
and recognized statuses. Only FINISHED records are then normalized into results;
scheduled, paused, live, postponed, cancelled, suspended, and awarded records do not
contribute features. Missing/invalid full-time scores in FINISHED records fail.

Season-specific competition queries are documented in the
[official competition reference](https://docs.football-data.org/general/v4/competition.html).
No historical subscription access is needed. A truncated or partial schedule fails
rather than being assumed complete. HTTP errors, including 403 and 429, propagate;
there is no fallback to partial history. The timeout is 15 seconds.

These checks establish structural coverage, not the accuracy/freshness of the
provider's statuses or scores. Refresh the snapshot when generating predictions.
A provider that has not published all 380 fixtures will be rejected until it does.

## Joining sources and preventing leakage

The archive ends at 2025-26 and the API snapshot must be 2026-27. `combine_history`
rejects duplicate IDs or date/home/away fixtures, overlapping seasons, conflicting
duplicate records, and a shortened archive. It never chooses a result arbitrarily.
Use archive/snapshot objects returned by their validating loader functions.

CSV dates are date-only ordering markers, **not actual kickoff or completion times**.
The archive's `available_at` defaults to when it is loaded. The API snapshot uses the
time its FINISHED results were observed. A caller-supplied `observed_at` must represent
an actual archived observation, not a backdated guess. `lastUpdated` and an estimated
match duration are not used to manufacture completion times.

`generate_hybrid_features` requires a 2026-27 fixture whose teams appear in the
validated schedule and whose kickoff is strictly after both source observations.
It then calls the existing generator, which excludes any result unavailable at that
cutoff, orders eligible matches chronologically, and reads both pre-match Elo ratings
before updating either. No upcoming fixture changes Elo. No zero imputation occurs.

This deliberately prevents a newly downloaded archive/snapshot from being used for
an earlier retrospective prediction. Persist source observations if historical replay
with real availability guarantees is needed. The parity tests separately model the
training code's previous-calendar-date convention using synthetic observation times;
that proves feature arithmetic/order consistency, not historical publication timing.

## Generate upcoming-fixture features

With the verified mapping, deployment code can call:

```python
from backend.historical_data import (
    load_team_mapping, load_historical_matches,
    fetch_current_season_snapshot, generate_hybrid_features,
)

team_ids = load_team_mapping()  # Historical mappings plus verified new clubs.
archive = load_historical_matches(team_ids=team_ids)
# Explicit authenticated request at runtime, not executed during this task:
snapshot = fetch_current_season_snapshot(team_ids=team_ids)
features = generate_hybrid_features(
    archive, snapshot,
    home_id=fixture["homeTeam"]["id"],
    away_id=fixture["awayTeam"]["id"],
    kickoff=fixture["utcDate"],
)
```

For an already archived or mocked complete-season response, use
`normalize_season_snapshot(payload, observed_at=observation_time, team_ids=team_ids)`
instead of fetching. No history-verification boolean needs to be bypassed by the
hybrid caller; the validated archive and schedule establish structural coverage.

The result has exactly the existing `FEATURE_COLUMNS` order. To connect the models,
check that `feature_columns_simple.joblib` equals that order, reject any `None` values,
and construct `pd.DataFrame([features], columns=saved_simple_columns)`. Pass it to
`home_poisson_simple.joblib` and `away_poisson_simple.joblib`, then pass their expected
goals to `ml.poisson_utils.calculate_match_probabilities`. No inference endpoint or
model files were changed. The existing endpoint still uses its original models.

## Live diagnostic (explicit opt-in)

Run from the repository root with `FOOTBALL_DATA_API_KEY` already configured in
the process environment:

```powershell
.venv/Scripts/python.exe -m backend.diagnose_live_features
```

If your key exists only in your local `.env`, you can explicitly load it in that
local process without printing it or modifying the file:

```powershell
.venv/Scripts/python.exe -c "from dotenv import load_dotenv; load_dotenv(); from backend.diagnose_live_features import main; raise SystemExit(main())"
```

The diagnostic itself never loads `.env`. It makes one current-season request
through `fetch_current_season_snapshot`, retaining the same response for fixture
selection. It validates the archive and schedule, combines completed results,
selects the earliest future SCHEDULED/TIMED fixture, and computes all ten inputs.
It compares the generated Elo values against a separate replay that carries the
archive ratings forward through current-season results. Feature arithmetic and
production retrieval functions are unchanged.

The JSON summary contains counts, selected fixture, ordered features, check results,
and stage-specific errors. Unknown values remain null rather than being reported
as zero. It also lists API names beside registry names (`mapped_name`) for every
current-season team, with `has_historical_records` indicating CSV coverage:
numeric membership and consistent API naming are checked, but semantic club identity
is based on the reviewed mapping and this visible cross-check, not fuzzy matching.
Transport errors expose only their status/category, and the token is redacted from
the summary. No raw responses or request headers are printed.

Exit code 0 means all diagnostic checks passed; 1 means a failure or unavailable
input, including missing credentials, denied access, incomplete schedule, unknown
teams, no upcoming fixture, or insufficient form history. Passing with zero finished
matches only validates pre-season archive features; it does not exercise live Elo
updates. This command uses the pipeline's configured 2026-27 season, not a silently
substituted API default season.

During implementation the real invocation validated 4,180 historical matches but
stopped because the process environment lacked the key. No authenticated request
was made. Real season availability, live team identity, merging real current results,
and real-fixture feature generation remain unverified until a successful local run.

## Everton vs Chelsea prediction diagnostic

Run from the repository root with the key already set in the environment:

```powershell
.venv/Scripts/python.exe -m backend.diagnose_prediction
```

If the key is only in your local `.env`, explicitly load it in that process:

```powershell
.venv/Scripts/python.exe -c "from dotenv import load_dotenv; load_dotenv(); from backend.diagnose_prediction import main; raise SystemExit(main())"
```

This reads the existing simplified home/away Poisson joblib artifacts and saved
feature-column list without training or writing artifacts. It requires exact ordered
agreement between the calculated features, saved columns, and both models'
`feature_names_in_`. Missing/non-finite features or invalid model outputs fail.
The report includes all ten inputs, expected Everton/Chelsea goals, Home/Draw/Away
percentages from the existing `calculate_match_probabilities`, and a sum-to-100 check.
The utility's existing 0-10 goal grid and normalization are unchanged.

The CLI defaults to fixture 560603. Team identities and actual kickoff/status
come from the API; the shared service also supports other fixture IDs. There is no fallback to
another fixture. A missing, postponed, started, or finished fixture produces an
explicit error. Both source observations must precede kickoff, and the diagnostic
checks the clock again before and after inference. If kickoff passes during the run,
the prediction is discarded. No historical cutoff override is exposed in the CLI.

Exit code 0 means a prediction passed all checks; otherwise it is 1. The script
does not load `.env` by itself or print the token. A run during implementation
successfully validated model metadata and 4,180 historical matches but stopped
because the process lacked `FOOTBALL_DATA_API_KEY`. No real Everton/Chelsea prediction
has been generated here. Offline tests distinguish mock outputs and real saved-model
inference on mocked API data from an authenticated live prediction.

## Offline tests

From the repository root:

```powershell
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

The suite uses actual CSVs read-only, synthetic matches, and mocked HTTP/environment
lookup. It never reads `.env` or makes authenticated calls. It compares all 4,180
pre-match Elo pairs with the historical function and all ten features at sampled
fixtures, every club's first match each season, and season-end fixtures. This includes
newly promoted and returning teams, insufficient form, and season continuity.

The historical test extracts only function definitions from `prepare_data.py`;
it does not execute dataset writes or retrain models. Negative tests cover invalid
mapping, missing files/games, duplicate fixtures/IDs, conflicting results, boundaries,
unknown teams, and availability cutoffs. Manual scripts in `backend/test_*` make live
calls at import time and are deliberately excluded from offline discovery.


## FastAPI prediction endpoint

`GET /predictions/model/{match_id}` uses `prediction_service.predict_fixture`.
The CLI prediction diagnostic calls the same service. Loading models, validating
feature order, calculating probabilities, and checking kickoff are shared. The
feature-only diagnostic retains its independent Elo-continuity check. No feature
formulas or saved artifacts changed.

From the repository root, with `FOOTBALL_DATA_API_KEY` already in the environment:

```powershell
.venv/Scripts/python.exe -m uvicorn backend.main:app --reload
```

If the key exists only in your local `.env`, explicitly load it at startup:

```powershell
.venv/Scripts/python.exe -m uvicorn backend.main:app --reload --env-file .env
```

Then, in another PowerShell window (use a currently upcoming fixture ID):

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/predictions/model/560603' | ConvertTo-Json
```

Success returns `fixture_id`, `home_team`, `home_team_id`, `away_team`,
`away_team_id`, `kickoff` (UTC), `expected_home_goals`, `expected_away_goals`,
`home_win_probability`, `draw_probability`, and `away_win_probability`.
Endpoint probabilities are fractions in [0, 1] summing to approximately 1;
the CLI keeps its percentage report, with generic `home`/`away` expected-goal keys.

| HTTP status | Meaning |
| --- | --- |
| 404 | Fixture not found in the configured current PL season |
| 409 | Kickoff reached/passed, or fixture is not scheduled/timed |
| 422 | Invalid fixture ID or insufficient five-match form history |
| 502 | API request failed or current-season response failed validation |
| 503 | Key not configured, models unavailable/incompatible, invalid local history, or inference validation failed |

Service errors use `detail.code` and `detail.message`; FastAPI's invalid-path errors
use its standard validation format. Internal exceptions, headers and API bodies
are not returned. The service checks source observations and wall-clock time before
inference and again afterward; a prediction crossing kickoff is discarded.

The existing `/predictions/model?match_index=...` historical endpoint remains.
Its original models now load on demand so missing model files cannot crash app
startup. `/health`, `/matches`, and `/fixtures` remain available. Each live prediction
reloads local artifacts/history and retrieves the season once; no storage or caching
was added. Concurrent requests can consume provider rate limits independently.

Offline request tests invoke the real ASGI application with mocked football-data.org
responses and models; no live key or additional HTTP client dependency is needed.
The suite also exercises actual saved models with mock data, historical parity,
and rejection of predictions when kickoff passes during inference.

## Restoring and verifying local assets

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
