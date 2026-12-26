"""Read-only rules, all comparisons use actual periods. No model, no dispatch."""
from __future__ import annotations

import math
from datetime import date, timedelta
import owner_watch_time as clock

DAY = timedelta(days=1)
METRICS = {
    'initiative':('Контроль бизнеса', ''), 'return_30':('Возврат за 30 дней', '%'),
    'visits': ('Визиты', ''), 'revenue': ('Услуги в полностью оплаченных визитах', '₽'),
    'ticket': ('Средний чек по услугам', '₽'), 'return_rate': ('Возврат новых гостей', '%'),
    'cancellations': ('Замеченные отмены', ''), 'occupancy': ('Загрузка', '%'),
    'free_hours': ('Суммарно свободно', 'ч'),
    'balance_timeweb': ('Баланс Timeweb', '₽'), 'balance_beget': ('Баланс Beget', '₽'),
    'balance_gemini': ('Внесённый остаток Gemini', 'USD'),
}
for channel, name in [('direct', 'Директ'), ('vk', 'VK')]:
    for key, title in [('spend','расходы'),('clicks','клики'),('bookings','записи'),('paid','оплаченные визиты')]:
        METRICS[f'ad_{key}_{channel}'] = (name+' · '+title, '₽' if key=='spend' else '')
SCHEDULE = ('free_hours','occupancy')
CONDITIONS = {'always':'каждая проверка', 'gt':'больше', 'lt':'меньше', 'gte':'не меньше',
              'lte':'не больше', 'drop':'падение больше', 'rise':'рост больше'}
CHANGE = ('drop','rise')
TIPS = {
    'free_hours':'Сверь длительность услуг и отдельные окна перед записью. Сумма часов может состоять из нескольких промежутков.',
    'occupancy':'Для выбора времени проверь свободные старты по конкретной услуге.',
    'visits':'Проверь, у каких мастеров изменилось число смен и повторных визитов.',
    'revenue':'Проверь число оплаченных визитов и сумму на визит по мастерам.',
    'ticket':'Сравни набор услуг и скидки за эти периоды.',
    'cancellations':'Проверь, какие из освободившихся окон удалось занять повторно.',
    'return_rate':'Сверь сроки повторного визита и будущие записи этой же группы.',
}


def fmt(n):
    if type(n) not in (float, int) or not math.isfinite(n):
        raise ValueError('invalid number')
    return f'{n:,.2f}'.rstrip('0').rstrip('.').replace(',', ' ').replace('.', ',')


def period(a, b):
    return a.strftime('%d.%m.%Y') + ('' if a==b else ' – '+b.strftime('%d.%m.%Y'))


def value(key,n):
    return (fmt(n)+' '+METRICS[key][1]).rstrip()


def condition(s):
    test=s['test']
    if test=='always':
        return CONDITIONS[test]
    unit='%' if test in CHANGE else METRICS[s['metric']][1]
    return f"{CONDITIONS[test]} {fmt(s['threshold'])} {unit}".rstrip()


def check(s, current, reference=None):
    test=s['test']
    if test=='always':
        return True
    if test in CHANGE:
        if reference is None or reference<=0:
            raise ValueError('undefined percent')
        delta = (current-reference)*100
        return (delta if test=='rise' else -delta) > reference*s['threshold']
    t=s['threshold']
    return {'gt':current>t, 'gte':current>=t, 'lt':current<t, 'lte':current<=t}[test]


def _initiative(yc,d,labels,sid,start,end,s,memory):
    """Surface a deterioration once, then only after recovery or material worsening."""
    import owner_watch_metrics as metrics
    span=end-start+DAY
    flags={}
    report=[]
    findings=[]
    caveats=[]
    for key in ('revenue','visits','ticket','return_30'):
        try:
            before=metrics.measure(key,yc,d,labels,sid,start-span,start-DAY)
            current=metrics.measure(key,yc,d,labels,sid,start,end)
        except ValueError as exc:
            if str(exc) not in ('no_average','empty_or_stale_cohort'):
                raise
            caveats.append(METRICS[key][0]+' · недостаточно данных.')
            continue
        a,b=before['value'],current['value']
        line=METRICS[key][0]+' · '+value(key,a)+' → '+value(key,b)
        if key=='return_30':
            old,latest=before['breakdown'],current['breakdown']
            line+=f" (группы по {old['guests']} и {latest['guests']} чел.)"
            if min(old['guests'],latest['guests'])<10:
                caveats.append('Мало новых гостей для сигнала о возврате.')
                continue
        report.append(line)
        if a<=0 or not check(s,b,a):
            continue
        pct=round((a-b)*100/a,2)
        findings.append(line+' · −'+fmt(pct)+' %')
        flags[key]=pct
    prior=memory.get('flags',{})
    new=any(key not in prior or drop>=prior[key]+5 for key,drop in flags.items())
    if findings:
        if 'visits' in flags and 'ticket' not in flags:
            advice='Сократилось число визитов. Проверь изменения смен и отказы по мастерам.'
        elif 'ticket' in flags:
            advice='Снизился средний чек. Проверь долю комплексов услуг и скидки.'
        elif 'revenue' in flags:
            advice='Сверь оплату состоявшихся визитов и долю полностью оплаченных услуг.'
        else:
            advice='Проверь, предлагают ли повторную запись новым гостям при расчёте.'
        body=findings+[advice,'Причины требуют проверки.']
    else:
        body=report+['На проверенных показателях порог снижения не превышен.']
    if not new:
        flags={k:prior[k] for k in flags}
    subject=d.master(sid) if sid else 'салон'
    return dict(body='Наблюдение · '+subject+'\n'+period(start-span,start-DAY)+' → '+period(start,end)+'\n'+
                '\n'.join(body+caveats),notify=new,memory={'flags':flags},data={'signals':len(findings)})


def assess(s, yc, d, due, now, memory):
    import owner_dialogue as od
    import owner_watch_metrics as metrics
    import owner_watch_sources as sources

    key=s['metric']
    start,end=clock.window(s,due)
    labels=od.aliases(d) if d is not None else {}
    sid=s.get('staff_id')
    if sid is not None and sid not in labels:
        raise ValueError('staff changed')
    title=METRICS[key][0]+' · '+(d.master(sid) if sid else 'салон')
    if key.startswith(('balance_', 'ad_')):
        title=METRICS[key][0]
    when=period(start,end)
    if key=='initiative':
        return _initiative(yc,d,labels,sid,start,end,s,memory)
    if s.get('each'):
        rows=metrics.measure_team(key,yc,d,labels,start,end)
        signals=[]
        for staff,row in rows.items():
            if staff not in labels:
                raise ValueError('staff changed')
            display=value(key,row['value'])
            if check(s,row['value']):
                signals.append(d.master(staff)+' — '+display)
        body=title+' · '+when+'\n'+('\n'.join(signals) if signals else
                'Нет смен под условие.' if rows else 'У мастеров нет смен.')
        if signals:
            body+='\n'+TIPS[key]
        return dict(body=body, notify=bool(signals) or s['test']=='always',
                    data={'matched':len(signals),'checked':len(rows)}, memory={})

    def read(a,b,group=None):
        if key.startswith(('balance_', 'ad_')):
            row=sources.measure(key,a,b,now)
        else:
            row=metrics.measure(key,yc,d,labels,sid,a,b,cohort=group)
        fmt(row['value'])
        return row

    stored=dict(memory)
    if key=='return_rate':
        # Freeze membership on the first planned cut, even if the first execution was delayed.
        anchor=date.fromisoformat(s['cohort_end'])
        if end<anchor:
            raise ValueError('cohort not ready')
        start=anchor-(s['days']-1)*DAY
        if 'cohort' not in stored:
            first=read(start,anchor)
            if not first.get('cohort'):
                raise ValueError('unknown membership')
            stored['cohort']=first['cohort']
            stored['initial']=first['value']
        result=read(start,end,stored['cohort'])
        when='первые визиты '+period(start,anchor)+', повторы по '+period(end,end)
    else:
        result=read(start,end)
    current=result['value']
    details=result.get('detail','')
    note=[title+' · '+when, value(key,current)]
    if details:
        note.append(details)
    reference=None
    if key=='return_rate':
        reference=stored['initial']
        note.append('В исходной группе на '+period(anchor,anchor)+' — '+value(key,reference)+'.')
    elif s.get('hypothesis') or s['test'] in CHANGE:
        length=end-start+DAY
        before_end=start-DAY
        before_start=before_end-length+DAY
        if before_end>=start:
            raise ValueError('overlapping windows')
        if s.get('hypothesis') and stored.get('base_period')==str(before_start):
            reference=stored['base']
            prior=stored.get('breakdown',{})
        else:
            previous=read(before_start,before_end)
            reference=previous['value']
            prior=previous.get('breakdown',{})
            if s.get('hypothesis'):
                stored.update(base=reference,base_period=str(before_start),breakdown=prior)
        note.append('Для сравнения за '+period(before_start,before_end)+' — '+value(key,reference)+'.')
    data={'value':current,'start':str(start),'end':str(end)}
    if reference is not None:
        delta=current-reference
        data.update(reference=reference,change='рост' if delta>0 else 'снижение' if delta<0 else 'без изменений')
        suffix=' п.п.' if METRICS[key][1]=='%' else ' '+METRICS[key][1]
        change=('+' if delta>0 else '')+fmt(delta)+suffix
        if reference>0 and METRICS[key][1]!='%':
            change+=' ('+('+' if delta>0 else '')+fmt(delta*100/reference)+' %)'
        note.append('Изменение '+change.strip()+'.')
        if key=='revenue':
            first=prior.get('paid_visits')
            last=result.get('breakdown',{}).get('paid_visits')
            if first and last:
                volume=round((last-first)*reference/first)
                ticket=delta-volume
                note.append(f'Оплаченные визиты {first} → {last}. При прежнем среднем чеке изменение числа визитов даёт {fmt(volume)} ₽. Изменение чека даёт ещё {fmt(ticket)} ₽.')
                if delta<0:
                    note.append('В первую очередь проверь '+('число смен и повторные визиты.' if volume<ticket else 'состав услуг и скидки.'))
    if s.get('hypothesis'):
        note.extend(['Решение · '+s['hypothesis'],'Это наблюдение. Оно не доказывает, что изменение вызвано решением.'])
    notify=check(s,current,reference)
    if notify and key in TIPS:
        note.append(TIPS[key])
    return dict(body='\n'.join(note),notify=notify,data=data,memory=stored)
