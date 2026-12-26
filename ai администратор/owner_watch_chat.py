"""Turn natural requests into reviewable, data-only CEO rules. Model calls never commit."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import re
import math

import club_insights as ci
import database as db
import master_maya
import owner_watch as worker
import owner_watch_reports as reports
import owner_watch_time as clock

NAME='manage_owner_watch'
ACTIONS=('create','edit','list','history','pause','resume','cancel','disable','enable')
STATES={'active':'в работе','paused':'пауза','done':'завершено','cancelled':'отменено'}
CADENCES={'daily':'каждый день','weekdays':'по будням','weekly':'каждую неделю',
          'monthly':'каждый месяц','once':'один раз','interval':'по интервалу'}
DAYS=('пн','вт','ср','чт','пт','сб','вс')
PROPS={
    'action':dict(type='string',enum=list(ACTIONS)),
    'task_id':dict(type='integer',minimum=1,maximum=2147483647),
    'metric':dict(type='string',enum=list(reports.METRICS)),
    'staff_code':dict(type='string',maxLength=10,description='М1 и т.д., all весь салон, each каждый мастер в смене для расписания'),
    'period':dict(type='string',enum=['previous','today','ahead','since']),
    'days':dict(type='integer',minimum=1,maximum=36500),
    'test':dict(type='string',enum=list(reports.CONDITIONS)),
    'threshold':dict(type='number',minimum=0,maximum=1e10),
    'cadence':dict(type='string',enum=list(CADENCES)),
    'at':dict(type='string',maxLength=5,description='ЧЧ:ММ Москва'),
    'weekday':dict(type='integer',minimum=1,maximum=7),
    'monthday':dict(type='integer',minimum=1,maximum=31),
    'every':dict(type='integer',minimum=1,maximum=3650000),
    'start':dict(type='string',maxLength=10,description='Дата начала YYYY-MM-DD'),
    'until':dict(type='string',maxLength=10,description='Последний день включительно или пусто до отмены'),
    'hypothesis':dict(type='string',maxLength=160,description='Только согласованная идея для оценки после внедрения без имён и контактов'),
}
TOOL={'type':'function','function':{'name':NAME,
    'description':'Мои поручения и проверка решений. Список, история или предварительный просмотр одного правила. Все изменения подтверждает владелец в чате.',
    'parameters':dict(type='object',properties=PROPS,additionalProperties=False,required=['action'])}}
GUIDE="""
Для просьбы следить, проверить позже, сообщать по условию, оценить внедрённое решение во времени или изменить поручение вызови manage_owner_watch отдельно. Обсуждение идеи или разовый анализ остаётся обычным разговором. Не придумывай успешное включение.
Для общего «следи за бизнесом» выбери initiative (падение услуг, визитов, чека или возврата за 30 дней; по умолчанию drop 15%, previous 7 дней). return_30 сравнивает завершённые 30-дневные окна возврата новых гостей. Для снижения возврата используй return_30.
previous = последние days полных дней, today = с сегодня, ahead = с завтра, since = с даты старта по вчера. Для free_hours (сумма, не отдельное окно) и occupancy используй today или ahead, 1–14 дней. «У кого-то» = each. Для балансов только today, 1 день. Реклама только аналитика по полным дням. revenue = услуги в полностью оплаченных визитах. return_rate закрепит группу впервые пришедших за days полных дней перед первой проверкой и проследит их повторы. Для цели решения передай hypothesis и дату внедрения start, период since. Для возврата используй previous. Однократная оценка через N дней — once, start в дату отчёта, previous и days=N. Сравнение drop/rise в % с предшествующим равным периодом. Указывай дату окончания, если известна. Пн=1. При edit передай номер и только изменения. Если непонятно, что измерять, уточни. Не обещай других фоновых действий.
"""


def _load(c,owner,task):
    row=c.execute('SELECT * FROM ceo_watch_tasks WHERE owner=? AND id=?',(owner,task)).fetchone()
    if not row:
        raise ValueError('unknown task')
    return row


def _make(args,d,old=None):
    import owner_dialogue as od
    now=d.now.astimezone(ci.TZ)
    s=dict(old or {})
    metric=args.get('metric',s.get('metric'))
    if metric not in reports.METRICS:
        raise ValueError('metric')
    for k,v in args.items():
        if k not in ('action','task_id','staff_code'):
            s[k]=v
    if 'staff_code' in args:
        code=args['staff_code']
        s.pop('staff_id',None)
        s['each']=code.casefold()=='each'
        # owner_agent normalises Latin M and A to Cyrillic for staff aliases.
        if not s['each'] and code.upper().replace('А','A')!='ALL':
            s['staff_id']={v:k for k,v in od.aliases(d).items()}[code]
    if s.get('staff_id') and s['staff_id'] not in d.staff:
        raise ValueError('departed')
    s.setdefault('start',str(now.date()))
    s.setdefault('until','')
    s.setdefault('at','10:30' if metric.startswith('ad_') else '09:00')
    s.setdefault('period','ahead' if metric in reports.SCHEDULE else 'today' if metric.startswith('balance_') else 'previous')
    s.setdefault('days',7 if metric=='initiative' else 1)
    if metric=='initiative':
        s.setdefault('test','drop')
        s.setdefault('threshold',15)
        if s['test']!='drop' or s.get('hypothesis') or s['period']!='previous':
            raise ValueError('automatic business review')
    if metric=='return_30' and s['period']=='today':
        raise ValueError('incomplete cohort')
    s.setdefault('test','always')
    if old and old['cadence']=='once' and s['cadence']!='once' and 'until' not in args:
        s['until']=''
    if s['cadence']=='once':
        s['until']=s['start']
    if s['test']=='always':
        if 'threshold' in args:
            raise ValueError('missing comparator')
        s.pop('threshold',None)
    elif not math.isfinite(s['threshold']):
        raise ValueError('invalid threshold')
    if s.get('hypothesis'):
        h=s['hypothesis'].strip()
        if not h or len(h)>160 or od.has_contact_pii(h) or '\n' in h or '://' in h:
            raise ValueError('unsafe label')
        s['hypothesis']=h
    change=s['test'] in reports.CHANGE
    future=metric in reports.SCHEDULE
    if s.get('each') and not future:
        raise ValueError('one master required')
    if metric.startswith(('balance_','ad_')) and s.get('staff_id'):
        raise ValueError('salon only')
    if metric.startswith('balance_'):
        if s['period']!='today' or s['days']!=1 or change or s.get('hypothesis'):
            raise ValueError('only current balance')
    elif future:
        if s['period'] not in ('ahead','today') or s['days']>14 or change or s.get('hypothesis'):
            raise ValueError('future only')
    elif metric=='return_rate':
        if s['period']!='previous' or change:
            raise ValueError('fixed cohort')
    elif s['period']=='today':
        if s['days']!=1 or change or s.get('hypothesis') or metric.startswith('ad_'):
            raise ValueError('no partial comparison')
    elif s['period'] not in ('previous','since'):
        raise ValueError('past only')
    if metric.startswith('ad_') and (s['period']!='previous' or s['days']>(45 if change else 90) or s.get('hypothesis')):
        raise ValueError('ad window')
    if s.get('hypothesis') and metric!='return_rate' and s['period']!='since':
        if not (s['cadence']=='once' and s['period']=='previous'):
            raise ValueError('use since')
    if change and s.get('hypothesis'):
        raise ValueError('choose one baseline')
    clock.validate(s,now.date())
    due=clock.first(s,now)
    if due is None:
        raise ValueError('expired')
    if metric=='return_rate':
        if not old or any(s.get(k)!=old.get(k) for k in ('metric','start','days','staff_id')):
            s['cohort_end']=str(due.date()-timedelta(days=1))
    else:
        s.pop('cohort_end',None)
    return s


def describe(s,d):
    cadence=s['cadence']
    freq=CADENCES[cadence]
    if cadence=='weekly':
        freq+=' · '+DAYS[s['weekday']-1]
    if cadence=='monthly':
        freq+=f" · {s['monthday']} числа или в последний день короткого месяца"
    if cadence=='interval':
        freq=f"интервал в днях — {s['every']}"
    title=reports.METRICS[s['metric']][0]
    if s.get('each'):
        title+=' · по каждому мастеру в смене'
    elif s.get('staff_id'):
        sid=s['staff_id']
        title+=' · '+(d.master(sid) if sid in d.staff else 'мастер вне списка')
    elif not s['metric'].startswith(('balance_', 'ad_')):
        title+=' · весь салон'
    time=f"{freq} в {s['at']} МСК · с {s['start']}"
    if cadence!='once':
        time+=' по '+s['until'] if s['until'] else ' до отмены'
    days=s['days']
    span={'ahead':f'с завтрашнего дня, дней — {days}', 'previous':f'прошлых полных дней — {days}',
          'today':('сегодня' if days==1 else f'с сегодняшнего дня, дней — {days}'),
          'since':'с начала наблюдения по вчера'}[s['period']]
    if s['metric']=='return_rate':
        b=date.fromisoformat(s['cohort_end'])
        span='закреплю новых гостей за '+reports.period(b-timedelta(days=days-1),b)
    if s['test'] in reports.CHANGE:
        span+=' к предыдущему равному периоду'
    if s['metric']=='initiative':
        title+='\nПроверю оплаченные услуги, визиты, средний чек и возврат за 30 дней. Повторю сигнал после восстановления или ухудшения ещё на 5 п.п.'
    if s.get('hypothesis'):
        title+='\nПроверяю решение «'+s['hypothesis']+'»'
    return title+'\n'+time+'\n'+span+' · '+reports.condition(s)


def show(owner,d,task=None,*,history=False):
    import owner_dialogue as od
    with db._db() as c:
        if history:
            _load(c,owner,task)
            rows=c.execute("""SELECT due,outcome,result FROM ceo_watch_runs WHERE task=?
                 ORDER BY due DESC,revision DESC LIMIT 10""",(task,)).fetchall()
            return f'Проверки поручения №{task}\n'+('\n\n'.join(
                datetime.fromtimestamp(row[0],ci.TZ).strftime('%d.%m.%Y %H:%M')+' · '+
                {'quiet':'без сигнала','missing':'нет данных','reported':'в чате'}[row[1]]+'\n'+
                od.unpack(row[2])['body'] for row in rows) or 'Проверок ещё не было.')
        rows=[_load(c,owner,task)] if task else c.execute("""SELECT * FROM ceo_watch_tasks WHERE owner=?
                 ORDER BY state='active' DESC,state='paused' DESC,id DESC""",(owner,)).fetchall()
        title='Мои поручения'+('' if worker.enabled(c,owner) else ' · все наблюдения выключены')
        lines=[]
        for r in rows:
            state=STATES[r['state']]
            last=c.execute('SELECT outcome FROM ceo_watch_runs WHERE task=? AND revision=? ORDER BY due DESC LIMIT 1',
                           (r['id'],r['revision'])).fetchone()
            if last and last[0]=='missing':
                state+=' · не хватило данных'
            lines.append(f"№{r['id']} · {state}\n"+describe(od.unpack(r['spec']),d))
        if not lines:
            return title+'\nПока пусто. Например, попроси меня каждый вечер проверять загрузку на завтра.'
        return title+'\n\n'+'\n\n'.join(lines)+'\n\nМожно спросить «История поручения №'+str(rows[0]['id'])+'».'


def proposal(owner,d,args):
    """Returns only a draft in the encrypted reply. A subsequent owner turn commits it."""
    import owner_dialogue as od
    if not master_maya.is_stas(owner) or d.data.get('branch')!=ci.BRANCH:
        raise PermissionError()
    action=args['action']
    task=args.get('task_id')
    if action in ('history','list'):
        return dict(reply=show(owner,d,task,history=action=='history'))
    draft={'action':action}
    with db._db() as c:
        if not worker.enabled(c,owner) and action!='enable':
            return dict(reply='Наблюдения выключены. Можешь написать «Включи наблюдения».')
        old=None
        if action in ('edit','pause','resume','cancel'):
            row=_load(c,owner,task)
            if row['state'] not in ('active','paused'):
                return dict(reply='Поручение уже закрыто. Его история доступна.')
            old=od.unpack(row['spec'])
            draft.update(task_id=task,revision=row['revision'],state=row['state'])
        elif task:
            raise ValueError('unexpected task')
    if action in ('create','edit'):
        s=_make(args,d,old)
        draft['spec']=s
        title='Новое поручение' if not old else f'Изменение поручения №{task}'
        due=clock.first(s,d.now)
        draft['due']=int(due.timestamp())
        view=title+'\n'+describe(s,d)+f'\nБлижайшая проверка {due:%d.%m.%Y в %H:%M} МСК.'
        if draft.get('state')=='paused':
            view+=' После изменения останется на паузе.'
        if s.get('each'):
            view+=' Сведу мастеров в одно сообщение.'
        if s.get('hypothesis'):
            view+=' Проверю динамику. Причину изменения по одному сравнению установить нельзя.'
    elif action in ('enable','disable'):
        view=('Возобновить фоновые поручения' if action=='enable' else 'Остановить все фоновые поручения')+'? Утренний отчёт останется как настроен.'
    else:
        label={'pause':'Приостановить','resume':'Возобновить','cancel':'Отменить'}[action]
        view=f'{label} поручение №{task}?\n'+describe(old,d)
    return dict(reply=view+'\n\nТолько в твоём чате CEO. Для подтверждения напиши «Подтверждаю поручение».',
                _watch_draft=draft,context=dict(question='Поручение',reply=view,filters={}))


def _apply(c,owner,d,draft,rid):
    import owner_dialogue as od
    now=d.now.astimezone(ci.TZ)
    action=draft['action']
    if action in ('create','edit'):
        due=clock.first(draft['spec'],now)
        if not due or int(due.timestamp())!=draft['due']:
            raise ValueError('past due')
    if action=='disable':
        c.execute('INSERT OR IGNORE INTO ceo_watch_off VALUES (?)',(owner,))
        c.execute('UPDATE ceo_watch_tasks SET token=NULL,lease=0,attempt=0 WHERE owner=?',(owner,))
        return 'Наблюдения выключены. Утренний отчёт оставила как был.'
    if action=='enable':
        if not worker.enabled(c,owner):
            for row in c.execute("SELECT * FROM ceo_watch_tasks WHERE owner=? AND state='active'",(owner,)).fetchall():
                due=worker.resume_due(c,row,od.unpack(row['spec']),now)
                c.execute('UPDATE ceo_watch_tasks SET due=?,state=? WHERE id=?',
                          (int(due.timestamp()) if due else None,'active' if due else 'done',row['id']))
            c.execute('DELETE FROM ceo_watch_off WHERE owner=?',(owner,))
        return 'Наблюдения включены. Пропущенные сообщения не дублирую.'
    if not worker.enabled(c,owner):
        raise ValueError('disabled')
    if action=='create':
        s=draft['spec']
        if s.get('staff_id') and s['staff_id'] not in d.staff:
            raise ValueError('staff changed')
        task=worker.insert(c,owner,s,now,rid)
        return f'Включила поручение №{task}.\n'+describe(s,d)
    task=draft['task_id']
    row=_load(c,owner,task)
    if row['state']!=draft['state'] or row['revision']!=draft['revision']:
        raise ValueError('stale draft')
    if action=='edit':
        old=od.unpack(row['spec'])
        new=draft['spec']
        due=clock.first(new,now)
        if due is None or (new.get('staff_id') and new['staff_id'] not in d.staff):
            raise ValueError('expired')
        keep=all(new.get(k)==old.get(k) for k in ('staff_id','metric','days','start','period','cohort_end','hypothesis'))
        c.execute("""UPDATE ceo_watch_tasks SET revision=revision+1,spec=?,memory=?,due=?,
            lease=0,token=NULL,attempt=0 WHERE owner=? AND id=?""",
            (od.pack(new),row['memory'] if keep else None,int(due.timestamp()),owner,task))
        return f'Обновила поручение №{task} · '+STATES[row['state']]+'.\n'+describe(new,d)
    state,verb={'pause':('paused','Приостановила'),'resume':('active','Возобновила'),
                'cancel':('cancelled','Отменила')}[action]
    if row['state']==state:
        return f'Поручение №{task} · '+STATES[state]+'.'
    at=None
    if action=='resume':
        due=worker.resume_due(c,row,od.unpack(row['spec']),now)
        if not due:
            raise ValueError('expired')
        at=int(due.timestamp())
    c.execute("""UPDATE ceo_watch_tasks SET state=?,due=?,lease=0,token=NULL,attempt=0,
                 memory=CASE WHEN ?='cancelled' THEN NULL ELSE memory END WHERE owner=? AND id=?""",
              (state,at,state,owner,task))
    return f'{verb} поручение №{task}.'


def _confirm(owner,d):
    import owner_dialogue as od
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        for row in c.execute("""SELECT rid,created,payload FROM maya_dialogue WHERE owner=? AND state='done'
                             ORDER BY rowid DESC LIMIT 20""",(owner,)):
            item=od.unpack(row['payload'])
            if item.get('scheduled') or item.get('watch_task'):
                continue
            draft=item.pop('_watch_draft',None)
            if not draft or not 0<=int(datetime.now().timestamp())-row['created']<=1800:
                break
            reply=_apply(c,owner,d,draft,row['rid'])
            c.execute('UPDATE maya_dialogue SET payload=? WHERE owner=? AND rid=?',
                      (od.pack(item),owner,row['rid']))
            return dict(reply=reply,_watch_confirmed=True)
    return dict(reply='Актуального предложения нет. Проверь «Мои поручения» или задай условия заново.')


def direct(owner,d,q):
    """Exact, local controls remain usable during a model outage."""
    q=q.strip().lower().replace('ё','е').rstrip('.!? ')
    confirm=q in ('подтверждаю поручение','подтверди поручение','подтверждаю наблюдение')
    simple={'мои поручения':'list','поручения':'list','покажи мои поручения':'list',
            'выключи наблюдения':'disable','включи наблюдения':'enable'}
    match=re.fullmatch(r'(история поручения|приостанови поручение|возобнови поручение|отмени поручение)\s*№?\s*([1-9]\d{0,8})',q)
    if not confirm and q not in simple and not match:
        return
    if not master_maya.is_stas(owner):
        raise PermissionError()
    try:
        if confirm:
            return _confirm(owner,d)
        if match:
            action={'история':'history','приостанови':'pause','возобнови':'resume','отмени':'cancel'}[match[1].split()[0]]
            return proposal(owner,d,dict(action=action,task_id=int(match[2])))
        return proposal(owner,d,dict(action=simple[q]))
    except (ValueError,KeyError):
        return dict(reply='Не удалось подтвердить поручение. Проверь номер и срок в «Моих поручениях».')


def experience(owner,d):
    """Use only reviewed decisions and checked observations, never groups or account balances."""
    import owner_dialogue as od
    if not master_maya.is_stas(owner):
        return []
    with db._db() as c:
        if not worker.enabled(c,owner):
            return []
        rows=c.execute("""SELECT t.id,t.spec,r.result,r.due FROM ceo_watch_tasks t JOIN ceo_watch_runs r
            ON r.task=t.id AND r.revision=t.revision WHERE t.owner=? AND t.state!='cancelled'
            AND r.outcome!='missing' AND r.due=(SELECT max(x.due) FROM ceo_watch_runs x
            WHERE x.task=t.id AND x.revision=t.revision AND x.outcome!='missing')
            ORDER BY r.due DESC LIMIT 40""",(owner,)).fetchall()
    insights=[]
    for row in rows:
        s=od.unpack(row['spec'])
        if not s.get('hypothesis'):
            continue
        data=od.unpack(row['result'])['data']
        if 'change' not in data:
            continue
        clean=od.scrub(s['hypothesis'],d)
        if not clean or od.has_contact_pii(clean):
            continue
        insights.append(dict(watch=row['id'],decision=clean,metric=s['metric'],
                             scope=od.aliases(d).get(s.get('staff_id'),'past_master' if s.get('staff_id') else 'salon'),
                             through=data['end'],observed=data['change']))
        if len(insights)>=5:
            break
    return insights
