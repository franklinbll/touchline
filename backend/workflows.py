"""All user mutations serialize on a fixture row, including simultaneous first submissions."""
from contextlib import contextmanager
import psycopg
from psycopg.rows import dict_row
from fastapi import HTTPException
from backend.database import get_connection, DatabaseConfigurationError
from backend.domain import state_for, brier, outcome, OUTCOMES, has_final_result
from backend.prediction_repository import COLUMNS


@contextmanager
def transaction():
    try:
        with get_connection() as connection:
            with connection.cursor(row_factory=dict_row) as cursor:
                cursor.execute("SET LOCAL statement_timeout = '10s'")
                yield cursor
    except psycopg.errors.RaiseException:
        raise HTTPException(409, 'Prediction is locked or its deadline has passed') from None
    except (psycopg.Error, DatabaseConfigurationError):
        raise HTTPException(503, 'Database unavailable or migration not applied; retry safely') from None


def locked_context(q, user_id, match_id):
    q.execute('SELECT * FROM public.fixtures WHERE match_id=%s FOR UPDATE', (match_id,))
    fixture = q.fetchone()
    if fixture is None:
        raise HTTPException(404, 'Fixture not found; synchronize fixtures first')
    q.execute('SELECT * FROM public.user_predictions WHERE user_id=%s AND match_id=%s', (user_id, match_id))
    prediction = q.fetchone()
    # Read clock AFTER acquiring the lock, not transaction-start now().
    q.execute('SELECT clock_timestamp() AS now')
    return fixture, prediction, q.fetchone()['now']


def submit(user_id, match_id, body):
    with transaction() as q:
        fixture, prediction, now = locked_context(q, user_id, match_id)
        if state_for(fixture, prediction, now) not in ('open', 'predicted'):
            raise HTTPException(409, 'Prediction locked, forfeited, or fixture unavailable')
        q.execute('''INSERT INTO public.user_predictions(user_id,match_id,home,draw,away,official_pick,submitted_at,updated_at)
                     VALUES (%s,%s,%s,%s,%s,%s,clock_timestamp(),clock_timestamp())
                     ON CONFLICT(user_id,match_id) DO UPDATE SET home=EXCLUDED.home,draw=EXCLUDED.draw,
                     away=EXCLUDED.away,official_pick=EXCLUDED.official_pick,updated_at=clock_timestamp() RETURNING *''',
                  (user_id,match_id,body.home,body.draw,body.away,body.official_pick))
        return q.fetchone()


def reveal(user_id, match_id):
    with transaction() as q:
        fixture, prediction, now = locked_context(q, user_id, match_id)
        q.execute('SELECT ' + ','.join(COLUMNS) + ' FROM public.model_predictions WHERE match_id=%s', (match_id,))
        model = q.fetchone()
        if model is None:
            raise HTTPException(404, 'Model not available yet; your prediction state has not changed')
        # A stale client's reveal request after completion is also read-only.
        if has_final_result(fixture):
            return model
        if not prediction or not prediction.get('revealed_at'):
            q.execute('''INSERT INTO public.user_predictions(user_id,match_id,revealed_at) VALUES (%s,%s,clock_timestamp())
                         ON CONFLICT(user_id,match_id) DO UPDATE SET revealed_at=clock_timestamp()''', (user_id,match_id))
        return model


def read_model(user_id, match_id):
    with transaction() as q:
        q.execute('''SELECT f.status,f.home_goals,f.away_goals,p.revealed_at
                     FROM public.fixtures f LEFT JOIN public.user_predictions p
                     ON p.match_id=f.match_id AND p.user_id=%s WHERE f.match_id=%s''', (user_id,match_id))
        state = q.fetchone()
        if not state or (not has_final_result(state) and state['revealed_at'] is None):
            raise HTTPException(403, 'Reveal the model first; this locks or forfeits your prediction')
        q.execute('SELECT ' + ','.join(COLUMNS) + ' FROM public.model_predictions WHERE match_id=%s', (match_id,))
        model = q.fetchone()
        if model is None:
            raise HTTPException(404, 'Model unavailable')
        return model


def list_fixtures(user_id, season, matchweek=None):
    with transaction() as q:
        q.execute('''SELECT f.*, p.home,p.draw,p.away,p.official_pick,p.revealed_at,p.submitted_at,
                     EXISTS(SELECT 1 FROM public.model_predictions m WHERE m.match_id=f.match_id) AS model_available,
                     clock_timestamp() AS server_now
                     FROM public.fixtures f LEFT JOIN public.user_predictions p ON p.match_id=f.match_id AND p.user_id=%s
                     WHERE f.season=%s ORDER BY f.kickoff_at,f.match_id''', (user_id,season))
        rows = q.fetchall()
    if not rows:
        return {'fixtures': [], 'current_matchweek': None, 'selected_matchweek': matchweek, 'season': season}
    upcoming = [r for r in rows if r['kickoff_at'] > r['server_now'] and r['status'] in ('TIMED','SCHEDULED')]
    active = [r for r in rows if r['status'] in ('IN_PLAY','PAUSED')]
    week = (active or upcoming or rows[-1:])[0]['matchweek']
    chosen = matchweek or week
    selected = []
    for row in rows:
        if row['matchweek'] != chosen:
            continue
        row['state'] = state_for(row, row, row['server_now'])
        selected.append(row)
    return {'fixtures': selected, 'current_matchweek': week, 'selected_matchweek': chosen, 'season': season}


def score_rows(rows):
    history = []
    for row in rows:
        actual = outcome(row['home_goals'], row['away_goals'])
        entry = {key: row[key] for key in ('match_id','matchweek','home_team','away_team','kickoff_at','home_goals','away_goals','official_pick')}
        entry.update(actual=actual, user_correct=row['official_pick'] == actual,
                     user_brier=brier([row[k]/100 for k in ('home','draw','away')], actual), model_correct=None, model_brier=None)
        if row['home_win_probability'] is not None:
            probs = [row[k] for k in ('home_win_probability','draw_probability','away_win_probability')]
            # Explicit deterministic model tie rule: H, then D, then A.
            entry.update(model_pick=OUTCOMES[probs.index(max(probs))], model_brier=brier(probs,actual))
            entry['model_correct'] = entry['model_pick'] == actual
        history.append(entry)
    paired = [r for r in history if r['model_brier'] is not None]
    def average(items, key):
        return sum(r[key] for r in items)/len(items) if items else None
    return {'history': history, 'summary': {
        'completed_predictions': len(history), 'correct': sum(r['user_correct'] for r in history),
        'average_brier': average(history,'user_brier'), 'compared_matches': len(paired),
        'paired_user_correct': sum(r['user_correct'] for r in paired), 'model_correct': sum(r['model_correct'] for r in paired),
        'paired_user_brier': average(paired,'user_brier'), 'model_brier': average(paired,'model_brier')}}


def performance(user_id, season):
    with transaction() as q:
        q.execute('''SELECT f.match_id,f.matchweek,f.home_team,f.away_team,f.kickoff_at,f.home_goals,f.away_goals,
                     p.home,p.draw,p.away,p.official_pick,m.home_win_probability,m.draw_probability,m.away_win_probability
                     FROM public.user_predictions p JOIN public.fixtures f USING(match_id)
                     LEFT JOIN public.model_predictions m USING(match_id)
                     WHERE p.user_id=%s AND p.official_pick IS NOT NULL AND f.season=%s AND f.status='FINISHED'
                     AND f.home_goals IS NOT NULL AND f.away_goals IS NOT NULL ORDER BY f.kickoff_at DESC''', (user_id,season))
        return score_rows(q.fetchall())
