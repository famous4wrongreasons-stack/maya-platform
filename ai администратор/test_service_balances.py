import json
import os
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch, AsyncMock, Mock
import test_club_acceptance as fixture


class OwnerBalances(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s=fixture.ClubAcceptanceTestCase()
        await self.s.asyncSetUp()
        self.addAsyncCleanup(self.s.asyncTearDown)
        self.owner=await self.s._login_via_telegram_bot(fixture.OWNER_TG_ID,'QA')
        self.db=self.s.database
        import service_balances as b
        self.b=b
        b._last_try.clear()

    async def ask(self,code=200,token='self',operation='service_balances',**kwargs):
        token=self.owner if token=='self' else token
        data=dict(mode='growth',operation=operation,role='owner',**kwargs)
        r=await self.s.client.post('/api/club/report',headers={'X-Session-Token':token} if token else {},json=data)
        self.assertEqual(r.status,code)
        if code==200:self.assertIn('no-store',r.headers.get('Cache-Control',''))
        return await r.json()

    async def test_acl_read_and_write(self):
        guest=await self.s._login_via_telegram_bot(fixture.GUEST_1_TG_ID,'QA')
        master=await self.s._login_via_telegram_bot(fixture.MASTER_ILYA_TG_ID,'QA')
        self.s.database.add_admin(fixture.GUEST_2_TG_ID)
        admin=await self.s._login_via_telegram_bot(fixture.GUEST_2_TG_ID,'QA')
        with patch.object(self.b,'status') as read,patch.object(self.b,'confirm') as write:
            for op in ('service_balances','service_balance_confirm'):
                for token,code in [(None,401),(guest,403),(master,403),(admin,403)]:
                    await self.ask(code,token,op,service='beget',amount='143.14',previous_at=None)
                with patch('master_maya.is_stas',return_value=False):
                    await self.ask(403,operation=op)
            self.s.proofs[self.owner].pop('finance_grant')
            for op in ('service_balances','service_balance_confirm'):
                await self.ask(423,operation=op)
            read.assert_not_called()
            write.assert_not_called()

    async def test_manual_versions_and_encryption(self):
        initial=await self.ask()
        self.assertEqual([it['id'] for it in initial['balances']['items']],list(self.b.SERVICES))
        self.assertTrue(all(it['amount'] is None for it in initial['balances']['items']))
        post=dict(operation='service_balance_confirm',service='gemini',amount='12345,67',previous_at=None)
        first=(await self.ask(**post))['balances']['items'][2]
        self.assertEqual(first['amount'],'12345.67')
        self.assertEqual(first['currency'],'USD')
        self.assertEqual(first['source'],'manual')
        self.assertFalse(first['stale'])
        stored=self.db.get_setting(self.b._PREFIX+'gemini')
        self.assertTrue(stored)
        self.assertNotIn('12345',stored)
        await self.ask(409,**post)
        post.update(previous_at=first['checked_at'],amount='0')
        second=(await self.ask(**post))['balances']['items'][2]
        self.assertEqual(second['amount'],'0.00')
        self.assertGreater(second['checked_at'],first['checked_at'])
        await self.ask(409,**post)
        self.assertFalse(self.s.sent_admin_messages or self.s.send_push.await_count)

    async def test_manual_validation(self):
        for val in [None,'-1.234','100000000','3e4','NaN','1 204','',True,3,[],{}]:
            await self.ask(400,operation='service_balance_confirm',service='beget',amount=val,previous_at=None)
        for service in ['unknown','../conf',None,{}]:
            await self.ask(400,operation='service_balance_confirm',service=service,amount='2.33',previous_at=None)
        await self.ask(400,operation='service_balance_confirm',service='timeweb',amount='1')
        result=await self.ask(operation='service_balance_confirm',service='timeweb',amount='-0,21',previous_at=None)
        self.assertEqual(result['balances']['items'][1]['amount'],'-0.21')

    async def test_cached_and_failure(self):
        await self.ask(operation='service_balance_confirm',service='beget',amount='33',previous_at=None)
        async def provider(name):
            if name=='beget':raise RuntimeError('must not leak')
            return 15.369
        with patch.object(self.b,'_configured',side_effect=lambda name:name!='gemini'),patch.object(self.b,'_fetch',side_effect=provider) as fn:
            answer=await self.ask()
            self.assertNotIn('must not leak',json.dumps(answer))
            x,y,z=answer['balances']['items']
            self.assertEqual((x['amount'],x['warning'],x['stale']),('33.00',True,True))
            self.assertEqual((y['amount'],y['source']),('15.37','api'))
            self.assertFalse(x['editable'])
            self.assertFalse(y['editable'])
            self.assertTrue(z['editable'])
            self.assertIsNone(z['amount'])
            await self.ask()
            self.assertEqual(fn.await_count,2)
            await self.ask(409,operation='service_balance_confirm',service='timeweb',amount='2',previous_at=y['checked_at'])

    async def test_providers_only_finances(self):
        with patch.dict(os.environ,{'BEGET_BALANCE_LOGIN':'qa','BEGET_BALANCE_API_PASSWORD':'test-only','TIMEWEB_FINANCE_TOKEN':'fake'}),patch('httpx.AsyncClient') as http:
            client=http.return_value.__aenter__.return_value
            response=Mock()
            response.json.return_value={'finances':{'balance':'64.38','currency':'RUB','autopay_card_info':'sensitive'}}
            client.get=AsyncMock(return_value=response)
            account=Mock()
            account.json.return_value={'status':'success','answer':{'status':'success','result':{'user_balance':'13.0','user_email':'sensitive'}}}
            client.post=AsyncMock(return_value=account)
            val=await self.ask(url='https://example.invalid/')
            self.assertNotIn('sensitive',json.dumps(val))
            self.assertEqual([it['amount'] for it in val['balances']['items']],['13.00','64.38',None])
            self.assertEqual(client.get.call_args.args[0],'https://api.timeweb.cloud/api/v1/account/finances')
            self.assertEqual(client.post.call_args.args[0],'https://api.beget.com/api/user/getAccountInfo')
            response.json.return_value={'finances':{'balance':40,'currency':'USD'}}
            with self.assertRaises(ValueError):await self.b._fetch('timeweb')

    async def test_usage_not_balance(self):
        for f,m,cost in [('maya_dialogue','gemini-helium',2.5),('maya_client','gemini-helium',1.4),('maya_dialogue','deepseek-v4-pro',55),('not_maya','gemini-helium',3)]:
            self.db.log_ai_usage(feature=f,model=m,input_tokens=12,output_tokens=1,cache_read_tokens=0,cache_write_tokens=0,cost_usd=cost)
        val=await self.ask()
        self.assertIsNone(val['balances']['items'][2]['amount'])
        self.assertEqual(val['balances']['maya_month_usd'],'3.90')

    async def test_stale(self):
        with self.db._db() as c:
            self.b._put(c,'beget','3.00',1000,'manual')
        val=await self.ask()
        self.assertTrue(val['balances']['items'][0]['stale'])

    async def test_source_tampering(self):
        result=await self.ask(operation='service_balance_confirm',service='beget',
                              amount='12,91',previous_at=None,source='api',checked_at=1,currency='USD')
        item=result['balances']['items'][0]
        self.assertEqual((item['source'],item['currency'],item['amount']),('manual','RUB','12.91'))
        self.assertGreater(item['checked_at'],1)
