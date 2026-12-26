"""Owner-only strategy. CRM data stays local, only whitelisted totals reach models."""
from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from itertools import chain
from contextlib import suppress
from datetime import date, datetime, timedelta
import hashlib
import json
import logging
import os
import re
import time

import club_insights as ci
import database as db

log = logging.getLogger(__name__)
PRO = 'deepseek-v4-pro'
FLASH = 'deepseek-flash'
SECOND = 'gpt-5.5'
DAYS = timedelta(days=1)
ACTIONS = {
    'return': 'Предлагайте повторную запись на выходе и считайте, сколько гостей выбрали дату.',
    'discovery': 'Обновите фото и свободное время в карточках салона. Считайте первые визиты с карт.',
    'check': 'Проверьте, какие услуги стали выбирать реже. Предлагайте дополнения только по потребности гостя.',
    'capacity': 'Сверьте свободные часы со сменами и отменами. Предлагайте гостям подходящие окна при записи.',
    'retain': 'Сохраните текущий график и проверьте долю повторных визитов через неделю.',
}
WORK = set()
def growth():
    # owner_growth also uses this module while installing its schema.
    import owner_growth
    return owner_growth

def install(c):
    c.executescript("""
      CREATE TABLE IF NOT EXISTS strategy_days(
        day TEXT PRIMARY KEY, snapshot TEXT NOT NULL, action TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS strategy_decisions(
        started TEXT PRIMARY KEY, action TEXT NOT NULL, due TEXT NOT NULL,
        baseline TEXT NOT NULL, outcome TEXT, closed TEXT);
      CREATE TABLE IF NOT EXISTS strategy_jobs(
        digest TEXT NOT NULL, model TEXT NOT NULL, created INTEGER NOT NULL,
        state TEXT NOT NULL, answer TEXT, PRIMARY KEY(digest,model));
    """)

def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',',':'))

def stop(message, status=409):
    return growth().Stop(message,status)

def dates_back(day, years):
    try:
        return day.replace(year=day.year-years)
    except ValueError:  # Leap day
        return date(day.year-years,2,28)

def calendar(d):
    """One pass, same population as the owner report. Only completed dates, Moscow."""
    daily = defaultdict(Counter)
    payments = d.data.get('payments',{})
    for rows in chain((g['past'] for g in d.people.values()),(getattr(d,'unlinked',()),)):
        for rid,_,_,stamp,_,_,gross in rows:
            day = stamp[:10]
            if day >= d.day.isoformat():
                continue
            group = daily[day]
            group['visits'] += 1
            hour=int(stamp[11:13])
            group['morning' if hour<13 else 'daytime' if hour<17 else 'evening'] += 1
            group['services'] += gross
            paid = payments.get(str(rid))
            if paid in (0,1):
                group['known'] += 1
                if paid:
                    group['paid'] += 1
                    group['amount'] += gross
    return daily

def visit_pattern(daily,today):
    """Two consecutive 28-day periods include four of every weekday."""
    def block(end):
        weekdays=[0]*7
        parts=Counter()
        for offset in range(1,29):
            day=end-offset*DAYS
            data=daily.get(day.isoformat(),{})
            weekdays[day.weekday()]+=data.get('visits',0)
            for key in ('morning','daytime','evening'):
                parts[key]+=data.get(key,0)
        return dict(weekdays=weekdays,**parts)
    return dict(previous=block(today-28*DAYS),current=block(today))

def total(daily,start,end):
    lo,hi = start.isoformat(),end.isoformat()
    counts = Counter()
    for key,values in daily.items():
        if lo<=key<hi:
            counts.update(values)
    n = counts['visits']
    return dict(start=lo,end=(end-DAYS).isoformat(),visits=n,services=counts['services'],
                known=counts['known'],paid=counts['paid'],
                amount=counts['amount'] if counts['known'] else None,
                complete=bool(n and n==counts['known']))

def history(daily,today):
    start=min(daily,default=None)
    years=[]
    for n in range(6):
        end=dates_back(today,n)
        if not start or end.isoformat()<=start: break
        lo=dates_back(today,n+1)
        year=total(daily,lo,end)
        year['partial']=start>lo.isoformat()
        season=total(daily,end-28*DAYS,end)
        year['season']=season['visits'] if start<=season['start'] and season['visits'] else None
        years.append(year)
    return years

def market(now, snap=None):
    """Only public branch links are shown locally. No page text goes to a model."""
    try:
        import market_intelligence as mi
        if snap is None:
            snap=mi.market_snapshot()
        observed=datetime.fromisoformat(snap['observed_at'])
        # Source timestamps are server-local, without a timezone.
        age=now.timestamp()-observed.timestamp()
        if age < -300: raise ValueError()
        summary=snap['summary']
        count=int(summary.get('competitors_scanned') or 0)
        if count<=0: raise ValueError()
        leaders=[]
        for row in snap.get('leaders',[])[:6]:
            branch=str(row.get('branch_id',''))
            if not re.fullmatch('[0-9]{1,25}',branch): continue
            leaders.append(dict(branch=branch,name=str(row.get('name',''))[:80],
                           price=None,
                           reviews=ci.number(row.get('reviews_count'))))
        return dict(observed=observed.astimezone(ci.TZ).strftime('%d.%m.%Y %H:%M'),
                    count=count,leaders=leaders,stale=age>36*3600 or bool(snap.get('stale')),
                    partial=snap.get('status')!='ok',
                    # The 2GIS profile feed has no regular tariff or service scope.
                    # Preserve nullable keys for existing clients, including old cached snapshots.
                    median=None, own=None, haircut_comparison=dict(
                        service='Мужская стрижка', source='2ГИС', state='not_comparable',
                        verified_regular_prices=0, reason='listing_minimum_only'))
    except Exception:
        return None

def evidence(c,day):
    """Do not add campaign inputs to visit revenue. Count only settled CRM matches."""
    start=int(datetime.combine(day-90*DAYS,datetime.min.time(),tzinfo=ci.TZ).timestamp())
    ads=[]
    for r in c.execute("""SELECT channel,count(*) tests,sum(visits) visits,sum(sales) sales,
             sum(costs) costs,sum(spend) spend,sum(target*visits) target
             FROM maya_tests WHERE created>=? GROUP BY channel ORDER BY channel""",(start,)):
        if r['channel'] not in growth().CHANNELS: continue
        net=r['sales']-r['costs']-r['spend']
        verdict='pause' if net<0 else 'revise' if net<r['target'] else 'repeat' if r['visits']>=5 and net>0 else 'wait'
        ads.append(dict(r,net=net,verdict=verdict))
    invites=[]
    # Matured cohorts only. A booking that moved into the future is still pending.
    for r in c.execute("""SELECT i.segment, count(*) n, count(p.visit) paid,coalesce(sum(p.amount),0) amount
          FROM maya_invites i LEFT JOIN maya_paid p ON p.token=i.token AND p.visit=i.record
            AND i.outcome='attended' AND p.day<?
          WHERE i.sent IS NOT NULL AND i.slot>=? AND i.slot<?
          GROUP BY i.segment ORDER BY i.segment""",
          (day.isoformat(),(day-90*DAYS).isoformat(),(day-7*DAYS).isoformat())):
        if r['segment'] in growth().LABELS:
            invites.append(dict(r))
    return ads,invites

def settle(c,daily,day):
    for row in c.execute('SELECT * FROM strategy_decisions WHERE closed IS NULL AND due<=?',(day.isoformat(),)).fetchall():
        due=date.fromisoformat(row['due'])
        before=json.loads(row['baseline'])
        after=total(daily,due-7*DAYS,due)
        # Recheck missing baseline payment flags when the first full scan completes.
        if not before['complete']:
            start=date.fromisoformat(row['started'])
            before=total(daily,start-7*DAYS,start)
        if not before['complete'] or not after['complete']:
            if day<due+3*DAYS: continue
            c.execute("UPDATE strategy_decisions SET outcome=?,closed=? WHERE started=? AND closed IS NULL",
                (encode(dict(result='unknown',delta=None,after=after)),day.isoformat(),row['started']))
            continue
        diff=after['amount']-before['amount']
        outcome=dict(after=after,delta=diff,result='up' if diff>0 else 'down' if diff<0 else 'flat')
        c.execute('UPDATE strategy_decisions SET baseline=?,outcome=?,closed=? WHERE started=? AND closed IS NULL',
                  (encode(before),encode(outcome),day.isoformat(),row['started']))

def recommendation(current,prev,ads,last,recent,prior,invites):
    if current['repeat']<prev['repeat']: action='return'
    elif current['new']<prev['new']: action='discovery'
    elif current['avg'] and prev['avg'] and current['avg']<prev['avg']: action='check'
    elif not prev['visits'] or current['visits']<prev['visits']: action='capacity'
    else: action='retain'
    reason='По динамике за 28 дней.'
    if recent['complete'] and prior['complete'] and recent['amount']<prior['amount'] and current['visits']>=prev['visits']:
        action='check'
        reason='При том же или большем числе визитов оплаченные услуги снизились. Сверьте чеки и статусы оплаты.'
    if last and last['outcome']:
        delta=last['outcome']['delta']
        if delta is None:
            reason='Для оценки прошлого шага не хватило подтверждённых оплат.'
        elif delta<=0:
            if last['action']==action:
                action={'return':'capacity','discovery':'return','capacity':'discovery',
                        'check':'return','retain':'capacity'}[action]
            reason='За неделю сумма оплаченных услуг не выросла. Проверьте другую гипотезу.'
        elif current['visits']>=prev['visits']:
            action=last['action']
            reason='Оплаченные услуги выросли. Проверьте, повторится ли результат.'
    if last and not last['outcome']:
        action=last['action']
        reason='Идёт проверка выбранного шага.'
    line=ACTIONS[action]
    losses=[r for r in ads if r['verdict']=='pause']
    if losses:
        row=min(losses,key=lambda r:r['net'])
        line='Не увеличивайте бюджет. Проверьте убыток по каналу «'+growth().CHANNELS[row['channel']]+'». '+line
    elif not last or not last['outcome']:
        winners=[x for x in ads if x['verdict']=='repeat']
        if winners and action=='discovery':
            winner=max(winners,key=lambda x:x['net'])
            line+=' По введённым результатам проверьте повторно канал «'+growth().CHANNELS[winner['channel']]+'».'
    if sum(x['n'] for x in invites)>=5 and not any(x['paid'] for x in invites):
        line+=' Нет подтверждённых оплат по приглашениям. Проверьте путь от предложения до визита.'
    return action,line,reason

def review(d,current=None,previous=None):
    if current is None:
        current,previous=growth().period(d)
    daily=calendar(d)
    today=d.day
    years=history(daily,today)
    recent=total(daily,today-28*DAYS,today)
    prior=total(daily,today-56*DAYS,today-28*DAYS)
    source=market(d.now)
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        settle(c,daily,today)
        ads,invites=evidence(c,today)
        decisions=[]
        for r in c.execute('SELECT * FROM strategy_decisions ORDER BY started DESC LIMIT 5'):
            decisions.append(dict(started=r['started'],due=r['due'],action=r['action'],title=ACTIONS[r['action']],
                baseline=json.loads(r['baseline']),outcome=json.loads(r['outcome']) if r['closed'] else None))
        last=decisions[0] if decisions else None
        # Completed decisions are evidence for the next month, not a permanent override.
        active=last if last and (not last['outcome'] or last['due']>=(today-28*DAYS).isoformat()) else None
        action,line,reason=recommendation(current,previous,ads,active,recent,prior,invites)
        snapshot=dict(asof=today.isoformat(),current=current,previous=previous,services_recent=recent,
                      services_prior=prior,ads=ads,invites=invites)
        prior_row=c.execute('SELECT day,action FROM strategy_days WHERE day<? ORDER BY day DESC LIMIT 1',
                            (today.isoformat(),)).fetchone()
        c.execute("""INSERT INTO strategy_days VALUES(?,?,?) ON CONFLICT(day)
            DO UPDATE SET snapshot=excluded.snapshot,action=excluded.action
            WHERE snapshot!=excluded.snapshot OR action!=excluded.action""",(today.isoformat(),encode(snapshot),action))
        c.execute("DELETE FROM strategy_jobs WHERE created<?",(int(d.now.timestamp())-31*86400,))
        c.execute("DELETE FROM strategy_days WHERE day<?",((today-1096*DAYS).isoformat(),))
    return dict(**snapshot,years=years,pattern=visit_pattern(daily,today),market=source,decisions=decisions,code=action,action=line,why=reason,
                prior_action=ACTIONS.get(prior_row['action']) if prior_row and prior_row['action']!=action else None,
                tracking=bool(last and not last['outcome']),
                channels=growth().CHANNELS,segments=growth().LABELS,
                can_track=total(daily,today-7*DAYS,today)['complete'])

def facts(report):
    # No names, arbitrary strings, messages, free text, URLs, contact data or IDs.
    payload={k:report[k] for k in ('asof','current','previous','services_recent','services_prior','code')}
    payload['years']=report['years']
    payload['pattern']=report['pattern']
    payload['ad_90d']=report['ads']
    payload['invite_90d']=report['invites']
    payload['tests']=[{k:x[k] for k in ('started','due','action','outcome','baseline')} for x in report['decisions']]
    source=report['market']
    if source and not source['stale']:
        payload['market_2gis']={k:source[k] for k in ('count','haircut_comparison','partial','observed')}
    return payload

PROMPT = """Ты аналитик руководителя барбершопа в Ставрополе. Отвечай по-русски, до 2500 знаков, без разметки.
Сравни два полных периода по 28 дней, затем сезон за несколько лет. Разделяй наблюдения и гипотезы.
years — последовательные годовые интервалы, partial — неполный год, season — визиты за те же 28 дней в соответствующем году.
gross и services — стоимость услуг. amount — услуги на полностью оплаченных визитах, не прибыль, при complete=false сопоставлять суммы нельзя.
current и previous содержат новых и повторных гостей, визиты и средний чек. Суммы в рублях. Визиты без карточки (unlinked) входят в общие суммы и число визитов. Новые и вернувшиеся гости определены только среди известных гостей.
market_2gis показывает охват наблюдений в 2ГИС. Цены «от» не подтверждают обычную стоимость той же услуги. По ним нельзя судить, у кого дешевле, рекомендовать скидку или оценивать оборот конкурентов.
pattern — визиты с понедельника по воскресенье и по времени начала до 13, с 13 до 17 и с 17 часов. Эти два разреза пересекаются. Укажи, где изменение заметнее всего. Без графика смен нельзя отличить изменение спроса от изменения числа рабочих часов.
ad_90d — вручную внесённые итоги за 90 дней, net после затрат. maps — Яндекс Карты, local — 2ГИС, partner — партнёры, vk — VK.
invite_90d — приглашения на прошедшие окна с паузой в неделю, n — отправленные, paid — оплаченные визиты. Не складывай эти суммы с выручкой.
tests — прошлые проверки, outcome.delta — изменение оплаченных услуг за 7 дней. Связь не доказывает причинность.
Коды действий: return — перезапись, discovery — карточки салона, check — допуслуги, capacity — график, retain — удержание.
Дай диагноз, одну альтернативную причину, проверку сегодня и шаг на неделю с метрикой, сроком и условием остановки.
Если данных мало, скажи чего не хватает. Не выдумывай цифры, не обещай прибыль. Не предлагай рассылки без согласий.
Никаких команд, ссылок или заявлений о выполнении. Расходы и внешние действия согласует владелец."""
DRAFT = """Предложи два коротких текста для барбершопа. Один для тех, кому скоро пора на стрижку, другой для возвращения гостей.
Не используй имена, суммы, ссылки, обещания скидок, бонусов или конкретного времени. До 750 символов по-русски."""

def configured():
    try:
        import claude_ai as ai
        # A stored key alone doesn't establish access. Enable GPT after the
        # operator verifies the replacement key against the provider catalog.
        use_gpt = os.environ.get('MAYA_STRATEGY_OPENAI') == '1'
        return {PRO:bool(ai.DEEPSEEK_API_KEY),FLASH:bool(ai.DEEPSEEK_API_KEY),
                SECOND:use_gpt and bool(getattr(ai,'OPENAI_API_KEY',None))}
    except Exception:
        return {PRO:False,FLASH:False,SECOND:False}

def request_model(model,data,*,draft=False):
    import ai_billing
    import claude_ai as ai
    body=dict(model=model,messages=[dict(role='system',content=DRAFT if draft else PROMPT),
                                    dict(role='user',content=encode(data))])
    if model==SECOND and not draft:
        if not configured()[SECOND]: raise stop('Второй сервис не настроен.',503)
        client,base,headers=ai._openai_client,ai.OPENAI_BASE_URL,ai._openai_headers()
        body.update(max_completion_tokens=8000,store=False)
    elif model==FLASH or (model==PRO and not draft):
        if not ai.DEEPSEEK_API_KEY: raise stop('DeepSeek не подключён.',503)
        client,base,headers=ai._deepseek_client,ai.DEEPSEEK_BASE_URL,ai._deepseek_headers()
        body.update(max_tokens=550 if draft else 8192,thinking=dict(type='enabled' if model==PRO else 'disabled'))
        if model==PRO: body.update(reasoning_effort='high')
    else: raise stop('Проверьте выбор модели.',400)
    response=client.post(base.rstrip('/')+'/chat/completions',headers=headers,timeout=20 if draft else 140,json=body)
    response.raise_for_status()
    raw=response.json()
    ai_billing.log_openai_usage('owner_growth' if draft else 'maya_strategy',model,{'usage':raw.get('usage') or {}})
    choice=raw['choices'][0]
    text=(choice.get('message',{}).get('content') or '').strip()
    if choice.get('finish_reason') not in (None,'stop') or not text or len(text)>8000:
        raise stop('Модель не вернула полный ответ.',503)
    return dict(model=model,answer=text)

def fingerprint(data):
    return hashlib.sha256((PROMPT+encode(data)).encode()).hexdigest()

def view(d,current=None,previous=None):
    report=review(d,current,previous)
    report['key']=fingerprint(facts(report))
    report.update(status(d.now,report['key']))
    with db._db() as c:
        prior=c.execute("SELECT digest,created FROM strategy_jobs WHERE digest<>? AND model=? AND state='done' ORDER BY created DESC,rowid DESC LIMIT 1",
                        (report['key'],PRO)).fetchone()
        if prior:
            report['previous_analysis']=dict(day=datetime.fromtimestamp(prior['created'],ci.TZ).strftime('%d.%m.%Y %H:%M'),
                models={r['model']:r['answer'] for r in c.execute("SELECT model,answer FROM strategy_jobs WHERE digest=? AND state='done'",(prior['digest'],))})
    return report

def jobs(c,digest,now):
    c.execute("UPDATE strategy_jobs SET state='failed' WHERE state='running' AND created<?",
              (int(now.timestamp())-300,))
    rows=c.execute("SELECT model,state,answer,created FROM strategy_jobs WHERE digest=? ORDER BY created,model",
                   (digest,)).fetchall()
    return {r['model']:dict(r) for r in rows}

def status(now,digest):
    with db._db() as c:
        info=jobs(c,digest,now)
    return dict(analysis=dict(key=digest,models=info,enabled=configured(),market_busy=market_busy(),market_error=_market_error))

def finish(digest,model,data,stamp):
    try:
        answer=request_model(model,data)['answer']
        state='done'
    except Exception as e:
        log.warning('Strategy request failed (%s, %s)',model,type(e).__name__)
        answer=None
        state='failed'
    with db._db() as c:
        c.execute("""UPDATE strategy_jobs SET state=?,answer=? WHERE digest=? AND model=? AND created=?
            AND state='running'""",(state,answer,digest,model,stamp))

def claim(digest,model,now):
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        existing=jobs(c,digest,now)
        if model!=PRO and existing.get(PRO,{}).get('state')!='done':
            raise stop('Сначала получите разбор DeepSeek по этой сводке.')
        old=existing.get(model)
        if old and old['state'] in ('running','done'): return False
        if c.execute("SELECT 1 FROM strategy_jobs WHERE state='running'").fetchone():
            raise stop('Дождитесь завершения текущего разбора.')
        stamp=int(now.timestamp())
        if old and stamp-old['created']<30:
            raise stop('Повторный запрос возможен через 30 секунд.')
        c.execute("INSERT OR REPLACE INTO strategy_jobs VALUES(?,?,?,'running',NULL)",(digest,model,stamp))
    return True

def schedule(coro):
    task=asyncio.create_task(coro)
    WORK.add(task)
    def ended(t):
        WORK.discard(t)
        if not t.cancelled() and t.exception():
            log.warning('Strategy background task unavailable (%s)',type(t.exception()).__name__)
    task.add_done_callback(ended)
    return task

def track(d,report,body):
    if 'snapshot' in body and body['snapshot']!=fingerprint(facts(report)):
        raise stop('Сводка изменилась. Обновите план перед проверкой.')
    if body.get('step')!=report['code'] or body.get('day')!=report['asof']:
        raise stop('План изменился. Обновите данные перед подтверждением.')
    baseline=total(calendar(d),d.day-7*DAYS,d.day)
    if not baseline['complete']:
        raise stop('Для сравнения нужна неделя с подтверждёнными статусами оплаты.')
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        active=c.execute("SELECT started,action FROM strategy_decisions WHERE closed IS NULL").fetchone()
        if active:
            if active[0]==report['asof'] and active[1]==report['code']: return
            raise stop('Одна проверка уже идёт.')
        c.execute("INSERT INTO strategy_decisions(started,action,due,baseline) VALUES(?,?,?,?)",
                  (report['asof'],report['code'],(d.day+8*DAYS).isoformat(),encode(baseline)))

async def execute(d,op,body):
    report=await asyncio.to_thread(review,d)
    if op=='track':
        await asyncio.to_thread(track,d,report,body)
        return dict(strategy=await asyncio.to_thread(view,d))
    model={'strategy':PRO,'compare':SECOND,'compare_flash':FLASH}.get(op)
    if not model: raise stop('Проверьте выбор модели.',400)
    data=facts(report)
    key=fingerprint(data)
    if (model!=PRO or 'snapshot' in body) and body.get('snapshot')!=key:
        raise stop('Данные изменились. Обновите план и получите новый разбор DeepSeek.')
    if not configured()[model]: raise stop('Подключение к модели не настроено.',503)
    started=await asyncio.to_thread(claim,key,model,d.now)
    if started:
        task=schedule(asyncio.to_thread(finish,key,model,data,int(d.now.timestamp())))
        await asyncio.wait([task],timeout=1)
    result=await asyncio.to_thread(status,d.now,key)
    # Compatibility with the previous app during a rolling update.
    result.update(model=model,answer=result['analysis']['models'][model]['answer'] or
                  'Разбор доступен в обновлённом разделе «Стратегия».')
    return result

_market_task=None
_market_error=False
_last_market=0.0

def market_busy():
    return bool(_market_task and not _market_task.done())

async def search(manual):
    global _market_error
    try:
        import market_intelligence as mi
        result=await asyncio.to_thread(mi.refresh_market_snapshot,force=manual)
        _market_error=bool(result.get('refresh_error') or result.get('stale') or not result.get('summary',{}).get('competitors_scanned'))
    except Exception:
        _market_error=True

def refresh(now,manual=True):
    global _market_task,_last_market
    if market_busy(): return dict(updating=True)
    if _last_market and time.monotonic()-_last_market<3600:
        if manual: raise stop('Обновлять поиск можно раз в час. Последняя выборка сохранена.')
        return
    _last_market=time.monotonic()
    _market_task=schedule(search(manual))
    return dict(updating=True)

async def cycle(index,now):
    directory=await index.get(now,require_payments=True)
    report=await asyncio.to_thread(review,directory)
    if not report['market'] or report['market']['stale']:
        refresh(now,False)
    return report

def monitor(index):
    async def loop():
        await asyncio.sleep(35)
        while True:
            try:
                now=datetime.now(ci.TZ)
                report=await cycle(index,now)
                delay=300 if not index.directory.data.get('payment_scan') else 3600
                # Review promptly after midnight in Moscow even after a late startup.
                tomorrow=datetime.combine(now.date()+DAYS,datetime.min.time(),tzinfo=ci.TZ)
                delay=min(delay,(tomorrow-now).total_seconds()+120)
            except Exception as e:
                log.warning('Strategy review postponed (%s)',type(e).__name__)
                delay=900
            await asyncio.sleep(delay)
    async def lifetime(app):
        import owner_routine
        task=asyncio.create_task(loop())
        watch=asyncio.create_task(owner_routine.run(index))
        try:
            yield
        finally:
            task.cancel()
            watch.cancel()
            await asyncio.gather(task,watch,return_exceptions=True)
    return lifetime
