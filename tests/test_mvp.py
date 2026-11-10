import unittest
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from unittest.mock import Mock, patch
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError
from backend.auth import current_user, public_config
from backend.domain import UserPrediction, brier, state_for
from backend import workflows
from backend.batch import run_batch
from backend.prediction_service import PredictionError
from backend.fixtures import fixture_record, sync_snapshot

NOW = datetime(2026,10,16,12,tzinfo=timezone.utc)
USER = '12345678-1234-1234-1234-123456789012'


class DomainTests(unittest.TestCase):
    def test_unique_winner_inferred(self):
        self.assertEqual(UserPrediction(home=40,draw=30,away=30).official_pick,'H')

    def test_tie_requires_explicit_highest(self):
        for pick in (None,'D'):
            with self.assertRaises(ValidationError):
                UserPrediction(home=45,draw=10,away=45,official_pick=pick)
        self.assertEqual(UserPrediction(home=45,draw=10,away=45,official_pick='A').official_pick,'A')

    def test_invalid_probabilities_and_identity(self):
        for args in [dict(home=-1,draw=51,away=50),dict(home=50,draw=50,away=50),
                     dict(home=float('nan'),draw=0,away=100),dict(home=float('inf'),draw=0,away=0),
                     dict(home=60,draw=20,away=20,official_pick='A'),dict(home=60,draw=20,away=20,user_id='other')]:
            with self.assertRaises(ValidationError): UserPrediction(**args)

    def test_brier(self):
        self.assertEqual(brier([1,0,0],'H'),0)
        self.assertEqual(brier([1,0,0],'A'),2)
        self.assertAlmostEqual(brier([1/3]*3,'D'),2/3)

    def test_deadlines_and_forfeits(self):
        fixture={'lock_at':NOW,'status':'TIMED'}
        self.assertEqual(state_for(fixture,None,NOW),'missed')
        self.assertEqual(state_for(fixture,{'official_pick':'H'},NOW),'locked')
        self.assertEqual(state_for(fixture,{'revealed_at':NOW,'official_pick':None},NOW),'forfeited')
        self.assertEqual(state_for(fixture,{'revealed_at':NOW,'official_pick':'H'},NOW),'revealed')


class AuthTests(unittest.TestCase):
    def test_no_bearer(self):
        with self.assertRaises(HTTPException) as ctx: current_user(None)
        self.assertEqual(ctx.exception.status_code,401)

    def test_uses_remote_verified_identity(self):
        response=Mock(status_code=200);response.json.return_value={'id':USER,'email':'test@example.invalid','role':'authenticated'}
        with patch('backend.auth.public_config',return_value={'supabase_url':'https://example.supabase.co','supabase_key':'public'}),patch('backend.auth.requests.get',return_value=response) as get:
            self.assertEqual(current_user(HTTPAuthorizationCredentials(scheme='Bearer',credentials='opaque'))['id'],USER)
            self.assertEqual(get.call_args.kwargs['headers']['Authorization'],'Bearer opaque')

    def test_forged_or_expired_rejected(self):
        with patch('backend.auth.public_config',return_value={'supabase_url':'https://example.supabase.co','supabase_key':'public'}),patch('backend.auth.requests.get',return_value=Mock(status_code=401)):
            with self.assertRaises(HTTPException) as ctx: current_user(HTTPAuthorizationCredentials(scheme='Bearer',credentials='forged'))
            self.assertEqual(ctx.exception.status_code,401)

    def test_privileged_configuration_never_exposed(self):
        with patch('backend.auth.load_dotenv'),patch.dict('os.environ',{'SUPABASE_URL':'https://example.supabase.co','SUPABASE_PUBLISHABLE_KEY':'sb_secret_not_public'},clear=True):
            with self.assertRaises(HTTPException): public_config()


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.q=Mock()
        @contextmanager
        def transaction(): yield self.q
        self.patcher=patch('backend.workflows.transaction',transaction);self.patcher.start();self.addCleanup(self.patcher.stop)
        self.fixture={'lock_at':NOW+timedelta(hours=1),'status':'TIMED'}
        self.body=UserPrediction(home=60,draw=20,away=20)

    def context(self,prediction=None,now=NOW):
        return patch('backend.workflows.locked_context',return_value=(self.fixture,prediction,now))

    def test_submit_and_edit_use_authenticated_id(self):
        for existing in (None,{'official_pick':'H','revealed_at':None}):
            with self.context(existing): workflows.submit(USER,123,self.body)
            self.assertEqual(self.q.execute.call_args.args[1][:2],(USER,123))
            self.assertIn('ON CONFLICT',self.q.execute.call_args.args[0])

    def test_reveal_first_and_edit_after_reveal_blocked(self):
        for state in ({'revealed_at':NOW,'official_pick':None},{'revealed_at':NOW,'official_pick':'H'}):
            with self.context(state),self.assertRaises(HTTPException) as ctx: workflows.submit(USER,123,self.body)
            self.assertEqual(ctx.exception.status_code,409)
        self.q.execute.assert_not_called()

    def test_kickoff_boundary_and_postponed(self):
        with self.context(now=self.fixture['lock_at']),self.assertRaises(HTTPException): workflows.submit(USER,123,self.body)
        self.fixture['status']='POSTPONED'
        with self.context(),self.assertRaises(HTTPException): workflows.submit(USER,123,self.body)

    def test_missing_model_never_forfeits(self):
        self.q.fetchone.return_value=None
        with self.context(),self.assertRaises(HTTPException): workflows.reveal(USER,123)
        self.assertEqual(self.q.execute.call_count,1)
        self.assertTrue(self.q.execute.call_args.args[0].startswith('SELECT'))

    def test_reveal_creates_forfeit_or_locks_existing(self):
        self.q.fetchone.return_value={'match_id':123}
        for state in (None,{'official_pick':'H','revealed_at':None}):
            with self.context(state): self.assertEqual(workflows.reveal(USER,123),{'match_id':123})
            self.assertIn('revealed_at=clock_timestamp()',self.q.execute.call_args.args[0])

    def test_repeat_reveal_is_idempotent(self):
        self.q.fetchone.return_value={'match_id':123}
        with self.context({'revealed_at':NOW}): workflows.reveal(USER,123)
        self.assertEqual(self.q.execute.call_count,1)

    def test_model_get_requires_this_users_reveal(self):
        self.q.fetchone.return_value=None
        with self.assertRaises(HTTPException) as ctx: workflows.read_model(USER,123)
        self.assertEqual(ctx.exception.status_code,403)
        self.assertEqual(self.q.execute.call_args.args[1],(USER,123))

    def test_lock_before_clock_for_concurrent_requests(self):
        self.q.fetchone.side_effect=[self.fixture,None,{'now':NOW}]
        workflows.locked_context(self.q,USER,123)
        sql=[c.args[0] for c in self.q.execute.call_args_list]
        self.assertIn('FOR UPDATE',sql[0]);self.assertIn('clock_timestamp()',sql[-1])

    def test_paired_performance_and_corrected_result(self):
        row=dict(match_id=1,matchweek=9,home_team='Home',away_team='Away',kickoff_at=NOW,home_goals=1,away_goals=0,official_pick='H',home=60,draw=20,away=20,home_win_probability=.5,draw_probability=.3,away_win_probability=.2)
        missing=dict(row,match_id=2,home_win_probability=None)
        result=workflows.score_rows([row,missing])
        self.assertEqual(result['summary']['completed_predictions'],2)
        self.assertEqual(result['summary']['compared_matches'],1)
        self.assertAlmostEqual(result['summary']['model_brier'],.38)
        corrected=workflows.score_rows([dict(row,home_goals=0,away_goals=1)])
        self.assertEqual(corrected['summary']['correct'],0)


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.fixtures=[dict(id=i,status='TIMED',utcDate=(NOW+timedelta(hours=2)).isoformat()) for i in (1,2,3)]
        self.report={'prediction':{'probabilities_percent':{'home_win':50,'draw':25,'away_win':25},'expected_goals':{'home':1.5,'away':1}},'prediction_generated_at_utc':NOW.isoformat(),'selected_fixture':{'kickoff_utc':self.fixtures[0]['utcDate']}}
        self.report['features']={}
        self.generation=Mock(cutoff=NOW,observed_at=NOW-timedelta(seconds=1),snapshot_sha256='a'*64)
        self.generation.predict.return_value=self.report
        self.predict_fixture=self.generation.predict
        decisions={f['id']:{'match_id':f['id'],'matchweek':9,'eligible':True,'reason':'previous_round_complete'} for f in self.fixtures}
        values=[('fetch_snapshot',{'matches':self.fixtures}),('model_version','version'),('get_prediction',None),
                ('prepare_generation',self.generation),('publish_prediction',True),('require_provenance_schema',None),
                ('sync_snapshot',{}),('read_schedule_context',{}),('select_eligibility',decisions),('results_fingerprint','same')]
        for name,value in values:
            p=patch('backend.batch.'+name,return_value=value);setattr(self,name,p.start());self.addCleanup(p.stop)
        self.insert_prediction=self.publish_prediction

    def test_all_missing_not_only_first(self):
        r=run_batch(Mock(),write=True,now=lambda:NOW)
        self.assertEqual(r['counts'],{'inserted':3})
        self.assertEqual(self.fetch_snapshot.call_count,2)

    def test_existing_first_does_not_starve_rest(self):
        self.get_prediction.side_effect=[{'original':True},None,None]
        r=run_batch(Mock(),write=True,now=lambda:NOW)
        self.assertEqual(r['counts'],{'already_stored':1,'inserted':2})
        self.assertEqual(self.predict_fixture.call_count,2)

    def test_dry_run_no_inserts(self):
        r=run_batch(Mock(),now=lambda:NOW)
        self.assertEqual(r['counts'],{'would_insert':3});self.insert_prediction.assert_not_called()

    def test_failure_and_insufficient_history_continue(self):
        self.predict_fixture.side_effect=[PredictionError(422,'insufficient_history','missing'),RuntimeError('secret'),self.report]
        r=run_batch(Mock(),write=True,now=lambda:NOW)
        self.assertEqual(r['counts'],{'unavailable':1,'failed':1,'inserted':1});self.assertNotIn('secret',str(r))

    def test_concurrent_insert_preserves_original(self):
        self.insert_prediction.return_value=False
        self.assertEqual(run_batch(Mock(),write=True,now=lambda:NOW)['counts'],{'already_stored':3})

    def test_rescheduled_or_started_skipped(self):
        self.fetch_snapshot.side_effect=[{'matches':self.fixtures},{'matches':[dict(f,status='IN_PLAY') for f in self.fixtures]}]
        self.assertEqual(run_batch(Mock(),write=True,now=lambda:NOW)['counts'],{'skipped':3});self.insert_prediction.assert_not_called()


class FixtureTests(unittest.TestCase):
    def test_finished_score_and_reschedule_sync(self):
        fixture={'id':1,'homeTeam':{'id':1,'name':'Home'},'awayTeam':{'id':2,'name':'Away'},'utcDate':NOW.isoformat(),'season':{'startDate':'2026-08-01'},'matchday':7,'status':'FINISHED','score':{'fullTime':{'home':2,'away':1}}}
        self.assertEqual(fixture_record(fixture)['home_goals'],2)
        self.assertIsNone(fixture_record(dict(fixture,status='POSTPONED'))['home_goals'])
        with patch('backend.fixtures.get_connection') as connection:
            q=connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
            q.fetchone.return_value={'kickoff_at':NOW-timedelta(days=1),'status':'TIMED'}
            sync_snapshot({'matches':[fixture]})
            sql=' '.join(c.args[0] for c in q.execute.call_args_list)
            self.assertIn('LEAST(fixtures.lock_at',sql);self.assertIn('fixture_changes',sql)
            self.assertNotIn('model_predictions',sql)


class ConcurrentWorkflowTests(unittest.TestCase):
    """Two real threads through workflow code; database locking is an isolated test double.

    SQL constraints/triggers are separately executed by test-database.mjs.
    """
    def run_race(self, operations):
        lock=threading.RLock()
        states={}
        barrier=threading.Barrier(2)
        class Cursor:
            result=None
            def execute(self,sql,args=()):
                if 'FROM public.fixtures' in sql:
                    self.result={'lock_at':NOW+timedelta(hours=1),'status':'TIMED'}
                elif 'FROM public.user_predictions' in sql:
                    self.result=states.get(args[0])
                elif 'clock_timestamp() AS now' in sql:
                    self.result={'now':NOW}
                elif 'FROM public.model_predictions' in sql:
                    self.result={'match_id':123}
                elif 'INSERT INTO public.user_predictions' in sql:
                    uid=args[0]
                    if len(args)==2:
                        states[uid]={**states.get(uid,{}),'revealed_at':NOW}
                    else:
                        states[uid]={'home':args[2],'draw':args[3],'away':args[4],'official_pick':args[5],'revealed_at':None}
                    self.result=states[uid].copy()
                else: raise AssertionError(sql)
            def fetchone(self): return self.result
        @contextmanager
        def transaction():
            with lock: yield Cursor()
        def run(operation):
            barrier.wait()
            try:
                if operation=='reveal': workflows.reveal(USER,123)
                else: workflows.submit(USER,123,UserPrediction(home=60,draw=20,away=20))
                return 200
            except HTTPException as error: return error.status_code
        with patch('backend.workflows.transaction',transaction),ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(run,operation) for operation in operations]
            results=[f.result(timeout=5) for f in futures]
            if 'reveal' in operations:
                with self.assertRaises(HTTPException): workflows.submit(USER,123,UserPrediction(home=50,draw=30,away=20))
        self.assertEqual(len(states),1)
        return results,states[USER]

    def test_simultaneous_submit_reveal_cannot_unlock(self):
        results,state=self.run_race(['submit','reveal'])
        self.assertIsNotNone(state['revealed_at'])
        self.assertEqual(results[1],200)
        self.assertIn(results[0],(200,409))

    def test_two_submissions_leave_one_record(self):
        results,state=self.run_race(['submit','submit'])
        self.assertEqual(results,[200,200]);self.assertEqual(state['official_pick'],'H')

    def test_two_reveals_leave_one_permanent_forfeit(self):
        results,state=self.run_race(['reveal','reveal'])
        self.assertEqual(results,[200,200]);self.assertIsNone(state.get('official_pick'))


if __name__=='__main__': unittest.main()
