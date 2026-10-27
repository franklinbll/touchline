"""One-request provider snapshots and idempotent, transactional fixture synchronization."""
import argparse
import json
import os
from datetime import datetime, timezone
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from dotenv import load_dotenv
from psycopg.rows import dict_row
from backend.database import ENV_PATH, get_connection
from backend.historical_data import CURRENT_SEASON, load_team_mapping, normalize_season_snapshot
from backend.feature_engineering import utc

URL = 'https://api.football-data.org/v4/competitions/PL/matches'


def provider_session():
    session = requests.Session()
    session.mount('https://', HTTPAdapter(max_retries=Retry(total=2, backoff_factor=1,
                  status_forcelist=[429, 500, 502, 503, 504], allowed_methods=['GET'], respect_retry_after_header=False)))
    return session


def fetch_snapshot(session, season=CURRENT_SEASON):
    load_dotenv(ENV_PATH, override=False)
    key = os.getenv('FOOTBALL_DATA_API_KEY')
    if not key:
        raise ValueError('Football API configuration missing')
    response = session.get(URL, headers={'X-Auth-Token': key}, params={'season': season}, timeout=20)
    response.raise_for_status()
    payload = response.json()
    observed = datetime.now(timezone.utc)
    normalize_season_snapshot(payload, observed_at=observed, team_ids=load_team_mapping(), season=season)
    payload['_observed_at'] = observed.isoformat()
    return payload


def read_schedule_context():
    """Read first-observed matchweeks and evidence of exceptional schedule moves."""
    with get_connection() as connection:
        connection.read_only = True
        with connection.cursor(row_factory=dict_row) as q:
            q.execute('''SELECT f.match_id,f.original_matchweek,f.kickoff_at,f.status,
                         EXISTS(SELECT 1 FROM public.fixture_changes c WHERE c.match_id=f.match_id
                         AND (c.old_status='POSTPONED' OR c.new_status='POSTPONED'
                              OR c.new_kickoff-c.old_kickoff >= interval '7 days')) AS deferred
                         FROM public.fixtures f''')
            return {row['match_id']:row for row in q.fetchall()}


def fixture_record(match):
    score = match['score']['fullTime'] if match['status'] == 'FINISHED' else {'home': None, 'away': None}
    return dict(match_id=match['id'], home_team_id=match['homeTeam']['id'], away_team_id=match['awayTeam']['id'],
                home_team=match['homeTeam']['name'], away_team=match['awayTeam']['name'], kickoff_at=utc(match['utcDate']),
                season=int(match['season']['startDate'][:4]), matchweek=match['matchday'], status=match['status'],
                home_goals=score['home'], away_goals=score['away'])


def sync_snapshot(payload):
    rows = [fixture_record(m) for m in payload['matches']]
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as q:
            for row in sorted(rows, key=lambda r: r['match_id']):
                q.execute('SELECT kickoff_at,status FROM public.fixtures WHERE match_id=%s FOR UPDATE', (row['match_id'],))
                old = q.fetchone()
                q.execute('''INSERT INTO public.fixtures
                  (match_id,home_team_id,away_team_id,home_team,away_team,kickoff_at,lock_at,season,matchweek,original_matchweek,status,home_goals,away_goals)
                  VALUES (%(match_id)s,%(home_team_id)s,%(away_team_id)s,%(home_team)s,%(away_team)s,%(kickoff_at)s,%(kickoff_at)s,%(season)s,%(matchweek)s,%(matchweek)s,%(status)s,%(home_goals)s,%(away_goals)s)
                  ON CONFLICT(match_id) DO UPDATE SET home_team=EXCLUDED.home_team,away_team=EXCLUDED.away_team,
                    kickoff_at=EXCLUDED.kickoff_at, lock_at=LEAST(fixtures.lock_at,EXCLUDED.kickoff_at),
                    matchweek=EXCLUDED.matchweek,status=EXCLUDED.status,home_goals=EXCLUDED.home_goals,
                    away_goals=EXCLUDED.away_goals,synced_at=clock_timestamp()''', row)
                if old and (old['kickoff_at'] != row['kickoff_at'] or old['status'] != row['status']):
                    q.execute('''INSERT INTO public.fixture_changes(match_id,old_kickoff,new_kickoff,old_status,new_status)
                                 VALUES (%s,%s,%s,%s,%s)''',
                              (row['match_id'],old['kickoff_at'],row['kickoff_at'],old['status'],row['status']))
    return {'synchronized': len(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    try:
        with provider_session() as session:
            payload = fetch_snapshot(session)
        print(json.dumps({'fixtures': len(payload['matches']), 'dry_run': True} if args.dry_run else sync_snapshot(payload)))
        return 0
    except Exception:
        print('Fixture synchronization failed. Check configuration, migration status, and provider availability. No credentials logged.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
