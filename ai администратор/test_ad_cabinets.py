import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import ad_cabinets as a


class Accounts(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.credentials={'vk':dict(client_id='fake-App_123',client_secret='fake-secret'), 'direct':dict(token='fake-direct')}
        self.states={'vk':'active','direct':'ON'}
        for p in (patch.object(a,'VAULT',self.root),patch.object(a,'http',side_effect=self.http),
                  patch.dict(sys.modules,config=SimpleNamespace(PII_ENCRYPTION_KEY=base64.urlsafe_b64encode(b'A'*32)))):
            p.start()
            self.addCleanup(p.stop)

    def http(self,method,url,token=None,**kw):
        if url.endswith('oauth2/token.json'):
            assert kw['data']==dict(grant_type='client_credentials',**self.credentials['vk'])
            return {'access_token':'fake-vk','expires_in':'86400'}
        if url.startswith(a.VK):
            assert token=='fake-vk'
            row=dict(id=48,name='VK <ad>',status=self.states['vk'],budget_limit_day='900.50',budget_limit=None)
            if method=='GET':
                if url.endswith('/48.json'):return row
                return {'count':1,'items':[row]}
            self.fail("VK campaign mutation attempted")
        assert url==a.YA and token=='fake-direct' and method=='POST'
        data=kw['json']
        if data['method']=='get':
            return dict(result={'Campaigns':[dict(Id=48,Name='Поиск',State=self.states['direct'],
                            Status='ACCEPTED',Currency='RUB',DailyBudget={'Amount':1200000000})]})
        self.fail("Direct campaign mutation attempted")

    def link(self,p):
        self.assertEqual(a.provision({'provider':p,'credentials':self.credentials[p]}),'checked')
        self.assertNotIn(b'fake-',(self.root/(p+'.enc')).read_bytes())
        self.assertEqual(a.load(p),self.credentials[p])
        self.assertNotIn('fake-',str(self.call(p,'list')))

    def call(self,p,op,s='owner',**fields):
        return a.dispatch(dict(operation='cabinet_'+op,provider=p,**fields),s)

    def test_missing_and_invalid(self):
        self.assertEqual(self.call('direct','list')['state'],'missing')
        self.assertEqual(self.call('../vk','list')['state'],'invalid')
        self.assertEqual(self.call('vk','list',page=-1)['state'],'invalid')
        self.assertEqual(self.call('vk','create')['state'],'read_only')
        self.assertEqual(self.call('vk','apply',confirm=True)['state'],'read_only')
        self.assertFalse(a.http.called)

    def test_safe_storage(self):
        self.link('vk')
        with self.assertRaisesRegex(a.Failure,'exists'):a.store_new('vk',self.credentials['vk'])
        os.chmod(self.root/'vk.enc',0o644)
        self.assertEqual(self.call('vk','list')['state'],'storage')

    def test_old_clients_receive_no_controls(self):
        for provider,states in [('direct',('ON','SUSPENDED')),('vk',('active','blocked'))]:
            self.link(provider)
            for state in states:
                self.states[provider]=state
                response=self.call(provider,'list')
                self.assertTrue(response['readOnly'])
                row=response['items'][0]
                self.assertEqual(row['id'],'48')
                self.assertIsNone(row['action'])
                self.assertNotIn('revision',row)
                self.assertNotIn('ticket',response)

    def test_confirmed_action_never_touches_provider(self):
        for provider in ('vk','direct'):
            self.link(provider)
            a.http.reset_mock()
            for operation in ('apply','review'):
                for intent in ('pause','resume'):
                    result=self.call(provider,operation,confirm=True,intent=intent,
                                     ticket='old',campaign_id='48',revision='old')
                    self.assertEqual(result,{'state':'read_only'})
            a.http.assert_not_called()

    def test_session_required(self):
        self.assertEqual(self.call('vk','list',s='')['state'],'invalid')
        a.http.assert_not_called()

    def test_list_pages(self):
        for provider in ('vk','direct'):
            self.link(provider)
            a.http.reset_mock()
            self.assertEqual(self.call(provider,'list',page=3)['page'],3)
            kwargs=a.http.call_args.kwargs
            if provider=='vk':
                self.assertEqual(kwargs['params']['offset'],3*a.PAGE)
            else:
                self.assertEqual(kwargs['json']['params']['Page']['Offset'],3*a.PAGE)

    def test_status_from_provider(self):
        for p in ('vk','direct'):
            self.link(p)
            self.states[p]='blocked' if p=='vk' else 'SUSPENDED'
            row=self.call(p,'list')['items'][0]
            self.assertEqual(row['status'],'Остановлена')
            self.assertIsNone(row['action'])

    def test_amount_and_draft(self):
        self.link('direct')
        self.assertEqual(self.call('direct','list')['items'][0]['day'],'1200 RUB')
        self.assertIsNone(a.campaign('direct',dict(Id=1,Name='n',State='ON',Status='DRAFT',Currency='RUB'))['action'])
        self.assertIsNone(a.campaign('vk',dict(id=1,name='n',status='deleted'))['action'])
        self.assertIsNone(a.money('-1','RUB'))

    def test_no_credentials_on_error(self):
        a.http.side_effect=a.Failure('rejected')
        with self.assertRaises(a.Failure):
            a.provision(dict(provider='direct',credentials=self.credentials['direct']))
        self.assertFalse(list(self.root.iterdir()))
