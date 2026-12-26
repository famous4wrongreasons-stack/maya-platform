"""Offline transport contracts. No access to the real config, model or customers."""
import json
import os
import sys
import types
import unittest
from unittest.mock import Mock, patch

import llm_provider as llm
from owner_grounding import grounded


class Provider(unittest.TestCase):
    def setUp(self):
        self.cfg = types.SimpleNamespace(DEEPSEEK_API_KEY='fake', AI_PROVIDER='gemini')
        self.http = Mock()
        self.billing = Mock()
        for wrapped in (patch.dict(os.environ, {}, clear=True),
                        patch.dict(sys.modules, {'config': self.cfg, 'ai_billing':self.billing}),
                        patch.object(llm, '_client', return_value=self.http)):
            wrapped.start()
            self.addCleanup(wrapped.stop)
        self.assistant = dict(role='assistant', content=None, tool_calls=[dict(
            type='function', id='c', function=dict(name='read', arguments='{}'),
            extra_content={'google':{'thought_signature':'opaque'}})])
        self.item=dict(finish_reason='tool_calls',message=self.assistant)
        self.http.post.return_value.json.return_value=dict(choices=[self.item])
        self.tools = [dict(type='function', function=dict(name='read', parameters={'type':'object','properties':{}}))]

    def test_default_and_keyless_switch(self):
        self.assertTrue(llm.enabled())
        for provider in ('gemini', 'deepseek', ''):
            self.cfg.AI_PROVIDER=provider
            llm.complete([], self.tools, role='ceo')
            request=self.http.post.call_args
            self.assertEqual(request.args[0], 'https://api.deepseek.com/chat/completions')
            self.assertEqual(request.kwargs['json']['tools'], self.tools)
            self.assertTrue(request.kwargs['json']['model'].startswith('deepseek-'))

    def test_gemini_role_and_round_trip(self):
        self.cfg.GEMINI_API_KEY = 'synthetic'
        for role, expected in (('client','gemini-2.5-flash'),('ceo','gemini-2.5-pro')):
            msg = llm.complete([],self.tools,role=role)
            tool = dict(role='tool',tool_call_id='c',content='{}')
            llm.complete([msg,tool],self.tools,role=role)
            req=self.http.post.call_args
            self.assertEqual(req.args[0], 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions')
            self.assertEqual(req.kwargs['headers']['Authorization'],'Bearer synthetic')
            body=req.kwargs['json']
            self.assertEqual(body['model'],expected)
            self.assertEqual(body['messages'][0],self.assistant)
            self.assertNotIn('thinking',body)
            self.assertNotIn('reasoning_effort',body)
        self.cfg.GEMINI_CLIENT_MODEL='gemini-custom-a'
        self.cfg.GEMINI_CEO_MODEL='gemini-custom-b'
        self.assertEqual(llm.model_name(),'gemini-custom-a')
        self.assertEqual(llm.model_name('ceo'),'gemini-custom-b')

    def test_opaque_metadata_and_incomplete_result(self):
        self.assistant.update(reasoning_content='opaque')
        self.assertEqual(llm.complete([],self.tools)['reasoning_content'],'opaque')
        self.item['finish_reason']='length'
        with self.assertRaises(ValueError): llm.complete([],self.tools)

    def test_no_keys_in_errors(self):
        self.http.post.side_effect=RuntimeError('sensitive')
        with self.assertRaisesRegex(RuntimeError,'chat unavailable') as caught:
            llm.complete([])
        self.assertNotIn('sensitive',str(caught.exception))
        self.cfg.DEEPSEEK_API_KEY=''
        with self.assertRaises(RuntimeError): llm.complete([])
        self.http.post.assert_called_once()

    def test_contacts(self):
        for text in ('Иванов Иван Петрович','иван петров','Пётр Иванов','мария иванова',
                     '+7 (000) 000-00-00','guest@example.org','Иван Петрович Иванов'):
            for part in text.split():
                if len(part)>3:self.assertNotIn(part, llm.redact(text))
        self.assertEqual(llm.redact('2026-12-01 — 2026-12-17'),'2026-12-01 — 2026-12-17')


class Grounding(unittest.TestCase):
    def test_numbers(self):
        facts=[dict(total_revenue=9200,goods_revenue=1000,visits=17,prior_to_date=dict(visits=11))]
        for text in ('Без товаров останется 8 200 ₽.','Доля товаров 10,87%.','Визитов больше на 6.',
                     'На 54,5% больше визитов.', 'За 1–17 декабря 2026 года выручка 9 200 ₽.'):
            self.assertTrue(grounded(text,facts),text)
        for text in ('Без товаров осталось 8755 ₽.','Выручка 17 ₽.','Доля товаров 10.01%.',
                     'Визитов 8 200.', '99999', 'В кассе сто тысяч рублей.'):
            self.assertFalse(grounded(text,facts),text)

    def test_invented_proposal_and_times(self):
        self.assertFalse(grounded('Например, выручка 12345 ₽.',[]))
        self.assertTrue(grounded('Предложу 3 идеи для возврата клиентов.',[]))
        self.assertFalse(grounded('У М1 смена с 14:05.',[]))
        self.assertTrue(grounded('У М1 смена с 14:05.',[{'shifts':['14:05–20:30']}]))

    def test_ads(self):
        data = [{'by_source':{'vk':dict(cac=740,paid=25,roas=230)}}]
        self.assertTrue(grounded('Цена 740 ₽, 25 клиентов, ROAS 230%.',data))
        self.assertFalse(grounded('Выручка 25 ₽.',data))

