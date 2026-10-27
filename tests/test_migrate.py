import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from backend import migrate


class MigrationPreservationTests(unittest.TestCase):
    def run_case(self, changed=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'migrations').mkdir()
            (root/'migrations'/'002_test.sql').write_text('SELECT 1;')
            with patch.object(migrate, 'ROOT', root), patch('sys.argv', ['migrate', '--apply']), \
                    patch.object(migrate, 'get_connection') as factory:
                context = factory.return_value
                q = context.__enter__.return_value.cursor.return_value.__enter__.return_value
                q.fetchone.side_effect = [('model_predictions', 'schema_migrations'), ('user_predictions',)]
                models = [(1, 'original')]
                users = [('user', 1, 'original')]
                q.fetchall.side_effect = [models, users, [],
                    [(1, 'changed')] if changed == 'model' else models,
                    [('user', 1, 'changed')] if changed == 'user' else users]
                result = migrate.main()
                sql = [call.args[0] for call in q.execute.call_args_list]
                self.assertLess(sql.index('LOCK TABLE public.user_predictions IN SHARE MODE'),
                                sql.index('SELECT * FROM public.user_predictions ORDER BY user_id,match_id'))
                self.assertIs(context.__exit__.call_args.args[0], ValueError if changed else None)
                return result

    def test_unchanged_records_commit(self):
        self.assertEqual(self.run_case(), 0)

    def test_changed_user_record_rolls_back(self):
        self.assertEqual(self.run_case('user'), 1)

    def test_changed_model_record_rolls_back(self):
        self.assertEqual(self.run_case('model'), 1)
