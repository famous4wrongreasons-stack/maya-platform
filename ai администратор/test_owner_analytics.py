"""End-to-end local analytics with synthetic visit history, never a live model or CRM."""
import unittest,types,sys
from datetime import date,datetime,timedelta
from unittest.mock import patch,Mock
import test_club_acceptance as base
base._ensure_test_config()
import owner_analytics as a
import owner_dialogue as od
import club_insights as ci

SID=1461615
OTHER=1461621

class Analytics(unittest.TestCase):
    def setUp(self):
        now=datetime(2026,12,16,13,24,tzinfo=ci.TZ)
        self.events=[]
        def add(ts,amount=1000,cid=1,sid=SID,done=1):
            self.events.append([len(self.events)+1,cid,sid,ts,done,60,amount])
        add('2023-01-01 13:24',sid=OTHER)
        add('2024-12-16 10:00')
        add('2025-01-05 11:15',2000,4)
        add('2025-12-01 10:00')
        add('2025-12-15 15:00',3000)
        add('2025-12-16 13:24',2000,2)
        add('2025-12-16 13:25',30000,2)
        add('2025-12-24 12:00',100000,4)
        add('2026-01-01 11:30',2500,4)
        add('2026-10-31 09:00',99999)
        add('2026-11-03 10:00',1700)
        add('2026-11-26 12:00',50000)
        add('2026-12-01 11:00',2100,2)
        add('2026-12-04 17:00',1000,2,OTHER)
        add('2026-12-12 11:00',6000,3,done=0)
        add('2026-12-16 13:24',2500,3)
        add('2026-12-16 13:25',20000,4)
        self.d=ci.Directory(dict(events=self.events,updated=now.timestamp(),
           contacts={str(i):['Гость'+str(i),'',''] for i in range(1,5)},
           payments={str(e[0]):1 for e in self.events}),now,{SID:{'name':'Стас Мосин'},OTHER:{'name':'Максим Чурсинов'}})
        self.names=od.aliases(self.d)
        self.hist=[]
        self.mock=Mock(side_effect=AssertionError('model call'))
    def ask(self,q,plan=None):
        # Replay the historic fixtures directly against the calculator. No model
        # routing here: the production chat now enters via native tool calls.
        question=od.scrub(q,self.d)
        ctx=dict(history=self.hist,filters=self.hist[-1]['filters'] if self.hist else {},today=str(self.d.day),notes=[])
        with patch.object(od,'reply',self.mock):
            try:
                f=a.resolve(question,ctx,self.d,self.names,plan)
                self.assertIsNotNone(f,q)
                answer=a.render(None,self.d,f,self.names)
            except a.Clarify as exc:
                return str(exc)
            except ValueError:
                return 'Уточни даты и показатель для сравнения.'
        self.mock.assert_not_called()
        self.assertNotIn('action',f)
        self.assertNotIn('search',f)
        ledger=f['metric'] in ('finance','payroll')
        groups=['finance'] if ledger else ['visits']+(['staff'] if f['team'] else [])
        note='Сверка с финансовым отчётом.' if ledger else answer[:1100]
        self.hist.append(dict(question=question[:900],reply=note,tools=groups,filters=f,interpreted=True))
        return od.visible(answer,self.d)
    def resolve(self,q,day=None):
        when=types.SimpleNamespace(day=day) if day else self.d
        f=a.resolve(od.scrub(q,self.d),{},when,self.names)
        self.assertIsNotNone(f,q)
        return tuple(str(y) for x in a.windows(f) for y in x)
    def test_original_conversation(self):
        self.ask('Сравни визиты за декабрь с прошлым месяцем')
        for q in ('На сколько Стас просел относительно прошлого года','Какая просадка у стаса','Какой рост? у него просадка','Хочу'):
            s=self.ask(q,dict(tools=[],reply='У нас рост на восемь процентов',follow=False))
            for x in ('Стас Мосин','01.12.2025–16.12.2025','01.12.2026–16.12.2026','13:24','3 → 2 (−33,3%)','6 000 ₽ → 4 600 ₽ (−23,3%)','2 000 ₽ → 2 300 ₽ (+15,0%)'):self.assertIn(x,s)
            for x in ('восемь','Ноябр','По мастерам','М1','31.10.'):self.assertNotIn(x,s)
    def test_without_context_is_ytd(self):
        s=self.ask('На сколько Стас просел относительно прошлого года')
        self.assertIn('01.01.2025–16.12.2025',s)
        self.assertIn('01.01.2026–16.12.2026',s)
        self.assertIn('4 → 6',s)
    def test_same_month(self):
        for q in ['Стас, декабрь к декабрю','Сравни визиты декабрь 2026 и декабрь 2025','Сравни Стаса за декабрь с прошлым годом','Сравни средний чек Стаса за декабрь с прошлым декабрем','Аналитика за декабрь год к году']:
            self.assertEqual(self.resolve(q),('2025-12-01','2025-12-16','2026-12-01','2026-12-16'),q)
    def test_last_month(self):
        self.assertEqual(self.resolve('Сравни визиты в декабре с прошлым месяцем'),('2026-11-01','2026-11-16','2026-12-01','2026-12-16'))
        self.assertEqual(self.resolve('Сравни по мастерам за декабрь 2025 с прошлым месяцем'),('2025-11-01','2025-11-30','2025-12-01','2025-12-31'))
    def test_dates(self):
        for q in ['Визиты Стаса с 1 по 10 декабря год к году','Визиты за 01.12.2026–10.12.2026 к прошлому году','Сравни услуги Стаса за 01–10 декабря с прошлым годом']:
            self.assertEqual(self.resolve(q),('2025-12-01','2025-12-10','2026-12-01','2026-12-10'),q)
    def test_context_legacy(self):
        self.hist=[dict(question='На сколько М1 просел относительно прошлого года',tools=['visits'],reply='по сравнению с ноябрем',filters=dict(start='2025-12-01',end='2025-12-31',barber=self.names[SID],comparison='previous'))]
        self.assertIn('01.12.2025–16.12.2025',self.ask('Какая просадка у Стаса?'))
    def test_switch(self):
        self.ask('Сравни Стаса за декабрь с прошлым годом')
        reply=self.ask('А у Максима?')
        self.assertIn('Максим Чурсинов',reply)
        self.assertIn('0 → 1 (нет базы для процента)',reply)
        self.assertNotIn('Стас',reply)
        self.assertNotIn('100%',reply)
        self.assertIn('3 → 3',self.ask('А по салону?'))
        self.assertIn('По мастерам · визиты',self.ask('А по всем мастерам?'))
    def test_payments(self):
        self.d.data['payments']={}
        s=self.ask('Сравни оплаченные услуги Стаса за декабрь год к году')
        self.assertIn('отметок',s)
        self.assertNotIn('Оплаченные услуги 0',s)
    def test_zero(self):
        s=self.ask('Сравни Стаса за август год к году')
        self.assertNotIn('Средний чек 0',s)
        self.assertIn('нет состоявшихся',s)
    def test_clients(self):
        s=self.ask('Сравни уникальных клиентов Стаса в декабре год к году')
        self.assertIn('Уникальные гости 2 → 2',s)
        self.assertIn('Новые гости 1 → 1',s)
        self.assertIn('Вернувшиеся гости 1 → 1',s)
        self.assertIn('Визиты 3 → 2',s)
    def test_complete(self):
        s=self.ask('Полный разбор декабря по всем мастерам год к году')
        for x in ('Визиты','Новые гости','Сумма услуг','Средний чек','Оплаченные услуги','Вернувшиеся гости','Уникальные гости','Дни с визитами','Минуты по записям','Стас Мосин','Максим Чурсинов'):self.assertIn(x,s)
    def test_calendar(self):
        self.assertEqual(self.resolve('Визиты за этот квартал к предыдущему кварталу'),('2026-07-01','2026-09-16','2026-10-01','2026-12-16'))
        self.assertEqual(self.resolve('Сравни визиты за эту неделю с прошлой неделей'),('2026-12-07','2026-12-09','2026-12-14','2026-12-16'))
        self.assertEqual(self.resolve('Сравни визиты за февраль год к году',date(2024,3,1)),('2023-02-01','2023-02-28','2024-02-01','2024-02-29'))
        self.assertEqual(self.resolve('Визиты за 7 дней к предыдущему периоду'),('2026-12-02','2026-12-08','2026-12-09','2026-12-15'))
    def test_no_false_growth(self):
        self.d.data['events']=[e for e in self.events if e[3][:10]>'2025-12-01']
        text=self.ask('Сравни визиты за декабрь к прошлому году')
        self.assertIn('неполная',text)
        self.assertNotIn('%',text)
    def test_filtered(self):
        s=self.ask('Сравни визиты за декабрь по пятницам после пяти с прошлым годом')
        self.assertIn('пт · 17:00–24:00',s)
        self.assertIn('0 → 1',s)
        self.assertIn('пт · 17:00–24:00',self.ask('А у Стаса?'))
        self.assertNotIn('17:00',self.ask('А по салону без фильтров?'))
    def test_receipts(self):
        a1=dict(total_revenue=1000,service_revenue=500,goods_revenue=500,certificate_revenue=0,abonement_revenue=0)
        with patch('club_api.calculate_period_finance',side_effect=[a1,dict(a1,total_revenue=1200,goods_revenue=700)]) as calc:
            s=self.ask('Сравни выручку за декабрь год к году')
        self.assertIn('Выручка 1 000 ₽ → 1 200 ₽ (+20,0%)',s)
        self.assertEqual([c.args[1:] for c in calc.call_args_list],[('2025-12-01','2025-12-15'),('2026-12-01','2026-12-15')])
        self.assertNotIn('1 200',str(self.hist))
    def test_receipts_failure(self):
        with patch('club_api.calculate_period_finance',side_effect=ValueError('test')):
            s=self.ask('Сравни выручку за декабрь с прошлым годом')
        self.assertIn('Не удалось',s)
        self.assertNotIn('0 ₽',s)
    def test_payroll(self):
        with patch('club_api.calculate_period_finance',return_value={'by_staff_id':{SID:{'gross':5000,'salary':2000}}}):
            self.assertIn('Начислено 2 000 ₽ → 2 000 ₽',self.ask('Сравни зарплату Стаса за ноябрь с прошлым годом'))
    def test_other_topic(self):
        self.ask('Визиты за декабрь год к году')
        for text in ['Какая погода в прошлом году?','Как запустить рекламу?','А теперь расскажи про кино','Хочу поговорить про отпуск']:
            self.assertIsNone(a.resolve(text,dict(history=self.hist,filters=self.hist[-1]['filters']),self.d,self.names))
    def test_no_invites(self):
        self.ask('Сравни визиты Стаса за декабрь год к году')
        self.ask('Хочу',dict(tools=['invites']))
        self.assertFalse(self.mock.called)


    def test_full_shortcut(self):
        self.ask('Сравни визиты Стаса за декабрь год к году по пятницам после пяти')
        s=self.ask('Покажи полный разбор салона по всем мастерам с начала года, год к году, без фильтров')
        for part in ('01.01.2025–16.12.2025','01.01.2026–16.12.2026','Стас Мосин','Максим Чурсинов','По мастерам · средний чек','Уникальные гости'):self.assertIn(part,s)
        self.assertNotIn('17:00',s)
        self.assertFalse(self.hist[-1]['filters']['barber'])
        r=a.compare_visit_metrics(self.d,self.names,'2026-11-18','2026-12-15',group_by_master=True)['_card']
        self.assertIn('21.10.2026–17.11.2026',r)
        self.assertIn('18.11.2026–15.12.2026',r)
    def test_calendar_grid(self):
        import calendar
        months='январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь'.split()
        for y in range(2023,2027):
            for i,word in enumerate(months,1):
                for n in [1,15,calendar.monthrange(y,i)[1]]:
                    day=date(y,i,n)
                    left=date(y-1,i,1)
                    end=left.replace(day=min(n,calendar.monthrange(y-1,i)[1]))
                    current=day.replace(day=1)
                    q='Сравни визиты за '+word+' год к году'
                    self.assertEqual(self.resolve(q,day),tuple(map(str,(left,end,current,day))),q)
    def test_calendar_follows_same_metric(self):
        s=self.ask('Сравни количество новых гостей Стаса за декабрь год к году')
        self.assertIn('Новые гости',s)
        s=self.ask('А с прошлым месяцем?')
        self.assertIn('01.11.2026–16.11.2026',s)
        self.assertIn('Новые гости',s)
        self.assertIn('Стас Мосин',s)
    def test_finance_limit_is_explicit(self):
        s=self.ask('Сравни выручку за год к прошлому году')
        self.assertIn('до 31 дня',s)
        self.assertNotIn('Выручка ',s)
    def test_unlinked_never_invents_people(self):
        self.d.data['contacts']={}
        s=self.ask('Сравни клиентов Стаса за декабрь год к году')
        self.assertNotIn('Уникальные гости 0',s)
        self.assertIn('без карточки',s)
    def test_no_unconfirmed_basis(self):
        for q in ('Сравни визиты за 31 февраля год к году','Сравни визиты за декабрь 2027 год к году'):
            t=self.ask(q)
            self.assertNotIn('%',t)
            self.assertIn('Уточни',t)
    def test_multiple_masters(self):
        t=self.ask('Дай полный разбор по Стасу и Максиму за декабрь год к году')
        self.assertIn('Стас Мосин 3 → 2',t)
        self.assertIn('Максим Чурсинов 0 → 1',t)
    def test_positive_result_unchanged_by_objection(self):
        self.ask('На сколько Максим просел за декабрь по сравнению с прошлым годом?')
        t=self.ask('Какой рост? У него просадка')
        self.assertIn('0 → 1',t)
        self.assertNotIn('минус',t)
    def test_zero_decline_and_small_change(self):
        self.assertEqual(a.percent(0,100),'нет базы для процента')
        self.assertEqual(a.percent(50,0),'−100,0%')
        self.assertEqual(a.percent(20000,19999),'−<0,1%')
        self.assertEqual(a.percent(56,39),'−30,4%')

