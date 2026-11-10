"""Final-result access is authenticated, read-only, and independent of a user's entry."""
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from fastapi import HTTPException
from backend import workflows
from backend.domain import has_final_result

NOW=datetime(2026,11,10,tzinfo=timezone.utc)
USER='00000000-0000-0000-0000-000000000001'

class FinishedModelTests(unittest.TestCase):
    def setUp(self):
        self.q=Mock()
        @contextmanager
        def transaction(): yield self.q
        patcher=patch('backend.workflows.transaction',transaction)
        patcher.start();self.addCleanup(patcher.stop)
        self.final={'status':'FINISHED','home_goals':2,'away_goals':1,'lock_at':NOW-timedelta(hours=2)}
        self.model={'match_id':1,'home_win_probability':.6,'draw_probability':.25,'away_win_probability':.15}

    def test_final_get_without_prediction_or_reveal_is_read_only(self):
        for reveal in (None,NOW-timedelta(hours=3),NOW):
            self.q.reset_mock()
            self.q.fetchone.side_effect=[dict(self.final,revealed_at=reveal),self.model]
            self.assertEqual(workflows.read_model(USER,1),self.model)
            self.assertEqual(self.q.execute.call_args_list[0].args[1],(USER,1))
            self.assertTrue(all(c.args[0].lstrip().startswith('SELECT') for c in self.q.execute.call_args_list))

    def test_nonfinal_and_partial_results_do_not_unlock_get(self):
        cases=[dict(self.final,status=s) for s in ('TIMED','IN_PLAY','PAUSED','POSTPONED','SUSPENDED','CANCELLED','AWARDED')]
        cases += [dict(self.final,home_goals=None),dict(self.final,away_goals=None)]
        for fixture in cases:
            self.q.reset_mock();self.q.fetchone.side_effect=[dict(fixture,revealed_at=None)]
            with self.assertRaises(HTTPException) as error: workflows.read_model(USER,1)
            self.assertEqual(error.exception.status_code,403)
            self.assertEqual(self.q.execute.call_count,1) # No model query at all.

    def test_explicit_reveal_still_allows_prefinal_get(self):
        self.q.fetchone.side_effect=[dict(self.final,status='TIMED',revealed_at=NOW),self.model]
        self.assertEqual(workflows.read_model(USER,1),self.model)

    def test_final_without_model_returns_unavailable(self):
        self.q.fetchone.side_effect=[dict(self.final,revealed_at=None),None]
        with self.assertRaises(HTTPException) as error: workflows.read_model(USER,1)
        self.assertEqual(error.exception.status_code,404)

    def test_final_post_reveal_does_not_create_or_modify_entry(self):
        for prediction in (None,{'official_pick':'H','revealed_at':None},{'official_pick':None,'revealed_at':NOW}):
            self.q.reset_mock();self.q.fetchone.return_value=self.model
            with patch('backend.workflows.locked_context',return_value=(self.final,prediction,NOW)):
                self.assertEqual(workflows.reveal(USER,1),self.model)
            self.assertEqual(self.q.execute.call_count,1)
            self.assertTrue(self.q.execute.call_args.args[0].startswith('SELECT'))

    def test_zero_zero_is_a_final_result(self):
        self.assertTrue(has_final_result(dict(self.final,home_goals=0,away_goals=0)))

    def test_history_carries_fixture_matchweek_without_changing_scores(self):
        row=dict(match_id=1,matchweek=7,home_team='Home',away_team='Away',kickoff_at=NOW,
                 home_goals=1,away_goals=1,official_pick='D',home=50,draw=50,away=0,
                 home_win_probability=.5,draw_probability=.3,away_win_probability=.2)
        self.q.fetchall.return_value=[row]
        result=workflows.performance(USER,2026)
        self.assertIn('f.matchweek',self.q.execute.call_args.args[0])
        self.assertEqual(result['history'][0]['matchweek'],7)
        self.assertTrue(result['history'][0]['user_correct'])
        self.assertEqual(result['history'][0]['user_brier'],.5)
        self.assertAlmostEqual(result['history'][0]['model_brier'],.78)

class FinishedModelEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_both_model_routes_keep_auth_and_result_gates(self):
        from test_prediction_endpoint import get
        from backend.main import app
        from backend.auth import current_user
        q=Mock()
        @contextmanager
        def transaction(): yield q
        for path in ('/api/fixtures/1/model','/predictions/model/1'):
            with patch('backend.workflows.transaction',transaction):
                status,_=await get(path)
                self.assertEqual(status,401)
                q.execute.assert_not_called()
                app.dependency_overrides[current_user]=lambda:{'id':USER}
                try:
                    q.fetchone.side_effect=[{'status':'IN_PLAY','home_goals':2,'away_goals':1,'revealed_at':None}]
                    self.assertEqual((await get(path))[0],403)
                    q.fetchone.side_effect=[{'status':'FINISHED','home_goals':2,'away_goals':1,'revealed_at':None},{'match_id':1}]
                    self.assertEqual(await get(path),(200,{'match_id':1}))
                finally:
                    app.dependency_overrides.clear()
                    q.reset_mock()
