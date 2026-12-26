"""Reproduce the two CEO failures, without a network or a live salon."""
import json
import unittest
from unittest.mock import patch
from datetime import datetime
from types import SimpleNamespace

import test_club_acceptance as fixtures
fixtures._ensure_test_config()
import club_insights as ci
import owner_dialogue as od
import owner_agent as agent

QUESTION = 'Кто лидер по количеству клиентов среди барберов'
TYPO = 'Кто Лидин среди мастеров в этом месяце по количеству клиентов'
ARGS = dict(group_by_master=True,start_date='2026-12-01',end_date='2026-12-17',metric='guests')
READ = dict(name='compare_visit_metrics',args=ARGS)
ECHO = 'Сравнение метрик по мастерам. Параметры среза: '+json.dumps([READ])
ANSWER = 'С 1 по 17 декабря лидирует М2 — 2 уникальных клиента.'


def say(s):
    return dict(role='assistant',content=s)


def report():
    return dict(role='assistant',content=None,tool_calls=[dict(type='function',id='read1',
            function=dict(name=READ['name'],arguments=json.dumps(ARGS)))])


class Natural(unittest.TestCase):
    def setUp(self):
        now=datetime(2026,12,17,18,21,tzinfo=ci.TZ)
        events=[[1,1,111,'2023-01-03 10:00',1,60,1000]]
        for i,(cid,sid) in enumerate([(1,111)]*3+[(1,222),(2,222)],2):
            events.append([i,cid,sid,f'2026-12-0{i} 10:00',1,60,1000])
        self.d=ci.Directory(dict(branch=ci.BRANCH,events=events,updated=now.timestamp(),payments={},
                    contacts={'1':['Тест Лидин','fake1','1234'],'2':['Гость','fake2','5678']}),
                    now,{111:dict(name='Тест Альфа'),222:dict(name='Тест Бета')})
        self.yc=SimpleNamespace(company_id=ci.BRANCH)
        self.history=[dict(question='Сколько визитов за месяц?',reply=ECHO,reads=[READ])]
        self.addCleanup(patch.stopall)
        patch.object(od,'context_for',side_effect=lambda o,d,q,x:dict(question=q,notes=[],history=self.history)).start()
        patch.object(od.db,'get_setting',return_value='60').start()
        self.complete=patch.object(agent.llm,'complete').start()

    def ask(self,q,*messages):
        self.complete.side_effect=messages
        r=od.reply(self.yc,self.d,1,q,None)
        self.assertIsNone(agent._PROTOCOL.search(r['reply']))
        self.assertNotIn('Параметры среза',str(self.complete.call_args_list))
        return r

    def test_typo_reaches_real_aggregation(self):
        r=self.ask(TYPO,report(),say(ANSWER))
        self.assertIn('лидирует Тест Бета',r['reply'])
        self.assertNotIn('Лидин',str(self.complete.call_args_list))
        self.assertNotIn('Тест Бета',str(self.complete.call_args_list))
        self.assertEqual(r['context']['reads'],[READ])
        self.assertEqual(r['context']['reply'],ANSWER)
        data=json.loads(self.complete.call_args.args[0][-1]['content'])
        self.assertEqual(data['current']['by_master']['М1']['unique_guests'],1)
        self.assertEqual(data['current']['by_master']['М1']['visits'],3)
        self.assertEqual(data['current']['guest_leaders'],['М2'])

    def test_recover_from_text_without_executing_it(self):
        r=self.ask(QUESTION,say(ECHO),report(),say(ANSWER))
        self.assertIn('Тест Бета',r['reply'])
        self.assertEqual(self.complete.call_count,3)
        self.assertEqual(r['context']['reply'],ANSWER)
        self.assertEqual(len(r['context']['reads']),1)
        messages=self.complete.call_args_list[0].args[0]
        meta=json.loads(messages[0]['content'].splitlines()[-1])
        self.assertEqual(meta['prior_filters'][0]['filters'][0]['start_date'],ARGS['start_date'])
        self.assertTrue(all(not agent._PROTOCOL.search(m['content']) for m in messages[1:]))

    def test_recovery_after_verified_read_does_not_requery(self):
        r=self.ask(QUESTION,report(),say(ECHO),say(ECHO))
        self.assertIn('Лидер Тест Бета',r['reply'])
        self.assertIn('По мастерам · уникальные гости',r['reply'])
        self.assertEqual(self.complete.call_count,3)
        self.assertNotIn('Параметры среза',str(r))

    def test_never_dispatch_content_and_never_replay_it(self):
        bad='[{"name":"manage_owner_memory","args":{"action":"forget","note_id":1}}]'
        with patch.object(agent,'_perform') as execute:
            r=self.ask('Как лучше удержать гостей?',say(bad),say('Спроси, понравилась ли стрижка.'))
        execute.assert_not_called()
        self.assertEqual(r['reply'],'Спроси, понравилась ли стрижка.')
        self.assertNotIn(bad,str(self.complete.call_args_list))

    def test_general_question_and_business_context(self):
        self.history.append(dict(question='Мне нужна идея',reply='Можно записать подкаст.',reads=[
            dict(name='get_finance_report',args=dict(start_date='команда',end_date='ещё')),
            dict(name='manage_owner_memory',args=dict(action='list')),None]))
        r=self.ask('Как объяснить JSON?',say('JSON хранит данные. Например, {"цвет":"лайм"}.'))
        self.assertIn('лайм',r['reply'])
        self.assertEqual(self.complete.call_count,1)
        messages=self.complete.call_args.args[0]
        self.assertIn('Можно записать подкаст.',str(messages))
        self.assertNotIn('команда',str(messages))

    def test_protocol_variants(self):
        for s in ('<tool_call>…</tool_call>',"get_finance_report(start_date='…')",
                  '{"group_by_master":true}',ECHO,'<｜DSML｜function_calls>'):
            self.assertRegex(s,agent._PROTOCOL)

