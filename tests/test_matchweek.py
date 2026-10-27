import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import pandas as pd
import psycopg
from backend.matchweek import select_eligibility
from backend.feature_engineering import CompletedMatch, FEATURE_COLUMNS
from backend.generation import GenerationContext, results_fingerprint
from backend.prediction_service import PredictionError
from backend.prediction_repository import publish_prediction, PredictionStorageError
from backend.history_archive import verify_or_restore, manifest
from test_prediction_repository import record
import test_mvp
NOW = test_mvp.NOW


def round_rows(week, kickoff, status='TIMED'):
    return [{'id':week*100+i,'matchday':week,'status':status,'utcDate':kickoff.isoformat(),
             'homeTeam':{'id':i*2+1},'awayTeam':{'id':i*2+2},
             'score':{'fullTime':{'home':1 if status=='FINISHED' else None,'away':0 if status=='FINISHED' else None}}}
            for i in range(10)]


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,10,27,12,tzinfo=timezone.utc)
        self.old=round_rows(8,self.now-timedelta(days=2),'FINISHED')
        self.new=round_rows(9,self.now+timedelta(days=4))

    def decisions(self,now=None,context=None):
        return select_eligibility(self.old+self.new,now or self.now,context=context)

    def test_complete_round_releases_all_ten_days_early(self):
        d=self.decisions();self.assertEqual(sum(v['eligible'] for v in d.values()),10)
        self.assertEqual(d[900]['reason'],'previous_round_complete')

    def test_monday_finish_waits_for_actual_finished_status(self):
        monday=datetime(2026,10,26,21,tzinfo=timezone.utc)
        self.old[-1].update(status='IN_PLAY',utcDate=(monday-timedelta(hours=1)).isoformat())
        self.assertFalse(self.decisions(monday)[900]['eligible'])
        self.old[-1]['status']='FINISHED'
        self.assertTrue(self.decisions(monday+timedelta(hours=1))[900]['eligible'])

    def test_postponed_does_not_block(self):
        self.old[0]['status']='POSTPONED'
        self.assertTrue(self.decisions()[900]['eligible'])

    def test_known_reschedule_is_separate_and_uses_actual_kickoff(self):
        self.old[0].update(status='TIMED',utcDate=(self.now+timedelta(days=14)).isoformat())
        ctx={800:{'deferred':True,'original_matchweek':8}}
        d=self.decisions(context=ctx)
        self.assertTrue(d[900]['eligible']);self.assertFalse(d[800]['eligible'])
        self.old[0]['utcDate']=(self.now+timedelta(hours=30)).isoformat()
        d=self.decisions(context=ctx);self.assertTrue(d[800]['eligible']);self.assertEqual(d[800]['reason'],'deferred_fixture_due')

    def test_new_postponement_history_detected_before_sync(self):
        self.old[0].update(status='TIMED',utcDate=(self.now+timedelta(days=20)).isoformat())
        self.assertTrue(self.decisions(context={800:{'status':'POSTPONED'}})[900]['eligible'])

    def test_large_observed_move_detected_before_sync(self):
        old_time=self.old[0]['utcDate']
        self.old[0].update(status='TIMED',utcDate=(self.now+timedelta(days=20)).isoformat())
        self.assertTrue(self.decisions(context={800:{'kickoff_at':old_time}})[900]['eligible'])

    def test_exceptional_fallback_only_within_48_hours(self):
        self.old[0].update(status='SUSPENDED')
        self.assertFalse(self.decisions()[901]['eligible'])
        near=self.now+timedelta(days=2)
        d=self.decisions(near)
        self.assertTrue(d[901]['eligible']);self.assertEqual(d[901]['reason'],'exceptional_48h_fallback')
        self.assertFalse(d[900]['eligible']);self.assertEqual(d[900]['reason'],'team_result_overdue')

    def test_normal_future_or_in_play_game_does_not_trigger_fallback(self):
        near=self.now+timedelta(days=2)
        for status,delta in [('TIMED',timedelta(hours=5)),('IN_PLAY',-timedelta(hours=1))]:
            self.old[0].update(status=status,utcDate=(near+delta).isoformat())
            self.assertFalse(self.decisions(near)[901]['eligible'])

    def test_unobserved_late_reschedule_uses_fallback_not_guessed_completion(self):
        self.old[0].update(status='TIMED',utcDate=(self.now+timedelta(days=14)).isoformat())
        self.assertFalse(self.decisions()[901]['eligible'])
        self.assertTrue(self.decisions(self.now+timedelta(days=2))[901]['eligible'])

    def test_midweek_and_catchup_only_remaining_future_fixtures(self):
        catchup=self.now+timedelta(days=5)
        self.new[0].update(status='FINISHED')
        for m in self.new[1:]: m['utcDate']=(catchup+timedelta(hours=8)).isoformat()
        d=self.decisions(catchup)
        self.assertFalse(d[900]['eligible']);self.assertTrue(d[901]['eligible'])

    def test_exact_kickoff_never_eligible(self):
        self.assertFalse(self.decisions(self.now+timedelta(days=4))[900]['eligible'])

    def test_incomplete_round_rejected_and_missing_previous_blocks(self):
        with self.assertRaises(ValueError):select_eligibility(self.old[:-1]+self.new,self.now)
        self.assertFalse(select_eligibility(self.new,self.now)[900]['eligible'])

    def test_original_round_preserved_if_provider_relabels(self):
        self.old[0]['matchday']=9
        self.assertTrue(self.decisions(context={800:{'original_matchweek':8}})[900]['eligible'])

    def test_season_opener_not_published_months_early(self):
        rows=round_rows(1,self.now+timedelta(days=20))
        self.assertFalse(select_eligibility(rows,self.now)[100]['eligible'])
        self.assertTrue(select_eligibility(rows,self.now+timedelta(days=14))[100]['eligible'])


class CoventryAndCutoffTests(unittest.TestCase):
    def test_original_training_four_vs_five_and_dropna(self):
        tree=ast.parse(Path('ml/prepare_data.py').read_text())
        ns={};exec(compile(ast.Module([n for n in tree.body if isinstance(n,ast.FunctionDef)],type_ignores=[]),'original_functions','exec'),ns)
        frame=pd.DataFrame([dict(HomeTeam='Coventry',AwayTeam='Opponent',Date=pd.Timestamp('2026-08-01')+pd.Timedelta(days=i*7),FTR='H') for i in range(5)])
        self.assertIsNone(ns['get_last_5_home_points'](frame.iloc[:4],'Coventry',pd.Timestamp('2026-10-27')))
        self.assertEqual(ns['get_last_5_home_points'](frame,'Coventry',pd.Timestamp('2026-10-27')),15)
        source=Path('ml/train_poisson_simple.py').read_text()
        self.assertIn('df.dropna(subset=feature_columns)',source)
        self.assertNotIn('SimpleImputer',source)

    def context(self,rows):
        models=[Mock(feature_names_in_=list(FEATURE_COLUMNS),predict=Mock(return_value=[1.5])) for _ in range(2)]
        return GenerationContext(tuple(rows),*models,list(FEATURE_COLUMNS),NOW,NOW-timedelta(seconds=1),'a'*64)

    def rows(self,count=5):
        return [CompletedMatch(i,NOW-timedelta(days=20-i),NOW-timedelta(days=19-i),1,2,2,0) for i in range(count)]

    def fixture(self):return dict(id=100,utcDate=(NOW+timedelta(days=4)).isoformat(),status='TIMED',homeTeam={'id':1},awayTeam={'id':2})

    def test_four_matches_rejected_without_imputation(self):
        with self.assertRaises(PredictionError) as ctx:self.context(self.rows(4)).predict(self.fixture(),lambda:NOW)
        self.assertIn('HomeLast5HomePoints',ctx.exception.report['missing_features'])

    def test_frozen_cutoff_excludes_future_and_unavailable_results(self):
        original=self.context(self.rows()).predict(self.fixture(),lambda:NOW)
        late=CompletedMatch(90,NOW-timedelta(days=1),NOW+timedelta(hours=1),1,2,0,9)
        future=CompletedMatch(100,NOW+timedelta(days=4),NOW+timedelta(days=4,hours=3),1,2,0,9)
        actual=self.context(self.rows()+[late,future]).predict(self.fixture(),lambda:NOW)
        self.assertEqual(actual['features'],original['features'])
        self.assertEqual(actual['features']['HomeLast5HomePoints'],15)

    def test_crossing_kickoff_during_inference_discards(self):
        clock=Mock(side_effect=[NOW,NOW+timedelta(days=4)])
        with self.assertRaises(PredictionError):self.context(self.rows()).predict(self.fixture(),clock)

    def test_results_fingerprint_detects_corrections(self):
        p={'matches':round_rows(8,NOW,'FINISHED')}
        old=results_fingerprint(p);p['matches'][0]['score']['fullTime']['home']=3
        self.assertNotEqual(old,results_fingerprint(p))


class ProvenanceTests(unittest.TestCase):
    def metadata(self,r):
        return dict(data_cutoff_at=r['generated_at']-timedelta(seconds=1),snapshot_observed_at=r['generated_at']-timedelta(seconds=2),
                    snapshot_sha256='a'*64,features=dict.fromkeys(FEATURE_COLUMNS,1),release_reason='previous_round_complete')

    def test_conflict_does_not_add_metadata_to_original(self):
        with patch('backend.prediction_repository.get_connection') as factory:
            q=factory.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
            q.fetchone.return_value=None;r=record()
            self.assertFalse(publish_prediction(r,self.metadata(r)));self.assertEqual(q.execute.call_count,1)

    def test_metadata_failure_rolls_back_prediction(self):
        with patch('backend.prediction_repository.get_connection') as factory:
            connection=factory.return_value.__enter__.return_value
            q=connection.cursor.return_value.__enter__.return_value
            q.fetchone.return_value=(1,);q.execute.side_effect=[None,psycopg.ProgrammingError('fake secret')]
            r=record()
            with self.assertRaises(PredictionStorageError):publish_prediction(r,self.metadata(r))
            self.assertIs(factory.return_value.__exit__.call_args.args[0],psycopg.ProgrammingError)

    def test_bad_cutoff_rejected_before_connection(self):
        r=record();meta=self.metadata(r);meta['data_cutoff_at']=r['generated_at']+timedelta(days=1)
        with patch('backend.prediction_repository.get_connection') as factory,self.assertRaises(ValueError):publish_prediction(r,meta)
        factory.assert_not_called()


class ArchiveTests(unittest.TestCase):
    def test_restore_exact_bytes_and_refuse_modified_existing(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(verify_or_restore(restore=True,root=directory),12)
            self.assertEqual(verify_or_restore(restore=True,root=directory),12)
            target=Path(directory)/next(iter(manifest()))
            target.write_text('changed')
            with self.assertRaises(ValueError):verify_or_restore(restore=True,root=directory)
            self.assertEqual(target.read_text(),'changed')


class NewBatchTests(unittest.TestCase):
    setUp = test_mvp.BatchTests.setUp
    def test_write_requires_migration_before_any_request(self):
        from backend.batch import run_batch
        self.require_provenance_schema.side_effect=PredictionStorageError('migration required')
        with self.assertRaises(PredictionStorageError):run_batch(Mock(),write=True,now=lambda:NOW)
        self.fetch_snapshot.assert_not_called();self.sync_snapshot.assert_not_called()

    def test_dry_run_never_syncs(self):
        from backend.batch import run_batch
        run_batch(Mock(),now=lambda:NOW)
        self.sync_snapshot.assert_not_called();self.require_provenance_schema.assert_not_called()

    def test_new_completed_result_between_snapshots_aborts_publication(self):
        from backend.batch import run_batch
        self.results_fingerprint.side_effect=['new','old']
        result=run_batch(Mock(),write=True,now=lambda:NOW)
        self.assertEqual(result['counts'],{'failed':3});self.publish_prediction.assert_not_called()

    def test_repeated_run_skips_all_stored_predictions(self):
        from backend.batch import run_batch
        run_batch(Mock(),write=True,now=lambda:NOW)
        self.get_prediction.return_value={'existing':True}
        self.predict_fixture.reset_mock();self.publish_prediction.reset_mock()
        result=run_batch(Mock(),write=True,now=lambda:NOW)
        self.assertEqual(result['counts'],{'already_stored':3})
        self.predict_fixture.assert_not_called();self.publish_prediction.assert_not_called()
