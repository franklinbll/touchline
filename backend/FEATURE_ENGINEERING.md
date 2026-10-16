# Hybrid Premier League feature engineering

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

`team_ids.json` contains all 34 historical CSV names. Twenty IDs were checked against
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

team_ids = load_team_mapping()  # Validates all 34 historical mappings.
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
