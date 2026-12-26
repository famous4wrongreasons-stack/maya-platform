"""Synthetic cross-source exercise. No directory, app data, project prompts or tools sent externally."""
import json

PROMPT=('Сделай аудит вымышленной студии за апрель–июнь 2025 в сравнении с теми же месяцами прошлого года. '
        'Покажи вклад числа визитов и чека, изменения по каждому мастеру, возможные причины оттока, '
        'пять проверяемых действий и оценку эффекта в рублях. Отдели гипотезы от фактов.')
SYSTEM=dict(role='system',content='Ты аналитик учебной студии. Пиши по-русски, просто и коротко. '
            'Суммы в рублях. Не выдумывай цифры, источники, имена или результаты действий. '
            'Для мастеров используй только метки из отчёта. Не выводи технические поля. Все данные вымышлены.')
DATES=dict(start_date='2025-04-01',end_date='2025-06-30')
LABELS={i:'М'+str(i) for i in range(1,6)}

def period(start,end,visits,ticket):
    return dict(start_date=start,end_date=end,visits=sum(visits),services_rub=sum(visits)*ticket,
        average_check_rub=ticket,by_master={LABELS[i+1]:dict(visits=n,services_rub=n*ticket,
            average_check_rub=ticket) for i,n in enumerate(visits)})

def examples():
    now=period('2025-04-01','2025-06-30',[150,200,130,170,150],2000)
    prior=period('2025-01-01','2025-03-31',[160,170,180,170,170],1900)
    # The 91-day previous period starts a day before January.
    prior['start_date']='2024-12-31'
    year=period('2024-04-01','2024-06-30',[200,200,200,200,200],1800)
    def window(row):
        return dict(start_date=row['start_date'],end_date=row['end_date'],visits_count=row['visits'],services_rub=row['services_rub'])
    for method,base in [('previous',prior),('year',year)]:
        args=dict(DATES,compare_to=method)
        yield 'compare_visit_metrics',dict(args,group_by_master=True),dict(compare_to=method,baseline=base,current=now)
        yield 'investigate_performance_drop',args,dict(compare_to=method,scope='salon',
            previous_period=window(base),current_period=window(now),baseline_history_incomplete=False,
            prior_cohort_followup=dict(prior_unique_guests_count=500,returned_in_current_count=300,not_in_current_count=200))
    for month,last,rev in [(4,30,500000),(5,31,520000),(6,30,580000)]:
        span=dict(start_date=f'2025-{month:02}-01',end_date=f'2025-{month:02}-{last}')
        yield 'get_finance_report',span,dict(span,total_revenue=rev,service_revenue=rev)
        yield 'get_owner_income',span,dict(span,revenue_after_all_payroll_rub=rev//2)
        yield 'audit_cash_and_records',span,dict(span,unclosed_overdue_count=0,unpaid_attended_count=0,
            cash_service_revenue_rub=rev,examples=[{'detail':'DROPPED_DETAIL'}]*150)
        yield 'get_capacity_plan',span,dict(span,minutes_total=24000,minutes_booked=17000)
    yield 'analyze_guest_loyalty',DATES,dict(DATES,salon=dict(new_guests=60,retention=dict(
        within_30_days=dict(eligible=40,returned=12,returned_pct=30))))
    yield 'analyze_guest_flow',DATES,dict(error='PRIVATE_FAILURE')

def packets(ag):
    cache={}
    for name,args,row in examples():
        if 'error' not in row:cache[(name,ag._dump(args))]=ag._dump(row)
    report=ag.owner_audit.calculate(ag._results(cache),set(LABELS.values()))
    assert report['services_delta_rub']==-200000 and report['visits_volume_effect_rub']==-360000
    return cache,report

def scripted(ag,od,d,last):
    from unittest.mock import patch
    data=list(examples())
    results={(name,json.dumps(args,sort_keys=True)):r for name,args,r in data}
    def read(od,yc,d,owner,labels,limit,name,args,q,out,*a,**kw):
        if name=='compare_visit_metrics':out['card']='Визиты за период · 800'
        return results[name,json.dumps(args,sort_keys=True)]
    def batch(start):
        return dict(role='assistant',content=None,tool_calls=[dict(type='function',id='r'+str(i),
            function=dict(name=n,arguments=ag._dump(a))) for i,(n,a,_) in enumerate(data[start:start+9],start)])
    trunc=ag.llm.IncompleteResult(truncated=True)
    with patch.object(ag,'_perform',side_effect=read) as reads, patch.object(ag.llm,'provider',return_value='gemini'), \
            patch.object(ag.llm,'complete',side_effect=[batch(0),batch(9),trunc,last]) as model, \
            patch.object(od,'aliases',return_value=LABELS.copy()),patch.object(od,'visible',side_effect=lambda s,d:s):
        result=ag._turns(od,None,d,42,dict(question=PROMPT,history=[],_py_sandbox=True,_management=True),60)
        assert reads.call_count==18 and len(result['context']['reads'])==17
        assert model.call_count==4 and all(m.kwargs['tools'] is None for m in model.call_args_list[-2:])
        for m in model.call_args_list[-2:]:
            payload=m.args[0][-1]['content']
            assert 'PRIVATE_FAILURE' not in payload and 'DROPPED_DETAIL' not in payload
            assert json.loads(payload)['calculated']['avg_ticket_effect_rub']==160000
            assert json.loads(payload)['unavailable'][0]['source']=='analyze_guest_flow'
        return result['reply']


def late_cut(ag,od,d):
    """Simulate the 09:12 turn with 20 seconds left, without sleeping."""
    from unittest.mock import patch
    elapsed=[0]
    data=list(examples())
    def batch(start):
        return dict(role='assistant',content=None,tool_calls=[dict(type='function',id='r'+str(i),
            function=dict(name=n,arguments=ag._dump(a))) for i,(n,a,_) in enumerate(data[start:start+9],start)])
    results={(n,ag._dump(dict(sorted(args.items())))):r for n,args,r in data}
    def read(od,yc,d,owner,labels,limit,name,args,q,out,*a,**kw):
        return results[name,ag._dump(dict(sorted(args.items())))]
    def model(messages,**kw):
        if not elapsed[0]:
            elapsed[0]=25
            return batch(0)
        if elapsed[0]==25:
            elapsed[0]=77
            return batch(9)
        elapsed[0]=130
        raise ag.llm.IncompleteResult(truncated=True)
    with patch.object(ag,'monotonic',side_effect=lambda:elapsed[0]),patch.object(ag,'_perform',side_effect=read), \
        patch.object(ag.llm,'provider',return_value='gemini'),patch.object(ag.llm,'complete',side_effect=model) as llm, \
        patch.object(od,'aliases',return_value=LABELS.copy()),patch.object(od,'visible',side_effect=lambda s,d:s):
        result=ag._turns(od,None,d,42,dict(question=PROMPT,history=[],_py_sandbox=True,_management=True),60)
        assert llm.call_count==3,'Expected direct local result, got %d requests'%llm.call_count
        assert llm.call_args.kwargs['tools'] is None
        assert result['reply'].count('•')==5 and '200\u202f000' in result['reply']
        assert 'переходы гостей' in result['reply']
