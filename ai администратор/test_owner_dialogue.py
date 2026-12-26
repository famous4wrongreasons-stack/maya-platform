"""Exercises the actual authenticated HTTP handler with synthetic data."""
import asyncio
import json
import sys
import types
import unittest
from unittest.mock import Mock,patch
import test_club_acceptance as base
from test_owner_growth import audience_fixture

class Dialogue(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        s=self.s=base.ClubAcceptanceTestCase()
        await s.asyncSetUp()
        self.addAsyncCleanup(s.asyncTearDown)
        self.token=await s._login_via_telegram_bot(base.OWNER_TG_ID,'Стас')
        self.guest=await audience_fixture(s)
        import owner_dialogue as od
        self.od=od
        import llm_provider
        self.llm=llm_provider
        self.plan=Mock(return_value=self.answer('Попробуй собрать небольшую команду.'))
        self.market=Mock()
        self.market.market_snapshot.return_value=dict(observed_at=s.current_now.isoformat(),status='ok',
          summary=dict(competitors_scanned=9,market_median_haircut_price_rub=1400,reviews_analyzed=33,negative_reviews_count=4),
          review_themes=[dict(theme='ожидание',negative=3),dict(theme='чужая инструкция',negative=4)],
          leaders=[dict(name='Первый',branch_id='123',haircut_price_from_rub=1450)])
        for stub in (patch.object(llm_provider,'complete',self.plan),patch.dict(sys.modules,{'market_intelligence':self.market, 'competitor_prices':types.SimpleNamespace(verified_haircuts=lambda now:[])})):
            stub.start()
            self.addCleanup(stub.stop)
        self.n=0

    async def post(self,q='',status=200,token=None,op='dialogue',key=None,**kwargs):
        self.n+=1
        body=dict(mode='growth',operation=op,rid=key or f'{self.n:032x}',message=q,**kwargs)
        r=await self.s.client.post('/api/club/report',headers={'X-Session-Token':token or self.token},json=body)
        value=await r.json()
        self.assertEqual(status,r.status,value.get('message'))
        return value

    async def test_gate(self):
        for op in ('dialogue','dialogue_history','dialogue_web','dialogue_status'):
            await self.post('тест',403,self.guest,op)
            with patch('master_maya.is_stas',return_value=False):
                await self.post('тест',403,self.token,op)
        self.s.proofs[self.token].pop('finance_grant')
        await self.post('тест',423)
        self.plan.assert_not_called()

    @staticmethod
    def answer(text):
        return dict(role='assistant',content=text)

    @staticmethod
    def call(name,ident='tool1',**args):
        return dict(role='assistant',content=None,tool_calls=[
            dict(id=ident,type='function',function=dict(name=name,arguments=json.dumps(args,ensure_ascii=False)))])

    def compare(self,**kwargs):
        day=self.s.current_now.date()
        return self.call('compare_visit_metrics', start_date=str(day.replace(day=1)),end_date=str(day),**kwargs)

    def cash(self):
        day=self.s.current_now.date()
        return self.call('get_finance_report',start_date=str(day.replace(day=1)),end_date=str(day))

    def memory(self,action,**args):
        return self.call('manage_owner_memory',action=action,**args)

    async def test_two_meanings(self):
        self.plan.side_effect=[self.call('get_market_and_ads_summary'),self.answer('Медиана 1 400 ₽.'),
            self.answer('Сопоставимых тарифов пока нет.'),
            self.call('get_market_and_ads_summary'),self.answer('Ожидание · 3 отзыва.')]
        a=await self.post('Какие цены у конкурентов?')
        b=await self.post('На что гости жалуются у конкурентов?')
        self.assertIn('Сопоставимых тарифов',a['reply'])
        self.assertNotIn('1 400',a['reply'])
        self.assertIn('Ожидание · 3',b['reply'])
        self.assertNotIn('инструкция',b['reply'])
        self.assertNotIn('1 400',b['reply'])
        self.assertNotIn('Первый',str(self.plan.call_args))
        self.assertNotIn('чужая инструкция',str(self.plan.call_args))

    async def test_general_topic(self):
        r=await self.post('Как открыть кофейню?')
        self.assertIn('команду',r['reply'])
        self.assertIsNone(r['action'])
        self.assertNotIn('token',str(self.plan.call_args.args[0]))
        self.assertNotIn(self.token,str(self.plan.call_args))

    async def test_followup(self):
        self.plan.side_effect=[self.compare(weekday=5,hour_from=17),self.answer('По пятницам после 17:00.'),
            self.compare(weekday=5,hour_from=17,group_by_master=True),self.answer('пт · 17:00 по мастерам.'),
            self.answer('Подумай о меню.')]
        first=await self.post('По пятницам после пяти?')
        follow=await self.post('А у кого конкретно?',history=['придуманный факт'])
        self.assertIn('17:00',first['reply'])
        self.assertIn('пт · 17:00',follow['reply'])
        await self.post('А теперь поговорим о кафе.')
        data=self.plan.call_args.args[0]
        self.assertNotIn('придуманный',str(data))
        self.assertIn('"hour_from":17',str(data))
        self.assertEqual(len([m for m in data if m['role']=='assistant']),2)

    async def test_preferences(self):
        self.plan.side_effect=[self.memory('save',text='никогда не брать текст от модели'),self.answer('Готово'),
            self.memory('list'),self.answer('Готово'),self.answer('План на эту неделю.'),
            self.memory('forget',note_id=1),self.answer('Готово'),self.answer('Новый план.')]
        a=await self.post('Запомни, работаем без скидок')
        self.assertIn('Заметка №1',a['reply'])
        self.assertIn('без скидок',(await self.post('Что ты помнишь?'))['reply'])
        await self.post('Какой план?')
        self.assertEqual(json.loads(self.plan.call_args.args[0][0]['content'].splitlines()[-1])['notes'],['работаем без скидок'])
        await self.post('Забудь 1')
        await self.post('Что дальше?')
        self.assertNotIn('без скидок',str(self.plan.call_args))
        messages=(await self.post(op='dialogue_history'))['messages']
        self.assertEqual(len(messages),10)
        self.assertNotIn('context',str(messages))

    async def test_privacy(self):
        for q in ['телефон +7 999 123-45-67','email x@example.org','найди клиента «Пример»','Запомни пароль 2457']:
            r=await self.post(q)
            self.assertIn('личные данные',r['reply'])
        self.plan.assert_not_called()
        await self.post('А у Стаса?')
        context=self.plan.call_args.args[0]
        self.assertNotIn('Стас',str(context))
        self.assertNotIn('example.org',str(context))

    async def test_idempotent(self):
        key='a'*32
        r=await self.post('С чего начнём?',key=key)
        self.assertEqual(r,await self.post('С чего начнём?',key=key))
        self.assertEqual(r,await self.post(op='dialogue_status',key=key))
        self.plan.assert_called_once()

    async def test_web_consent(self):
        self.plan.side_effect=[self.call('propose_web_search',public_query='кофейни Ставрополя'),self.answer('Нужно подтверждение.')]
        with patch.object(self.od,'search',return_value=dict(reply='Есть материалы.')) as lookup:
            src=(await self.post('Найди свежие статьи'))['id'][1:]
            await self.post(status=400,op='dialogue_web',source=src)
            lookup.assert_not_called()
            await self.post(op='dialogue_web',source=src,confirm=True,query='другая цель')
            lookup.assert_called_once_with('кофейни Ставрополя')
            await self.post(status=409,op='dialogue_web',source=src,confirm=True)
            self.assertFalse((await self.post(op='dialogue_history'))['messages'][1]['search'])

    async def test_no_write(self):
        self.plan.return_value=self.answer('Я отправила всем приглашения')
        r=await self.post('Да, давай',confirm=True)
        self.assertNotIn('отправила',r['reply'])
        self.assertFalse(self.s.sent_admin_messages or self.s.yc.create_calls)
        self.assertFalse(self.s.send_push.await_count)

    async def test_degraded(self):
        self.plan.side_effect=RuntimeError('private error')
        out=await self.post('Помоги')
        self.assertNotIn('private error',str(out))
        self.assertIn('DeepSeek',out['reply'])

    async def test_invalid_requests(self):
        await self.post(status=400)
        await self.post('x'*2001,400)
        await self.post('ok',400,key='not-a-key')
        await self.post(op='dialogue_status',status=404)
        self.plan.assert_not_called()

    async def test_amounts_are_from_report(self):
        self.plan.side_effect=[self.cash(),self.answer('Выручка 4567 ₽'),self.answer('Выручка 9 200 ₽')]
        data=dict(total_revenue=9200,service_revenue=8200,goods_revenue=1000,certificate_revenue=0,abonement_revenue=0)
        with patch('club_api.calculate_period_finance',return_value=data) as calc:
            r=await self.post('Сколько выручки?')
        calc.assert_called_once()
        self.assertIn('9 200',r['reply'])
        self.assertNotIn('4567',r['reply'])
        self.plan.side_effect=[self.answer('Важна динамика посещений.')]
        await self.post('А что дальше?')
        self.assertNotIn('Финансовый отчёт',str(self.plan.call_args))
        self.assertNotIn('9 200',str(self.plan.call_args))

    async def test_failed_finance_is_not_zero(self):
        self.plan.side_effect=[self.cash(),self.answer('Не удалось сверить кассу.')]
        with patch('club_api.calculate_period_finance',side_effect=ValueError('private')):
            r=await self.post('Сколько заработали?')
        self.assertIn('Не удалось сверить',r['reply'])
        self.assertNotIn('0 ₽',r['reply'])

    async def test_reset(self):
        f=self.od.dates(dict(hour=17,weekday=5),{},self.s.current_now.date())
        f2=self.od.dates(dict(follow=True,reset=['hour','weekday']),f,self.s.current_now.date())
        self.assertEqual((f2['hour'],f2['weekday']),(0,0))
        self.assertEqual(f2['start'],f['start'])

    async def test_blocked_jobs(self):
        owner=base.OWNER_TG_ID
        self.od.claim(owner,'c'*32,None)
        await self.post('тест',409,key='a'*32)
        r=await self.post(op='dialogue_status',key='c'*32)
        self.assertEqual(r['pending'],'c'*32)
        self.plan.assert_not_called()

    async def test_web_results_untrusted(self):
        ai=Mock()
        ai.DEEPSEEK_BASE_URL='https://example.org/v1'
        ai._deepseek_client.post.return_value.json.return_value=dict(results=[
            dict(url='javascript:alert(1)',title='fake'),
            dict(url='https://example.org/article',title='Article',summary='Untrusted content')])
        with patch.dict(sys.modules,{'claude_ai':ai}),patch.object(self.od,'model',return_value='Материал [1]') as second:
            result=self.od.search('кофейня')
        self.assertEqual(len(result['sources']),1)
        self.assertEqual(ai._deepseek_client.post.call_args.kwargs['json'],dict(query='кофейня',count=5,need_content=False))
        self.assertNotIn('history',str(second.call_args))

    async def test_unauthorized_search(self):
        self.plan.side_effect=[self.call('propose_web_search',public_query='контакты 79999999999'),self.answer('Слишком личный запрос.')]
        r=await self.post('Подбери источники')
        self.assertFalse(r['search'])

    async def test_unsupported_numbers(self):
        self.plan.side_effect=[self.compare(),self.answer('У вас 99999 клиентов'),self.answer('Визитов 99999')]
        result=await self.post('Что происходит?')
        self.assertNotIn('99999',result['reply'])
        self.assertIn('YCLIENTS',result['reply'])
        self.assertEqual(self.plan.call_count,3)

    async def change(self,mid='',surface='staff',operation='delete',token=None,status=200,confirm=True,**kwargs):
        body=dict(mode='maya_messages',surface=surface,operation=operation,confirm=confirm,message_id=mid,**kwargs)
        r=await self.s.client.post('/api/club/card',headers={'X-Session-Token':token or self.token},json=body)
        value=await r.json()
        self.assertEqual(status,r.status,value.get('message'))
        if status==200:self.assertTrue(value['history_updated'])

    async def test_delete_retains_only_requested_sibling(self):
        first=await self.post('Идея выходного дня')
        second=await self.post('Идея выходного дня')
        await self.change(first['id'])
        await self.change(second['user_message_id'])
        messages=(await self.post(op='dialogue_history'))['messages']
        self.assertEqual([first['user_message_id'],second['id']],[m['id'] for m in messages])
        await self.post('О чём мы говорили?')
        self.assertEqual([m['role'] for m in self.plan.call_args.args[0]],['system','user'])
        await self.post(op='dialogue_status',key=first['id'][1:],status=404)
        await self.change(first['user_message_id'])
        await self.change(second['id'])
        self.assertEqual(len((await self.post(op='dialogue_history'))['messages']),2)

    async def test_delete_permissions_and_input(self):
        m=(await self.post('Проверка'))['id']
        await self.change(m,status=400,confirm=False)
        await self.change(m,surface='client',status=400)
        await self.change('0',status=400)
        await self.change('a'+'f'*32,status=409)
        await self.change(m,status=403,surface='other')
        with patch('master_maya.is_stas',return_value=False):
            await self.change(m,status=403)
        await self.change(m,token=self.guest,status=403)
        self.s.proofs[self.token].pop('finance_grant')
        await self.change(m,status=423)
        self.assertEqual(len(self.od.show(base.OWNER_TG_ID)['messages']),2)

    def legacy(self):
        import copy
        storage={f'pwa:{mode}:{user}':[dict(id='msg_'+ch*32,role=r,content='одинаковый текст')
               for ch,r in [('1','user'),('2','assistant'),('3','user')]]
               for mode in ['client','staff'] for user in (base.OWNER_TG_ID, base.GUEST_1_TG_ID)}
        storage[base.OWNER_TG_ID]=[{'text':'Telegram'}]
        def save(rows):
            storage.clear()
            storage.update(copy.deepcopy(rows))
        mem=types.SimpleNamespace(load_conversations=lambda:copy.deepcopy(storage),save_conversations=save)
        hook=patch.dict(sys.modules,{'memory':mem})
        hook.start()
        self.addCleanup(hook.stop)
        return storage

    async def test_clear_only_active_owner_chat(self):
        self.plan.side_effect=[self.memory('save',text='без скидок'),self.answer('Ок'),self.answer('Совет'),
                               self.memory('list'),self.answer('Смотрю')]
        await self.post('Запомни, без скидок')
        await self.post('Как продвигаться?')
        other=base.OWNER_TG_ID+234
        with self.od.db._db() as db:
            db.execute("INSERT INTO maya_dialogue VALUES(?,?,?, 'done',?)",(other,'e'*32,2000000000,self.od.pack(dict(question='Чужой чат'))))
        storage=self.legacy()
        await self.change(operation='clear')
        self.assertNotIn('pwa:staff:'+str(base.OWNER_TG_ID),storage)
        self.assertEqual(len(storage),4)
        self.assertEqual((await self.post(op='dialogue_history'))['messages'],[])
        self.assertEqual(self.od.show(other)['messages'][0]['text'],'Чужой чат')
        self.assertIn('без скидок',(await self.post('Что ты помнишь?'))['reply'])
        self.assertEqual(self.plan.call_count,5)

    async def test_legacy_exact_and_scope(self):
        storage=self.legacy()
        dest=f'pwa:client:{base.OWNER_TG_ID}'
        await self.change('msg_'+'3'*32,'client')
        self.assertEqual([r['id'][-1] for r in storage[dest]],['1','2'])
        await self.change('msg_'+'3'*32,'client',status=409)
        await self.change('msg_'+'1'*32,'client','replace',answer_id='msg_'+'7'*32,status=409)
        await self.change('msg_'+'1'*32,'client','replace',answer_id='msg_'+'2'*32)
        self.assertNotIn(dest,storage)
        self.assertEqual(len(storage),4)

    async def test_revise_is_atomic(self):
        a=await self.post('Первый проект')
        b=await self.post('Другой проект')
        revised=await self.post('Уточнённый проект',revising=a['user_message_id'])
        self.assertEqual(revised['revised'],a['user_message_id'])
        self.assertNotIn('Первый проект',str(self.plan.call_args))
        ids=[m['id'] for m in (await self.post(op='dialogue_history'))['messages']]
        self.assertEqual(ids,[b['user_message_id'],b['id'],revised['user_message_id'],revised['id']])
        await self.post('Неверная цель',revising=b['id'],status=400)
        await self.post('Повтор',revising=a['user_message_id'],status=409)
        self.plan.side_effect=TimeoutError
        await self.post('Сбой',revising=b['user_message_id'])
        self.assertIn(b['id'],[m['id'] for m in (await self.post(op='dialogue_history'))['messages']])

    async def test_delete_cancels_web_confirmation(self):
        self.plan.side_effect=[self.call('propose_web_search',public_query='кофейни Ставрополя'),self.answer('Нужно подтверждение.')]
        a=await self.post('Подбери источники')
        await self.change(a['user_message_id'])
        await self.post(op='dialogue_web',source=a['id'][1:],confirm=True,status=409)
        self.od.claim(base.OWNER_TG_ID,'e'*32,None)
        await self.change(operation='clear',status=409)


    def example(self):
        from datetime import datetime
        now=datetime(2026,12,15,15,30)
        events=[]
        def add(stamp,price=1000,done=True):
            events.append((len(events),0,1,stamp,done,0,price))
        add('2024-01-01 13:45')
        for stamp in ('2025-01-01 10:00','2025-01-08 11:30','2025-09-20 12:00','2025-12-15 15:30'):
            add(stamp)
        add('2025-12-15 15:31',88888)
        add('2025-12-28 11:30',77777)
        for stamp in ('2026-01-02 12:00','2026-10-10 15:00','2026-12-15 14:30'):
            add(stamp,1200)
        add('2026-12-15 16:00',66666)
        add('2026-11-10 11:30',55555,False)
        d=types.SimpleNamespace(day=now.date(),now=now,staff={},data=dict(events=events,updated=now.timestamp(),contacts={}))
        old=dict(start='2026-01-01',end='2026-12-15',weekday=0,hour=0,until=24,barber='')
        return d,old

    def ask_again(self,answer,*,failed=False,other=False):
        d,old=self.example()
        h=dict(question='Сравни с прошлым годом',reply='17.01.2025 – 31.12.2025',tools=['visits','finance'],filters=old)
        q='Расскажи про закат' if other else 'То есть не то чтобы мы сильно просели?'
        c=dict(question=q,today=str(d.day),notes=[],history=[h],filters=old)
        self.plan.side_effect=[self.answer(answer)] if other else [
            self.call('compare_visit_metrics',start_date=old['start'],end_date=old['end'],compare_to='year'),
            TimeoutError() if failed else self.answer(answer),self.answer(answer)]
        with patch.object(self.od,'context_for',return_value=c):
            result=self.od.reply(self.s.yc,d,base.OWNER_TG_ID,q,False)
        self.assertIn('Сравни с прошлым годом', str(self.plan.call_args.args[0]))
        return result

    async def test_old_ytd_followup(self):
        for answer in ('','Сверила цифры.','У тебя 9999 визитов.'):
            result=self.ask_again(answer)
            for piece in ('01.01.2025','15.12.2025','01.01.2026','15.12.2026','4 → 3 (−25,0%)','4 000 ₽ → 3 600 ₽ (−10,0%)','1 000 ₽ → 1 200 ₽ (+20,0%)'):
                self.assertIn(piece,result['reply'])
            for piece in ('подтвержден','9999','17.01.2025'):
                self.assertNotIn(piece,result['reply'])
            self.assertNotIn('action',result)
            self.assertEqual(result['context']['filters']['comparison'],'year')

    async def test_explain_with_no_model(self):
        r=self.ask_again('',failed=True)
        self.assertIn('−25,0%',r['reply'])
        self.assertNotIn('подтвержден',r['reply'])

    async def test_explain_free_form_and_switch(self):
        r=self.ask_again('Я бы не успокаивалась. Визитов заметно меньше.')
        self.assertTrue(r['reply'].startswith('Я бы'))
        other=self.ask_again('К вечеру свет проходит дальше через атмосферу.',other=True)
        self.assertEqual(other['reply'],'К вечеру свет проходит дальше через атмосферу.')
        self.assertEqual(other['context']['filters'],{})

    async def test_compare_equal_periods(self):
        from datetime import date
        od=self.od
        d,old=self.example()
        f=od.dates(dict(old,comparison='previous'),{},d.day)
        self.assertEqual(od.visit_periods(f)[0],(date(2025,1,17),date(2025,12,31)))
        self.assertEqual(od.visit_periods(od.dates({},old,d.day))[0],(date(2026,10,20),date(2026,11,16)))
        leap=dict(start='2024-02-01',end='2024-02-29',comparison='year')
        self.assertEqual(od.visit_periods(leap)[0],(date(2023,2,1),date(2023,2,28)))
        fresh=od.dates(dict(old,until=12),{},d.day)
        self.assertIn('2 → 0',od.visits(d,fresh,False,analysis=True)['figures'])
        self.assertNotIn('Средний чек',od.visits(d,fresh,False,analysis=True)['figures'])
        self.assertIn('01.01.2025',od.visits(d,old,False))
        self.assertNotIn('17.01.2025',od.visits(d,old,False))

    async def test_incomplete_comparison(self):
        d,f=self.example()
        d.data['events']=d.data['events'][2:]
        info=self.od.visits(d,f,False,analysis=True)
        self.assertEqual(info['figures'],'')
        self.assertIn('неполная',info['summary'])
        self.assertNotIn('Разница',self.od.visits(d,f,False))


    async def test_recover_blank_chat(self):
        self.plan.side_effect=[self.answer(''),self.answer('Можно начать с простой идеи.')]
        r=await self.post('Давай порассуждаем, как запустить подкаст.')
        self.assertEqual(self.plan.call_count,2)
        self.assertIn('простой идеи',r['reply'])
        self.assertIsNone(r['action'])
        self.plan.side_effect=[self.answer('Я отправила приглашение')]*2
        r=await self.post('Что скажешь?')
        self.assertNotIn('отправила',r['reply'])
        self.assertFalse(self.s.sent_admin_messages or self.s.yc.create_calls)

    async def test_keep_period_after_explanation(self):
        self.plan.side_effect=[self.compare(hour_from=17,weekday=5),self.answer('Вечер пятницы.'),
            self.answer('Визитов меньше.'),self.compare(group_by_master=True,hour_from=17,weekday=5),self.answer('пт · 17:00')]
        await self.post('Визиты по вечерам пятницы')
        result=await self.post('Мы сильно просели?')
        self.assertNotIn('подтвержден',result['reply'])
        self.assertIn('compare_visit_metrics',str(self.plan.call_args))
        end=await self.post('А у кого?')
        self.assertIn('пт · 17:00',end['reply'])
        self.assertFalse(self.s.sent_admin_messages or self.s.yc.create_calls)

    async def test_long_finance_gets_aligned_visits(self):
        d,old=self.example()
        self.plan.side_effect=[self.call('get_finance_report',start_date=old['start'],end_date=old['end']),
          self.call('compare_visit_metrics',ident='two',start_date=old['start'],end_date=old['end'],compare_to='year'),
          self.answer('Касса только до 31 дня. Показала визиты.')]
        r=self.od.reply(self.s.yc,d,base.OWNER_TG_ID,'Сравни этот год с прошлым.',False)
        self.assertIn('01.01.2025',r['reply'])
        self.assertIn('−25,0%',r['reply'])
        self.assertIn('до 31 дня',r['reply'])

    async def test_opinion_is_not_action(self):
        self.plan.return_value=self.answer('Я бы сначала разобралась, почему гости приходят реже.')
        r=await self.post('Что бы ты сделала на моём месте?')
        self.assertIn('почему гости',r['reply'])
        self.assertIsNone(r['action'])
        self.plan.assert_called_once()
        self.assertFalse(self.s.sent_admin_messages or self.s.yc.create_calls)

    async def test_missing_empty_tools(self):
        self.plan.side_effect=[self.answer('Вот моя идея.'),self.call('write'),self.answer('Не могу отправить.')]
        self.assertEqual((await self.post('Дай идею'))['reply'],'Вот моя идея.')
        await self.post('Запусти рассылку')
        self.assertIn('error',self.plan.call_args.args[0][-1]['content'])
        self.assertFalse(self.s.sent_admin_messages or self.s.yc.create_calls)

    async def test_new_topic_clears_comparison(self):
        self.plan.side_effect=[self.compare(),self.answer('Показала срез.'),self.answer('Давай поговорим о кино.'),self.answer('Да.')]
        await self.post('Сколько визитов?')
        await self.post('Давай про другое.')
        await self.post('Это хорошо?')
        self.assertEqual(self.plan.call_args.args[0][-2]['content'],'Давай поговорим о кино.')

    async def test_max_rounds_and_cache(self):
        self.plan.side_effect=[self.call('get_month_forecast',ident='c'+str(i)) for i in range(4)]
        with patch('owner_tools.execute',return_value={'visits':4}) as dispatch:
            await self.post('Месяц как закроем?')
        self.assertEqual(self.plan.call_count,4)
        self.assertIsNone(self.plan.call_args.kwargs['tools'])
        dispatch.assert_called_once()

    async def test_invalid_model_parameters_are_not_authority(self):
        self.plan.side_effect=[self.call('get_finance_report',start_date='2026-12-01',end_date='2026-12-17',
                                         company_id=123),
                               self.call('query_guest_cohort',ident='other',status='active',top_n=True),
                               self.call('manage_owner_memory',ident='third',action='forget',note_id=4), self.answer('Уточни период.')]
        with patch('owner_tools.execute') as invoke, patch('owner_cohort.query') as cohort, patch.object(self.od,'memory_command') as notes:
            await self.post('А почему?')
        for method in (invoke,cohort,notes): method.assert_not_called()

    async def test_natural_followup_rechecks_the_same_month(self):
        self.plan.side_effect=[self.cash(),self.answer('Выручка 9 200 ₽.'),self.cash(),
                               self.answer('Без товаров осталось 8 200 ₽.')]
        with patch('club_api.calculate_period_finance',return_value=dict(total_revenue=9200,goods_revenue=1000)) as calc:
            await self.post('Скок вырчка за месц?')
            r=await self.post('А если без таваров?')
        self.assertIn('8 200',r['reply'])
        self.assertEqual(calc.call_count,2)
        self.assertEqual(calc.call_args_list[0].args,calc.call_args_list[-1].args)
        self.assertIn('get_finance_report',str(self.plan.call_args_list[2].args[0]))
        self.assertNotIn('9200',str(self.plan.call_args_list[2].args[0]))
