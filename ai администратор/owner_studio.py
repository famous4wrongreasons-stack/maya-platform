"""Verified CEO reports. Files are generated from server-side facts, never from model prose."""
from __future__ import annotations

import base64
from datetime import date, datetime, timedelta
import math
import re
from threading import BoundedSemaphore

import club_insights as ci
import database as db
import owner_cohort
import owner_sandbox_cohorts as store

DAY = timedelta(days=1)
FORMATS = {
    'pdf': 'application/pdf',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    'png': 'image/png',
}
_FILES = BoundedSemaphore(2)
_PLAN = BoundedSemaphore(1)
TOOL = dict(type='function',function=dict(name='get_management_report',
    description=('ТОЛЬКО когда владелец явно просит общий план загрузки мастеров на 14 дней, сохранённый план или недельный отчёт с файлами (PDF/Excel). '
                 'НЕ вызывай для запросов списка клиентов/гостей (по мастеру, визитам, услугам, «не записались в месяце») — для списков гостей используй run_analytics_python (с GUEST_IDS и show_guest_list=true) или query_guest_cohort. '
                 'plan — свежий план на 14 дней, previous — сохранённый план, week — две полные недели.'),
    parameters=dict(type='object',additionalProperties=False,required=['report'],properties={
        'report':dict(type='string',enum=['plan','previous','week'])})))
GUIDE = """
get_management_report вызывай ТОЛЬКО при явной просьбе показать план загрузки мастеров на 14 дней, сохранённый план или недельный отчёт с файлами.
Если владелец просит список гостей/клиентов (по мастеру, постоянному мастеру, числу визитов, услугам или без записи в месяце) — НЕ вызывай get_management_report, а сразу отбирай гостей через run_analytics_python (GUEST_IDS + show_guest_list=true) или query_guest_cohort.
Отчёты по плану, неделе, compare_visit_metrics и кассе get_finance_report можно скачать в чате.
Для проверки гипотезы отделяй наблюдаемую динамику от причин. Заметки можно сохранять по явной просьбе.
Ежедневную сводку в 09:00 МСК владелец включает и отключает на карточке плана.
Рекламу анализируй без запуска и расходов.
"""


def _od():
    import owner_dialogue
    return owner_dialogue


def _label(value):
    return date.fromisoformat(value).strftime('%d.%m.%Y')


def _period(a,b):
    return _label(a)+' – '+_label(b)


def _chart(title,rows,index,unit):
    return dict(title=title,labels=[r[0] for r in rows],values=[r[index] for r in rows],unit=unit)


def _names(d):
    return {code:d.master(sid) for sid,code in _od().aliases(d).items()}


def _checked(value):
    if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or value<0):
        raise ValueError('invalid_summary')
    return value


def metric_report(name,data,d):
    """Typed projection only. Never export guest records or arbitrary calculated strings."""
    if name=='get_finance_report' and not data.get('staff_code') and data.get('total_revenue') is not None:
        from owner_tools import _CASH
        rows=[[title,_checked(data.get(k))] for k,title in _CASH.items() if k!='total_revenue']
        total=_checked(data['total_revenue'])
        if all(v is not None for _,v in rows) and abs(sum(v for _,v in rows)-total)>.01:
            return None
        return dict(title='Касса салона',subtitle=_period(data['start_date'],data['end_date'])+' · YCLIENTS',
                    headers=['Показатель','Сумма, ₽'],rows=[['Выручка',total],*rows],
                    notes=['Разбивка выручки до вычета расходов.'],
                    chart=_chart('Состав выручки',rows,1,'₽'))
    if name!='compare_visit_metrics' or 'current' not in data or 'baseline' not in data:
        return None
    names=_names(d)
    def fields(row):
        return [_checked(row.get(k)) for k in ('visits','unique_guests','services_rub','average_check_rub')]
    current,base=data['current'],data['baseline']
    a,b=(_period(obj['start_date'],obj['end_date']) for obj in (base,current))
    rows=[[a,*fields(base)],[b,*fields(current)]]
    chart=_chart('Визиты',rows,1,'')
    if current.get('by_master'):
        team=[[names[code],*fields(row)] for code,row in current['by_master'].items()]
        chart=_chart('Визиты за текущий период',team,1,'')
        rows.extend(team)
    who=names.get(data.get('staff_code'),'Салон')
    notes=['Сумма услуг по состоявшимся визитам. Один гость мог посетить разных мастеров.']
    if data.get('source_group_count') is not None:
        notes.append('Расчёт внутри выбранной группы из '+str(data['source_group_count'])+' чел.')
        who='Выбранная группа · '+who
    if data.get('last_day_cutoff_msk'):
        notes.append('Последний день обоих периодов до '+data['last_day_cutoff_msk']+' МСК.')
    if data.get('weekday') or data.get('hour_from',0)!=0 or data.get('hour_to',24)!=24:
        notes.append('День недели (Пн = 1) — '+str(data.get('weekday') or 'все')+
                     '. Часы с '+str(data.get('hour_from',0))+' до '+str(data.get('hour_to',24))+' МСК.')
    return dict(title='Визиты и услуги',subtitle=who+' · '+b+' · YCLIENTS',
                headers=['Период / мастер','Визиты','Гости','Услуги, ₽','Средний чек, ₽'],
                rows=rows,notes=notes,chart=chart)


def attach(out,name,data,d):
    if out.get('_studio',{}).get('watch') or data.get('error'):
        return
    try:
        doc=metric_report(name,data,d)
    except (ValueError,TypeError,KeyError,OverflowError):
        doc=None
    if doc:
        out['_studio']=dict(doc=doc,kind='metrics')


def week(d,labels):
    """Two disjoint completed seven-day windows, validated against visit events."""
    import owner_analytics
    if not -60<=d.now.timestamp()-float(d.data.get('updated',0))<=900 or not d.data.get('events'):
        raise ValueError('stale_history')
    start,end=d.day-7*DAY,d.day-DAY
    events=d.data['events']
    if len({e[0] for e in events})!=len(events):
        raise ValueError('duplicate_events')
    result=owner_analytics.compare_visit_metrics(d,labels,str(start),str(end),group_by_master=True)
    checked=[]
    for row,lo,hi in ((result['baseline'],start-7*DAY,end-7*DAY),(result['current'],start,end)):
        events=[e for e in d.data['events'] if e[4] and str(lo)<=e[3][:10]<=str(hi)]
        if (row['start_date']!=str(lo) or row['end_date']!=str(hi) or len(events)!=row['visits']
                or sum(e[6] for e in events)!=row['services_rub']):
            raise ValueError('week_mismatch')
        visits={code:sum(e[2]==sid for e in events) for sid,code in labels.items()}
        if visits!={code:values['visits'] for code,values in row['by_master'].items()}:
            raise ValueError('team_mismatch')
        checked.append(dict({k:row[k] for k in ('start_date','end_date','visits','services_rub','unique_guests')},
                            by_master=visits))
    return checked,metric_report('compare_visit_metrics',result,d)


def _followup(owner,d,weeks):
    """Compare only masters flagged in the verified daily plan seven days ago."""
    import owner_capacity
    target=d.day-7*DAY
    start=int(datetime.combine(target,datetime.min.time(),tzinfo=ci.TZ).timestamp())
    with db._db() as c:
        prior=c.execute("""SELECT payload FROM maya_dialogue
            WHERE owner=? AND state='done' AND created>=? AND created<? ORDER BY created""",
            (owner,start,start+86400)).fetchall()
    for item in prior:
        data=_od().unpack(item['payload'])
        if data.get('scheduled_day')!=str(target) or not data.get('scheduled') or 'reply' not in data:
            continue
        old=data.get('_studio') or {}
        if old.get('kind')!='plan' or not _same_team(old,d):
            return ''
        report=owner_capacity.validate(old['facts'])
        if not report['complete'] or report['start_date']!=weeks[1]['start_date']:
            return ''
        codes=[r['code'] for r in report['rows'] if r['needs_attention']]
        if not codes:return ''
        changes=[f"{code} · {weeks[0]['by_master'][code]} → {weeks[1]['by_master'][code]}" for code in codes]
        return ('В плане от '+target.strftime('%d.%m')+' у этих мастеров была низкая загрузка. '
                'Визиты за 7 дней до плана и за 7 дней с даты плана\n'+'\n'.join(changes)+
                '\nПо этой динамике нельзя определить эффект приглашений.')
    return ''


def _same_team(studio,d):
    if studio.get('staff')!={code:sid for sid,code in _od().aliases(d).items()}:
        return False
    names=_names(d)
    return [names[r['code']] for r in studio['facts']['rows']]==[r[0] for r in studio['doc']['rows']]


def _trend(weeks):
    before,after=weeks
    return ('С '+_label(after['start_date'])+' по '+_label(after['end_date'])+
            ' относительно предыдущих 7 дней. Визиты '+str(before['visits'])+' → '+str(after['visits'])+
            ', услуги '+_od().rub(before['services_rub'])+' → '+_od().rub(after['services_rub'])+'.')


def _plan_report(report,d):
    import owner_capacity
    owner_capacity.validate(report)
    names=_names(d)
    if set(names)!={r['code'] for r in report['rows']}:
        raise ValueError('incomplete_team')
    rows=[[names[r['code']],r['scheduled_minutes'],r['booked_minutes'],r['blocked_minutes'],
           r['free_minutes'],r['load_pct'],r['eligible_count']] for r in report['rows']]
    notes=['Загрузка — доля времени смен, занятого записями. Сегодня учтено только оставшееся время.',
           'Свободные минуты не гарантируют, что услуга поместится в расписание.',
           'Гости для проверки — от трёх визитов у основного мастера, 20 дней без визита, без будущих записей.',
           'Перед отправкой отдельно проверяются согласие и доступность Push.']
    return dict(title='Загрузка мастеров',subtitle=_period(report['start_date'],report['end_date'])+
                ' · '+report['as_of'][-5:]+' МСК · YCLIENTS',
                headers=['Мастер','Смена, мин','Записи, мин','Блок, мин','Свободно, мин','Загрузка, %','Гости'],
                rows=rows,notes=notes,chart=_chart('Доля смены, занятая записями',rows,5,'%'))


def _summary(report,weekly=None):
    rows=report['rows']
    text=[]
    flagged=sorted([r for r in rows if r['needs_attention']],key=lambda r:-r['free_minutes'])
    if flagged:
        text.append('Есть свободное время и загрузка ниже '+str(report['threshold'])+'% — '+
                    ', '.join(x['code'] for x in flagged)+'.')
        first=flagged[0]
        text.append(first['code']+' — больше всего свободного времени среди этих мастеров. Самый длинный промежуток — '+
                    str(first['longest_gap_minutes'])+' мин. Сначала проверь подходящие услуги и даты.')
    elif any(r['load_pct'] is not None for r in rows):
        text.append('Среди проверенных смен нет мастеров с загрузкой ниже порога и свободным временем.')
    elif all(r['status']=='no_shifts' for r in rows):
        text.append('На этот период рабочих смен не найдено.')
    off=[r['code'] for r in rows if r['status']=='no_shifts']
    if off:text.append('Без предстоящих смен — '+', '.join(off)+'.')
    conflict=[r['code'] for r in rows if r.get('calendar_conflict')]
    if conflict:text.append('Смены и записи расходятся. Нужна проверка графика — '+', '.join(conflict)+'.')
    outside=[r['code'] for r in rows if r.get('outside_shift_minutes')]
    if outside:text.append('Часть записей выходит за границы смен. Учтены только минуты в смене — '+', '.join(outside)+'.')
    if not report['complete']:
        text.append('Часть данных не удалось проверить. Пропуски не считаю нулями.')
    if report['complete'] and any(r['eligible_count'] for r in flagged):
        text.append('Выбери мастера, чтобы проверить постоянных гостей без новой записи. '
                    'Это ещё не получатели Push.')
    if weekly:text.append(_trend(weekly))
    return '\n\n'.join(text)


def management(owner,yc,d,limit,kind):
    """Return only derived, anonymous facts as the second element."""
    import owner_capacity
    od=_od()
    labels=od.aliases(d)
    if kind=='previous':
        with db._db() as c:
            for rid,data in reversed(od.recent(c,owner,120)):
                studio=data.get('_studio',{})
                if studio.get('kind')=='plan' and 'reply' in data and _same_team(studio,d):
                    report=owner_capacity.validate(studio['facts'])
                    copy=dict(studio,groups={},watch=False,kind='archive')
                    return copy,report,'Сохранённый план на '+report['as_of']+' МСК.\n\n'+copy['summary']
        raise ValueError('no_archived_plan')
    if kind=='week':
        weeks,doc=week(d,labels)
        return dict(doc=doc,kind='week'),dict(periods=weeks),_trend(weeks)
    if kind!='plan' or not _PLAN.acquire(blocking=False):
        raise ValueError('report_busy')
    try:
        report=owner_capacity.validate(owner_capacity.build(yc,d,labels,limit))
        doc=_plan_report(report,d)
        private=report.pop('_groups')
        groups={}
        if report['complete']:
            for code,keys in private.items():
                if keys:
                    groups[code]=owner_cohort.from_keys(d,keys)
        try:
            weeks,_=week(d,labels)
        except Exception:
            weeks=None
        summary=_summary(report,weeks)
        if not weeks:summary+='\n\nСравнение двух полных недель сейчас недоступно.'
        if any(row.get('outside_shift_minutes') for row in report['rows']):
            doc['notes'].append('У некоторых мастеров записи выходят за границы смен. В расчёт вошли только минуты в смене.')
        if not report['complete']:
            doc['notes'].append('Есть непроверенные данные. Группы гостей недоступны до полной сверки.')
        if weeks:
            doc['notes'].append(_trend(weeks))
            try:
                progress=_followup(owner,d,weeks)
            except (ValueError,TypeError,KeyError,IndexError):
                progress=''
            if progress:
                summary+='\n\n'+progress
                note=od.visible(progress,d)
                if len(note)<=400:doc['notes'].append(note)
        value=dict(doc=doc,kind='plan',facts=report,groups=groups,watch=True,summary=summary,
                   staff={code:sid for sid,code in labels.items()})
        return value,dict(**report,weekly=weeks),summary
    finally:
        _PLAN.release()


def plan_reply(yc,d,owner,limit):
    studio,_,text=management(owner,yc,d,limit,'plan')
    return dict(reply=_od().visible(text,d),_studio=studio,
                context=dict(question='Покажи план загрузки на 14 дней',reply=text,reads=[],filters={}))


def _lookup(owner,rid,*,watch=False):
    od=_od()
    if not isinstance(rid,str) or not re.fullmatch('[a-f0-9]{32}',rid):
        raise od.fail('Неизвестный отчёт.')
    import time
    with db._db() as c:
        row=c.execute("SELECT payload FROM maya_dialogue WHERE owner=? AND rid=? AND state='done' AND created>=?",
                      (owner,rid,int(time.time())-od.MAX_AGE)).fetchone()
    item=od.unpack(row['payload']) if row else {}
    value=item.get('_studio')
    if (not value or item.get('private') or 'reply' not in item or
            (watch and (not value.get('watch') or value.get('kind')!='plan'))):
        raise od.fail('Отчёт недоступен. Открой новый план.',404)
    if not public(rid,value,False,datetime.now(ci.TZ)):
        raise od.fail('Не удалось проверить данные отчёта. Открой новый план.',409)
    return value


def public(rid,studio,active,now):
    """Never put frozen selection handles, payloads or participant keys into history."""
    try:
        return _public(rid,studio,active,now)
    except (ValueError,KeyError,TypeError,AttributeError,IndexError):
        return None


def _public(rid,studio,active,now):
    doc=studio['doc']
    watch=studio.get('watch') is True
    rows=[]
    if studio.get('kind') in ('plan','archive'):
        import owner_capacity
        report=owner_capacity.validate(studio['facts'])
        expected=[[row[0],r['scheduled_minutes'],r['booked_minutes'],r['blocked_minutes'],
                   r['free_minutes'],r['load_pct'],r['eligible_count']]
                  for r,row in zip(report['rows'],doc['rows'],strict=True)]
        if expected!=doc['rows'] or doc['chart']!=_chart('Доля смены, занятая записями',expected,5,'%'):
            raise ValueError('report_mismatch')
        recent=0<=(now-datetime.strptime(report['as_of'],'%Y-%m-%d %H:%M').replace(tzinfo=ci.TZ)).total_seconds()<86400
        for row,values in zip(report['rows'],doc['rows'],strict=True):
            rows.append(dict(name=values[0],status=row['status'],code=row['code'] if watch and recent and row['code'] in studio['groups'] else '',
                       load_pct=row['load_pct'],free_minutes=row['free_minutes'],
                       needs_attention=row['needs_attention'] is True,eligible_count=row['eligible_count']))
    return dict(id=rid,title=doc['title'],subtitle=doc['subtitle'],formats=list(FORMATS),rows=rows,
                watch=watch,active=active)


def export_file(owner,body):
    fmt=body.get('format')
    if not isinstance(fmt,str) or fmt not in FORMATS:
        raise _od().fail('Выбери формат отчёта.')
    studio=_lookup(owner,body.get('report_id'))
    if not _FILES.acquire(blocking=False):raise _od().fail('Уже готовлю файлы. Повтори через минуту.',429)
    try:
        import owner_exports
        raw=owner_exports.render(studio['doc'],fmt)
        if not raw or len(raw)>6_000_000:raise _od().fail('Слишком большой отчёт.',413)
        return dict(content_base64=base64.b64encode(raw).decode('ascii'),mime=FORMATS[fmt],filename='MAYA-'+studio['kind']+'.'+fmt)
    finally:
        _FILES.release()


def group_reply(owner,d,body,limit):
    """Intersect the original snapshot with fresh eligibility. Do not silently add anyone."""
    import owner_capacity
    import owner_sandbox_data
    od=_od()
    studio=_lookup(owner,body.get('report_id'),watch=True)
    report=owner_capacity.validate(studio['facts'])
    code=body.get('staff_code')
    if not isinstance(code,str) or code not in studio['groups'] or not report['complete']:
        raise od.fail('Для этого мастера нужен новый расчёт.',409)
    dt=datetime.strptime(report['as_of'],'%Y-%m-%d %H:%M').replace(tzinfo=ci.TZ)
    row=next(r for r in report['rows'] if r['code']==code)
    original=studio['groups'][code]
    token=original['context_filters']['sandbox_token']
    frozen=store.resolve(ci.BRANCH,token)
    if (not 0<=(d.now-dt).total_seconds()<86400 or not frozen or len(frozen)!=row['eligible_count']
          or d.now.timestamp()-float(d.data.get('updated',0))>900 or
          not _same_team(studio,d)):
        raise od.fail('Не удалось подтвердить состав группы. Обнови план.',409)
    people=dict(zip(owner_sandbox_data.guest_keys(d.people.values()),d.people.values()))
    if not set(frozen)<=people.keys():
        raise od.fail('Изменились карточки гостей. Собери план заново.',409)
    sid=next(s for s,k in od.aliases(d).items() if k==code)
    def still_ok(g):
        p=d.person(g,sid,limit,'primary')
        return p and p['count']>=3 and p['days']>=20 and not g['future'] and p['status']!='check'
    keys=[k for k in frozen if still_ok(people[k])]
    req=owner_cohort.from_keys(d,keys) if keys!=frozen else original
    message=f"По плану — {len(frozen)} чел. После повторной проверки в группе — {len(keys)}."
    if keys:
        message+='\n\nОт трёх визитов у основного мастера, от 20 дней без визита, нет будущей записи. ' \
                 'Для Push ещё нужно проверить согласие и доступность устройства.'
        message+='\n\nВариант приглашения\n«{имя}, добрый день! Это „Мужская Эстетика“. Если планируете стрижку, поможем выбрать удобное время у вашего мастера. Какой день вам подходит?»'
    else:message+=' Список пуст. Ничего не отправлено.'
    entry=dict(kind='plan',token=req['context_filters']['sandbox_token'],count=len(keys),python=True,master=code)
    context=dict(question='Покажи гостей по плану для '+code,reply='Проверена группа для '+code+'.',
                 reads=[],selections=[entry],filters={})
    return dict(reply=message,context=context,private=True,directory_request=dict(req,selection_size=len(keys)))
