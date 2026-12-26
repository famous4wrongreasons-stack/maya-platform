"""Shortcuts for explicit owner reads. No actions, network generation, or saved answers."""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import timedelta
from time import monotonic

import club_insights as ci
import owner_analytics as analytics

log = logging.getLogger(__name__)
DAY = timedelta(days=1)
HELP = """Могу проверить, как идут дела в салоне, и разобраться, что изменилось.

Записи и смены
Покажу, кто работает, где есть перерывы в расписании и на какое время можно записаться на конкретную услугу.

Гости
Найду постоянных и тех, кто давно не приходил. Можно уточнить состав списка и проверить, кто из него уже вернулся.

Деньги
Разберу выручку, средний чек и зарплаты. Отдельно покажу твой доход мастера и сколько осталось после выплат команде.

Поручения
Могу следить за показателями и писать сюда, когда выполнится условие. Например, «Каждый понедельник показывай, сколько было визитов за прошлую неделю».

С чего начнём?"""
TASK_HELP = """Напиши, что проверить, когда и при каком условии тебе сообщить.

Например, «Каждый день в 10 утра сообщай, сколько визитов было вчера».

Проверь предложенные условия и ответь «Подтверждаю поручение». Активные проверки можно посмотреть по запросу «Мои поручения»."""
_HELP = re.compile(r'(?:(?:скажи|расскажи|напомни)(?: мне)? )?(?:что (?:ты |майя )?(?:сейчас |теперь |еще )?(?:умеешь|можешь|умеет|может)(?: делать)?(?: в режиме (?:сео|ceo|руководителя))?|чем ты (?:можешь помочь|полезна)|какие (?:у тебя|твои) (?:возможности|функции|навыки))')
_TASKS = re.compile(r'(?:мои поручения|поручения|покажи мои поручения|история поручения №? ?[1-9]\d{0,8})')
_YEAR = 'покажи полный разбор салона по всем мастерам с начала года год к году без фильтров'
_MONTH = 'покажи показатели салона за 28 полных дней по мастерам'
_METRICS = {'гостей':'guests','клиентов':'guests','новых гостей':'new','новых клиентов':'new',
            'визитов':'visits','средний чек':'ticket','сумма услуг':'services','сводка':'overview','сводку':'overview'}
_PERIOD = re.compile(
    r'(?:(?:сколько|какой|какая|покажи|дай) )?(?:было )?('+'|'.join(_METRICS)+
    r')(?: было)?(?: по салону| в салоне)? (?:за )?(сегодня|вчера|этот месяц|месяц|прошлый месяц|эту неделю|прошлую неделю|28 полных дней)( по мастерам)?')


def normalize(q):
    text=' '.join(re.sub(r'[,.!?…]+',' ',q.lower().replace('ё','е')).split())
    return re.sub(r'^(?:майя|мая|маюша|майюша|maya)(?: (?:сео|ceo))? ','',text)


def period(q,day):
    if q == _YEAR:
        return day.replace(month=1,day=1),day,'year','overview',True
    if q == _MONTH:
        return day-28*DAY,day-DAY,'previous','overview',True
    m=_PERIOD.fullmatch(q)
    if not m:
        return
    label,term,team=m.groups()
    month=day.replace(day=1)
    monday=day-day.weekday()*DAY
    a,b={'сегодня':(day,day),'вчера':(day-DAY,day-DAY),
         'этот месяц':(month,day),'месяц':(month,day),
         'прошлый месяц':((month-DAY).replace(day=1),month-DAY),
         'эту неделю':(monday,day),'прошлую неделю':(monday-7*DAY,monday-DAY),
         '28 полных дней':(day-28*DAY,day-DAY)}[term]
    return a,b,'previous',_METRICS[label],bool(team)


def plain(q,text):
    return dict(reply=text,context=dict(question=q,reply=text,filters={},reads=[]))


def report(q,d,spec):
    import owner_dialogue as od,owner_studio
    a,b,comparison,metric,team=spec
    labels=od.aliases(d)
    args=dict(start_date=str(a),end_date=str(b),compare_to=comparison,metric=metric,group_by_master=team)
    result=analytics.compare_visit_metrics(d,labels,**args)
    row=result['current']
    if row['start_date']!=str(a) or row['end_date']!=str(b):
        raise ValueError('metrics period')
    def metric_line(key):
        field={'guests':'unique_guests','visits':'visits','new':'new_guests',
               'ticket':'average_check_rub','services':'services_rub'}[key]
        title={'guests':'Уникальные гости','visits':'Визиты','new':'Новые гости',
               'ticket':'Средний чек','services':'Сумма услуг'}[key]
        n=row[field]
        value=('нет данных' if n is None else od.rub(n) if key in ('ticket','services') else str(n))
        return title+' — '+value
    stamp='YCLIENTS · данные на '+d.asof+' МСК'
    heading=analytics.interval((a,b))
    if team:
        body=analytics.render(None,d,result['_filters'],labels) if q in (_YEAR,_MONTH) else result['_card']
    else:
        lines=['В салоне · '+heading]
        keys=('visits','guests','new','services','ticket') if metric=='overview' else (metric,)
        lines.extend(metric_line(k) for k in keys)
        if row['unlinked_visits'] and any(k in ('guests','new') for k in keys):
            lines.append('Для числа гостей учитываю только визиты с карточкой.')
        if not row['visits'] and 'ticket' in keys:
            lines.append('За этот период нет завершённых визитов с услугами.')
        body='\n'.join(lines)
    out=plain(q,body+'\n\n'+stamp)
    out['reply']=od.visible(out['reply'],d)
    out['context'].update(filters=result['_filters'],reads=[dict(name='compare_visit_metrics',args=args)])
    if team:
        owner_studio.attach(out,'compare_visit_metrics',result,d)
    return out


async def respond(owner, index, now, question, yc, omit=None):
    """Called only inside an already authenticated, claimed CEO turn."""
    if str(getattr(yc,'company_id',''))!=str(ci.BRANCH) or len(question)>170:
        return
    q=normalize(question)
    started=monotonic()
    def done(kind,data):
        log.info('CEO fast kind=%s ms=%d',kind,round((monotonic()-started)*1000))
        return data
    if _HELP.fullmatch(q):
        return done('help',plain(q,HELP))
    if q in ('как дать поручение','как тебе дать поручение','как дать тебе поручение','как создать поручение'):
        return done('help',plain(q,TASK_HELP))
    import owner_fast_schedule
    spec=period(q,now.date())
    tasks=_TASKS.fullmatch(q)
    if not spec and not tasks and not owner_fast_schedule.matches(q):
        return
    saved=getattr(index,'directory',None)
    if saved is not None and saved.data.get('branch')!=ci.BRANCH:
        return
    staff=getattr(index,'staff',None) or getattr(saved,'staff',None)
    if not staff:
        return
    d=ci.Directory(dict(branch=ci.BRANCH,updated=now.timestamp(),contacts={},events=[]),now,staff)
    if tasks:
        import owner_watch_chat
        return done('tasks',await asyncio.to_thread(owner_watch_chat.direct,owner,d,q))
    if not spec:
        answer=await asyncio.to_thread(owner_fast_schedule.answer,q,yc,d)
        if answer is not None:
            return done('schedule',answer)
        return
    # Never reinterpret a bare follow-up about a guest group or a single master
    # as a salon total. Full-salon questions and explicit buttons stand alone.
    if q not in (_YEAR,_MONTH) and not re.search(r'\b(?:по салону|в салоне)\b',q):
        import owner_dialogue as od
        def scoped():
            with od.db._db() as c:
                last=next((row for rid,row in reversed(od.recent(c,owner,3)) if rid!=omit),{})
            ctx=last.get('context') or {}
            f=ctx.get('filters') or {}
            return bool(ctx.get('selections') or last.get('directory_request') or f.get('barber')
                        or f.get('tags') or f.get('weekday') or f.get('hour') or f.get('until',24)!=24
                        or any(r.get('args',{}).get('staff_code') for r in ctx.get('reads',[])))
        if await asyncio.to_thread(scoped):
            return
    try:
        fresh=await index.get(now)
        if (fresh.day!=now.date() or fresh.data.get('branch')!=ci.BRANCH or not fresh.staff
                or not -30<=now.timestamp()-float(fresh.data['updated'])<=300):
            raise ValueError('stale snapshot')
        return done('metrics',await asyncio.to_thread(report,q,fresh,spec))
    except Exception as exc:
        log.warning('CEO fast metrics unavailable (%s)',type(exc).__name__)
        return dict(reply='Не удалось сверить свежие визиты в YCLIENTS. Попробуй ещё раз чуть позже.')


_ANALYSIS=re.compile(r'(?i)\b(?:аудит\w*|отток\w*|посещаемост\w*|загрузк\w*|удержани\w*|посещени\w*|визит\w*|выручк\w*|средн\w+ чек\w*|повторн\w+ гост\w*)\b')


def snapshot_reader(index,now,d,notify):
    """Overlap the existing lazy refresh with the first model round for analysis.
    Called on the HTTP loop. Both closures run in the dialogue worker thread.
    """
    loop=asyncio.get_running_loop()
    task=None

    def begin(text):
        nonlocal task
        if (task is None and isinstance(index,ci.Insights)
                and d.data.get('branch')==ci.BRANCH
                and now.timestamp()-float(d.data.get('updated') or 0)>=180
                and _ANALYSIS.search(text)):
            # No user message or model output is sent to the directory.
            task=asyncio.run_coroutine_threadsafe(index.get(now),loop)

    def read():
        nonlocal task
        if task is None:
            task=asyncio.run_coroutine_threadsafe(index.get(now),loop)
        if not task.done():
            notify()
        return task.result(timeout=24)
    read.begin=begin
    return read
