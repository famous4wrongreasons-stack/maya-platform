"""No YCLIENTS mutations outside an isolated synthetic guest fixture."""
import unittest
from datetime import timedelta
from unittest.mock import patch,AsyncMock
import test_club_acceptance as f
from test_owner_growth import audience_fixture

class Offers(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        s=self.s=f.ClubAcceptanceTestCase()
        await s.asyncSetUp()
        self.addAsyncCleanup(s.asyncTearDown)
        self.owner=await s._login_via_telegram_bot(f.OWNER_TG_ID,'QA')
        self.guest=await audience_fixture(s)
        self.master=await s._login_via_telegram_bot(f.MASTER_ILYA_TG_ID,'QA')
        s.database.add_admin(f.GUEST_2_TG_ID)
        self.admin=await s._login_via_telegram_bot(f.GUEST_2_TG_ID,'QA')
        import maya_offers as mo
        self.m=mo
        s.yc.get_client=lambda cid:dict(s.yc.clients[cid],client_agreements=dict(
            client_id=cid,company_id=503759,salon_id=503759,is_personal_data_processing_allowed=True,is_newsletter_allowed=True))
        self.now=s.current_now

    async def post(self,user,route='report',status=200,**data):
        if route=='report':data['mode']='growth'
        r=await self.s.client.post('/api/club/'+route,headers={'X-Session-Token':user} if user else {},json=data)
        js=await r.json()
        self.assertEqual(r.status,status,js.get('message'))
        return js

    async def invite(self,book=True):
        item,=(await self.post(self.owner))['choices']
        await self.post(self.owner,operation='send',channel='app',token=item['token'],confirm=True)
        view=await self.post(self.guest,'me')
        code=view['visit_offer']['code']
        self.assertRegex(code,'^MI-[A-F0-9]{32}$')
        self.assertNotIn(item['token'],code)
        if book:
            await self.post(self.guest,'card',mode='invitation',reply='open',token=item['token'])
            bid=await self.post(self.guest,'book',staff_id=1460233,date='2027-01-05',time='10:00',
                service_ids=[self.s.yc.services_by_staff[1460233][0]['id']],invitation=item['token'],request_id='growth_book_test')
            self.rec=self.s.yc.records[bid['record_id']]
            active=(await self.post(self.guest,'me'))['visit_offer']
            self.assertTrue(active['booked'])
            self.assertEqual(code,active['code'])
        return code,item

    async def test_visit(self):
        code,item=await self.invite()
        for user,status in [(None,401),(self.guest,403),(self.master,403)]:
            await self.post(user,'cert',status,mode='gift_offer_lookup',code=code)
        r=(await self.post(self.admin,'cert',mode='gift_offer_lookup',code=code))['offer_pass']
        self.assertEqual(r['text'],item['text'])
        self.assertNotIn('7999111',str(r))
        self.assertFalse(r['today'])
        self.s.current_now=self.m.gr.slot_time(item['slot'])
        ident=dict(role='admin',chat_id=f.GUEST_2_TG_ID,session_token=self.admin)
        req=dict(mode='gift_offer_confirm',code=code,visit=self.rec['id'],confirm=True)
        scan=lambda:self.m.scan(self.s.yc,ident,req,self.s.current_now)
        with patch.dict(self.rec,staff_id=999):self.assertRaises(self.m.gr.Stop,scan)
        with patch.dict(self.rec,client={'id':502}):self.assertRaises(self.m.gr.Stop,scan)
        with patch.dict(req,confirm=False):self.assertRaises(self.m.gr.Stop,scan)
        self.assertTrue(scan()['used'])
        self.assertRaises(self.m.gr.Stop,scan)
        for changes,expected in [({'attendance':1},(1,0)),({'paid_full':1},(1,1)),({'paid_full':0},(1,0)),({'deleted':1},(0,0))]:
            self.rec.update(changes)
            self.m.gr.observe([self.rec],{},self.s.current_now)
            with self.m.db._db() as c:stats=self.m.stats(c)
            self.assertEqual((stats['returns'],stats['paid']),expected)
            self.assertEqual(stats['scans'],1)
            self.assertEqual(stats['amount'],expected[1]*self.rec['services'][0]['cost'])

    async def test_guest_buttons(self):
        code,item=await self.invite(False)
        await self.post(self.guest,'card',409,mode='visit_offer',code=code,channel='whatsapp',confirm=True)
        await self.post(self.guest,'card',mode='invitation',token=item['token'],reply='other')
        self.assertEqual((await self.post(self.owner))['inbox']['stats']['other'],1)
        await self.post(self.guest,'card',mode='invitation',token=item['token'],reply='decline')
        self.assertIsNone((await self.post(self.guest,'me'))['visit_offer'])
        await self.post(self.admin,'cert',409,mode='gift_offer_lookup',code=code)

    async def test_filter(self):
        for user in (self.master,self.admin,self.guest):
            await self.post(user,status=403,operation='crm_permissions')
        def search(path,data):
            self.assertEqual(path,'company/503759/clients/search')
            return dict(data=[dict(id=501)],meta=dict(total_count=1))
        self.s.yc._post=search
        res=await self.post(self.owner,operation='crm_permissions')
        self.assertTrue(res['crm']['rows'][0]['linked'])
        self.assertNotIn('7999111',str(res))
        self.s.yc.get_client=lambda cid:dict(id=cid,client_agreements={'is_newsletter_allowed':True})
        await self.post(self.owner,status=409,operation='crm_permissions')

    async def test_separate(self):
        cur=(await self.post(self.guest,'me',only_consents=True))['consents']
        rev=cur['revision']
        for flag in (True,False):
            q=dict(purpose='telegram',version=cur['versions']['telegram'],revision=cur['msg_rev'],accept=flag,
                data=flag,data_version=cur['versions']['telegram_data'])
            await self.post(self.guest,'me',409,decision=dict(q,data=not flag))
            cur=(await self.post(self.guest,'me',decision=q))['consents']
            self.assertEqual(cur['messengers'],dict(whatsapp=False,telegram=flag))
            self.assertEqual(cur['revision'],rev)
            await self.post(self.guest,'me',409,decision=q)

    async def ask(self,ch):
        code,_=await self.invite()
        await self.post(self.guest,'card',409,mode='visit_offer',code=code,channel='sms',confirm=True)
        await self.post(self.guest,'card',mode='visit_offer',code=code,channel=ch,confirm=True)
        q,=(await self.post(self.owner))['inbox']['requests']
        return code,dict(operation='service',channel=ch,id=q['id'],confirm=True),q['ref']

    async def test_cancel(self):
        code,data,ref=await self.ask('telegram')
        await self.post(self.guest,'card',mode='visit_offer',code=code,channel='cancel')
        with patch('maya_offers.provider') as provider:
            await self.post(self.owner,status=409,**data)
            provider.assert_not_called()

    async def test_route(self):
        code,data,ref=await self.ask('telegram')
        with patch('chatpush_status.status',return_value=dict(state='checked',telegram='connected')),patch(
                'maya_offers.provider',return_value={'delivery':{'id':67}}) as send:
            await self.post(self.owner,status=400,**dict(data,confirm=False))
            await self.post(self.owner,status=409,**dict(data,channel='sms'))
            await self.post(self.admin,status=403,**data)
            result=await self.post(self.owner,**data)
            self.assertEqual(result['inbox']['requests'][0]['status'],'accepted')
            await self.post(self.owner,status=409,**data)
            send.assert_awaited_once()
            sent=send.await_args.args[2]
            self.assertEqual(sent['dispatch_routing'],['tdlib'])
            self.assertNotIn(code,sent['text'])
            self.assertNotIn('стрижк',sent['text'])
            send.return_value={'delivery':{'id':67,'status':2}}
            r=await self.post(self.owner,operation='delivery_status',id=data['id'])
            self.assertEqual(r['inbox']['requests'][0]['status'],'delivered')
        def msg(text,phone='79991112233',direction='incoming',kind='person'):
            self.m.incoming(dict(type='tdlib_incoming_msg',payload=dict(direction=direction,chat_type=kind,
                sender_phone_number=phone,message=dict(id=9,timestamp=int(self.now.timestamp()),text=text))),self.now)
        text='Другое время #'+ref
        msg('Личный разговор')
        msg(text,kind='group')
        msg(text,direction='outgoing')
        msg(text,phone='79994445566')
        self.assertEqual((await self.post(self.owner))['inbox']['replies'],[])
        msg(text)
        msg(text)
        answer,=(await self.post(self.owner))['inbox']['replies']
        self.assertEqual(answer['intent'],'other')
        r=await self.post(self.owner,operation='reviewed',id=answer['id'],confirm=True)
        self.assertEqual(r['inbox']['replies'],[])

    async def test_opt_out(self):
        code,data,ref=await self.ask('whatsapp')
        ev=dict(type='whatsapp_incoming_msg',payload={'new_message':dict(direction='incoming',
            chat_phone='79991112233',message=dict(id='a',timestamp=int(self.now.timestamp()),text='СТОП'))})
        self.m.incoming(ev,self.now)
        self.m.incoming(ev,self.now)
        self.assertEqual((await self.post(self.owner))['inbox']['stops'],1)
        await self.post(self.owner,status=409,**data)

    async def test_timeout(self):
        _,data,_=await self.ask('whatsapp')
        with patch('chatpush_status.status',return_value=dict(state='checked',whatsapp='connected')),patch(
                'maya_offers.provider',side_effect=TimeoutError) as send:
            r=await self.post(self.owner,**data)
            self.assertEqual(r['inbox']['requests'][0]['status'],'unknown')
            await self.post(self.owner,status=409,**data)
            send.assert_awaited_once()
            self.assertEqual(send.await_args.args[2]['dispatch_routing'],['whatsapp'])

    async def test_direct(self):
        code,item=await self.invite(False)
        ref=(await self.post(self.guest,'me'))['visit_offer']['ref']
        ev=dict(type='whatsapp_incoming_msg',payload={'new_message':dict(direction='incoming',
            chat_phone='79991112233',message=dict(id='b',timestamp=int(self.now.timestamp()),text='Запишите #'+ref))})
        self.m.incoming(ev,self.now)
        self.m.incoming(ev,self.now)
        r,=(await self.post(self.owner))['inbox']['replies']
        self.assertEqual((r['intent'],r['crm']),('booking',501))
        self.assertNotIn(code,str(r))
        self.assertFalse(self.s.yc.create_calls)
