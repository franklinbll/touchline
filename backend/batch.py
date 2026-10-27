"""Status-driven matchweek publication. Default dry-run has no database writes."""
import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from backend.fixtures import fetch_snapshot, provider_session, sync_snapshot, read_schedule_context
from backend.diagnose_prediction_storage import model_version
from backend.prediction_service import PredictionError
from backend.prediction_repository import get_prediction, publish_prediction, require_provenance_schema
from backend.feature_engineering import utc
from backend.matchweek import select_eligibility, PLAYABLE
from backend.generation import prepare_generation, results_fingerprint


def run_batch(session, *, write=False, now=None):
    now = now or (lambda: datetime.now(timezone.utc))
    if write:
        require_provenance_schema()
    payload = fetch_snapshot(session)
    schedule_context = read_schedule_context()
    decisions = select_eligibility(payload['matches'],utc(now()),context=schedule_context)
    if write:
        sync_snapshot(payload)
    candidates = sorted((m for m in payload['matches'] if decisions[m['id']]['eligible']), key=lambda m:(m['utcDate'],m['id']))
    results, pending = [], []
    generation = None
    version = model_version() if candidates else None
    for fixture in candidates:
        item = {'match_id':fixture['id'],'matchweek':decisions[fixture['id']]['matchweek'],
                'reason':decisions[fixture['id']]['reason']}
        results.append(item)
        try:
            if get_prediction(fixture['id']) is not None:
                item['status'] = 'already_stored'
                continue
            if generation is None:
                generation = prepare_generation(payload,now=now)
            report = generation.predict(fixture,now)
            p = report['prediction']
            record = dict(match_id=fixture['id'],home_win_probability=p['probabilities_percent']['home_win']/100,
                          draw_probability=p['probabilities_percent']['draw']/100,away_win_probability=p['probabilities_percent']['away_win']/100,
                          home_expected_goals=p['expected_goals']['home'],away_expected_goals=p['expected_goals']['away'],
                          generated_at=utc(report['prediction_generated_at_utc']),kickoff_at=utc(report['selected_fixture']['kickoff_utc']),model_version=version)
            provenance = dict(data_cutoff_at=generation.cutoff,snapshot_observed_at=generation.observed_at,
                              snapshot_sha256=generation.snapshot_sha256,features=report['features'],release_reason=item['reason'])
            item.update(status='would_insert',probability_sum_percent=p.get('probability_sum_percent',sum(p['probabilities_percent'].values())))
            pending.append((item,record,provenance))
        except PredictionError as error:
            item.update(status='unavailable' if error.code=='insufficient_history' else 'failed',code=error.code)
            if error.report.get('missing_features'):
                item['missing_features']=error.report['missing_features']
        except Exception:
            item.update(status='failed',code='generation_or_storage_unavailable')
    if write and pending:
        try:
            final_payload = fetch_snapshot(session)
            if results_fingerprint(final_payload) != results_fingerprint(payload):
                raise ValueError('Completed results changed; retry with fresh features')
            if model_version() != version:
                raise ValueError('Model artifacts changed')
            final_decisions = select_eligibility(final_payload['matches'],utc(now()),context=schedule_context)
            latest = {m['id']:m for m in final_payload['matches']}
        except Exception:
            for item,_,_ in pending:
                item.update(status='failed',code='final_snapshot_changed_or_unavailable_retry')
        else:
            for item,record,provenance in pending:
                try:
                    fixture = latest.get(record['match_id'])
                    if (not fixture or fixture['status'] not in PLAYABLE or utc(fixture['utcDate'])<=utc(now())
                            or utc(fixture['utcDate']) != record['kickoff_at']
                            or not final_decisions.get(record['match_id'],{}).get('eligible')):
                        item.update(status='skipped',code='fixture_changed_or_started')
                        continue
                    item['status']='inserted' if publish_prediction(record,provenance) else 'already_stored'
                except Exception:
                    item.update(status='failed',code='insert_uncertain_safe_to_retry')
    blocked = [d for m in payload['matches'] if (d:=decisions[m['id']])['eligible'] is False
               and utc(m['utcDate'])>utc(now())]
    return {'dry_run':not write,'eligible':len(candidates),'counts':dict(Counter(i['status'] for i in results)),
            'data_cutoff_at':generation.cutoff.isoformat() if generation else None,
            'snapshot_observed_at':payload.get('_observed_at'),'results':results,'blocked':blocked}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--write',action='store_true')
    mode.add_argument('--dry-run',action='store_true')
    parser.add_argument('--report',type=Path,help='Optional sanitized JSON report path')
    args=parser.parse_args()
    try:
        with provider_session() as session:
            report=run_batch(session,write=args.write)
    except Exception:
        report={'status':'failed','code':'batch_unavailable_check_configuration_schema_and_provider'}
    rendered=json.dumps(report,indent=2)
    print(rendered)
    if args.report:
        args.report.write_text(rendered+'\n',encoding='utf-8')
    return 1 if report.get('status')=='failed' or report.get('counts',{}).get('failed') else 0


if __name__=='__main__':
    raise SystemExit(main())
