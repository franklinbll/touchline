"""Pure, status-based release decisions. No weekdays or fixture IDs are hardcoded."""
from collections import defaultdict
from datetime import timedelta
from backend.feature_engineering import utc

PLAYABLE = {'TIMED', 'SCHEDULED'}
EXCLUDED = {'POSTPONED', 'CANCELLED', 'AWARDED'}


def select_eligibility(matches, now, *, context=None, fallback_hours=48):
    context = context or {}
    rounds = defaultdict(list)
    for match in matches:
        week = context.get(match['id'], {}).get('original_matchweek', match['matchday'])
        if type(week) is not int or not 1 <= week <= 38:
            raise ValueError('Invalid matchweek')
        rounds[week].append(match)
    if any(len(rows) != 10 for rows in rounds.values()):
        raise ValueError('Require ten fixtures per original matchweek')
    deferred = {m['id'] for m in matches if context.get(m['id'], {}).get('deferred', False)}
    for match in matches:
        old = context.get(match['id'], {})
        if old.get('status') == 'POSTPONED' or (old.get('kickoff_at') and
                utc(match['utcDate']) - utc(old['kickoff_at']) >= timedelta(days=7)):
            deferred.add(match['id'])
    decisions = {}
    for week, rows in sorted(rounds.items()):
        normal = [m for m in rows if m['id'] not in deferred and m['status'] not in EXCLUDED]
        start = min((utc(m['utcDate']) for m in normal), default=None)
        previous = rounds.get(week-1)
        reason = 'previous_round_incomplete'
        blockers = []
        ready = False
        if week == 1:
            ready = start is not None and start-now <= timedelta(days=7)
            reason = 'season_opener' if ready else 'season_opener_not_due'
        elif previous is not None:
            blockers = [m for m in previous if m['status'] != 'FINISHED'
                        and m['status'] not in EXCLUDED and m['id'] not in deferred]
            begun = any(m['status'] == 'FINISHED' or utc(m['utcDate']) <= now for m in previous)
            ready = begun and not blockers
            if ready:
                reason = 'previous_round_complete'
            elif start is not None and start-now <= timedelta(hours=fallback_hours) and blockers:
                exceptional = all(m['status'] == 'SUSPENDED' or utc(m['utcDate']) > start
                                  or now-utc(m['utcDate']) >= timedelta(hours=6) for m in blockers)
                if exceptional:
                    ready, reason = True, 'exceptional_48h_fallback'
        else:
            reason = 'previous_round_missing'
        for match in rows:
            kickoff = utc(match['utcDate'])
            item = {'match_id': match['id'], 'matchweek': week, 'eligible': False,
                    'reason': reason, 'blocking_match_ids': [m['id'] for m in blockers]}
            if kickoff <= now:
                item['reason'] = 'kickoff_passed'
            elif match['status'] not in PLAYABLE:
                item['reason'] = 'fixture_not_playable'
            elif match['id'] in deferred:
                item['eligible'] = kickoff-now <= timedelta(hours=fallback_hours)
                item['reason'] = 'deferred_fixture_due' if item['eligible'] else 'deferred_fixture_not_due'
            else:
                item['eligible'] = ready
            teams = {match['homeTeam']['id'], match['awayTeam']['id']}
            overdue = [m for m in matches if m['id'] != match['id'] and m['status'] in (PLAYABLE | {'IN_PLAY','PAUSED','SUSPENDED'})
                       and now-utc(m['utcDate']) >= timedelta(hours=6)
                       and teams.intersection({m['homeTeam']['id'],m['awayTeam']['id']})]
            if item['eligible'] and overdue:
                item.update(eligible=False, reason='team_result_overdue', blocking_match_ids=[m['id'] for m in overdue])
            decisions[match['id']] = item
    return decisions
