"""Past campaigns are visible only to the owner. Old tickets can never launch."""
import asyncio
import json
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import test_club_acceptance as base

base._ensure_test_config()
import maya_campaigns as m
import pii_crypto


class PastCampaigns(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ident = dict(role='owner', chat_id=8, session_token='test')
        self.owner = m.metrics.digest('owner/8')
        for item in (patch.object(m.db, 'DB_PATH', temp.name+'/history.sqlite'),
                     patch.object(m.ads, 'http', side_effect=AssertionError('provider call')),
                     patch.dict(sys.modules, master_maya=SimpleNamespace(is_stas=lambda x: x==8))):
            item.start()
            self.addCleanup(item.stop)

    def call(self, operation='campaign_history', ident=None):
        return asyncio.run(m.handle(dict(operation=operation, job='a'*32, revision='legacy',
                                         amount=100, confirm=True), ident or self.ident, time.time))

    def insert(self, job, owner=None, state='done', age=0):
        stamp = int(time.time()) - age
        record = dict(plan={'title': 'Тест'}, accounts={'hidden': 'private'})
        progress = {'vk': {'state': 'working' if state=='working' else 'submitted'}}
        with m.db._db() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS maya_ad_launches(
                job TEXT PRIMARY KEY, owner TEXT, binding TEXT, created INTEGER, accepted INTEGER,
                state TEXT, revision TEXT, content TEXT, progress TEXT)""")
            c.execute("INSERT INTO maya_ad_launches VALUES(?,?,?,?,?,?,?,?,?)",
                      (job, owner or self.owner, 'test', stamp, None if state=='review' else stamp,
                       state, 'legacy', pii_crypto.encrypt(json.dumps(record)), pii_crypto.encrypt(json.dumps(progress))))

    def test_empty_history_does_not_create_campaign_table(self):
        self.assertEqual(self.call(), dict(readOnly=True, items=[]))
        with m.db._db() as c:
            self.assertFalse(c.execute("SELECT name FROM sqlite_master WHERE name='maya_ad_launches'").fetchone())

    def test_owner_view_omits_review_private_and_old(self):
        self.insert('one')
        self.insert('other', owner='someone')
        self.insert('expired', age=181*86400)
        self.insert('draft', state='review')
        result = self.call()
        item, = result['items']
        self.assertEqual(item['job'], 'one')
        self.assertNotIn('private', str(item))
        self.assertNotIn('revision', item)
        m.ads.http.assert_not_called()

    def test_unfinished_not_retried(self):
        self.insert('abandoned', state='working', age=600)
        item, = self.call()['items']
        self.assertEqual(item['progress']['vk']['state'], 'uncertain')
        m.ads.http.assert_not_called()

    def test_past_authorizations_cannot_be_redeemed(self):
        self.insert('a'*32, state='review')
        for op in ('plan','review','launch','cancel','limit','create','pause','resume'):
            with self.subTest(op=op), self.assertRaisesRegex(m.Invalid,'просмотр'):
                self.call('campaign_'+op)
        with m.db._db() as c:
            self.assertEqual(c.execute("SELECT state FROM maya_ad_launches").fetchone()[0], 'review')
        m.ads.http.assert_not_called()

    def test_no_owner_impersonation(self):
        for role, uid, session in [('guest',8,'x'), ('master',8,'x'), ('admin',8,'x'), ('owner',3,'x'), ('owner',8,'')]:
            ident=dict(role=role,chat_id=uid,session_token=session)
            for op in ('campaign_history','campaign_launch'):
                with self.subTest(role=role, op=op), self.assertRaisesRegex(m.Invalid,'Нет доступа'):
                    self.call(op, ident)

    def test_no_provider_write_workers(self):
        for name in ('publish','publish_vk','publish_direct','vk_post','ycall','yaction',
                     'claim','ticket','review','apply_limit','limit_review','proposal'):
            self.assertFalse(hasattr(m, name))
        self.assertFalse(hasattr(m.ads, 'change'))
