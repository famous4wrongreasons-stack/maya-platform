"""No external AI, network, or user data. Exercise the existing owner authorization and tool loop."""
import json
import unittest
from unittest.mock import patch

import test_owner_dialogue as fixture


QUESTION = ('Проведи комплексный аудит моего бизнеса за последние три месяца. Найди скрытые потери '
            'денег, слабые места каждого мастера и причины оттока. Предложи пять решений. '
            'Отдели подтверждённые факты от предположений.')


class Composition(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixture.Dialogue.asyncSetUp
    post=fixture.Dialogue.post
    call=staticmethod(fixture.Dialogue.call)
    answer=staticmethod(fixture.Dialogue.answer)
    compare=fixture.Dialogue.compare

    def truncated(self):
        return self.llm.IncompleteResult(truncated=True)

    async def test_truncated_after_comparison_keeps_request_facts_and_card(self):
        import owner_analytics
        final='Объём визитов и средний чек проверила отдельно. Причину ухода покажет разговор с гостями.'
        turn=self.compare(group_by_master=True)
        turn['reasoning_content']='PRIVATE_DRAFT'
        self.plan.side_effect=[turn,self.truncated(),self.answer(final)]
        with patch.object(owner_analytics,'compare_visit_metrics',wraps=owner_analytics.compare_visit_metrics) as reads:
            result=await self.post(QUESTION,client_shell='pwa',py_sandbox=True)
        self.assertEqual(reads.call_count,1)
        self.assertEqual(self.plan.call_count,3)
        self.assertIn(final,result['reply'])
        self.assertIn('Визиты',result['reply'])
        self.assertNotIn('Показываю проверенные цифры',result['reply'])
        previous,retry=self.plan.call_args_list[-2:]
        self.assertIsNone(retry.kwargs['tools'])
        self.assertGreater(retry.kwargs['max_tokens'],previous.kwargs['max_tokens'])
        self.assertLessEqual(retry.kwargs['timeout'],70)
        self.assertNotIn('PRIVATE_DRAFT',str(retry.args[0]))
        self.assertNotIn('tool_call_id',str(retry.args[0]))
        task=json.loads(retry.args[0][-1]['content'])
        self.assertIn('комплексный аудит',task['question'])
        self.assertEqual(len(task['results']),1)
        self.assertEqual(task['results'][0]['result'],json.loads(previous.args[0][-1]['content']))

    async def test_bad_recovery_never_replays_or_bypasses_validation(self):
        for bad in (self.truncated(),RuntimeError('offline'),
                    self.answer('Выручка 97 765 421 ₽.'),self.answer('Я отправила сообщение.'),
                    self.answer('user@example.org'),self.answer('compare_visit_metrics'),
                    self.call('manage_owner_memory','mutate',action='save',text='PRIVATE_DRAFT')):
            with self.subTest(bad=type(bad).__name__):
                self.plan.reset_mock()
                self.plan.side_effect=[self.compare(),self.truncated(),bad]
                result=await self.post(QUESTION)
                self.assertEqual(self.plan.call_count,3)
                self.assertNotIn('memory',result)
                self.assertIn('Полный разбор не удалось завершить',result['reply'])
                self.assertNotIn('Показываю проверенные цифры',result['reply'])
                for term in ('97 765 421','отправила','example.org','compare_visit_metrics','PRIVATE_DRAFT'):
                    self.assertNotIn(term,result['reply'])

    async def test_no_blind_retry_without_verified_results(self):
        self.plan.side_effect=[self.truncated()]
        result=await self.post(QUESTION)
        self.assertEqual(self.plan.call_count,1)
        self.assertIn('Не удалось завершить',result['reply'])

    async def test_sandbox_facts_without_card_do_not_replay_source(self):
        import owner_python_sandbox as sandbox
        source='RESULT={"demo_rub":12345} # INTERNAL_SOURCE'
        answer='Сумма услуг за период — 12 345 ₽.'
        self.plan.side_effect=[self.call(sandbox.NAME,code=source,purpose='Услуги'),
                               self.truncated(),self.answer(answer)]
        with patch.object(sandbox,'_run',return_value={'result':{'demo_rub':12345},'ids':[]}) as run:
            result=await self.post(QUESTION,client_shell='ios_native',py_sandbox=True)
        self.assertEqual(run.call_count,1)
        self.assertEqual(self.plan.call_count,3)
        self.assertEqual(result['reply'],answer)
        self.assertNotIn('INTERNAL_SOURCE',str(self.plan.call_args.args[0]))
        self.assertIn('12345',self.plan.call_args.args[0][-1]['content'])

    async def test_no_recovery_for_memory_action(self):
        import owner_dialogue as dialogue
        self.plan.side_effect=[self.call('manage_owner_memory',action='list'),self.truncated()]
        with patch.object(dialogue,'memory_command',return_value='Доступных заметок нет.') as memory:
            result=await self.post('Что ты помнишь?')
        self.assertEqual(memory.call_count,1)
        self.assertEqual(self.plan.call_count,2)
        self.assertIn('заметок нет',result['reply'])

    async def test_unrelated_failure_after_read_does_not_resubmit(self):
        for failure in (self.llm.IncompleteResult(truncated=False),RuntimeError('offline')):
            self.plan.reset_mock()
            self.plan.side_effect=[self.compare(),failure]
            await self.post(QUESTION)
            self.assertEqual(self.plan.call_count,2)

    async def test_normal_analysis_unchanged(self):
        text='Для начала стоит сравнить число визитов и средний чек.'
        self.plan.side_effect=[self.compare(),self.answer(text)]
        result=await self.post(QUESTION)
        self.assertIn(text,result['reply'])
        self.assertEqual(self.plan.call_count,2)

    async def test_full_transport_only_signals_actual_output_limit(self):
        from unittest.mock import Mock
        # Dialogue fixture temporarily replaces complete, exercise a real isolated import.
        from importlib.util import spec_from_file_location, module_from_spec
        spec=spec_from_file_location('qa_llm', self.llm.__file__)
        llm=module_from_spec(spec)
        spec.loader.exec_module(llm)
        net=Mock()
        with patch.object(llm,'_client',return_value=net), patch.object(llm,'_setting',return_value='fixture'), \
                patch.object(llm,'model_name',return_value='gemini-helium'),patch.object(llm,'provider',return_value='gemini'), \
                patch('ai_billing.log_openai_usage', create=True):
            for reason in ('length', 'content_filter','stop'):
                net.post.return_value.json.return_value={'choices':[{'message':{'role':'assistant','content':''},'finish_reason':reason}]}
                with self.assertRaises(llm.IncompleteResult) as failure:
                    llm.complete([{'role':'user','content':QUESTION}],role='ceo')
                self.assertEqual(failure.exception.truncated,reason=='length')
            self.assertEqual(net.post.call_count,3)
