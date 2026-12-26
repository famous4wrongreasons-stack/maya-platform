"""Offline-only account, protected storage, owner access and no-send checks."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch, MagicMock

from cryptography.fernet import Fernet
import test_club_acceptance as fixture
import chatpush_status as cp


SAMPLE = b'test-only-dummy-credential'
OK = {'state':'checked', 'whatsapp':'connected', 'telegram':'connected'}
ACCOUNT = {'account':{'whatsapp_session':1, 'tdlib_session':'3', 'access_token':SAMPLE.decode(),
                      'phone':'sensitive', 'email':'private'}, 'meta':{'code':200, 'status':'success'}}


class Account(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.path = Path(base.name) / 'account.enc'
        self.replace = patch.object(cp, 'VAULT', self.path)
        self.replace.start()
        self.addCleanup(self.replace.stop)
        cfg = types.ModuleType('config')
        cfg.PII_ENCRYPTION_KEY = Fernet.generate_key()
        modules = patch.dict(sys.modules, config=cfg)
        modules.start()
        self.addCleanup(modules.stop)
        cp._last = None
        cp._lock = asyncio.Lock()

    def test_channel_states(self):
        self.assertEqual(cp._parse(ACCOUNT),OK)
        for i in range(6):
            r = cp._parse({'data':{'account':{'tdlib_session':i, 'whatsapp_session':'0'}}})
            self.assertEqual(r['telegram'],'connected' if i == 3 else 'disconnected')
            self.assertEqual(r['whatsapp'],'disconnected')
        self.assertEqual(cp._parse({'account':{'whatsapp_session':'1'}})['telegram'],'unknown')
        self.assertEqual(cp._parse({'account':{'tdlib_session':3, 'whatsapp_session':True}})['whatsapp'],'unknown')

    def test_unknown_is_not_success(self):
        for data in ({}, [], {**ACCOUNT,'success':False}, {**ACCOUNT,'error':'private'},
                     {**ACCOUNT,'meta':{'status':'error'}}, {'account':{'tdlib_session':20}},
                     {'account':{'tdlib_session':True,'whatsapp_session':1.0}}):
            self.assertEqual(cp._parse(data), {'state':'unexpected'})

    async def test_method_host_no_redirect_and_filtered_output(self):
        async def parts(_):
            yield json.dumps(ACCOUNT).encode()
        client = MagicMock()
        http = types.SimpleNamespace(ClientSession=client, ClientTimeout=MagicMock(), DummyCookieJar=MagicMock())
        with patch.dict(sys.modules, aiohttp=http):
            session = client.return_value.__aenter__.return_value = MagicMock()
            reply = session.get.return_value.__aenter__.return_value = MagicMock()
            reply.status = 200
            reply.content.iter_chunked = parts
            self.assertEqual(await cp._account(SAMPLE.decode()),OK)
            self.assertFalse(client.call_args.kwargs['trust_env'])
            session.get.assert_called_once()
            call = session.get.call_args
            self.assertEqual(call.args,('https://api.chatpush.ru/api/v1/account',))
            self.assertFalse(call.kwargs['allow_redirects'])
            self.assertIs(call.kwargs['ssl'], True)
            self.assertEqual(call.kwargs['headers']['Authorization'],'Bearer '+SAMPLE.decode())
            session.post.assert_not_called()
            for code,state in [(401,'rejected'),(403,'forbidden'),(429,'limited'),(302,'unavailable'),(500,'unavailable')]:
                reply.status = code
                self.assertEqual(await cp._account(SAMPLE.decode()),dict(state=state))
            reply.status = 200
            async def big(_):
                yield b' '*(cp.MAX_BODY+1)
            reply.content.iter_chunked = big
            self.assertEqual(await cp._account(SAMPLE.decode()),dict(state='unexpected'))
            session.get.side_effect = TimeoutError(SAMPLE.decode())
            self.assertEqual(await cp._account(SAMPLE.decode()),dict(state='unavailable'))

    async def test_bad_input_never_stored(self):
        with patch.object(cp,'_account',return_value={'state':'rejected'}) as get:
            for bad in (b'', b'x\nA: x', b'x y', b'x'*4097, b'\0', b'\x80'):
                self.assertEqual((await cp.connect(bad))['state'],'invalid')
            self.assertEqual(await cp.status(), {'state':'missing'})
            get.assert_not_called()
            self.assertEqual((await cp.connect(SAMPLE))['state'],'rejected')
            self.assertFalse(self.path.exists())

    async def test_encrypted_and_no_overwrite(self):
        with patch.object(cp,'_account',return_value=OK.copy()) as get:
            self.assertEqual(await cp.connect(SAMPLE),OK)
            blob = self.path.read_bytes()
            self.assertNotIn(SAMPLE,blob)
            self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
            self.assertEqual(cp._load(),SAMPLE.decode())
            self.assertEqual(await cp.connect(SAMPLE),OK)
            self.assertEqual((await cp.connect(b'other'))['state'],'exists')
            self.assertEqual(self.path.read_bytes(),blob)
            get.reset_mock()
            x, y = await asyncio.gather(cp.status(),cp.status())
            self.assertEqual(x, y)
            self.assertEqual(x['state'],'checked')
            get.assert_awaited_once()
            self.path.chmod(0o644)
            self.assertEqual(await cp.status(), {'state':'storage'})
            self.path.chmod(0o600)
            self.path.write_bytes(b'corrupt')
            self.assertEqual(await cp.status(), {'state':'storage'})

    async def test_insecure_directory_or_symlink(self):
        with patch.object(cp,'_account',return_value=OK.copy()):
            self.path.parent.chmod(0o755)
            with self.assertRaises(ValueError):
                await cp.connect(SAMPLE)
            self.assertFalse(self.path.exists())
            self.path.parent.chmod(0o700)
            self.path.symlink_to(self.path.parent/'no')
            self.assertEqual(await cp.status(), {'state':'storage'})


class Owner(unittest.IsolatedAsyncioTestCase):
    async def test_authorized_status_only(self):
        s = fixture.ClubAcceptanceTestCase()
        await s.asyncSetUp()
        self.addAsyncCleanup(s.asyncTearDown)
        owner = await s._login_via_telegram_bot(fixture.OWNER_TG_ID,'QA')
        guest = await s._login_via_telegram_bot(fixture.GUEST_1_TG_ID,'QA')
        master = await s._login_via_telegram_bot(fixture.MASTER_ILYA_TG_ID,'QA')
        s.database.add_admin(fixture.GUEST_2_TG_ID)
        admin = await s._login_via_telegram_bot(fixture.GUEST_2_TG_ID,'QA')
        async def ask(token, code, **extra):
            data = dict(mode='growth',operation='chatpush_status',role='owner')
            data.update(extra)
            r = await s.client.post('/api/club/report',headers={'X-Session-Token':token} if token else {},json=data)
            self.assertEqual(r.status,code)
            return await r.json()
        with patch.object(cp,'status',return_value=OK) as check, patch.object(cp,'connect') as connect:
            for token, code in [(None,401),(guest,403),(master,403),(admin,403)]:
                await ask(token,code)
            with patch('master_maya.is_stas',return_value=False):
                await ask(owner,403)
            check.assert_not_called()
            result = await ask(owner,200,phone='example',url='https://example.test/')
            self.assertEqual(result['chatpush'],OK)
            for channel in ('sms','telegram','whatsapp','tdlib'):
                await ask(owner,400,operation='send',confirm=True,channel=channel)
            await ask(owner,400,operation='connect',confirm=True)
            s.proofs[owner].pop('finance_grant')
            await ask(owner,423)
            check.assert_awaited_once_with()
            connect.assert_not_called()
            self.assertFalse(s.sent_admin_messages or s.send_push.await_count)
