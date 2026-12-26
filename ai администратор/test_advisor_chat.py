"""Synthetic multi-turn and transport checks. No sockets or customer data."""
import unittest
import json
from types import SimpleNamespace as Box
from unittest.mock import patch, Mock
from test_owner_natural import say, report, ANSWER, QUESTION
import owner_agent as agent
import owner_dialogue as od
import owner_grounding as proof
from owner_analytics import Clarify
import llm_provider as llm
_real_complete=llm.complete
from test_owner_natural import Natural as Fixture



def call(i, name, **args):
    return dict(role='assistant',content=None,reasoning_content='opaque',
                tool_calls=[dict(type='function',id=str(i),function=dict(name=name,arguments=json.dumps(args)))])


class OwnerAdvice(unittest.TestCase):
    setUp=Fixture.setUp
    ask=Fixture.ask

    def test_history(self):
        turns=[dict(question='Открытие филиала',reply='Обсудили новую точку.')]+[
            dict(question='Другой разговор '+str(i),reply='Обсудили.') for i in range(75)]
        seen=agent._history(dict(question='А насчёт филиала какие новые идеи?',history=turns))
        self.assertEqual(seen[0]['question'],'Открытие филиала')
        self.assertEqual(seen[-1],turns[-1])
        self.assertIn(turns[-20],seen)
        self.assertNotIn(turns[3],seen)
        self.assertFalse(agent._deep(dict(question='Привет, как ты?')))
        self.assertTrue(agent._deep(dict(question='А если вдвое дешевле?')))
        self.assertNotIn('4500',agent._summary('За день 4500 ₽', [dict(name='get_owner_income')]))

    def test_deep_does_not_route_by_keyword(self):
        a=self.ask('Почему люди любят барбершопы?',say('Многим важны привычный мастер и комфорт.'))
        self.assertIn('комфорт',a['reply'])
        self.assertTrue(self.complete.call_args.kwargs['deep'])
        self.assertEqual(len(self.complete.call_args.kwargs['tools']),26)

    def test_real_dispatch_of_explicit_scenario(self):
        r=self.ask('Если цена 2 000 ₽ и скидка 25%, сколько остаётся?',
                   call(1,'model_unit_economics',price_rub=2000,discount_percent=25),
                   say('При скидке 25% цена составит 1 500 ₽.'))
        self.assertEqual(r['context']['reads'][0]['name'],'model_unit_economics')
        last=self.complete.call_args.args[0]
        self.assertEqual(json.loads(last[-1]['content'])['price_after_rub'],1500)
        self.assertEqual(last[-1]['tool_call_id'],'1')
        self.assertEqual(last[-2]['reasoning_content'],'opaque')
        self.assertNotIn('opaque',str(r))

    def test_extended_turns(self):
        messages=[call(i,'model_unit_economics',price_rub=1000,discount_percent=i*5) for i in range(1,6)]
        result=self.ask('Посчитай для цены 1000 ₽ скидки 5%, 10%, 15%, 20%, 25%.',
                        *messages,say('При скидке 25% останется 750 ₽.'))
        self.assertEqual(len(result['context']['reads']),5)
        self.assertEqual(self.complete.call_count,6)

    def test_wrong_master_retry(self):
        r=self.ask(QUESTION,report(),say('Лидирует М1 — 2 уникальных клиента.'),say(ANSWER))
        self.assertEqual(self.complete.call_count,3)
        self.assertIn('Тест Бета',r['reply'])

    def test_followup_retry_with_same_dates_and_real_results(self):
        self.history[0]['reply']=ANSWER
        q='А по визитам?'
        compare=report()
        fn=compare['tool_calls'][0]['function']
        fn['arguments']=json.dumps(dict(json.loads(fn['arguments']),metric='visits'))
        r=self.ask(q,say('У М2 350 визитов.'),compare,say('М1 — 3 визита.'))
        self.assertIn('Тест Альфа',r['reply'])
        self.assertEqual(r['context']['reads'][0]['args']['metric'],'visits')
        first,repair,final=self.complete.call_args_list
        self.assertNotIn('tool_choice',first.kwargs)
        self.assertEqual(repair.kwargs['tool_choice'],'required')
        self.assertFalse(repair.kwargs['deep'])
        self.assertFalse(final.kwargs['deep'])
        self.assertNotIn('tool_choice',final.kwargs)
        self.assertNotIn('manage_owner_memory',str(repair.kwargs['tools']))
        self.assertNotIn('yclients_propose_change',str(repair.kwargs['tools']))
        self.assertTrue(repair.args[0][-1]['content'].endswith(q))
        self.assertEqual(json.loads(final.args[0][-1]['content'])['current']['by_master']['М1']['visits'],3)

    def test_plain_followup_keeps_conversation_open(self):
        r=self.ask('А если просто поболтаем?',say('Давай. Как прошёл день?'))
        self.assertIn('Как прошёл день?',r['reply'])
        self.assertNotIn('tool_choice',self.complete.call_args.kwargs)
        self.assertEqual(self.complete.call_count,1)

    def test_failing_followup_through_transport(self):
        self.history[0]['reply']=ANSWER
        http=Mock()
        def server(url,*,json,**kwargs):
            self.assertEqual(url,'https://api.deepseek.com/chat/completions')
            body=json
            last=body['messages'][-1]
            if http.post.call_count==1:
                self.assertEqual(body['thinking']['type'],'enabled')
                self.assertIn('А по визитам?',last['content'])
                msg=say('Лидирует М2 — 120 визитов.')
            elif http.post.call_count==2:
                self.assertEqual(body['thinking']['type'],'disabled')
                self.assertEqual(body['tool_choice'],'required')
                self.assertNotIn('120 визитов',str(body))
                msg=call('visit','compare_visit_metrics',start_date='2026-12-01',end_date='2026-12-17',
                         group_by_master=True,metric='visits')
                del msg['reasoning_content']
            else:
                self.assertEqual(last['role'],'tool')
                self.assertEqual(last['tool_call_id'],'visit')
                self.assertIn('"visits":3',last['content'])
                self.assertNotIn('tool_choice',body)
                self.assertEqual(body['thinking']['type'],'disabled')
                msg=say('По визитам лидирует М1 — 3 визита.')
            response=Mock()
            response.json.return_value=dict(choices=[dict(message=msg,finish_reason='tool_calls' if 'tool_calls' in msg else 'stop')])
            return response
        http.post.side_effect=server
        with patch.object(llm,'complete',_real_complete),patch.object(llm,'_client',return_value=http), \
             patch.object(llm,'_setting',return_value='dummy'),patch.object(llm,'provider',return_value='deepseek'):
            result=od.reply(self.yc,self.d,1,'А по визитам?',None)
        self.assertEqual(http.post.call_count,3)
        self.assertIn('Тест Альфа',result['reply'])
        self.assertNotIn('120 визитов',str(result))

    def test_no_silent_mutation_on_recovery(self):
        with patch.object(od,'memory_command') as save:
            self.ask('А по визитам?',say('У М2 350 визитов.'),call(1,'manage_owner_memory',action='save'))
            save.assert_not_called()

    def test_conditions(self):
        proof.scenario_inputs('model_unit_economics',dict(price_rub=2500,volume=10,
                    minutes=60,discount_percent=25),'Цена 2,5 тыс ₽ за час, 10 услуг по 1 часу, скидка 25%')
        with self.assertRaises(Clarify):
            proof.scenario_inputs('model_unit_economics',dict(fixed_cost_rub=0),'10 услуг по 2 000 ₽')
        with self.assertRaises(Clarify):
            proof.scenario_inputs('get_capacity_plan',dict(hour_value_rub=2026),'на 17.12.2026')
        self.assertTrue(proof.grounded('Если бюджет 20 000 ₽, начнём с теста.',[],question='У меня 20 тыс.'))
        self.assertFalse(proof.grounded('Выручка 20 000 ₽.',[],question='У меня 20 тыс.'))
        self.assertTrue(proof.grounded('Привет! С чего начнём?',[]))

    def test_slots_and_stats_are_attributed(self):
        data=[dict(by_master={'М1':dict(starts=['12:00']),'М2':dict(starts=['15:00'])})]
        self.assertTrue(proof.grounded('Свободны М1 в 12:00 и М2 в 15:00.',data))
        self.assertFalse(proof.grounded('Свободны М1 в 15:00 и М2 в 12:00.',data))
        data=[dict(current=dict(by_master={'М1':dict(unique_guests=4,visits=6),'М2':dict(unique_guests=6,visits=9)}))]
        self.assertFalse(proof.grounded('У М1 6 клиентов.',data))
        self.assertTrue(proof.grounded('У М1 6 визитов, у М2 6 клиентов.',data))

    def test_time_spelling_and_ad_codes(self):
        a=[dict(as_of_msk='2026-12-17 11:00',by_master={'М1':dict(starts=['09:00'])})]
        self.assertTrue(proof.grounded('М1 свободен в 9:00',a))
        self.assertFalse(proof.grounded('Свободно в 11:00',a))
        b=[dict(total=dict(utilization_pct=75,busy_minutes=90))]
        for s in ('1 ч 30 мин','1,5 часа','90 минут'):
            self.assertTrue(proof.grounded('Загрузка 75%, занят '+s,b))
        self.assertFalse(proof.grounded('Занят 99 часов',b))
        proof.scenario_inputs('model_unit_economics',dict(price_rub=2000,minutes=90),'2к за 1 час 30 минут')
        ads=[dict(channels={'vk':dict(ads=[dict(code='VK-1',spend_rub=900)])})]
        self.assertTrue(proof.grounded('Расход по VK-1 составил 900 ₽.',ads))
        self.assertFalse(proof.grounded('Расход по VK-2 составил 900 ₽.',ads))

del Fixture


class Transport(unittest.TestCase):
    def test_prior_is_data_current_round_intact(self):
        first=dict(role='system',content='help')
        user=dict(role='user',content='ещё')
        tool=call('abc','test')
        old=[first,user,say('контекст'),user,tool,dict(role='tool',content='ok',tool_call_id='abc')]
        current=llm._thinking_inputs(old)
        self.assertEqual(current[-2:],old[-2:])
        self.assertIn('контекст',current[1]['content'])
        self.assertEqual(current[0],first)
        self.assertEqual(len(old),6)

    def test_rate_limit_retry_once_not_read_timeout(self):
        http=Mock()
        result=Mock()
        result.json.return_value={'choices':[{'message':say('Всё хорошо.'),'finish_reason':'stop'}]}
        error=Exception()
        error.response=Box(status_code=429,headers={'Retry-After':'0'})
        http.post.side_effect=[error,result]
        with patch.object(llm,'_client',return_value=http),patch.object(llm,'_setting',return_value='dummy'),patch.object(llm,'provider',return_value='deepseek'):
            r=llm.complete([dict(role='user',content='Привет')],deep=True)
            self.assertEqual(r['content'],'Всё хорошо.')
            self.assertEqual(http.post.call_count,2)
            self.assertEqual(http.post.call_args.kwargs['json']['reasoning_effort'],'high')
            http.post.side_effect=type('ReadTimeout',(Exception,),{})()
            self.assertRaises(RuntimeError,llm.complete,[])
            self.assertEqual(http.post.call_count,3)

