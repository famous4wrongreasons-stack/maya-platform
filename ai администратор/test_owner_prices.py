"""Fixture tariffs are deliberately different from the public listing. No YCLIENTS or LLM calls."""
import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_club_acceptance as base
base._ensure_test_config()

import club_insights as ci
import owner_tools
import owner_dialogue as od
import owner_agent as agent
import llm_provider
from owner_grounding import grounded

NOW = datetime(2026, 12, 17, 17, 59, tzinfo=ci.TZ)
PRICES = 'get_service_prices'
MARKET = 'get_market_and_ads_summary'


def entry(title, lo, hi=None, **kw):
    return dict(title=title, price_min=lo, price_max=lo if hi is None else hi, **kw)


def response(*rows):
    return dict(success=True, data=dict(services=list(rows)))


def call(name, ident='a', **args):
    return dict(role='assistant',content=None,tool_calls=[dict(type='function',id=ident,
                function=dict(name=name,arguments=json.dumps(args)))])


def say(text):
    return dict(role='assistant',content=text)


class PriceSources(unittest.TestCase):
    def setUp(self):
        self.yc=SimpleNamespace(company_id=ci.BRANCH, _get=Mock())
        self.d=ci.Directory(dict(branch=ci.BRANCH, updated=NOW.timestamp(), contacts={},events=[],payments={}),
                            NOW, {101:{'name':'Тест Первый'},102:{'name':'Тест Второй'}})
        self.values={101:2000,102:2000}
        self.labels=od.aliases(self.d)
        self.cache={}
        self.tariffs=Mock(return_value=[])
        self.snapshot=dict(observed_at=NOW.isoformat(), status='ok', summary=dict(
            own_haircut_price_rub=800,market_median_haircut_price_rub=800, competitors_scanned=29,
            own_rating=5,own_reviews_count=560),leaders=[
                dict(name='Другая компания',branch_id='99999',reviews_count=952,haircut_price_from_rub=600)])
        for p in (patch('competitor_prices.prefetch_haircuts'),
                  patch('competitor_prices.verified_haircuts', self.tariffs),
                  patch('market_intelligence.market_snapshot', return_value=self.snapshot),
                  patch('ad_performance.last',return_value=(None,None))):
            p.start()
            self.addCleanup(p.stop)
        def read(path, params):
            if path!='book_services/503759' or set(params) != {'staff_id'}:raise AssertionError()
            amount=self.values[params['staff_id']]
            if not amount:raise TimeoutError('private')
            return response(entry('Укладка',800),entry('Детская стрижка',1700),
                            entry('Мужская стрижка',amount,comment='Тест Первый, +70000000000'),
                            entry('Стрижка под насадку',1200))
        self.yc._get.side_effect=read

    def read(self, name=MARKET, **args):
        return owner_tools.execute(name,args,yc=self.yc,d=self.d,labels=self.labels,limit=60,price_cache=self.cache)

    def turn(self, q, seq, history=()):
        context=dict(history=history,notes=[],question=q)
        with patch.object(llm_provider,'complete',side_effect=seq) as model:
            result=agent._turns(od,self.yc,self.d,1,context,60)
        return result,model

    def test_screenshot(self):
        data=self.read(discount_percent=25)
        own=data['our_haircut_yclients']
        self.assertEqual(own['source'],'YCLIENTS')
        self.assertEqual(own['services'],[dict(service='Мужская стрижка',staff_codes=['М1','М2'],
                                              price_rub=2000,after_discount_rub=1500,saving_rub=500)])
        self.assertNotIn('800',str(own))
        self.assertNotIn('our_price_rub',data['market'])
        self.assertNotIn('800',str(data['market']))
        self.assertNotIn('600',str(data['market']))
        self.assertEqual(data['market']['haircut_comparison']['state'],'not_comparable')
        self.assertEqual(data['competitor_haircuts']['state'],'unavailable')
        self.assertTrue(grounded('Цена в 2ГИС указана без состава услуги.',[data]))
        self.assertFalse(grounded('Медиана цен 2ГИС 800 ₽. У лидеров 600 ₽.',[data]))
        self.assertEqual(data['market']['our_reviews'],560)
        self.assertTrue(grounded('У нас стрижка 2 000 ₽. Скидка 25% — экономия 500 ₽. К оплате 1 500 ₽.',[data]))
        self.assertFalse(grounded('У нас стрижка 7777 ₽.',[data]))

    def test_comparable_sources_use_regular_tariffs_without_revealing_names(self):
        item=dict(name='Название сети',url='https://oldboybarbershop.com/stavropol',checked_msk='17.12.2026 17:58',
                  prices_rub=[1800,1500,1800],comment='не в модель')
        self.tariffs.return_value=[item,dict(item,prices_rub=['от 600'],url='https://other.example/')]
        data=self.read(discount_percent=25)
        rates=data['competitor_haircuts']
        self.assertEqual(rates['verified_salons'],1)
        self.assertEqual(rates['regular_tariffs'][0]['regular_prices_rub'],[1500,1800])
        self.assertEqual(data['_sources'][0],dict(title='П2 · Название сети',url=item['url']))
        self.read(discount_percent=15)
        self.tariffs.assert_called_once()
        text='В прайсе П2 стрижка 1 500 и 1 800 ₽. У нас 2 000 ₽, со скидкой 1 500 ₽. Одного салона для вывода о рынке мало.'
        result,model=self.turn('Сравни мужскую стрижку со скидкой 25% с рынком',[call(MARKET,discount_percent=25),say(text)])
        self.assertEqual(result['reply'],text)
        self.assertEqual(result['sources'][0]['url'],item['url'])
        for marker in ('Название сети','oldboybarbershop.com','не в модель','Другая компания','haircut_from_rub'):
            self.assertNotIn(marker,str(model.call_args))

    def test_market_history_rechecked_without_repeating_wrong_minimum(self):
        history=[dict(question='Как скидка для новых гостей?',reply='У конкурентов от 600 ₽. Наши 1500 ₽ выше рынка.',
                      reads=[dict(name=MARKET,args=dict(discount_percent=25))])]
        text='За стрижку сэкономят 500 ₽. Цену той же услуги у конкурентов я пока не подтвердила.'
        result,model=self.turn('А ты уверена?', [call(MARKET,discount_percent=25),say(text)],history)
        self.assertEqual(result['reply'],text)
        self.assertIn('discount_percent',str(model.call_args))
        self.assertNotIn('выше рынка',str(model.call_args))
        self.assertNotIn('600 ₽',str(model.call_args))
        self.assertIn('Как скидка для новых гостей?',str(model.call_args))
        self.assertIn('market_scope',result['context'])

    def test_sources_fail_independently(self):
        self.tariffs.side_effect=TimeoutError('private')
        data=self.read()
        self.assertEqual(data['our_haircut_yclients']['state'],'ok')
        self.assertEqual(data['market']['our_reviews'],560)
        self.assertEqual(data['competitor_haircuts']['state'],'unavailable')
        self.assertNotIn('private',str(data))

    def test_price_per_barber_and_cache_per_turn(self):
        self.values[102]=1800
        self.assertEqual(len(self.read()['our_haircut_yclients']['services']),2)
        result=self.read(PRICES,staff_code='М2',discount_percent=12.5)['our_services_yclients']
        self.assertEqual(len(result['services']),4)
        self.assertTrue(all(r['staff_codes']==['М2'] for r in result['services']))
        row=next(r for r in result['services'] if r['service']=='Мужская стрижка')
        self.assertEqual(row['after_discount_rub'],1575)
        self.assertEqual(self.yc._get.call_count,2)
        self.values[102]=2300
        self.cache={}
        self.assertEqual(self.read()['our_haircut_yclients']['services'][1]['price_rub'],2300)

    def test_outage_and_stale_public_snapshot(self):
        self.values[101]=None
        part=self.read()['our_haircut_yclients']
        self.assertEqual(part['state'],'partial')
        self.assertEqual(part['unverified_staff'],['М1'])
        self.values[102]=None
        self.cache={}
        data=self.read()
        self.assertEqual(data['our_haircut_yclients']['services'],[])
        self.assertEqual(data['our_haircut_yclients']['state'],'unavailable')
        self.assertNotIn('private',str(data))
        self.cache={}
        self.values[102]=2100
        self.snapshot['stale']=True
        data=self.read()
        self.assertEqual(data['market']['state'],'stale')
        self.assertEqual(data['our_haircut_yclients']['services'][0]['price_rub'],2100)

    def test_range_and_missing_haircut(self):
        self.yc._get.side_effect=None
        self.yc._get.return_value=response(entry('Детская стрижка',800),entry('Мужская стрижка + борода',2300),
                                           entry('Укладка',700,900))
        self.assertFalse(self.read()['our_haircut_yclients']['services'])
        row=next(r for r in self.read(PRICES,discount_percent=10)['our_services_yclients']['services']
                 if r['service']=='Укладка')
        self.assertEqual(row['minimum']['after_discount_rub'],630)
        self.assertEqual(row['maximum']['after_discount_rub'],810)
        self.assertNotIn('price_rub',row)

    def test_invalid_scope_and_values(self):
        for kwargs in (dict(staff_code='М9'),dict(staff_id=101),dict(discount_percent=True),
                       dict(discount_percent=101),dict(discount_percent=-1),dict(discount_percent=float('nan'))):
            with self.assertRaises(ValueError):self.read(PRICES,**kwargs)
        self.yc._get.assert_not_called()
        self.yc._get.side_effect=None
        for attrs in (dict(company_id=77),dict(staff_id=103),dict(price_max=0),
                      dict(price_min='NaN'),dict(price_min=-1)):
            self.cache={}
            self.yc._get.return_value=response({**entry('Мужская стрижка',2000),**attrs})
            self.assertFalse(self.read()['our_haircut_yclients']['services'])

    def test_dialogue_preserves_creative_text_and_rechecks(self):
        text='Я бы вынесла на первый план знакомство с мастером. При скидке 25% первая стрижка обойдётся в 1 500 ₽.'
        result,model=self.turn('Чё думаешь насчёт рекламы со скидкой?', [call(MARKET,discount_percent=25),say(text)])
        self.assertEqual(result['reply'],text)
        self.assertEqual(model.call_count,2)
        for marker in ('Другая компания','Тест Первый','+70000000000','own_haircut_price_rub'):
            self.assertNotIn(marker,str(model.call_args))
        self.values[101]=2400
        result,model=self.turn('А если тока у меня и 15%?', [call(PRICES,staff_code='М1',discount_percent=15),
                        say('Получится 2 040 ₽, экономия 360 ₽.')],[result['context']])
        self.assertIn('2 040',result['reply'])
        self.assertIn('насчёт рекламы',str(model.call_args))
        self.assertEqual(self.yc._get.call_count,3)

    def test_free_ideas_require_no_catalogue(self):
        text='Я бы показала короткое видео со стрижкой до и после. Хочешь, набросаю сценарий?'
        result,model=self.turn('Как преподнести акцию без цифр?', [say(text)])
        self.assertEqual(result['reply'],text)
        self.yc._get.assert_not_called()
        self.assertEqual(model.call_count,1)

