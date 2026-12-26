import unittest
import test_owner_dialogue as fixture
import audit_fixture as fx

class Pipeline(unittest.IsolatedAsyncioTestCase):
    answer=staticmethod(fixture.Dialogue.answer)
    async def asyncSetUp(self):
        await fixture.Dialogue.asyncSetUp(self)
        import owner_agent as ag, club_insights as ci
        self.ag=ag
        self.d=ci.Directory(dict(branch=503759,updated=self.s.current_now.timestamp(),contacts={},events=[]),
            self.s.current_now,{i:dict(name='Вымышленный') for i in fx.LABELS})

    async def test_repeated_truncation_and_unverified_money(self):
        for last in (self.llm.IncompleteResult(truncated=True),dict(role='assistant',content='Чистая прибыль 97 643 111 ₽.'),
                     RuntimeError('timeout')):
            reply=fx.scripted(self.ag,self.od,self.d,last)
            self.assertNotIn('97 643',reply)
            self.assertNotIn('не удалось завершить',reply)
            self.assertEqual(reply.count('•'),5)
            self.assertIn('200\u202f000',reply)
            self.assertIn('М5',reply)

    async def test_verified_prose_wins(self):
        reply=fx.scripted(self.ag,self.od,self.d,dict(role='assistant',
            content='Сумма услуг снизилась на 200 000 ₽. Вклад среднего чека составил 160 000 ₽.'))
        self.assertIn('Вклад среднего чека',reply)
        self.assertNotIn('Цели для проверки',reply)

    async def test_unchanged_is_not_zero(self):
        reply=fx.scripted(self.ag,self.od,self.d,dict(role='assistant',content='М2: 0 визитов.'))
        self.assertIn('М2 · визиты 200 → 200',reply)
        self.assertNotIn('М2: 0 визитов',reply)
        self.assertIn('переходы гостей',reply)

    async def test_protected_scope_and_restricted_inputs(self):
        from owner_selection import Session
        cache,summary=fx.packets(self.ag)
        sel=Session({'question':fx.PROMPT},True)
        self.assertTrue(self.ag._audit_data(sel,{},cache,fx.LABELS))
        for key in ('private','directory_request','push_action','yclients_action','memory','search','_call_tracker_used'):
            self.assertEqual(self.ag._audit_data(sel,{key:True},cache,fx.LABELS),{})
        sel.active=set()
        self.assertEqual(self.ag._audit_data(sel,{},cache,fx.LABELS),{})

    async def test_late_truncation_no_charge_for_short_retry(self):
        fx.late_cut(self.ag,self.od,self.d)

    async def test_faster_synthesis_needs_coverage(self):
        names=['get_finance_report']*3+['get_owner_income']*2+['compare_visit_metrics']*2+[
                'analyze_guest_flow','analyze_guest_loyalty','get_capacity_plan','analyze_reviews','analyze_visit_quality']
        reads=[{'name':n} for n in names]
        cache={(n,str(i)):'{}' for i,n in enumerate(names)}
        ready=self.ag._audit_ready
        self.assertTrue(ready(cache,reads,2,106,True))
        self.assertFalse(ready(cache,reads,1,106,True))
        self.assertFalse(ready(cache,reads,2,148,True))
        self.assertFalse(ready(cache,reads[:-1],2,106,True))
        self.assertFalse(ready(cache,[r for r in reads if r['name']!='analyze_guest_flow']+[reads[0]],2,106,True))
        for name in ('manage_owner_memory','propose_web_search','yclients_propose_change',
                     'query_guest_cohort','inspect_push_audience','manage_called_guests'):
            self.assertFalse(ready({**cache,(name,''):'{}'},reads,2,31,False))
