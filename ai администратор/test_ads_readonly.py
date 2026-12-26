"""Ad read-only boundary, from the authenticated HTTP endpoint to the provider transport."""
import unittest
from unittest.mock import patch

import test_club_acceptance as base

base._ensure_test_config()
import ad_cabinets as ads
import ad_performance as metrics


class Endpoint(base.ClubAcceptanceTestCase):
    async def request(self, token, operation, **fields):
        return await self.client.post('/api/club/report', headers={'X-Session-Token':token},
            json=dict(mode='growth', operation=operation, **fields))

    async def test_disabled_even_with_confirmation(self):
        token=await self._login_via_telegram_bot(base.OWNER_TG_ID,'Тест')
        with patch.object(ads,'load') as load, patch.object(ads,'http') as provider:
            for op in ('campaign_plan','campaign_review','campaign_launch','campaign_cancel','campaign_limit',
                       'cabinet_review','cabinet_apply','cabinet_pause','campaign_copy'):
                for account in ('vk','direct'):
                    with self.subTest(op=op,account=account):
                        res=await self.request(token,op,provider=account,ticket='legacy',job='a'*32,
                                               revision='old',amount=5000,confirm=True,intent='resume')
                        self.assertEqual(res.status,409)
                        self.assertIn('только просмотр',(await res.json())['message'])
            load.assert_not_called()
            provider.assert_not_called()

    async def test_views_keep_owner_and_unlock_checks(self):
        with patch.object(ads,'load') as load, patch.object(metrics,'result') as report:
            for uid in (base.GUEST_1_TG_ID,base.MASTER_ILYA_TG_ID,339683535,base.OWNER_TG_ID):
                token=await self._login_via_telegram_bot(uid,'Тест')
                if uid == base.OWNER_TG_ID:
                    self.proofs[token].pop('finance_grant')
                for op in ('cabinet_list','campaign_history','ad_performance','ad_link','cabinet_apply','campaign_launch'):
                    with self.subTest(op=op, uid=uid):
                        res=await self.request(token,op,provider='vk',role='owner',confirm=True)
                        self.assertEqual(res.status,423 if uid==base.OWNER_TG_ID else 403)
            load.assert_not_called()
            report.assert_not_called()

    async def test_list_statistics_links_and_history(self):
        token=await self._login_via_telegram_bot(base.OWNER_TG_ID,'Тест')
        fixture={'count':1,'items':[dict(id=9,name='Демо',status='active',budget_limit=500)]}
        with patch.object(ads,'load',return_value={}),patch.object(ads,'get_token',return_value='fake'), \
             patch.object(ads,'http',return_value=fixture) as provider, \
             patch.object(metrics,'result',return_value={'state':'loading'}):
            res=await self.request(token,'cabinet_list',provider='vk',confirm=True,intent='pause')
            self.assertEqual(res.status,200)
            data=(await res.json())['cabinet']
            self.assertTrue(data['readOnly'])
            self.assertIsNone(data['items'][0]['action'])
            self.assertEqual(data['items'][0]['status'],'Активна')
            self.assertEqual((await (await self.request(token,'ad_performance')).json())['performance']['state'],'loading')
            link=await (await self.request(token,'ad_link',source='vk',ad='42')).json()
            self.assertEqual(metrics.read_link(link['ref']),('vk','42'))
            history=await (await self.request(token,'campaign_history')).json()
            self.assertEqual(history['campaign'],{'readOnly':True,'items':[]})
            self.assertEqual(provider.call_count,1)
            self.assertEqual(provider.call_args.args[:2],('GET',ads.VK+'ad_plans.json'))


class RequestPolicy(unittest.TestCase):
    def test_direct_transport_denies_commands(self):
        import requests
        with patch.object(requests,'Session',create=True) as session:
            for method in ('add','update','delete','suspend','resume','moderate','archive'):
                with self.subTest(method=method), self.assertRaisesRegex(ads.Failure,'read_only'):
                    ads.http('POST',ads.YA,'test',json={'method':method,'params':{}})
            session.assert_not_called()

    def test_vk_transport_denies_commands(self):
        import requests
        with patch.object(requests,'Session',create=True) as session:
            for path in ('ad_plans.json','ad_plans/8.json','banners.json','content/static.json'):
                for method in ('DELETE','POST','PUT','PATCH'):
                    with self.subTest(path=path, method=method), self.assertRaisesRegex(ads.Failure,'read_only'):
                        ads.http(method,ads.VK+path,'test',json={'status':'active'})
            session.assert_not_called()

    def test_exact_request_shapes(self):
        query={'json':{'method':'get','params':{}}}
        for path in (ads.YA,metrics.DIRECT+'clients'):
            self.assertTrue(ads.allowed_request('POST',path,query))
            self.assertFalse(ads.allowed_request('POST',path,dict(query,data='other')))
        for path in (ads.VK+'ad_plans/25.json',ads.VK+'banners.json',ads.VK+'statistics/banners/day.json',
                     ads.VK+'ad_plans.json','https://ads.vk.ru/api/v3/user.json'):
            self.assertTrue(ads.allowed_request('GET',path,{'params':{}}))
            self.assertFalse(ads.allowed_request('GET',path,{'params':{},'json':{}}))
        self.assertFalse(ads.allowed_request('GET','https://example.org/',{'params':{}}))

    def test_vk_token_renewal_remains_possible(self):
        url=ads.VK+'oauth2/token.json'
        grant=dict(client_id='fake',client_secret='fake',grant_type='client_credentials')
        self.assertTrue(ads.allowed_request('POST',url,{'data':grant}))
        grant.update(refresh_token='fake',grant_type='refresh_token')
        self.assertTrue(ads.allowed_request('POST',url,{'data':grant}))
        self.assertFalse(ads.allowed_request('POST',url,{'data':grant,'json':{}}))
        self.assertFalse(ads.allowed_request('POST',url,{'data':dict(grant,grant_type='other')}))


# Run the underlying acceptance suite separately, as in test_owner_growth.
for name in dir(base.ClubAcceptanceTestCase):
    if name.startswith('test_'):
        setattr(Endpoint, name, None)
