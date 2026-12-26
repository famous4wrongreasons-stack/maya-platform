"""A mixed salon audit must finish with validated aggregates only."""
import json
import unittest
from unittest.mock import patch

import audit_fixture as fx
import test_owner_dialogue as fixture


def mixed_reads():
    # Keep the two batches and the order of sources from the 09:12 incident.
    examples = list(fx.examples())
    finance = [r for r in examples if r[0] == 'get_finance_report']
    income = [r for r in examples if r[0] == 'get_owner_income']
    metrics = [r for r in examples if r[0] == 'compare_visit_metrics']
    return [
        *finance, *income[:2], *metrics,
        ('analyze_visit_quality', fx.DATES, {'summary': {'unpaid_count': 8}}),
        ('analyze_guest_flow', fx.DATES, {'lost_from_days': 60, 'risk_from_days': 30}),
        next(r for r in examples if r[0] == 'analyze_guest_loyalty'),
        next(r for r in reversed(examples) if r[0] == 'get_capacity_plan'),
        ('analyze_reviews', {'days': 90}, {'reviews_count': 57}),
        ('get_app_audience_and_consents', {}, {'client_cards': 123, 'pwa_signed_in': 67}),
        ('get_month_forecast', {}, {'actual': {'visits': 165, 'services_rub': 330000}}),
        ('get_service_prices', {}, {'our_services_yclients': {
            'source': 'YCLIENTS', 'state': 'ok', 'services': [
                {'service': 'Мужская стрижка', 'staff_codes': ['М1'], 'price_rub': 2100}]}}),
        ('run_analytics_python', {'purpose': 'Проверка', 'code':
            'raw_python_marker = 37\nRESULT = {"late_visits": raw_python_marker}'},
            {'late_visits': 37}),
        ('simulate_price_change', {'team_delta_rub': 100}, {'zero_churn_services_gain_rub': 12800}),
    ]


class MixedAudit(unittest.IsolatedAsyncioTestCase):
    answer = staticmethod(fixture.Dialogue.answer)

    async def asyncSetUp(self):
        await fixture.Dialogue.asyncSetUp(self)
        import club_insights as ci
        self.d = ci.Directory(dict(branch=503759, updated=self.s.current_now.timestamp(),
                                   contacts={}, events=[]), self.s.current_now,
                              {i: dict(name='Вымышленный') for i in fx.LABELS})

    def audit(self, truncate=False):
        import owner_agent as ag
        import owner_python_sandbox as sandbox
        data = mixed_reads()
        table = {(n, json.dumps(a, sort_keys=True)): row for n, a, row in data}

        def read(od, yc, d, owner, labels, limit, name, args, q, out, *a, **kw):
            return table[name, json.dumps(args, sort_keys=True)]

        def batch(lo, hi):
            return dict(role='assistant', content=None, tool_calls=[
                dict(id=f'mix{i}', type='function', function=dict(name=n, arguments=ag._dump(a)))
                for i, (n, a, _) in enumerate(data[lo:hi], lo)])

        reply = 'Сумма услуг снизилась на 200 000 ₽. Вклад среднего чека составил 160 000 ₽.'
        history = [dict(question='Старый вопрос HISTORY_QUESTION', reply='Ответ HISTORY_ANSWER')]
        context = dict(question=fx.PROMPT, history=history, _py_sandbox=True, _management=True)
        responses = [batch(0, 8), batch(8, 17)]
        if truncate:
            responses.append(ag.llm.IncompleteResult(truncated=True))
        responses.append(self.answer(reply))
        with patch.object(ag, '_perform', side_effect=read) as reads, \
             patch.object(sandbox, 'execute', return_value={'late_visits': 37}) as python, \
             patch.object(ag.llm, 'provider', return_value='gemini'), \
             patch.object(ag.llm, 'complete', side_effect=responses) as model, \
             patch.object(self.od, 'aliases', return_value=fx.LABELS.copy()), \
             patch.object(self.od, 'visible', side_effect=lambda s, d: s):
            result = ag._turns(self.od, None, self.d, 42, context, 60)

        self.assertEqual(model.call_count, len(responses))
        self.assertEqual(reads.call_count, 16)
        python.assert_called_once()
        self.assertEqual([r['name'] for r in result['context']['reads']], [n for n, _, _ in data])
        self.assertNotIn('raw_python_marker', str(result))
        for key in ('memory', 'push_action', 'yclients_action', 'search', 'directory_request', 'private'):
            self.assertFalse(result.get(key), key)
        planning = model.call_args_list[:2]
        self.assertTrue(all(m.kwargs['tools'] for m in planning))
        self.assertIn('HISTORY_QUESTION', str(planning[0].args[0]))
        for call in model.call_args_list[2:]:
            self.assertIsNone(call.kwargs['tools'])
            messages = call.args[0]
            for marker in ('raw_python_marker', 'HISTORY_QUESTION', 'HISTORY_ANSWER'):
                self.assertNotIn(marker, str(messages))
            packet = json.loads(messages[-1]['content'])
            self.assertEqual(packet['question'], fx.PROMPT)
            self.assertEqual(packet['calculated']['services_delta_rub'], -200000)
            self.assertEqual(packet['calculated']['avg_ticket_effect_rub'], 160000)
            self.assertCountEqual([r['source'] for r in packet['results']], [n for n, _, _ in data])
            rows = {r['source']: r['result'] for r in packet['results']}
            self.assertEqual(rows['get_app_audience_and_consents']['client_cards'], 123)
            self.assertEqual(rows['get_month_forecast']['actual']['visits'], 165)
            self.assertEqual(rows['get_service_prices']['our_services_yclients']['services'][0]['price_rub'], 2100)
            self.assertEqual(rows['run_analytics_python']['late_visits'], 37)
            self.assertEqual(rows['simulate_price_change']['zero_churn_services_gain_rub'], 12800)
        self.assertIn('Вклад среднего чека', result['reply'])

    async def test_first_final_after_seventeen_reads(self):
        self.audit()

    async def test_truncated_final_no_replayed_reads(self):
        self.audit(truncate=True)
