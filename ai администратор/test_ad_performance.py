import asyncio, unittest, json
from datetime import datetime, timedelta
from unittest.mock import patch, Mock, AsyncMock, MagicMock
import test_club_acceptance as base
base._ensure_test_config()
import ad_performance as p

now=datetime(2026,12,16,10,0,tzinfo=p.ci.TZ)
end=now.date()-p.DAY
start=end-27*p.DAY
vk=p.TARGET+'?utm_medium=cpc&utm_campaign=maya_local&utm_source=vk&utm_content=ad_'
direct=vk.replace('=vk','=yandex')
def row(rid,cid,days,url='',cost=2000,**kw):
    return dict(dict(id=rid,client={'id':cid},date=str(end-days*p.DAY)+' 11:00',attendance=1,
                     paid_full=1,from_url=url,services=[dict(title='Стрижка',cost=cost)]),**kw)
def prepare(rows,extra=()):
    all_rows=list(rows)+list(extra)
    events=[[r['id'],r['client']['id'],1,r['date'],1,60,2000] for r in all_rows if p.ci.attended(r)]
    contacts={str(r['client']['id']):['Демо','',''] for r in all_rows if r['client']['id']}
    data=dict(contacts=contacts,events=events,updated=now.timestamp(),full=now.timestamp())
    return p.ci.Directory(data,now,{1:{'name':'Мастер'}})
def period(rows,costs=None,extra=()):
    return p.measure(p.collect(prepare(rows,extra),rows,end),{'vk':('ok',costs or {}),'direct':('missing',{})},start,end)

class Metrics(unittest.TestCase):
    def test_strict(self):
        self.assertEqual(p.tag(vk+'197'),('vk','197'))
        self.assertEqual(p.tag(direct+'1'),('direct','1'))
        self.assertEqual(p.tag(vk.split('&utm_content')[0]),('vk',''))
        for bad in [vk+'1&utm_source=vk',vk+'77&ut'+'m_content=ad_55',vk+'2.5',vk+'-7',vk+'0',vk+'4&utm_medium=ppc',vk.replace('https','http')+'1',vk.replace('.com/','.com.test/')+'1',vk.replace('ad_','')+'7',vk+'5'*20]:
            self.assertIsNone(p.tag(bad))
    def test_paid_cohort(self):
        rows=[row(1,1,25,vk+'4'),row(2,1,25,vk+'4',500),row(3,1,2),row(4,1,0,direct+'9'),
              row(5,2,3,vk+'4'),row(6,3,0,vk+'4',paid_full=0),row(7,4,0,vk+'4',attendance=-1),
              row(8,0,0,vk+'4'),row(9,7,0,vk+'4',services=[dict(title='Сертификат',cost=800)])]
        r=period(rows,{('4',end):(41,75500)},[row(10,2,400)])
        c,d=r['channels']
        self.assertEqual((c['new'],c['returns'],c['repeaters'],c['firstSales'],c['cac']),(1,2,1,250000,75500))
        self.assertEqual((d['paid'],d['new'],d['spend'],d['balance']),(1,0,None,None))
        self.assertEqual(c['sales'],650000)
        self.assertEqual(r['overall']['sales'],1050000)
        self.assertEqual(r['overall']['unlinked'],1)
        self.assertEqual(r['overall']['unknown'],1)
        self.assertEqual(sum(r['series']),1050000)
        self.assertNotIn('Демо',json.dumps(r,ensure_ascii=False))
    def test_no_guessing(self):
        rows=[row(1,1,8,vk+'11'),row(2,1,8),row(3,2,2,direct+'4'),row(4,2,2,vk+'4')]
        r=period(rows,{('4',end):(50,84000)})
        self.assertTrue(all(c['new']==c['paid']==0 and c['cac'] is None for c in r['channels']))
        self.assertIsNone(r['channels'][0]['balance'])
        with self.assertRaises(ValueError):period(rows+[rows[0]])
    def test_return_after_window(self):
        r=period([row(1,1,87,vk+'7'),row(2,1,0)])
        c=r['channels'][0]
        self.assertEqual((c['new'],c['paid'],c['sales'],c['returns'],c['returnSales']),(0,0,0,1,200000))
    def test_advice(self):
        rows=[row(i,i,3,vk+('11' if i<6 else '22')) for i in range(1,11)]
        r=period(rows,{('11',end):(40,120000),('22',end):(32,240000),('33',end):(30,40000)})
        room=dict(people=[{}],missing=0)
        self.assertEqual(p.advice(r,dict(room,missing=1)),[])
        self.assertEqual(p.advice(r,dict(room,people=[])),[])
        suggestion=p.advice(r,room)[0]
        self.assertEqual((suggestion['donor'],suggestion['recipient'],suggestion['test']),('22','11',24000))
        self.assertEqual(r['channels'][0]['ads'][2]['signal'],'check_link')
        r['channels'][0]['ads'][0]['new']=4
        self.assertEqual(p.advice(r,room),[])
    def test_vk(self):
        metrics={'base':{'clicks':10,'spent':'30.45'}}
        data=[{'currency':'RUB'},{'count':1,'items':[{'id':1}]},{'items':[{'id':1,'rows':[dict(metrics,date=str(end))],'total':metrics}]}]
        with patch.object(p.ads,'http',side_effect=data) as http:
            self.assertEqual(p.vk_stats('demo',start,end),{('1',end):(10,3045)})
            self.assertTrue(all(c.args[0]=='GET' for c in http.call_args_list))
        with patch.object(p.ads,'http',side_effect=data[:2]+[{'items':[]}]):
            with self.assertRaises(ValueError):p.vk_stats('demo',start,end)
    def test_direct(self):
        import requests
        with patch.object(p.ads,'http',return_value={'result':{'Clients':[{'Currency':'RUB'}]}}),patch.object(requests,'Session',create=True) as request:
            client=request.return_value.__enter__.return_value
            result=client.post.return_value.__enter__.return_value
            result.status_code=200
            result.iter_content.return_value=[('Date\tAdId\tClicks\tCost\n'+str(end)+'\t17\t21\t1234.56\n').encode()]
            self.assertEqual(p.direct_stats('test',start,end),{('17',end):(21,123456)})
            self.assertEqual(client.post.call_args.args[0],p.DIRECT+'reports')
            result.status_code=202
            with self.assertRaisesRegex(p.ads.Failure,'pending'):p.direct_stats('test',start,end)
    def test_bad_data(self):
        for v in ('NaN','-1','Infinity'):
            with self.assertRaises(ValueError):p.amount(v)
        rows={}
        p.add(rows,7,str(end),0,80,start,end)
        with self.assertRaises(ValueError):p.add(rows,7,str(end),0,80,start,end)
        with self.assertRaises(ValueError):p.add(rows,8,str(end+p.DAY),0,80,start,end)
    def test_capacity(self):
        with patch('owner_growth.windows',return_value=([dict(minutes=n,staff=1,master='М',day=str(now.date()),start='12:00') for n in (59,85,120)],0)):
            room=p.capacity(None,None)
            self.assertEqual(room['people'][0]['hours'],3)

class Endpoint(base.ClubAcceptanceTestCase):
    async def test_private(self):
        async def req(uid):
            t=await self._login_via_telegram_bot(uid,'Тест')
            return await self.client.post('/api/club/report',headers={'X-Session-Token':t},json=dict(mode='growth',operation='ad_performance'))
        with patch.object(p,'result',new=AsyncMock(return_value={'state':'loading'})) as fn:
            for uid in [base.GUEST_1_TG_ID,base.MASTER_ILYA_TG_ID,339683535]:
                self.assertEqual((await req(uid)).status,403)
            fn.assert_not_called()
            res=await req(base.OWNER_TG_ID)
            self.assertEqual(res.status,200)
            self.assertEqual((await res.json())['performance']['state'],'loading')
            fn.assert_awaited_once()
    async def test_daily(self):
        p._jobs.clear()
        push=AsyncMock(return_value=1)
        idx=Mock(yc=object(),get=AsyncMock(return_value=prepare([])))
        with patch.object(p.ci,'_pages',return_value=[]),patch.object(p,'platform',return_value=('ok',{})),patch.object(p,'capacity',return_value={'people':[],'missing':0}),patch.object(p,'DAILY_PUSH',True),patch('config.FOUNDER_IDS',[base.OWNER_TG_ID],create=True),patch('master_maya.is_stas',return_value=True):
            self.assertEqual(await p.daily(idx,now-timedelta(seconds=1),push),1)
            push.assert_not_awaited()
            await asyncio.gather(p.daily(idx,now,push),p.daily(idx,now,push))
            self.assertEqual(idx.get.await_count,1)
            self.assertEqual((await p.result(idx,now))['state'],'ready')
            p.save(p.last(now)[1],now)
            await p.daily(idx,now,push)
            push.assert_awaited_once()
            self.assertEqual(push.await_args.args[0],base.OWNER_TG_ID)
            self.assertNotIn('₽',str(push.await_args))
            with self.database._db() as c:
                self.assertNotIn('channels',c.execute('SELECT summary FROM maya_ad_days').fetchone()[0])
        p._jobs.clear()
    async def test_failure(self):
        idx=Mock(get=AsyncMock(side_effect=ValueError('private')))
        p._jobs.clear()
        self.assertEqual(await p.result(idx,now),dict(state='unavailable'))
        self.assertEqual(await p.result(idx,now),dict(state='unavailable'))
        idx.get.assert_awaited_once()
        p._jobs.clear()
    async def test_signed_booking(self):
        async def api(token,route,body):
            return await self.client.post('/api/club/'+route,headers={'X-Session-Token':token},json=body)
        guest=await self._login_via_telegram_bot(base.GUEST_1_TG_ID,'Демо')
        owner=await self._login_via_telegram_bot(base.OWNER_TG_ID,'Тест')
        payload={'mode':'growth','operation':'ad_link','source':'vk','ad':'58'}
        self.assertEqual((await api(guest,'report',payload)).status,403)
        self.assertEqual((await api(owner,'report',dict(payload,ad='bad'))).status,400)
        ref=(await (await api(owner,'report',payload)).json())['ref']
        self.assertEqual(p.read_link(ref),('vk','58'))
        self.assertIsNone(p.read_link(ref.replace('vk.58','vk.1')))
        req={'staff_id':1460233,'service_ids':[101],'date':'2027-01-05','time':'14:00','request_id':'demo-1','ad_ref':ref}
        res=await api(guest,'book',req)
        self.assertEqual(res.status,200)
        rid=(await res.json())['record_id']
        dup=await api(guest,'book',dict(req,ad_ref=p.link('direct','23')))
        self.assertEqual((await dup.json())['record_id'],rid)
        refs=p.booking_refs(end)
        self.assertEqual(list(refs.values()),[('vk','58')])
        rec=row(rid,1,0)
        records=p.collect(prepare([rec]),[rec],end,refs)
        stats=p.measure(records,{'vk':('ok',{('58',end):(2,20000)}),'direct':('missing',{})},start,end)
        self.assertEqual(stats['channels'][0]['ads'][0]['cac'],20000)
        self.assertEqual(stats['overall']['linked'],1)
        self.assertFalse(p.booking_refs(end+150*p.DAY))
        rec['from_url']=direct+'1'
        self.assertFalse(p.collect(prepare([rec]),[rec],end,refs)[0][0][1])
    async def test_bad_link_does_not_break_booking(self):
        guest=await self._login_via_telegram_bot(base.GUEST_1_TG_ID,'Гость')
        res=await self.client.post('/api/club/book',headers={'X-Session-Token':guest},json={'staff_id':1460233,'service_ids':[101],'date':'2027-01-05','time':'14:00','request_id':'test2','ad_ref':'vk.58.'+'0'*32})
        self.assertEqual(res.status,200)
        self.assertFalse(p.booking_refs(end))
