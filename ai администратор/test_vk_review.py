"""Offline VK review using real encrypted files and a fake HTTP transport."""
import base64
import errno
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_club_acceptance as base

base._ensure_test_config()
import ad_cabinets as a
import maya_campaigns as m


class TestVKReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name)
        self.runtime = self.vault / 'vk-runtime'
        self.legacy = self.vault / 'vk-session.enc'
        self.session = self.runtime / 'vk-session.enc'
        self.creds = dict(client_id='fixture-app', client_secret='fixture-secret')
        self.now = 1700000000
        self.grants = []
        self.reads = []
        self.responses = {
            a.VK + 'ad_plans.json': {'count': 1, 'items': [
                dict(id=44, name='Test', status='blocked', budget_limit='5000.00')
            ]},
            'https://ads.vk.ru/api/v3/user.json': {'currency': 'RUB'},
            'https://ads.vk.ru/api/v1/urls/': {
                'id': 73, 'url_types': ['vk_group'], 'has_bad_landing': False
            },
            a.VK + 'packages.json': {'items': [
                dict(id=3122, status='active'), dict(id=3127, status='active')
            ]},
        }
        config = SimpleNamespace(PII_ENCRYPTION_KEY=base64.urlsafe_b64encode(b'F' * 32))
        for p in (patch.object(a, 'VAULT', self.vault),
                  patch.object(a.time, 'time', lambda: self.now),
                  patch.dict(sys.modules, config=config),
                  patch.object(a, 'http', side_effect=self.fake_http)):
            p.start()
            self.addCleanup(p.stop)
        a.store_new('vk', self.creds)

    def fake_http(self, method, url, token=None, **kwargs):
        if url == a.VK + 'oauth2/token.json':
            self.assertEqual(method, 'POST')
            n = len(self.grants)
            expected = dict(self.creds, grant_type='client_credentials')
            if n:
                expected.update(grant_type='refresh_token', refresh_token=f'fixture-refresh-{n}')
            self.assertEqual(kwargs['data'], expected)
            self.grants.append(expected['grant_type'])
            return dict(access_token=f'fixture-access-{n+1}',
                        refresh_token=f'fixture-refresh-{n+1}', expires_in=86400)
        self.assertEqual(method, 'GET', 'a review must not write to the ad account')
        self.assertEqual(token, f'fixture-access-{len(self.grants)}')
        if url.endswith('/urls/'):
            self.assertEqual(kwargs['params']['url'], m.COMMUNITY)
        self.reads.append(url)
        return self.responses[url]

    def review(self, objective='message'):
        return m.verify_all(dict(channels=['vk'], objective=objective))

    def test_existing_vault_without_runtime(self):
        self.assertEqual(a.vk_session_path(), self.legacy)
        a.get_token('vk', self.creds, initial=True)
        self.assertTrue(self.legacy.is_file())
        self.assertFalse(self.runtime.exists())
        self.assertEqual(self.review()['vk']['package'], 3127)
        self.assertEqual(self.grants, ['client_credentials'])

    def test_runtime_review_and_refresh(self):
        self.runtime.mkdir(mode=0o700)
        self.assertEqual(a.vk_session_path(), self.session)
        credentials = (self.vault / 'vk.enc').read_bytes()
        a.get_token('vk', self.creds, initial=True)
        self.assertEqual(a.maintain_vk(), 'current')
        self.assertFalse(self.legacy.exists())
        self.assertFalse(self.legacy.with_suffix('.lock').exists())
        for objective, package in [('message', 3127), ('join', 3122)]:
            self.reads.clear()
            self.assertEqual(self.review(objective), {
                'vk': dict(account=a.fingerprint(self.creds), url=73, package=package)
            })
            self.assertCountEqual(self.reads, self.responses.keys())
            self.now += 86400
        self.assertEqual(self.grants, ['client_credentials', 'refresh_token'])
        self.assertEqual(a.maintain_vk(), 'checked')
        self.assertEqual(a.get_token('vk', self.creds), 'fixture-access-3')
        self.assertEqual(self.grants, ['client_credentials', 'refresh_token', 'refresh_token'])
        self.assertEqual((self.vault / 'vk.enc').read_bytes(), credentials)
        self.assertEqual(stat.S_IMODE(self.session.stat().st_mode), 0o600)
        self.assertNotIn(b'fixture-', self.session.read_bytes())

    def test_bad_runtime_never_falls_back_to_legacy(self):
        a.get_token('vk', self.creds, initial=True)
        self.runtime.mkdir(mode=0o700)
        self.runtime.chmod(0o755)
        with self.assertRaisesRegex(a.Failure, '^storage$'):
            a.vk_session_path()
        with self.assertRaisesRegex(a.Failure, '^storage$'):
            a.get_token('vk', self.creds)
        self.assertEqual(self.grants, ['client_credentials'])
        self.runtime.chmod(0o700)
        self.vault.chmod(0o755)
        with self.assertRaisesRegex(a.Failure, '^storage$'):
            a.vk_session_path()

    def test_wrong_runtime_owner(self):
        self.runtime.mkdir(mode=0o700)
        with patch.object(a, 'vault_path', return_value=self.vault / 'vk.enc'), \
                patch.object(a.os, 'geteuid', return_value=os.geteuid()+1):
            with self.assertRaisesRegex(a.Failure, '^storage$'):
                a.vk_session_path()

    def test_runtime_symlink_is_rejected(self):
        target = self.vault / 'other'
        target.mkdir(mode=0o700)
        self.runtime.symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(a.Failure, '^storage$'):
            a.vk_session_path()
        self.assertEqual(list(target.iterdir()), [])

    def test_storage_failure_is_local_and_private(self):
        self.runtime.mkdir(mode=0o700)
        a.get_token('vk', self.creds, initial=True)
        open_file = os.open

        def readonly_lock(path, *args, **kwargs):
            if Path(path) == self.session.with_suffix('.lock'):
                raise OSError(errno.EROFS, 'fixture-secret', str(path))
            return open_file(path, *args, **kwargs)

        with patch.object(a.os, 'open', side_effect=readonly_lock):
            with self.assertRaisesRegex(a.Failure, '^storage$'):
                a.get_token('vk', self.creds)
            with self.assertRaisesRegex(m.Invalid, 'на сервере') as err:
                self.review()
        self.assertNotIn('fixture-', str(err.exception))
        self.assertNotIn(str(self.vault), str(err.exception))
        self.assertEqual(self.reads, [])
        self.assertEqual(self.grants, ['client_credentials'])

    def test_review_rejects_unverified_platform_data(self):
        self.runtime.mkdir(mode=0o700)
        a.get_token('vk', self.creds, initial=True)
        for endpoint, reply in [
            (a.VK + 'ad_plans.json', dict(count=1, items=None)),
            ('https://ads.vk.ru/api/v3/user.json', dict(currency='USD')),
            ('https://ads.vk.ru/api/v1/urls/', dict(id=73, url_types=['other'])),
            (a.VK + 'packages.json', dict(items=[dict(id=3127, status='blocked')])),
        ]:
            with self.subTest(endpoint=endpoint), patch.dict(self.responses, {endpoint: reply}):
                self.reads.clear()
                with self.assertRaises(m.Invalid) as err:
                    self.review()
                self.assertIn(endpoint, self.reads)
                self.assertNotIn('fixture-', str(err.exception))
        self.assertEqual(self.grants, ['client_credentials'])
