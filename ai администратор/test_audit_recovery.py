"""Exercise the authenticated CEO path with synthetic reads and a scripted provider."""
from datetime import timedelta
import unittest
from unittest.mock import patch

import test_owner_dialogue as fixture


AUDIT = ('Проведи комплексный аудит бизнеса за последние три месяца. Найди потери денег, '
         'слабые места мастеров и причины оттока. Проверь выводы расчётами и предложи пять '
         'решений. Отдели факты от гипотез.')
FINAL = 'Подтвердила 147 визитов. Причины ухода пока остаются гипотезой.'


class AuditRecovery(unittest.IsolatedAsyncioTestCase):
    post = fixture.Dialogue.post
    call = staticmethod(fixture.Dialogue.call)
    answer = staticmethod(fixture.Dialogue.answer)

    async def asyncSetUp(self):
        await fixture.Dialogue.asyncSetUp(self)
        from owner_agent import owner_tools, advisor_growth
        day = self.s.current_now.date()
        self.period = dict(start_date=str(day - timedelta(days=90)), end_date=str(day - timedelta(days=1)))
        self.flow = self.call('analyze_guest_flow', 'flow', **self.period)
        self.metrics = self.call('compare_visit_metrics', 'comparison', group_by_master=True, **self.period)
        # An ordinary failed salon-wide read must not become a failed selection of people.
        self.growth = self.enterContext(patch.object(advisor_growth, 'execute', return_value={
            'error': 'Срез недоступен', 'lost_guests': 98431,
        }))
        self.reads = self.enterContext(patch.object(owner_tools, 'execute', side_effect=self.read))
        self.enterContext(patch.object(self.llm, 'provider', return_value='gemini'))

    @staticmethod
    def read(name, args, **kwargs):
        if name == 'get_today_live_status':
            return dict(date=args['date'], completed=8)
        if name == 'compare_visit_metrics':
            return dict(current=dict(start_date=args['start_date'], end_date=args['end_date'], visits=147),
                        _card='Визиты за период · 147')
        raise AssertionError(name)

    def cut(self):
        return self.llm.IncompleteResult(truncated=True)

    @staticmethod
    def batch(*turns):
        return dict(role='assistant', content=None, tool_calls=[t['tool_calls'][0] for t in turns])

    async def test_seventeen_reads_plus_failed_group_capable_metric_finish_without_tools(self):
        # Two realistic batches under the 12 calls per round bound, 17 confirmed reads.
        days = [self.call('get_today_live_status', f'day{i}',
                          date=str(self.s.current_now.date() - timedelta(days=i + 1))) for i in range(16)]
        self.plan.side_effect = [self.batch(self.flow, *days[:8]), self.batch(*days[8:], self.metrics),
                                 self.cut(), self.answer(FINAL)]
        result = await self.post(AUDIT, client_shell='pwa', py_sandbox=True)
        self.assertEqual(self.reads.call_count, 17)
        self.assertEqual(self.growth.call_count, 1)
        self.assertEqual(self.plan.call_count, 4)
        for request in self.plan.call_args_list[-2:]:
            self.assertIsNone(request.kwargs.get('tools'))
            self.assertNotIn('tool_choice', request.kwargs)
        retry = str(self.plan.call_args.args[0])
        self.assertIn('147', retry)
        self.assertNotIn('98431', retry)
        self.assertIn(FINAL, result['reply'])
        self.assertNotIn('push_action', result)
        self.assertNotIn('directory_request', result)

    async def test_invalid_unscoped_metric_does_not_poison_next_success(self):
        invalid = self.call('analyze_guest_flow', 'no-dates')
        self.plan.side_effect = [self.batch(invalid, self.metrics), self.cut(), self.answer(FINAL)]
        result = await self.post(AUDIT)
        self.growth.assert_not_called()
        self.assertEqual(self.reads.call_count, 1)
        self.assertEqual(self.plan.call_count, 3)
        self.assertIsNone(self.plan.call_args.kwargs.get('tools'))
        self.assertIn(FINAL, result['reply'])

    async def test_failure_of_actual_guest_selection_remains_blocking(self):
        cohort = self.call('query_guest_cohort', 'group', status='all')
        self.plan.side_effect = [cohort, self.flow, self.cut(), self.answer(FINAL)]
        result = await self.post('Собери группу гостей и проверь их переходы к другим мастерам.',
                                 client_shell='ios_native', py_sandbox=True)
        self.assertEqual(self.growth.call_count, 1)
        self.assertEqual(self.plan.call_count, 3)
        self.assertNotIn(FINAL, result['reply'])
        self.assertNotIn('push_action', result)
        self.assertNotIn('directory_request', result)

    async def test_unverified_push_audience_never_replaced_with_salon_counts(self):
        audience = self.call('inspect_push_audience', 'audience')
        self.plan.side_effect = [self.batch(self.metrics, audience), self.cut(), self.answer(FINAL)]
        with patch('owner_push_broadcast.inspect_audience', side_effect=RuntimeError('offline')) as inspect, \
                patch('owner_push_broadcast.prepare_broadcast') as prepare:
            result = await self.post('Сколько гостей могут получить пуш? Проверь аудиторию.')
        inspect.assert_called_once()
        prepare.assert_not_called()
        self.assertEqual(self.plan.call_count, 2)
        self.assertNotIn('push_action', result)
        self.assertNotIn('147', result['reply'])

    async def test_existing_action_never_replayed(self):
        proposal = self.call('yclients_propose_change', 'proposal', operation='update_service')
        self.plan.side_effect = [self.batch(self.metrics, proposal), self.cut(), self.answer(FINAL)]
        draft = dict(title='Проверка услуги', bullets=['Черновик'], steps=[])
        with patch('owner_yclients_admin.prepare_change', return_value=({'ready': True}, draft)) as prepare:
            result = await self.post('Проверь визиты и подготовь изменение услуги.')
        prepare.assert_called_once()
        self.assertEqual(self.plan.call_count, 2)
        self.assertFalse(result['yclients_action']['done'])
        self.assertNotIn(FINAL, result['reply'])

    async def test_single_recovery_still_checks_numbers_and_refuses_tool_replay(self):
        for last in (self.cut(), self.answer('Салон потерял 98 431 клиента.'),
                     self.call('yclients_propose_change', 'injected', operation='update_service')):
            with self.subTest(last=type(last).__name__):
                self.plan.reset_mock()
                self.plan.side_effect = [self.batch(self.metrics, self.flow), self.cut(), last]
                with patch('owner_yclients_admin.prepare_change') as prepare:
                    result = await self.post(AUDIT)
                prepare.assert_not_called()
                self.assertEqual(self.plan.call_count, 3)
                self.assertIsNone(self.plan.call_args.kwargs.get('tools'))
                self.assertNotIn('98 431', result['reply'])
                self.assertNotIn('yclients_action', result)
                self.assertTrue(result['reply'].strip())
