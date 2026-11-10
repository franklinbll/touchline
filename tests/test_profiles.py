import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch
from pydantic import ValidationError
from backend.api import router
from backend.auth import current_user
from backend.profiles import ProfileUpdate, read_profile, save_profile

USER = '12345678-1234-1234-1234-123456789012'

class ProfileTests(unittest.TestCase):
    def test_validation(self):
        for value in (None, '', '   '):
            self.assertIsNone(ProfileUpdate(display_name=value).display_name)
        self.assertEqual(ProfileUpdate(display_name='  José ⚽  ').display_name, 'José ⚽')
        self.assertEqual(len(ProfileUpdate(display_name='x'*50).display_name), 50)
        for value in ('x'*51, 'bad\nname', 'bad\x00name', 'hidden\u202ename', 42):
            with self.assertRaises(ValidationError): ProfileUpdate(display_name=value)
        with self.assertRaises(ValidationError): ProfileUpdate(display_name='Name', user_id='other')

    def test_storage_and_missing_profile(self):
        q = Mock()
        @contextmanager
        def transaction(): yield q
        with patch('backend.profiles.transaction', transaction):
            q.fetchone.return_value = None
            self.assertEqual(read_profile(USER), {'user_id':USER,'display_name':None})
            self.assertEqual(q.execute.call_args.args[1], (USER,))
            save_profile(USER, ProfileUpdate(display_name='Name'))
            self.assertEqual(q.execute.call_args.args[1], (USER,'Name'))
            self.assertIn('ON CONFLICT(user_id)', q.execute.call_args.args[0])

    def test_api_authorization(self):
        from fastapi import HTTPException
        from backend.api import profile, update_profile
        with self.assertRaises(HTTPException) as error: current_user(None)
        self.assertEqual(error.exception.status_code,401)
        for route in router.routes:
            if route.path == '/api/profile':
                self.assertTrue(any(d.call is current_user for d in route.dependant.dependencies))
        with patch('backend.api.save_profile', return_value={'user_id':USER,'display_name':'Name'}) as save:
            update_profile(ProfileUpdate(display_name='Name'),user={'id':USER})
            self.assertEqual(save.call_args.args[0],USER)
        with patch('backend.api.read_profile',return_value={'user_id':USER,'display_name':None}) as read:
            profile(user={'id':USER})
            read.assert_called_once_with(USER)
