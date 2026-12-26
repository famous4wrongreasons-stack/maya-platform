"""Offline signed receipts and owner-only dialog registration."""
import time
import json
import unittest
import types
from unittest.mock import AsyncMock, patch
from datetime import datetime
import test_club_acceptance as base
base._ensure_test_config()
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import club_api as c
import ad_performance as a
import owner_growth as g

class Site(unittest.IsolatedAsyncioTestCase):
    async def test_receipt(self):
        key=Ed25519PrivateKey.generate()
        stamp=int(time.time())
        make=lambda text:dict(receipt=text,signature=key.sign(text.encode()).hex())
        txt=f's1:503759:direct:332:915:2026-12-19:{stamp}'
        obj=make(txt)
        self.assertIsNone(c._site_receipt(obj,stamp))
        with patch.object(c,'_SITE_VERIFY_KEY',key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)):
            self.assertIsNone(c._site_receipt(obj,stamp+301))
            self.assertIsNone(c._site_receipt(dict(obj,phone=''),stamp))
            self.assertIsNone(c._site_receipt(dict(obj,receipt=txt.replace('915','916')),stamp))
            for bad in ('s2:','s1:99999:vk:', 's1:503759:other:1:1:2026-01-01:'):
                self.assertIsNone(c._site_receipt(make(bad+str(stamp)),stamp))
            for bad in ('2026-11-31','2026-1-11','2026-12-19x'):
                self.assertIsNone(c._site_receipt(make(txt.replace('2026-12-19',bad)),stamp))
            req=types.SimpleNamespace(content_length=205,content_type='application/json',json=AsyncMock(return_value=obj))
            with patch.object(a,'remember_source',return_value=True) as save:
                response=await c._ad_receipt_handler(req)
                self.assertEqual(response.status,200)
                save.assert_called_once_with('direct','915','2026-12-19','332','site')
                save.return_value=False
                self.assertEqual((await c._ad_receipt_handler(req)).status,503)
                req.json.return_value={}
                self.assertEqual((await c._ad_receipt_handler(req)).status,403)
                req.content_length=999
                self.assertEqual((await c._ad_receipt_handler(req)).status,400)
                self.assertEqual(save.call_count,2)
    async def test_owner(self):
        args=dict(operation='ad_inquiry',ad='912',nonce='d'*32,source='vk',confirm=True)
        async def call(role,**changes):
            return await g.handle(dict(args,**changes),dict(role=role,session_token='abc',chat_id=base.OWNER_TG_ID),None,None,lambda:datetime.now(a.ci.TZ),None)
        import master_maya
        with patch.object(master_maya,'is_stas',return_value=False):
            with self.assertRaises(g.Stop):await call('owner')
        with patch.object(master_maya,'is_stas',return_value=True), patch.object(a,'register_inquiry',return_value={'ref':'ok'}) as register:
            for role in ['guest','admin','master']:
                with self.assertRaises(g.Stop):await call(role)
            with self.assertRaises(g.Stop):await call('owner',confirm=False)
            with self.assertRaises(g.Stop):await call('owner',source='direct')
            register.assert_not_called()
            self.assertEqual(await call('owner'),{'ref':'ok'})
            register.assert_called_once()

