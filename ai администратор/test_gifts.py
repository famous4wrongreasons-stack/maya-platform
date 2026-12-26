import test_club_acceptance as base
from datetime import datetime
from unittest.mock import patch,AsyncMock
import asyncio


class Gifts(base.ClubAcceptanceTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        import gift_shop
        self.shop=gift_shop
        self.guest=await self._login_via_telegram_bot(base.GUEST_1_TG_ID,'Гость')
        self.owner=await self._login_via_telegram_bot(base.OWNER_TG_ID,'Руководитель')
        self.enable=patch.object(self.yukassa_api,'gifts_enabled',return_value=True)
        self.ready=self.enable.start()
        self.addCleanup(self.enable.stop)
        self.form=dict(amount=5000,name='Получатель',kind='gift',channel='share',greeting='С праздником!',
                       receipt='buyer@example.com',request_id='gift_test_order1')

    async def call(self,t,op,expect=200,**data):
        resp=await self.client.post('/api/club/cert',headers={'X-Session-Token':t} if t else {},
                                   json=dict(mode='gift_'+op,**data))
        value=await resp.json()
        self.assertEqual(resp.status,expect,(op,value.get('error')))
        return value

    async def order(self,**fields):
        form={**self.form,**fields}
        data=await self.call(self.guest,'create',**form)
        self.assertEqual((await self.call(self.guest,'create',**form))['order_id'],data['order_id'])
        self.assertEqual(len(self.yk_payments),1)
        self.payment=next(iter(self.yk_payments.values()))
        self.assertEqual(self.payment['customer_email'],'buyer@example.com')
        self.assertFalse(self.payment['customer_phone'])
        self.oid=data['order_id']
        self.payment.update(status='succeeded',paid=True,amount=dict(value='5000.00',currency='RUB'))

    async def activate(self):
        return (await self.call(self.guest,'status',oid=self.oid))['order']

    async def test_gift_access(self):
        await self.call(None,'list',401)
        await self.call(self.guest,'manual',403)
        master=await self._login_via_telegram_bot(base.MASTER_ILYA_TG_ID,'Мастер')
        for op in self.shop.STAFF:
            await self.call(master,op[5:],403)
        await self.order()
        await self.call(master,'status',404,oid=self.oid)
        self.proofs[self.owner].pop('finance_grant')
        await self.call(self.owner,'lookup',423,code='n/a')
        await self.call(None,'view',404,token='x'*43)
        admin=await self._login_via_telegram_bot(339683535,'Администратор')
        await self.call(admin,'manual')
        await self.call(admin,'list',403)

    async def test_gift_validation(self):
        for invalid in [dict(amount=12),dict(name=''),dict(when='2000-01-01T11:00'),
                        dict(channel='email',contact='not email'),dict(channel='whatsapp',contact='123')]:
            await self.call(self.guest,'create',400,**{**self.form,**invalid})
        self.ready.return_value=False
        await self.call(self.guest,'create',503,**self.form)
        self.assertFalse(self.yk_payments)

    async def test_gift_payment(self):
        await self.order()
        original=dict(self.payment)
        for change in [dict(amount=dict(value='1',currency='RUB')),dict(paid=False),dict(test=True),dict(metadata={}),
                       dict(amount=dict(value='5000',currency='USD'))]:
            self.payment.update(change)
            await self.call(self.guest,'status',409,oid=self.oid)
            self.payment.clear()
            self.payment.update(original)
        self.assertEqual((await self.call(self.owner,'list'))['totals']['sold'],0)
        row=await self.activate()
        self.assertEqual(row['delivery'],'share')
        self.assertNotIn('code',row)
        view=await self.call(None,'view',token=row['url'].split('#')[1])
        self.assertNotIn('buyer',str(view))
        self.assertNotIn('contact',str(view))
        self.assertEqual(view['gift']['name'],'Получатель')
        self.assertFalse(self.database.get_gift_certificate(view['gift']['code']))
        self.payment['refunded_amount']={'value':'100'}
        await self.shop.reconcile(self.payment['id'],self.payment,None)
        await self.call(None,'view',404,token=row['url'].split('#')[1])

    async def test_only_link_delivery(self):
        opts=await self.call(self.guest,'options')
        self.assertEqual(opts['delivery'],'share')
        self.assertFalse({'sms','email','telegram','whatsapp'} & opts.keys())
        for channel in ('sms','email','telegram','whatsapp'):
            await self.call(self.guest,'create',400,**{**self.form,'channel':channel,'contact':'+79990001122'})
        self.assertFalse(self.yk_payments)

    async def test_no_recipient_address_or_delivery_date(self):
        for extra in (dict(contact='recipient@example.com'),dict(when='2030-01-01T12:00')):
            await self.call(self.guest,'create',400,**self.form,**extra)
        self.assertFalse(self.yk_payments)
        self.assertEqual(self.shop.get("SELECT count(*) FROM app_gifts")[0],0)

    async def test_gift_charge(self):
        await self.order(kind='self')
        summary=await self.activate()
        token=summary['url'].split('#')[1]
        code=(await self.call(None,'view',token=token))['gift']['code']
        await self.call(self.owner,'lookup',code=code)
        def visit(i):
            return dict(id=i,datetime=datetime.now(self.shop.MSK).isoformat(),services=[dict(cost=3000)])
        self.yc.get_record=visit
        self.yc.get_company_records=lambda *a,**kw:[visit(1),dict(visit(2),deleted=True)]
        self.assertEqual(len((await self.call(self.owner,'visits'))['visits']),1)
        b=dict(code=code,rub=2000,balance=5000,visit=1,request_id='request_charge1')
        async def charge(status=200,**kwargs):
            return await self.call(self.owner,'charge',status,**{**b,**kwargs})
        await charge(400,rub=-2)
        await charge(400,rub=3001)
        result=await charge()
        self.assertEqual(result['remaining'],3000)
        self.assertTrue((await charge())['duplicate'])
        await charge(409,request_id='request_charge2')
        await charge(409,request_id='request_charge3',visit=2)
        await self.call(self.owner,'confirm',id=result['charge_id'])
        await self.call(self.owner,'confirm',409,id=result['charge_id'])
        await charge(request_id='request_charge4',balance=3000,visit=3,rub=3000)
        await charge(409,request_id='request_charge5',balance=0,visit=4,rub=1)
        self.assertEqual((await self.call(None,'view',token=token))['gift']['balance'],0)
        self.assertNotIn('url',await self.activate())
        self.assertEqual(len((await self.call(self.owner,'list'))['history']),2)


    async def active_full_request(self):
        await self.order()
        self.token=(await self.activate())['url'].split('#')[1]
        gift=(await self.call(None,'view',token=self.token))['gift']
        return dict(code=gift['code'],balance=gift['balance'],request_id='full_redemption_01')

    async def test_full_redeem_access(self):
        body=await self.active_full_request()
        await self.call(None,'redeem_full',401,**body)
        await self.call(self.guest,'redeem_full',403,**body)
        self.proofs[self.owner].pop('finance_grant')
        await self.call(self.owner,'redeem_full',423,**body)
        self.assertEqual(self.shop.get('SELECT balance FROM app_gifts')[0],5000)

    async def test_full_redeem_admin_without_yclients(self):
        body=await self.active_full_request()
        admin=await self._login_via_telegram_bot(339683535,'Администратор')
        self.yc.get_record=self.yc.get_company_records=lambda *a,**kw:self.fail('Unexpected visit lookup')
        result=await self.call(admin,'redeem_full',**body)
        self.assertEqual((result['kind'],result['rub'],result['remaining'],result['duplicate']),('full',5000,0,False))
        self.assertTrue((await self.call(admin,'redeem_full',**body))['duplicate'])
        await self.call(admin,'redeem_full',409,**dict(body,balance=4000))
        await self.call(admin,'redeem_full',409,**dict(body,request_id='full_redemption_02'))
        await self.call(self.owner,'redeem_full',409,**body)
        self.assertEqual(self.shop.get('SELECT count(*) FROM app_gift_charges')[0],0)
        ledger=await self.call(self.owner,'list')
        self.assertEqual(ledger['totals'],dict(sold=1,sales=5000,balance=0))
        h,=ledger['history']
        self.assertEqual((h['kind'],h['visit'],h['id'],h['balance'],h['rub']),('full',None,None,0,5000))
        self.assertTrue(h['actor'] and h['created'])
        self.assertNotIn(body['code'],str(ledger))
        await self.call(self.owner,'confirm',409,id=h['id'])
        await self.shop.reconcile(self.payment['id'],self.payment,None)
        self.assertEqual((await self.call(None,'view',token=self.token))['gift']['balance'],0)
        self.assertNotIn('url',await self.activate())
        await self.call(None,'pdf',409,token=self.token)

    async def test_full_redeem_partial_and_stale(self):
        body=await self.active_full_request()
        self.yc.get_record=lambda i:dict(id=i,datetime=datetime.now(self.shop.MSK).isoformat(),services=[dict(cost=2000)])
        v=dict(body,visit=7,rub=2000,request_id='partial_charge_01')
        first=await self.call(self.owner,'charge',**v)
        await self.call(self.owner,'redeem_full',409,**body)
        self.assertEqual((await self.call(self.owner,'lookup',code=body['code']))['gift']['balance'],3000)
        body['balance']=3000
        await self.call(self.owner,'redeem_full',409,**dict(body,request_id=v['request_id']))
        result=await self.call(self.owner,'redeem_full',**body)
        self.assertEqual((result['rub'],result['remaining']),(3000,0))
        await self.call(self.owner,'charge',409,**dict(v,visit=8,request_id='partial_charge_02'))
        await self.call(self.owner,'confirm',id=first['charge_id'])
        self.shop.install()
        ledger=await self.call(self.owner,'list')
        self.assertEqual([(h['kind'],h['visit'],h['rub'],bool(h['checked'])) for h in ledger['history']],
                         [('full',None,3000,False),('visit',7,2000,True)])

    async def test_full_redeem_invalid_or_expired(self):
        body=await self.active_full_request()
        for change in [dict(visit=7),dict(rub=100),dict(request_id=''),dict(balance=True),dict(balance=0),
                       dict(balance='5000'),dict(balance=5001),dict(balance=-1),dict(balance=None)]:
            await self.call(self.owner,'redeem_full',400,**dict(body,**change))
        await self.call(self.owner,'redeem_full',404,**dict(body,code='ME-0001'))
        due,expires=self.shop.get('SELECT due,expires FROM app_gifts')
        for t,status in [(due-1,404),(expires,409)]:
            with patch.object(self.shop,'now',return_value=t):
                await self.call(self.owner,'redeem_full',status,**body)
        self.assertEqual(self.shop.get('SELECT balance FROM app_gifts')[0],5000)
        self.assertFalse((await self.call(self.owner,'list'))['history'])

    async def test_full_redeem_unconfirmed_or_refunded(self):
        body=await self.active_full_request()
        for status in ['pending','canceled']:
            self.payment.update(status=status)
            await self.call(self.owner,'redeem_full',409,**body)
        self.payment.update(status='succeeded',refunded_amount=dict(value='1.00'))
        await self.call(self.owner,'redeem_full',409,**body)
        self.assertEqual(tuple(self.shop.get('SELECT balance,state FROM app_gifts')),(5000,'review'))
        self.assertFalse((await self.call(self.owner,'list'))['history'])

    async def test_full_redeem_atomic(self):
        body=await self.active_full_request()
        r=self.shop.get("SELECT * FROM app_gifts")
        def debit(i):
            try:
                self.shop.redeem_full(r,body,dict(chat_id=i,role='admin'))
                return 200
            except self.shop.Error as e:
                return e.status
        results=await asyncio.gather(*(asyncio.to_thread(debit,i) for i in [22,33]))
        self.assertEqual(sorted(results),[200,409])
        self.assertEqual(self.shop.get("SELECT balance FROM app_gifts")[0],0)
        self.assertEqual(self.shop.get("SELECT count(*) FROM app_gift_full_redemptions")[0],1)

    async def test_full_redeem_rollback(self):
        body=await self.active_full_request()
        r=self.shop.get('SELECT * FROM app_gifts')
        with self.database._db() as con:
            con.execute("""CREATE TRIGGER reject_update BEFORE UPDATE OF balance ON app_gifts
                           BEGIN SELECT RAISE(ABORT,'simulated failure'); END""")
        with self.assertRaisesRegex(Exception,'simulated failure'):
            self.shop.redeem_full(r,body,dict(chat_id=22,role='admin'))
        self.assertEqual(self.shop.get("SELECT balance FROM app_gifts")[0],5000)
        self.assertFalse((await self.call(self.owner,'list'))['history'])

    async def test_link_only_after_payment(self):
        created=await self.call(self.guest,'create',**self.form)
        self.assertNotIn('url',created)
        order=(await self.call(self.guest,'mine'))['orders'][0]
        self.assertNotIn('url',order)
        self.assertEqual(order['delivery'],'pending')
        token=self.shop.info(self.shop.get('SELECT * FROM app_gifts'))['token']
        await self.call(None,'view',404,token=token)
        pay=next(iter(self.yk_payments.values()))
        pay.update(status='canceled',paid=False)
        result=await self.call(self.guest,'status',oid=created['order_id'])
        self.assertNotIn('url',result['order'])
        await self.call(None,'view',404,token=token)

    async def test_gift_expiry(self):
        await self.order()
        row=await self.activate()
        token=row['url'].split('#')[1]
        deadline=self.shop.get('SELECT expires FROM app_gifts')[0]
        with patch.object(self.shop,'now',return_value=deadline):
            self.assertNotIn('url',await self.activate())
            data=await self.call(None,'view',token=token)
            self.assertTrue(data['gift']['expired'])
            await self.call(None,'pdf',409,token=token)

    async def test_gift_double_submit(self):
        await self.order()
        await self.activate()
        r=self.shop.get("SELECT * FROM app_gifts")
        def debit(i):
            try:
                b=dict(visit=i,request_id='concurrent_req_'+str(i),rub=3000,balance=5000)
                self.shop.charge(r,b,dict(chat_id=i,role='admin'),dict(id=i,price=3000))
                return 200
            except self.shop.Error as e:
                return e.status
        results=await asyncio.gather(*(asyncio.to_thread(debit,i) for i in [22,33]))
        self.assertEqual(sorted(results),[200,409])
        self.assertEqual(self.shop.get("SELECT balance FROM app_gifts")[0],2000)


    def offer_form(self,rid='qa_one_order_0001',**changes):
        return {**self.form,'kind':'self','amount':2000,'expected_price':100,'request_id':rid,**changes}

    async def test_offer_role(self):
        import master_maya
        for token in (self.guest,await self._login_via_telegram_bot(base.MASTER_ILYA_TG_ID,'Master'),
                    await self._login_via_telegram_bot(339683535,'Admin')):
            self.assertIsNone((await self.call(token,'options'))['offer'])
            await self.call(token,'create',409,**self.offer_form())
            await self.call(token,'resume',403,oid='missing',expected_price=100)
        self.assertEqual((await self.call(self.owner,'options'))['offer'],dict(price=100,amount=2000))
        self.assertFalse(self.shop.offer_for(dict(role='owner',chat_id=base.OWNER_TG_ID)))
        with patch.object(master_maya,'is_stas',return_value=False):
            self.assertIsNone((await self.call(self.owner,'options'))['offer'])
            await self.call(self.owner,'create',409,**self.offer_form())
        for delta in [dict(amount=100),dict(amount=3000),dict(amount=5000),dict(expected_price=10),
                      dict(expected_price=100.0),dict(expected_price=2000)]:
            await self.call(self.owner,'create',400 if delta.get('amount')==100 else 409,**self.offer_form(**delta))
        self.assertFalse(self.yk_payments)
        for token,amount in [(self.guest,2000),(self.owner,3000),(self.owner,5000)]:
            r=await self.call(token,'create',**self.offer_form('normal_order_'+str(amount),amount=amount,expected_price=amount))
            self.assertEqual(r['price'],amount)
        self.assertEqual([p['amount_rub'] for p in self.yk_payments.values()],[2000,3000,5000])

    async def test_offer_one_payment(self):
        form=self.offer_form()
        first=await self.call(self.owner,'create',**form)
        self.assertEqual(first['price'],100)
        self.assertEqual(first,await self.call(self.owner,'create',**form))
        oid=first['order_id']
        p=next(iter(self.yk_payments.values()))
        self.assertEqual(p['amount_rub'],100)
        self.assertEqual(p['idempotence_key'],'gift-'+oid)
        self.assertEqual(p['metadata'],dict(gift_id=oid))
        await self.call(self.owner,'create',409,**self.offer_form('qa_one_order_0002'))
        await self.call(self.owner,'create',409,**self.offer_form(expected_price=2000))
        await self.call(self.guest,'resume',403,oid=oid,expected_price=100)
        self.assertEqual(first,await self.call(self.owner,'resume',oid=oid,expected_price=100))
        self.assertEqual(len(self.yk_payments),1)
        offer=(await self.call(self.owner,'options'))['offer']
        self.assertEqual(offer['pending']['oid'],oid)
        self.assertNotIn('url',offer['pending'])
        p.update(status='succeeded',paid=True,amount=dict(value='2000.00',currency='RUB'))
        await self.call(self.owner,'status',409,oid=oid)
        self.assertEqual(self.shop.get('SELECT balance FROM app_gifts')[0],0)
        p['amount']['value']='100.00'
        r=await self.call(self.owner,'status',oid=oid)
        order=r['order']
        self.assertEqual((order['amount'],order['price'],order['balance']),(2000,100,2000))
        view=(await self.call(None,'view',token=order['url'].split('#')[1]))['gift']
        self.assertEqual(view['amount'],2000)
        self.assertNotIn('price',view)
        self.assertEqual((await self.call(self.owner,'list'))['totals'],dict(sold=1,sales=100,balance=2000))
        self.assertIsNone((await self.call(self.owner,'options'))['offer'])
        await self.call(self.owner,'resume',409,oid=oid,expected_price=100)
        await self.call(self.owner,'create',409,**self.offer_form('qa_one_order_0002'))
        row=self.shop.get("SELECT * FROM app_gifts")
        self.shop.charge(row,dict(visit=22,request_id='test_redeem_once',rub=700,balance=2000),
                         dict(chat_id=base.OWNER_TG_ID,role='owner'),dict(id=22,price=2000))
        await self.shop.reconcile(p['id'],p,None)
        self.assertEqual((await self.call(self.owner,'list'))['totals'],dict(sold=1,sales=100,balance=1300))
        p['refunded_amount']={'value':'100'}
        await self.shop.reconcile(p['id'],p,None)
        self.assertIsNone((await self.call(self.owner,'options'))['offer'])
        await self.call(self.owner,'create',409,**self.offer_form('qa_one_order_0003'))
        regular=await self.call(self.owner,'create',**self.offer_form('qa_regular_0001',expected_price=2000))
        self.assertEqual(regular['price'],2000)
        self.assertEqual(len(self.yk_payments),2)

    async def test_offer_cancel(self):
        first=await self.call(self.owner,'create',**self.offer_form())
        p=next(iter(self.yk_payments.values()))
        p.update(status='canceled')
        await self.call(self.owner,'resume',409,oid=first['order_id'],expected_price=100)
        self.assertEqual((await self.call(self.owner,'options'))['offer'],dict(price=100,amount=2000))
        other=await self.call(self.owner,'create',**self.offer_form('qa_cancel_order2'))
        self.assertNotEqual(other['order_id'],first['order_id'])
        self.assertEqual(other['price'],100)

    async def test_offer_concurrent(self):
        def attempt(i):
            ident=dict(chat_id=base.OWNER_TG_ID,session_token='local',role='owner')
            try:
                asyncio.run(self.shop.create(self.offer_form('parallel_req_'+str(i)),ident))
                return 200
            except self.shop.Error as ex:
                return ex.status
        results=await asyncio.gather(*(asyncio.to_thread(attempt,i) for i in range(4)))
        self.assertEqual(sorted(results),[200,409,409,409])
        self.assertEqual(len(self.yk_payments),1)

    async def test_offer_retry(self):
        with patch.object(self.shop.yk,'create_payment',side_effect=TimeoutError):
            await self.call(self.owner,'create',502,**self.offer_form())
        oid=(await self.call(self.owner,'options'))['offer']['pending']['oid']
        result=await self.call(self.owner,'resume',oid=oid,expected_price=100)
        self.assertEqual(result['order_id'],oid)
        self.assertEqual(len(self.yk_payments),1)
        self.assertEqual(next(iter(self.yk_payments.values()))['idempotence_key'],'gift-'+oid)
        self.shop.install()
        self.assertEqual((await self.call(self.owner,'options'))['offer']['pending']['oid'],oid)

    async def test_offer_old_order(self):
        with patch.object(self.shop.yk,'create_payment',side_effect=TimeoutError):
            await self.call(self.owner,'create',502,**self.offer_form())
        later=self.shop.now()+4000
        with patch.object(self.shop,'now',return_value=later):
            self.assertNotIn('pending',(await self.call(self.owner,'options'))['offer'])
            linked=await self.call(self.owner,'create',**self.offer_form('replacement_order_1'))
        with patch.object(self.shop,'now',return_value=later+4000):
            self.assertEqual((await self.call(self.owner,'options'))['offer']['pending']['oid'],linked['order_id'])
            await self.call(self.owner,'create',409,**self.offer_form('replacement_order_2'))
        self.assertEqual(len(self.yk_payments),1)

    async def test_offer_receipt(self):
        import types
        sent=[]
        class FakeClient:
            def __init__(self, *args, **kwargs): pass
            async def __aenter__(self): return self
            async def __aexit__(self,*args): pass
            async def post(self,url,headers,json):
                sent.append(json)
                return types.SimpleNamespace(status_code=200,raise_for_status=lambda:None,json=lambda:dict(
                    id='offline',confirmation=dict(confirmation_url='https://provider.test/checkout'),status='pending'))
        yk=self.shop.yk
        with patch.object(yk,'create_payment',self._orig_yk_create),patch.object(yk,'_auth_header',return_value='fake'),patch.object(yk,'httpx',types.SimpleNamespace(AsyncClient=FakeClient)):
            await self.call(self.owner,'create',**self.offer_form())
        self.assertEqual(sent[0]['amount'],dict(currency='RUB',value='100.00'))
        self.assertEqual(sent[0]['receipt']['items'][0]['amount'],sent[0]['amount'])
        self.assertIn('2 000',sent[0]['receipt']['items'][0]['description'])


    async def test_same_share_link_after_rechecks(self):
        await self.order()
        bot=AsyncMock()
        await asyncio.gather(*(self.shop.reconcile(self.payment['id'],self.payment,bot) for _ in range(2)))
        bot.send_message.assert_not_called()
        row=await self.activate()
        self.assertEqual(row['delivery'],'share')
        self.assertFalse(row['sent'])
        self.assertEqual((await self.call(self.guest,'mine'))['orders'][0]['url'],row['url'])
        self.assertEqual((await self.call(self.owner,'list'))['totals']['sold'],1)

    async def test_no_manual_send_or_retry(self):
        await self.order()
        await self.activate()
        self.assertFalse((await self.call(self.owner,'manual'))['orders'])
        await self.call(self.guest,'retry',409,oid=self.oid)
        await self.call(self.owner,'sent',409,oid=self.oid)
        self.assertEqual((await self.activate())['delivery'],'share')

    async def test_no_link_in_staff_report_or_other_account(self):
        await self.order()
        row=await self.activate()
        self.assertIn('url',row)
        self.assertFalse((await self.call(self.owner,'mine'))['orders'])
        await self.call(self.owner,'status',404,oid=self.oid)
        entry=(await self.call(self.owner,'list'))['orders'][0]
        self.assertFalse({'url','token','contact','receipt','code'} & entry.keys())

    async def test_private_receipt_and_personal_greeting(self):
        await self.order(greeting='Поздравляю! 🎁')
        row=await self.activate()
        raw=self.shop.get("SELECT * FROM app_gifts")
        self.assertFalse(self.shop.info(raw)['contact'])
        self.assertNotIn('buyer@example.com',raw['details'])
        self.assertNotIn('receipt',row)
        view=(await self.call(None,'view',token=row['url'].split('#')[1]))['gift']
        self.assertEqual(view['greeting'],'Поздравляю! 🎁')
        self.assertFalse({'receipt','contact','buyer','token'} & view.keys())

    async def test_self_without_recipient(self):
        await self.order(kind='self',name='')
        row=await self.activate()
        self.assertEqual(row['kind'],'self')
        self.assertIn('url',row)
        self.assertNotIn('contact',row)
        view=await self.call(None,'view',token=row['url'].split('#')[1])
        self.assertEqual(view['gift']['greeting'],'')

    async def test_issued_order_preserves_prior_delivery(self):
        await self.order(kind='self')
        url=(await self.activate())['url']
        with self.database._db() as con:
            con.execute("UPDATE app_gifts SET delivery='sent',sent=?",(self.shop.now(),))
        await self.shop.reconcile(self.payment['id'],self.payment,None)
        row=await self.activate()
        self.assertEqual((row['delivery'],row['url']),('sent',url))

    async def test_default_link_without_channel(self):
        form={k:v for k,v in self.form.items() if k!='channel'}
        await self.call(self.guest,'create',**form)
        row=self.shop.get("SELECT * FROM app_gifts")
        self.assertEqual(self.shop.info(row)['channel'],'share')
        self.assertEqual(row['due'],0)

    async def test_resume_guest(self):
        original=await self.call(self.guest,'create',**self.form)
        oid=original['order_id']
        body=dict(oid=oid,expected_price=5000)
        await self.call(self.owner,'resume',409,**body)
        await self.call(self.guest,'resume',409,oid=oid,expected_price=2000)
        for _ in range(2):
            self.assertEqual(await self.call(self.guest,'resume',**body),original)
        self.assertEqual(len(self.yk_payments),1)
        self.assertTrue((await self.call(self.guest,'mine'))['orders'][0]['resumable'])
        p=next(iter(self.yk_payments.values()))
        p.update(status='succeeded',paid=True,amount=dict(value='5000.00',currency='RUB'))
        await self.call(self.guest,'resume',409,**body)
        row=(await self.call(self.guest,'mine'))['orders'][0]
        self.assertNotIn('resumable',row)
        self.assertEqual(row['balance'],5000)


for name in dir(base.ClubAcceptanceTestCase):
    if name.startswith("test_"):
        setattr(Gifts,name,None)

