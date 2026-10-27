# Matchweek publication and activation

Status last verified October 27, 2026: migration 002 is applied; nine Matchweek 9 predictions and their provenance records were published successfully. The five original model predictions and two user-prediction records were preserved, giving 14 stored model predictions in total. Coventry–Sunderland remains unavailable because its required home-form window is incomplete.

The implementation was committed and pushed to `main` as `d97c22e`. Both GitHub Actions workflows are available, and `PREDICTIONS_SCHEDULE_ENABLED` was verified as `false`. Scheduled publication remains disabled pending the first successful GitHub dry run and explicit activation. Historical verification results below describe their respective stages, not the current database state.

## Coventry investigation

1. `ml/prepare_data.py:get_last_5_home_points` selects only earlier home matches and returns `None` unless at least five exist. It sums points from the latest five; using four or extrapolating would change its definition. The archive concatenates PL seasons, so valid prior-season home games count.
2. `ml/train_poisson_simple.py` drops rows missing any required feature (`df.dropna(subset=feature_columns)`) before splitting/training. Of 4,180 processed rows, 238 have missing required features. Early-season fixtures with sufficient older PL history stay in training; fixtures without that history are omitted. The saved pipelines contain a scaler and Poisson regressor, with no imputer.
3. Coventry has no entries in the 2015–2026 PL archive and only four completed PL home fixtures in the current snapshot. Missing `HomeLast5HomePoints` is expected, not an inference bug. Other required inputs are complete.
4. There is no training-consistent substitute for this missing value. Keep Coventry–Sunderland unavailable rather than feed four-match totals, zero, Championship results, averages or fabricated history into the trained models. A later fixture can become available once all required five-match windows exist. The fifth home fixture cannot supply its own pre-match feature.

Regression tests execute the original training helper with four and five home matches, verify training's missing-row policy, and reject incomplete inference inputs. Feature definitions, transformations and model artifacts are unchanged.

## Release rules

`backend.matchweek.select_eligibility` uses fixture status and UTC kickoff timestamps, not weekday release times. It groups ten fixtures by the stored original matchweek (provider matchday for a first observation). Missing/incomplete round structure fails closed.

- After the previous round has begun and all its normal fixtures are `FINISHED`, release every future `TIMED`/`SCHEDULED` fixture in the next round. A Monday or midweek finish works identically to Sunday. Existing publications are always skipped.
- Explicit `POSTPONED`, `CANCELLED` and `AWARDED` fixtures do not hold up the next round. Only completed scored matches feed the features; awarded results are not invented scorelines.
- A recorded postponement or an observed kickoff move of at least seven days marks a fixture as deferred. Its own missing prediction is released within 48 hours of its actual new kickoff, using current eligible history. Original matchweek remains unchanged. Published predictions remain unchanged even after rescheduling.
- Within 48 hours of the next normal round's first kickoff, unresolved prior-round blockers qualify for fallback only if **every blocker** is suspended, scheduled after that round starts, or at least six hours overdue. Ordinary upcoming or recently in-play prior fixtures still block release.
- Teams with an unresolved result at least six hours overdue are excluded individually even during fallback. Other teams can proceed. This prevents treating a likely missing completed result as absent history.
- Season opener bootstrap: release within seven days of the first normal fixture; there is no prior round to wait for. The configured season is still 2026–27; season rollover requires review.
- Every invocation recomputes readiness, so missed executions catch up on missing predictions before kickoff. No prediction is generated after kickoff, including when kickoff is crossed during inference.

The API does not provide an authoritative original scheduled date. Historical deferral detection therefore depends on observed change history. A late-rescheduled game first encountered after the change is handled conservatively by the exceptional fallback until sufficient schedule evidence exists. Provider outages, invalid snapshots and incomplete result data fail closed and retry on the next run.

## Data refresh and immutable publication

`backend.batch --write` first requires the provenance schema, fetches/validates the full 380-fixture season, reads schedule history and synchronizes current fixture statuses/results. It uses one frozen source snapshot and loads the eleven archived seasons plus completed current-season results. `backend.generation` rebuilds the existing ten features and chronological Elo at an actual cutoff recorded after loading sources. Both kickoff and result availability must precede that cutoff. The source observation time is retained separately; it is not restamped for each fixture. Models are loaded once; nothing is fitted or retrained.

The final provider refresh detects changed completed results (including corrections), changed kickoff/status and lost eligibility. Changed results or model artifacts abort pending publication for a fresh retry. Each valid fixture is then published independently: prediction plus provenance in one transaction, `ON CONFLICT DO NOTHING`. A failed fixture does not starve others. Concurrent/repeated publication cannot replace the first row, even with another model version.

Migration `002_prediction_provenance.sql` adds a private RLS-protected table storing match ID, generation time, data cutoff, snapshot observation time, SHA-256 of the relevant snapshot fields, the ten actual input values and release reason. Update/delete/truncate are forbidden. Existing predictions get no invented metadata. Existing user tables, reveal rules and migration 001 are unchanged. The snapshot hash identifies inputs but does not retain the raw API response; feature values are retained for auditing.

## GitHub Actions setup

1. **Completed:** migration 002 was explicitly approved and applied to live Supabase. `python -B -m backend.migrate` inspects the ledger without applying changes. The runner now checks both existing model and user predictions before committing, holding brief write-blocking locks during preservation checks.
2. Review/commit/push these changes to the repository's default branch when ready. Include both workflows, `runtime-assets/history.zip`, `history.sha256`, the existing manifest and tracked saved models. Do not include `.env` or credentials. The current implementation is already on `main`; these packaging requirements also apply to future changes.
3. Configure repository Actions secrets `DATABASE_URL` (with TLS and connectivity from GitHub-hosted runners) and `FOOTBALL_DATA_API_KEY`. No Supabase public Auth key or service-role API key is needed by this worker. Use a server-side database credential with required fixture/history reads/writes and prediction/provenance SELECT/INSERT rights; keep it out of the frontend.
4. Enable Actions. The verification workflow restores/checks assets, runs Python/isolated database tests and builds the frontend without production credentials. Create repository Actions variable `PREDICTIONS_SCHEDULE_ENABLED=false` before activation. Scheduled publication is skipped unless its value is `true`; manual dispatch remains available on the default branch.
5. Dispatch **Publish matchweek predictions** with `dry_run=true` first. Inspect the Actions summary/artifact. After successful setup and the GitHub dry run, change `PREDICTIONS_SCHEDULE_ENABLED` to `true` to enable the next scheduled publication. Set it back to `false` to stop future scheduled jobs (an already-running job must be canceled separately). Manual dispatch with `dry_run=false` is an explicit publication and remains available while scheduling is disabled. The manual default is dry-run.

Publication runs at minutes 7, 22, 37 and 52 each hour in UTC. It does not depend on local DST. Concurrency prevents overlapping workflow runs; the database remains the final duplicate protection. GitHub schedules run only on the default branch and may be delayed or skipped under load, so this is not an exact release-time guarantee. Catch-up logic handles missed runs. See [GitHub's schedule documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

Reports distinguish inserted, already stored, unavailable, skipped and failed fixtures. Hard failures exit nonzero; insufficient-history partial publication is reported without failing the entire run. Enable repository Actions failure notifications for operational visibility. No separate fixture-sync schedule is needed: every successful write-mode invocation syncs the season even if there are no missing predictions.

## Local debugging and verification

From the repository root, using the project's Python environment:

```powershell
python -B -m backend.history_archive --restore
python -B -m backend.check_assets
python -B -m backend.batch --dry-run --report batch-report.json
# Only after migration approval/application and publication setup:
python -B -m backend.batch --write --report batch-report.json
```

Dry-run performs reads only: no fixture synchronization, predictions or metadata writes. The optional ignored JSON report contains sanitized fixture IDs/statuses/cutoff information, not credentials. The archive verifies both the ZIP checksum and all twelve manifest-listed CSV hashes before restoring missing files, and refuses differing existing files. Six saved models remain tracked directly.

After a real publication, verify the run's `inserted` count and use this read-only query in a trusted database console:

```sql
SELECT f.match_id, f.home_team, f.away_team, p.generated_at,
       v.data_cutoff_at, v.snapshot_observed_at, v.release_reason
FROM public.fixtures f
LEFT JOIN public.model_predictions p USING (match_id)
LEFT JOIN public.prediction_provenance v USING (match_id)
WHERE f.season = 2026 AND f.original_matchweek = 9
ORDER BY f.kickoff_at, f.match_id;
```

Use the relevant matchweek when debugging later rounds. Repeat the worker: prior published rows should report `already_stored`, preserving probabilities and timestamps. Users still must follow the existing reveal/lock flow to see probabilities.

## Verification on October 27, 2026

Live read-only dry-run at 17:17 UTC: all ten upcoming matchweek 9 fixtures eligible; **9 would insert, 1 unavailable**. Fixture 560625 (Coventry–Sunderland) lacks only `HomeLast5HomePoints`. All nine probability totals equal 100% within floating-point precision. No live migration or publication was performed during that dry run; the approved migration and publication were completed afterward.

128 Python tests passed, including original training-feature/Elo parity and new release/cutoff/partial-publication/archive tests. 35 isolated PostgreSQL checks passed, covering both migrations, preservation, immutability, RLS and metadata-failure rollback. The frontend production build passed and both workflow YAML files parsed successfully. All 18 original historical/model assets match their existing hashes. At that pre-migration stage, a read-only check confirmed the original five prediction IDs remained and the provenance table was absent. Later migration-runner tests added three passing checks for preservation and rollback. The GitHub-hosted workflow itself still needs its first configured run.


## Fixture synchronization commands

From the repository root with the backend environment installed:

```powershell
.\.venv\Scripts\python.exe -B -m backend.fixtures --dry-run
# Writes fixture/status/result updates; use only with the intended database:
.\.venv\Scripts\python.exe -B -m backend.fixtures
```

Fixture sync makes one season request and upserts fixtures/results transactionally. It preserves the original matchweek and earliest deadline, records schedule changes, and never changes published model predictions. The batch worker already synchronizes fixtures in write mode; a separate scheduled sync is unnecessary. No worker or synchronization endpoint is exposed to the browser.
