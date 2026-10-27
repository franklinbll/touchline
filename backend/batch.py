"""Process ALL eligible fixtures. Default is dry-run; --write explicitly enables inserts."""
import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from backend.fixtures import fetch_snapshot, provider_session
from backend.diagnose_prediction_storage import eligible, model_version
from backend.prediction_service import predict_fixture, PredictionError
from backend.prediction_repository import get_prediction, insert_prediction
from backend.feature_engineering import utc


class SnapshotSession:
    """Reuse the real validated response across inference calls; never refetch per fixture."""
    def __init__(self, payload):
        self.payload = payload

    def get(self, *args, **kwargs):
        return self

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def run_batch(session, *, write=False, now=None):
    now = now or (lambda: datetime.now(timezone.utc))
    payload = fetch_snapshot(session)
    cached = SnapshotSession(payload)
    candidates = sorted((m for m in payload['matches'] if eligible(m, now())), key=lambda m: (m['utcDate'],m['id']))
    results, pending = [], []
    version = model_version() if candidates else None
    for fixture in candidates:
        item = {'match_id': fixture['id']}
        results.append(item)
        try:
            if get_prediction(fixture['id']) is not None:
                item['status'] = 'already_stored'
                continue
            report = predict_fixture(fixture['id'], session=cached, now=now)
            p = report['prediction']
            record = dict(match_id=fixture['id'], home_win_probability=p['probabilities_percent']['home_win']/100,
                          draw_probability=p['probabilities_percent']['draw']/100, away_win_probability=p['probabilities_percent']['away_win']/100,
                          home_expected_goals=p['expected_goals']['home'], away_expected_goals=p['expected_goals']['away'],
                          generated_at=utc(report['prediction_generated_at_utc']), kickoff_at=utc(report['selected_fixture']['kickoff_utc']), model_version=version)
            item['status'] = 'would_insert'
            pending.append((item,record))
        except PredictionError as error:
            item.update(status='unavailable' if error.code == 'insufficient_history' else 'failed', code=error.code)
        except Exception:
            item.update(status='failed', code='generation_or_storage_unavailable')
    if write and pending:
        try:
            latest = {m['id']: m for m in fetch_snapshot(session)['matches']}
            if model_version() != version:
                raise ValueError('Artifacts changed')
        except Exception:
            for item, _ in pending:
                item.update(status='failed', code='final_snapshot_or_artifacts_unavailable')
        else:
            for item, record in pending:
                try:
                    fixture = latest.get(record['match_id'])
                    if not fixture or not eligible(fixture, now()) or utc(fixture['utcDate']) != record['kickoff_at']:
                        item.update(status='skipped', code='fixture_changed_or_started')
                        continue
                    item['status'] = 'inserted' if insert_prediction(record) else 'already_stored'
                except Exception:
                    # A commit response may be lost. A retry first reads the unique row.
                    item.update(status='failed', code='insert_uncertain_safe_to_retry')
    return {'dry_run': not write, 'eligible': len(candidates), 'counts': dict(Counter(i['status'] for i in results)), 'results': results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--write', action='store_true')
    mode.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    try:
        with provider_session() as session:
            report = run_batch(session, write=args.write)
        print(json.dumps(report, indent=2))
        return 1 if report['counts'].get('failed') else 0
    except Exception:
        print('Batch unavailable. Check configuration, database and provider connectivity. No credentials logged.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
