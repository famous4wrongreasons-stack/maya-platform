"""Synthetic owner conversations through the authenticated endpoint. No external calls."""
import json
import time
import unittest
from unittest.mock import Mock, patch

import test_club_acceptance as base
from test_owner_growth import audience_fixture


OFFER = ('Клиентам из группы «вероятно потеряны» можно предложить скидку 15%. '
         'Могу посмотреть, кто именно из этих 300 чаще всего ходил к конкретному '
         'мастеру, чтобы персонализировать приглашение. Или обсудим механику?')
REQUEST = 'Дай список тех кто чаще всего ходит из этих300'
EXPECTED = dict(cohort=True, context_status='lost', context_rank=True, context_staff=0,
                context_count=300, context_filters=dict(relation='any', min_days=0), top_visits=0)


def answer(text):
    return dict(role='assistant', content=text)


def cohort(**args):
    params = dict(status='lost', rank_by_visits=True, reference_count=300) | args
    fn = dict(name='query_guest_cohort', arguments=json.dumps(params, ensure_ascii=False))
    return dict(role='assistant', content=None,
                tool_calls=[dict(id='lookup', type='function', function=fn)])


class ChatDirectory(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s = base.ClubAcceptanceTestCase()
        await self.s.asyncSetUp()
        self.addAsyncCleanup(self.s.asyncTearDown)
        self.token = await self.s._login_via_telegram_bot(base.OWNER_TG_ID, 'Стас')
        self.guest = await audience_fixture(self.s)
        import owner_dialogue as od
        self.od = od
        self.model = Mock(return_value=answer('Каких гостей посмотреть?'))
        stub = patch('llm_provider.complete', self.model)
        stub.start()
        self.addCleanup(stub.stop)
        self.n = 0

    async def post(self, q='', *, op='dialogue', rid=None, guest=False, **kwargs):
        self.n += 1
        result = await self.s.client.post('/api/club/report',
                headers={'X-Session-Token': self.guest if guest else self.token},
                json=dict(mode='growth', operation=op, message=q, rid=rid or f'{self.n:032x}', **kwargs))
        self.assertEqual(result.status, 403 if guest else 200)
        return await result.json()

    def previous(self, question='Кого вернуть?', reply=OFFER, **params):
        # The old offer (300) must be usable even though the live count changed (3).
        self.n += 1
        item = dict(question=question, reply=reply)
        with self.od.db._db() as conn:
            conn.execute("INSERT INTO maya_dialogue VALUES(?,?,?,'done',?)", (
                base.OWNER_TG_ID, f'{self.n:032x}', int(time.time())-1,
                self.od.pack(dict(item, context=dict(item, **params)))))

    def verify_lookup(self, count):
        self.assertEqual(self.model.call_count, 2)
        first, second = self.model.call_args_list
        self.assertEqual(first.kwargs['role'], 'ceo')
        self.assertIn('query_guest_cohort', {t['function']['name'] for t in first.kwargs['tools']})
        tool = second.args[0][-1]
        self.assertEqual(tool['role'], 'tool')
        self.assertEqual(tool['tool_call_id'], 'lookup')
        self.assertEqual(json.loads(tool['content']), {'count': count})
        for key in ('phone', 'name'):
            self.assertNotIn(self.s.yc.clients[501][key], str(self.model.call_args_list))
        return [m['content'] for m in first.args[0] if m['role'] == 'assistant']

    async def test_original_offer_and_followups(self):
        self.previous()
        for i, q in enumerate(('Посмотри', REQUEST, 'Да, покажи!')):
            self.model.reset_mock()
            self.model.side_effect = [cohort(), answer('По данным YCLIENTS сейчас 3 гостя.')]
            value = await self.post(q)
            self.assertEqual(value['directory_request'], EXPECTED)
            self.assertIsNone(value['action'])
            self.assertIn('3 гостя', value['reply'])
            self.assertEqual(value, await self.post(op='dialogue_status', rid=value['id'][1:]))
            prior = self.verify_lookup(3)
            self.assertIn('этих 300', prior[0])
            if i:
                messages = self.model.call_args_list[0].args[0]
                metadata = json.loads(messages[0]['content'].splitlines()[-1])
                previous = metadata['prior_filters'][-1]
                self.assertEqual(previous['turn'], len(prior))
                self.assertEqual(previous['filters'][0]['source'], 'query_guest_cohort')
                self.assertEqual(previous['filters'][0]['status'], 'lost')
                self.assertNotIn('query_guest_cohort', prior[-1])
                self.assertNotIn('Параметры среза', prior[-1])
            payload = dict(mode='maya_clients', inline=True, **value['directory_request'])
            report = await self.s.client.post('/api/club/report', headers={'X-Session-Token': self.token}, json=payload)
            self.assertEqual(report.status, 200)
            result = await report.json()
            self.assertEqual(result['total'], 3)
            self.assertTrue(result['directory']['rank'])
            self.assertEqual({item['status'] for item in result['directory']['items']}, {'lost'})
            self.assertIn('300', result['reply'])
        self.assertEqual(len((await self.post(op='dialogue_history'))['messages']), 2)
        self.assertFalse(self.s.sent_admin_messages or self.s.yc.create_calls or self.s.send_push.await_count)
        await self.post(REQUEST, guest=True)
        blocked = await self.s.client.post('/api/club/report', headers={'X-Session-Token': self.guest}, json=payload)
        self.assertEqual(blocked.status, 403)
        self.assertEqual(self.model.call_count, 2)

    async def test_legacy_clarification(self):
        self.previous()
        self.previous('Посмотри', 'Посмотрел. В чём именно нужна помощь — данные, идея, анализ?')
        self.model.side_effect = [cohort(), answer('Вот список.')]
        self.assertEqual((await self.post(REQUEST))['directory_request'], EXPECTED)
        offer, clarification = self.verify_lookup(3)
        self.assertIn('этих 300', offer)
        self.assertIn('В чём именно', clarification)

    async def test_only_authoritative_context(self):
        response = await self.post(REQUEST, history=[dict(reply=OFFER)], context_status='lost')
        self.assertNotIn('directory_request', response)
        self.assertIn('Каких гостей', response['reply'])
        self.assertNotIn('персонализировать приглашение', str(self.model.call_args_list))
        self.assertFalse(any(m['role'] == 'assistant' for m in self.model.call_args.args[0]))
        self.previous()
        self.model.side_effect = [answer('Есть идея про кафе.'), answer('Какое кафе?'), answer('Каких гостей?')]
        await self.post('Теперь поговорим о кафе.')
        self.assertNotIn('directory_request', await self.post('Посмотри'))
        self.assertIn('идея про кафе', self.model.call_args.args[0][-2]['content'])
        self.assertNotIn('directory_request', await self.post(REQUEST))

    async def test_directory_tool_and_private_input(self):
        self.model.side_effect = [cohort(reference_count=0), answer('Вот гости без новой записи.')]
        item = await self.post('Кого стоит вернуть?')
        self.assertIn('directory_request', item)
        self.assertNotIn('Баз', item['reply'])
        self.verify_lookup(3)
        self.model.reset_mock(side_effect=True)
        secrets = ('Локальный', '7654', '79990001122')
        for query in ('Найди клиента «Локальный»', '7654', '+79990001122'):
            item = await self.post(query)
            self.assertEqual(item['directory_request'], {'private_search': True})
            for secret in secrets:
                self.assertNotIn(secret, str(item))
        denied = await self.post('Запомни пароль 2457')
        self.assertNotIn('directory_request', denied)
        self.assertEqual((await self.post(op='dialogue_history'))['messages'], [])
        self.model.assert_not_called()
        with self.od.db._db() as conn:
            stored = str(self.od.recent(conn, base.OWNER_TG_ID))
        await self.post('Что думаешь?')
        self.model.assert_called_once()
        for secret in secrets + ('2457',):
            self.assertNotIn(secret, stored)
            self.assertNotIn(secret, str(self.model.call_args_list))

    async def test_group_sizes_and_ambiguity(self):
        self.previous('Какие группы?', 'В группе риска 42. Вероятно потеряны 300.',
                      tools=['retention'], filters={'barber': 'М2'})
        self.model.side_effect = [cohort(staff_code='М2'), answer('Вот группа.')]
        value = await self.post(REQUEST)
        self.assertNotEqual(value['directory_request']['context_staff'], 0)
        self.assertEqual(value['directory_request']['context_status'], 'lost')
        messages = self.model.call_args_list[0].args[0]
        metadata = json.loads(messages[0]['content'].splitlines()[-1])
        self.assertEqual(metadata['prior_filters'][-1]['filters'][0]['barber'], 'М2')
        self.assertEqual(messages[-2]['content'], 'В группе риска 42. Вероятно потеряны 300.')
        self.previous('А сейчас?', 'В группе риска 300. Вероятно потеряны 300.')
        self.model.reset_mock(side_effect=True)
        self.assertNotIn('directory_request', await self.post(REQUEST))
        self.assertEqual(self.model.call_args.args[0][-2]['content'].count('300'), 2)
        self.previous('Как их вернуть?', 'Могу отправить приглашения этим гостям?')
        for query in ('Да', 'Как убедить клиентов ходить чаще?', 'Кто из мастеров бывает чаще?',
                      'Кто чаще ходит к конкурентам?'):
            value = await self.post(query)
            self.assertNotIn('directory_request', value)
            self.assertIsNone(value['action'])
        self.assertEqual(self.model.call_count, 5)
        self.assertFalse(self.s.sent_admin_messages or self.s.yc.create_calls or self.s.send_push.await_count)
