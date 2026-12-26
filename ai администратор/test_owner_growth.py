"""All tests use synthetic appointments, an isolated database and no external send."""
import asyncio
import json
import sys
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch, AsyncMock, Mock
import test_club_acceptance as base

async def audience_fixture(s):
    import club_insights as ci
    now=s.current_now
    sid=1460233
    guest=await s._login_via_telegram_bot(base.GUEST_1_TG_ID,'Гость')
    status=(await (await s._entry(guest)).json())['consents']
    result=await s._entry(guest,decision=s._decision(status,'ads',True))
    assert result.status==200
    svc=s.yc.services_by_staff[sid][0]['id']
    last=(now-timedelta(days=120)).strftime('%Y-%m-%d 15:00')
    s.yc.records[41]=dict(id=41,datetime=last,attendance=1,length=3600,staff_id=sid,
        client=s.yc.clients[501],services=[dict(title='Стрижка',id=svc,cost=2000)])
    rows=[[41,501,sid,last,1,60,2000]]
    contacts={'501':ci._contact(s.yc.clients[501])}
    for i,age in enumerate([30,31,32,34,37,38,39,12,21,22,25,29,4,5,6,12,60,72,121,150]):
        contacts[str(700+i)]=['Тест','','']
        rows.append([100+i,700+i,sid,(now-timedelta(days=age)).strftime('%Y-%m-%d 11:00'),1,60,2000])
    snap=dict(branch=503759,schema=1,contacts=contacts,events=rows,updated=now.timestamp(),full=now.timestamp())
    ci.store_file(Path(s.db_path).with_name('.club-insights-503759.enc'),snap)
    return guest

class Growth(base.ClubAcceptanceTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        import owner_growth as gr
        self.g=gr
        self.owner=await self._login_via_telegram_bot(base.OWNER_TG_ID,'Стас')
        self.guest=await audience_fixture(self)
        self.cid=self.database.get_client(base.GUEST_1_TG_ID)['id']
        self.sid=1460233
    async def post(self,t,expect=200,route='report',**data):
        result=await self.client.post('/api/club/'+route,headers={'X-Session-Token':t} if t else {},json=data)
        res=await result.json()
        self.assertEqual(result.status,expect,(res.get('message'),res.get('error')))
        return res
    async def plan(self):
        return await self.post(self.owner,mode='growth')
    async def approve(self,token,expect=200,**data):
        return await self.post(self.owner,expect,**dict(dict(mode='growth',operation='send',token=token,channel='app',confirm=True),**data))
    async def test_permissions(self):
        for user,code in [(None,401),(self.guest,403),(await self._login_via_telegram_bot(base.MASTER_ILYA_TG_ID,'Мастер'),403),
                          (await self._login_via_telegram_bot(339683535,'Админ'),403)]:
            await self.post(user,code,mode='growth',role='owner',confirm=True)
            for op in ('cabinet_list','cabinet_review','cabinet_apply'):
                await self.post(user,code,mode='growth',operation=op,provider='vk',role='owner',confirm=True)
        with patch('master_maya.is_stas',return_value=False):
            await self.post(self.owner,403,mode='growth',operation='cabinet_list',provider='vk')
            await self.post(self.owner,403,mode='growth')
        self.proofs[self.owner].pop('finance_grant')
        await self.post(self.owner,423,mode='growth')
        await self.post(self.owner,423,mode='growth',operation='cabinet_list',provider='vk')
    async def test_chat_access_rechecked_for_each_operation(self):
        with patch('llm_provider.complete') as complete:
            for op in ('dialogue','dialogue_history','dialogue_status','dialogue_web'):
                request=dict(mode='growth',operation=op,rid='f'*32,message='касса',role='owner',confirm=True)
                await self.post(self.owner,403,company_id=111,**request)
                await self.post(self.guest,403,**request)
                with patch('master_maya.is_stas',return_value=False):
                    await self.post(self.owner,403,**request)
            self.proofs[self.owner].pop('finance_grant')
            for op in ('dialogue','dialogue_history','dialogue_status','dialogue_web'):
                await self.post(self.owner,423,mode='growth',operation=op,rid='b'*32)
            complete.assert_not_called()
    async def test_return_booking(self):
        data=await self.plan()
        self.assertEqual(data['counts']['lost'],3)
        self.assertEqual(data['counts']['risk'],2)
        item,=data['choices']
        self.assertEqual(item['slot'],'2027-01-05T10:00')
        self.assertNotIn(self.yc.clients[501]['phone'],str(data))
        self.assertEqual(data['metrics'],[])
        token=item['token']
        await self.approve(token,400,confirm=False)
        await self.approve(token,400,channel='sms')
        self.assertFalse((await self.approve(token))['duplicate'])
        self.assertTrue((await self.approve(token))['duplicate'])
        self.assertFalse((await self.plan())['choices'])
        view=await self.post(self.guest,route='me')
        self.assertEqual(view['invitation']['text'],item['text'])
        await self.post(self.guest,route='card',mode='invitation',reply='open',token=token)
        bid=await self.post(self.guest,route='book',staff_id=self.sid,date='2027-01-05',time='10:00',
           service_ids=[self.yc.services_by_staff[self.sid][0]['id']],invitation=token,request_id='growth_book_test')
        rec=self.yc.records[bid['record_id']]
        self.g.observe([rec],{},self.current_now)
        row=(await self.plan())['metrics'][0]
        self.assertEqual((row['booked'],row['attended'],row['gross']),(1,0,0))
        rec['attendance']=1
        self.g.observe([rec],{},self.current_now)
        row=(await self.plan())['metrics'][0]
        self.assertEqual((row['attended'],row['gross']),(1,rec['services'][0]['cost']))
        rec['deleted']=True
        self.g.observe([rec],{},self.current_now)
        row=(await self.plan())['metrics'][0]
        self.assertEqual((row['canceled'],row['gross']),(1,0))
    async def test_revoke_before_send(self):
        t=(await self.plan())['choices'][0]['token']
        status=(await (await self._entry(self.guest)).json())['consents']
        await self._entry(self.guest,decision=self._decision(status,'ads',False))
        await self.approve(t,409)
        self.assertFalse((await self.plan())['choices'])
    async def test_stale(self):
        t=(await self.plan())['choices'][0]['token']
        self.yc.taken_slots.add((self.sid,'2027-01-05','10:00'))
        await self.approve(t,409)
        self.yc.taken_slots.clear()
        self.yc.records[45]=dict(self.yc.records[41],id=45,datetime='2027-01-07 15:00',attendance=0)
        await self.approve(t,409)
        del self.yc.records[45]
        self.current_now+=timedelta(minutes=16)
        await self.approve(t,409)
    async def test_concurrent_confirmation(self):
        t=(await self.plan())['choices'][0]['token']
        push=AsyncMock(return_value=1)
        send=lambda:self.g.send(self.yc,base.OWNER_TG_ID,dict(token=t,channel='push'),lambda:self.current_now,push)
        r=await asyncio.gather(send(),send())
        self.assertEqual(sum(x['duplicate'] for x in r),1)
        self.assertEqual(push.await_count,1)
        self.assertEqual((await self.plan())['metrics'][0]['sent'],1)
    async def test_waitlist(self):
        self.database.add_slot_interest(self.cid,base.GUEST_1_TG_ID,self.sid,'2027-01-05T13:00')
        r=dict(self.yc.records[41],datetime='2027-01-05 13:00',id=47)
        old=self.g.observe([r],{},self.current_now)
        self.g.observe([],old,self.current_now)
        choice=(await self.plan())['choices'][0]
        self.assertEqual((choice['segment'],choice['freed'],choice['slot']),('wait',True,'2027-01-05T13:00'))
        self.assertEqual(self.send_push.await_count,0)
    async def test_no_double_contact(self):
        self.database.set_marketing_last_sent(self.cid)
        self.assertFalse((await self.plan())['choices'])
    async def test_privacy(self):
        t=(await self.plan())['choices'][0]['token']
        await self.approve(t)
        other=await self._login_via_telegram_bot(base.GUEST_2_TG_ID,'Гость')
        await self.post(other,409,route='card',mode='invitation',reply='open',token=t)
        await self.post(self.guest,route='card',mode='invitation',reply='decline',token=t)
        self.assertIsNone((await self.post(self.guest,route='me'))['invitation'])
        self.assertEqual((await self.plan())['metrics'][0]['declined'],1)
    async def test_automatic_analysis(self):
        data=await self.plan()
        self.assertEqual(data['changes'][0]['current'],8)
        self.assertEqual(data['changes'][0]['previous'],8)
        self.assertIn('один визит',data['choices'][0]['reason'])
        self.assertNotIn('скидк',data['choices'][0]['text'])
        self.assertEqual(data['previous']['visits'],8)
        self.assertEqual(data['current']['visits'],8)
        self.assertTrue(data['estimate']>0)
        self.assertFalse(self.yc.create_calls or self.sent_admin_messages)
    async def test_costs(self):
        body=dict(mode='growth',operation='ad',token='growth_ad_test',channel='vk',
                  sales=6000,visits=3,costs=3600,target=500,spend=900)
        await self.post(self.owner,400,**body)
        for _ in range(2):
            row=(await self.post(self.owner,confirm=True,**body))['result']
            self.assertEqual((row['cac'],row['cap'],row['margin']),(300,300,1500))
        self.assertEqual(len((await self.plan())['ads']),1)
        await self.post(self.owner,400,confirm=True,**dict(body,spend=-10))
    async def test_aggregate_only(self):
        mock=Mock()
        mock._deepseek_client.post.return_value.json.return_value={'choices':[{'message':{'content':'План'}}]}
        mock.DEEPSEEK_BASE_URL='https://example.test'
        with patch.dict(sys.modules,{'claude_ai':mock,'ai_billing':Mock()}):
            for kind in ('strategy','draft'):
                await self.post(self.owner,mode='growth',operation=kind,confirm=True)
                payload=str(mock._deepseek_client.post.call_args.kwargs['json'])
                for part in ['Дмитрий','Тестов','112233',str(base.GUEST_1_TG_ID),'1460233','Стас','phone','token=']:
                    self.assertNotIn(part,payload)

    async def test_quiet_hours_or_changed_prefs(self):
        t=(await self.plan())['choices'][0]['token']
        with self.database._db() as c:
            c.execute("INSERT INTO notify_prefs(client_id,prefs) VALUES(?,?)",
                      (self.cid,json.dumps(dict(quiet_from=20,quiet_to=14))))
        await self.approve(t,409)
        with self.database._db() as c:
            c.execute("UPDATE notify_prefs SET prefs=? WHERE client_id=?",
                      (json.dumps(dict(marketing=False)),self.cid))
        self.assertFalse((await self.plan())['choices'])

    async def test_dupe_card_blocked(self):
        t=(await self.plan())['choices'][0]['token']
        self.yc.clients[800]=dict(self.yc.clients[501],id=800)
        await self.approve(t,409)
        self.assertFalse((await self.plan())['metrics'])

    async def test_reviewable_tasks(self):
        payload=dict(mode='growth',operation='task',channel='maps')
        await self.post(self.owner,400,**payload)
        a=await self.post(self.owner,**payload,confirm=True)
        b=await self.post(self.owner,**payload,confirm=True)
        self.assertTrue(b['existing'])
        self.assertEqual(a['task_id'],b['task_id'])
        self.assertFalse(self.sent_admin_messages)
    async def test_consent_funnel(self):
        result=await self.plan()
        self.assertEqual([result['counts'][k] for k in ('opted','linked','due_linked','eligible','suitable')],[1]*5)
        self.database.set_marketing_last_sent(self.cid)
        self.assertFalse((await self.plan())['counts'].get('eligible'))
    async def test_consent_after_send(self):
        token=(await self.plan())['choices'][0]['token']
        await self.approve(token)
        status=(await (await self._entry(self.guest)).json())['consents']
        await self._entry(self.guest,decision=self._decision(status,'ads',False))
        self.assertIsNone((await self.post(self.guest,route='me'))['invitation'])
        await self.post(self.guest,409,route='card',mode='invitation',reply='open',token=token)
    async def test_new_booking_before_push(self):
        token=(await self.plan())['choices'][0]['token']
        self.yc.records[51]=dict(self.yc.records[41],id=51,datetime='2027-01-06 11:00',attendance=0)
        call=AsyncMock(return_value=1)
        with self.assertRaises(self.g.Stop):
            await self.g.send(self.yc,base.OWNER_TG_ID,dict(token=token,channel='push'),lambda:self.current_now,call)
        call.assert_not_called()
    def test_demand_signal(self):
        a,b=dict(visits=84,new=20,repeat=40,avg=1800),dict(visits=100,new=25,repeat=43,avg=1900)
        analysis=self.g.diagnosis(a,b)
        for n in ('16,0%', 'на 3','на 5','100 ₽'):self.assertIn(n,analysis)
    def test_cycle(self):
        ci=self.g.ci
        def event(i,n):
            date=self.current_now.date()-timedelta(days=n)
            return [i,1,1460233,str(date)+' 10:00',int(n>0),60,2000]
        def pick(ages):
            d=ci.Directory(dict(updated=self.current_now.timestamp(),contacts={'1':['Тест','','']},
                events=[event(i,n) for i,n in enumerate(ages)]),self.current_now,{1460233:dict(name='Тест')})
            return self.g.segment(d,next(iter(d.people.values())),120)
        self.assertEqual(pick([28,56,84]),('due',28,28))
        self.assertIsNone(pick([-2,120,150,180]))
        self.assertEqual(pick([59])[0],None)
        self.assertEqual(pick([60])[0],'risk')
        self.assertEqual(pick([120])[0],'lost')


    async def test_public_marketing_links(self):
        d=await self.plan()
        options={t['channel']:t for t in d['ideas']}
        self.assertEqual(set(options),set(self.g.SOURCES))
        self.assertEqual(options['community']['platform'],'https://vk.ru/ma13sthetic')
        self.assertIn('utm_source=vk&utm_medium=social&utm_campaign=community',options['community']['booking'])
        for ch,t in options.items():
            self.assertEqual(self.g.booking_channel(t['booking']),ch)
            self.assertNotIn('phone',t['booking'])
        url=options['vk']['booking']
        for val in (None,{},'https://[',url+'&utm_campaign=community',url.replace('503759','1'),
                     url.replace('yclients.com','yclients.com.evil.example'),url.replace('cpc','other')):
            self.assertIsNone(self.g.booking_channel(val))

    async def test_marketing_read(self):
        now=self.current_now
        def row(i,ch,**kw):
            entry=dict(id=i,attendance=1,paid_full=1,datetime=(now-timedelta(days=1)).isoformat(),
                  services=[{'title':'Стрижка','cost':1900}],from_url=self.g.public_links(ch)['booking']+'&phone=secret')
            return dict(entry,**kw)
        records=[row(1,'community'),row(2,'community',paid_full=None),row(3,'vk',deleted=1),
            row(4,'direct',attendance=0),row(5,'maps',attendance=-1),row(6,'partner',from_url='unverified'),
            row(7,'direct',services=[{'title':'Сертификат','cost':2000}]),row(8,'local',datetime=(now-timedelta(days=28)).isoformat())]
        with patch.object(self.g.ci,'_pages',return_value=records):
            data=(await self.post(self.owner,mode='growth',operation='channel_report'))['report']
        self.assertEqual((data['total'],data['unmarked']),(4,1))
        self.assertEqual(data['channels']['community'],dict(booked=2,attended=2,paid=1,services=1900))
        self.assertEqual(data['channels']['direct']['booked'],1)
        self.assertEqual(data['channels']['direct']['attended'],0)
        self.assertNotIn('secret',str(data))
        self.assertFalse(self.yc.create_calls or self.sent_admin_messages)
        with patch.object(self.g.ci,'_pages',side_effect=RuntimeError('unavailable')):
            await self.post(self.owner,503,mode='growth',operation='channel_report')
        await self.post(self.guest,403,mode='growth',operation='channel_report')
        self.proofs[self.owner].pop('finance_grant')
        await self.post(self.owner,423,mode='growth',operation='channel_report')

    async def test_marketing_channels_separate(self):
        for channel in ('community','direct','vk'):
            await self.post(self.owner,mode='growth',operation='ad',confirm=True,
                token='test_marketing_'+channel,channel=channel,sales=3000,visits=1,costs=1000,target=300,spend=500)
        self.assertEqual(len(set(a['channel'] for a in (await self.plan())['ads'])),3)


# The base suite runs separately against its own, unmodified fixture.
for name in dir(base.ClubAcceptanceTestCase):
    if name.startswith('test_'):
        setattr(Growth,name,None)
