"""Owner-approved invitations. No SMS, contact export, automatic discount or ad purchase."""
from __future__ import annotations
import asyncio
import json
import logging
import re
import secrets
from collections import Counter, defaultdict
from datetime import datetime, timedelta, date
from statistics import median

import app_consent as consent
import maya_offers as offers
import maya_strategy as strategy
import owner_dialogue as dialogue
import club_insights as ci
import database as db
import pii_crypto as crypto

log = logging.getLogger(__name__)
LABELS = {'wait':'Лист ожидания','due':'Пора на стрижку','risk':'В группе риска','lost':'Давно не были'}
CHANNELS = {'maps':'Яндекс Карты','local':'2ГИС','partner':'Соседние фитнес-клубы','vk':'VK Реклама','community':'Сообщество ВК','direct':'Яндекс Директ'}
IDEAS = {
 'community':'Покажите работу мастера с разрешения гостя. Добавьте ссылку на запись и проверьте, сколько гостей пришло по ней.',
 'direct':'Проверьте поиск по запросу «барбершоп рядом» в районе Лермонтова, 343. Исключите запросы о вакансиях и обучении. До запуска задайте лимит.',
 'maps':'Обновить фото работ и время ближайших записей в карточке на Яндекс Картах. Дать отдельную ссылку на запись.',
 'local':'Проверить цены и услуги в 2ГИС. Добавить отдельную ссылку для записи к свободным мастерам.',
 'partner':'Предложить соседнему фитнес-клубу взаимное размещение QR-кодов с раздельным учётом визитов.',
 'vk':'Проверить спрос в районе салона через VK на одном примере работы с ценой. Запускать только с лимитом расходов.'}
class Stop(Exception):
    def __init__(self, message='Обновите план и проверьте данные.', status=409):
        super().__init__(message)
        self.status=status

def install():
    with db._db() as c:
        db._notify_prefs_ensure(c)
        db._marketing_last_ensure(c)
        c.executescript("""
          CREATE TABLE IF NOT EXISTS maya_audience_day(
            day TEXT PRIMARY KEY, first_count INTEGER NOT NULL, latest INTEGER NOT NULL, sampled INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS maya_invites(
            token TEXT NOT NULL PRIMARY KEY, owner INTEGER NOT NULL, client INTEGER NOT NULL,
            fingerprint TEXT NOT NULL, crm INTEGER NOT NULL, staff INTEGER NOT NULL, slot TEXT NOT NULL,
            segment TEXT NOT NULL, text_enc TEXT NOT NULL, consent_rev INTEGER NOT NULL,
            created INTEGER NOT NULL, expires INTEGER NOT NULL, sent INTEGER,
            push TEXT, reply TEXT, record INTEGER UNIQUE, outcome TEXT, gross INTEGER, checked INTEGER);
          CREATE INDEX IF NOT EXISTS maya_recipient ON maya_invites(client,sent);
          CREATE INDEX IF NOT EXISTS maya_action ON maya_invites(staff,slot,sent);
          CREATE TABLE IF NOT EXISTS maya_vacancies(
            staff INTEGER NOT NULL, slot TEXT NOT NULL, observed INTEGER NOT NULL, PRIMARY KEY(staff,slot));
          CREATE TABLE IF NOT EXISTS maya_tests(
            token TEXT PRIMARY KEY, channel TEXT NOT NULL, created INTEGER NOT NULL, spend INTEGER NOT NULL,
            visits INTEGER NOT NULL, sales INTEGER NOT NULL, costs INTEGER NOT NULL, target INTEGER NOT NULL);
        """)

        offers.install(c)
        strategy.install(c)
        dialogue.install(c)
        import ad_performance
        ad_performance.install(c)

def rub(x):
    return f'{x:,}'.replace(',', ' ')+' ₽'

def slot_time(s):
    return datetime.fromisoformat(s).replace(tzinfo=ci.TZ)

def sale(r):
    return ci.service_value_rub(ci.real_services(r))

def customer(r):
    return ci.number((r.get('client') or {}).get('id') or r.get('client_id'))

def barber(r):
    return ci.number(r.get('staff_id') or (r.get('staff') or {}).get('id'))

def period(d):
    """Two complete 28 day blocks, with the same weekdays. Split out new/returning guests."""
    totals=[Counter(),Counter()]
    for g in d.people.values():
        past=g['past']
        if not past: continue
        first=date.fromisoformat(past[-1][3][:10])
        seen=set()
        for _,_,_,when,_,_,amount in past:
            age=(d.day-date.fromisoformat(when[:10])).days
            if age>56: break
            if age<=0: continue
            i=(age-1)//28
            row=totals[i]
            row['visits']+=1
            row['gross']+=amount
            if i not in seen:
                row['new' if (d.day-first).days<=28*(i+1) else 'repeat']+=1
                seen.add(i)
    for _,_,_,when,_,_,amount in getattr(d,'unlinked',()):
        age=(d.day-date.fromisoformat(when[:10])).days
        if 1<=age<=56:
            row=totals[(age-1)//28]
            row['visits']+=1
            row['unlinked']+=1
            row['gross']+=amount
    return [dict(visits=r['visits'],unlinked=r['unlinked'],new=r['new'],repeat=r['repeat'],gross=r['gross'],
                 avg=round(r['gross']/r['visits']) if r['visits'] else None) for r in totals]

def diagnosis(current, previous):
    factors=[]
    for k,label in [('new','Первичных гостей'),('repeat','Вернувшихся гостей')]:
        delta=previous[k]-current[k]
        if delta>0: factors.append((delta,f'{label} стало меньше на {delta}.'))
    factors.sort(reverse=True)
    lines=[item[1] for item in factors]
    if current['avg'] and previous['avg'] and current['avg']<previous['avg']:
        lines.append('Средний чек снизился на '+rub(previous['avg']-current['avg'])+'.')
    if previous['visits']>current['visits'] and not factors:
        lines.append('Гости стали приходить реже. Проверьте интервал между стрижками.')
    if not previous['visits']:
        return 'Для сравнения пока недостаточно истории.'
    delta=current['visits']-previous['visits']
    if delta:
        lines.insert(0,('Визитов меньше на ' if delta<0 else 'Визитов больше на ')+
                     f"{abs(delta)} ({abs(delta)*100/previous['visits']:.1f}%).".replace('.',',',1))
    return ' '.join(lines) or 'Снижения по числу новых гостей, возвратам и среднему чеку не видно.'

def staff_changes(d):
    """Differences in completed visits are signals, not staff performance scores."""
    totals={sid:[0,0] for sid in d.staff}
    from itertools import chain
    for rows in chain((g['past'] for g in d.people.values()),(getattr(d,'unlinked',()),)):
        for row in rows:
            age=(d.day-date.fromisoformat(row[3][:10])).days
            if age>56: break
            if age>0 and row[2] in totals:
                totals[row[2]][(age-1)//28]+=1
    return sorted([dict(master=d.master(sid),current=n,previous=old) for sid,(n,old) in totals.items() if n or old],
                  key=lambda r:r['current']-r['previous'])

def offer_reason(guest,kind,days,cycle,extra):
    if kind=='wait':
        return 'Гость сам выбрал время. Подтвердите окно без скидки.'
    if cycle and days<=cycle+7:
        return 'Срок близок к обычному. Достаточно предложить время без скидки.'
    if kind=='lost' and len(guest['past'])>=3 and extra>=15:
        return 'У гостя было не менее трёх визитов. Есть 15 минут на консультацию по форме стрижки. Бонус нужно согласовать отдельно.'
    if kind=='lost' and len(guest['past'])==1:
        return 'Был один визит. Предложите знакомого мастера и уточните пожелания. Не обещайте скидку заранее.'
    if kind=='risk' and extra>=15:
        return 'Есть запас времени. На визите уточните, нужна ли укладка. Сначала согласуйте цену с гостем.'
    return 'Пригласите к знакомому мастеру без скидки. Ориентир по времени — прошлый визит.'

def signal(d):
    current,previous=period(d)
    if previous['visits'] and any(current[k]<previous[k] for k in ('visits','new','repeat')):
        return diagnosis(current,previous)
    return ''

def windows(yc,d):
    today=d.day.isoformat()
    second=(d.day+timedelta(days=1)).isoformat()
    periods=defaultdict(list)
    unknown=set()
    for r in ci._pages(yc,today,second):
        if not ci.active(r): continue
        dt=ci.stamp(r)
        if not dt: raise ValueError('missing time')
        key=barber(r),dt.date().isoformat()
        if not ci.duration(r):
            unknown.add(key)
            continue
        a=dt.hour*60+dt.minute
        periods[key].append((a,a+ci.duration(r)))
        if key[1]==today and a+ci.duration(r)>1440:
            periods[(key[0],second)].append((0,a+ci.duration(r)-1440))
    first=d.now.hour*60+d.now.minute
    result=[]
    for sid in d.staff:
        try:
            rows=yc.get_staff_schedule(sid,today,second)
            for day in (today,second):
                shifts=ci.working(rows,day)
                if (sid,day) in unknown or not shifts: continue
                checks=d.checks[sid]
                mins=round(median(x[0] for x in checks)) if checks else None
                price=round(median(x[1] for x in checks)) if checks else None
                for a,b in ci.gaps(shifts,periods[sid,day]):
                    a=max(a,first) if day==today else a
                    if b<=a: continue
                    result.append(dict(staff=sid,master=d.master(sid),day=day,start=ci.clock(a),end=ci.clock(b),
                        minutes=b-a,capacity=(b-a)//mins if mins else None,price=price))
        except Exception:
            unknown.update((sid,key) for key in (today,second))
    result=[x for x in result if (x['staff'],x['day']) not in unknown]
    return sorted(result,key=lambda x:(x['day'],x['start'],x['staff'])),len(unknown)

def eligible(c,cid,fingerprint,now,kind,*,sending=False):
    """Only one linked account. Use the latest version of explicit app consent."""
    if c.execute("SELECT 1 FROM maya_stops WHERE fingerprint=?",(fingerprint,)).fetchone():return
    matches=c.execute('SELECT id,telegram_chat_id FROM clients WHERE phone_hash=? LIMIT 2',(fingerprint,)).fetchall()
    if not fingerprint or len(matches)!=1 or matches[0][0]!=cid or not matches[0][1]: return
    chat=matches[0][1]
    import config
    if (chat in getattr(config,'FOUNDER_IDS',[]) or
        c.execute('SELECT 1 FROM masters_telegram WHERE telegram_chat_id=? AND is_active=1',(chat,)).fetchone() or
        c.execute('SELECT 1 FROM admins WHERE telegram_user_id=?',(chat,)).fetchone() or
        c.execute("SELECT 1 FROM web_sessions WHERE chat_id=? AND staff_id IS NOT NULL AND staff_id>0",(chat,)).fetchone()):
        return
    state=consent._status(c,db,cid)
    if not consent.permitted(c,db,cid,"app",state): return
    prefs=dict(db.NOTIFY_PREFS_DEFAULTS)
    row=c.execute('SELECT prefs FROM notify_prefs WHERE client_id=?',(cid,)).fetchone()
    if row:
        try: prefs.update(json.loads(row[0]))
        except (TypeError,ValueError): return
    if not prefs['marketing'] or not prefs['freed_slot'] or (kind!='wait' and not prefs['cycle']): return
    if sending:
        if not 10<=now.hour<20: return
        a,b=prefs['quiet_from'],prefs['quiet_to']
        if a is not None and b is not None and (now.hour-a)%24 < (b-a)%24: return
    days=max(7,db.MARKETING_FREQ_DAYS.get(prefs['marketing_freq'],30))
    cutoff=(datetime.now()-timedelta(days=days)).isoformat(timespec='seconds')
    if c.execute('SELECT 1 FROM client_marketing_last WHERE client_id=? AND sent_at>?',(cid,cutoff)).fetchone(): return
    if c.execute("SELECT 1 FROM freed_slot_offers WHERE client_id=? AND action IN ('sent','accepted') AND offered_at>?",(cid,cutoff)).fetchone(): return
    if c.execute("SELECT 1 FROM maya_invites WHERE sent>? AND (client=? OR fingerprint=?)",
                 (int(now.timestamp())-days*86400,cid,fingerprint)).fetchone(): return
    return state['revision'],chat

def segment(d,g,limit):
    p=d.person(g,0,limit)
    if p['status'] in ('none','booked','check'): return None
    dates=sorted({date.fromisoformat(row[3][:10]) for row in g['past'][:8]},reverse=True)
    cycles=[(x-y).days for x,y in zip(dates,dates[1:]) if 10<=(x-y).days<=90]
    cycle=round(median(cycles)) if len(cycles)>=2 else None
    kind=p['status']
    if kind=='active':
        kind='due' if cycle and p['days']>=cycle else None
    return kind,p['days'],cycle

def learning(c,now):
    data={}
    for row in c.execute("""SELECT segment,count(*) n,sum(outcome='attended') won,coalesce(sum(gross),0) revenue
          FROM maya_invites WHERE sent IS NOT NULL AND slot<? GROUP BY segment""",
          ((now-timedelta(days=1)).strftime('%Y-%m-%dT%H:%M'),)):
        n,won=row['n'],row['won'] or 0
        data[row['segment']]=dict(n=n,won=won,gross=row['revenue'],score=round((won+1)/(n+5),3))
    return data

def creative(kind,master,slot):
    when=slot_time(slot).strftime('%d.%m в %H:%M')
    intro={'wait':'Вы просили сообщить, если появится время.', 'due':'Хотите освежить стрижку?',
           'risk':'Удобно заглянуть на стрижку?', 'lost':'Будем рады снова видеть вас в «Мужской Эстетике».'}
    return f'{intro[kind]} {master} · {when}. Проверьте время и выберите услугу в приложении.'

def audience(d,free,limit):
    now=d.now
    ts=int(now.timestamp())
    frequencies=Counter(x[1] for x in d.data['contacts'].values() if x[1])
    counts=Counter()
    candidates=[]
    with db._db() as c:
        accounts={r['phone_hash']:r['id'] for r in c.execute("""SELECT DISTINCT c.id,c.phone_hash FROM clients c
          JOIN app_consent_events e ON c.id=e.client_id WHERE e.purpose='ads' AND e.decision=1""")}
        # Show why the eligible in-app audience can be much smaller than the CRM.
        opted={cid for cid, in c.execute("SELECT DISTINCT client_id FROM app_consent_events WHERE purpose='ads' AND decision=1")
               if (s:=consent._status(c,db,cid))['ready'] and s['ads']}
        counts['opted']=len(opted)
        accounts={k:v for k,v in accounts.items() if k and v in opted}
        queue={(r[0],r[1],r[2]) for r in c.execute("SELECT client_id,staff_id,slot_datetime FROM slot_waitlist WHERE notified_at IS NULL AND slot_datetime>=?",(now.strftime('%Y-%m-%dT%H:%M'),))}
        fresh={(r[0],r[1]) for r in c.execute("SELECT staff,slot FROM maya_vacancies WHERE observed>?",(ts-86400,))}
        reserved={(r[0],r[1]) for r in c.execute("SELECT staff,slot FROM maya_invites WHERE sent IS NOT NULL AND slot>=? AND coalesce(reply,'')!='decline'",(now.strftime('%Y-%m-%dT%H:%M'),))}
        memory=learning(c,now)
        for w in free:
            # One invitation per window. Surface a released start or an exact waitlist match first.
            sid=w['staff']
            a,b=w['day']+'T'+w['start'],w['day']+'T'+w['end']
            w['released']=sorted(t for master,t in fresh if master==sid and a<=t<b)
            w['queue']=sorted({t for _,master,t in queue if master==sid and a<=t<b})
            w['reserved']=any(master==sid and a<=t<b for master,t in reserved)
        for g in d.people.values():
            name,fp,tail=g['card']
            cid=accounts.get(fp)
            unique=cid and frequencies[fp]==1
            if unique: counts['linked']+=1
            info=segment(d,g,limit)
            if not info: continue
            kind,days,cycle=info
            if kind: counts[kind]+=1
            if not unique: continue
            if kind: counts['due_linked']+=1
            allowed_normal=eligible(c,cid,fp,now,kind) if kind else None
            if allowed_normal: counts['eligible']+=1
            last=g['past'][0]
            duration=last[5] or 60
            for w in free:
                sid=w['staff']
                if w['reserved'] or w['minutes']<duration: continue
                a=ci.minute(w['start'])
                if w['day']==now.date().isoformat(): a=max(a,now.hour*60+now.minute+30)
                upper=ci.minute(w['end'])-duration
                if a>upper: continue
                waits=[t for t in w['queue'] if (cid,sid,t) in queue and a<=ci.minute(t[11:])<=upper]
                k='wait' if waits else kind
                if not k or not waits and sid!=last[2]: continue
                released=[t for t in w['released'] if a<=ci.minute(t[11:])<=upper]
                start=(a+14)//15*15
                if not waits and not released and start>upper: continue
                slot=(waits or released or [w['day']+'T'+ci.clock(start)])[0]
                allowed=eligible(c,cid,fp,now,k) if waits else allowed_normal
                if not allowed: continue
                score=memory.get(k,{})
                quality=score['score'] if score.get('n',0)>=5 else .2
                rank=(k!='wait',not bool(released),-quality,slot,abs(days-(cycle or limit//2)),cid)
                candidates.append((rank,dict(client=cid,crm=last[1],staff=sid,slot=slot,fp=fp,revision=allowed[0],
                   segment=k,label=LABELS[k],master=w['master'],name=(name or 'Гость').split()[0][:28]+' · ••'+tail,
                   days=days,cycle=cycle,reason=offer_reason(g,k,days,cycle,upper-ci.minute(slot[11:])),freed=bool(slot in released),text=creative(k,w['master'],slot),
                   window=(sid,w['day'],w['start']),price=w['price'])))
    chosen=[]
    used=set()
    windows_used=set()
    for _,row in sorted(candidates,key=lambda x:x[0]):
        win=row.pop('window')
        if row['client'] in used or win in windows_used: continue
        used.add(row['client'])
        windows_used.add(win)
        chosen.append(row)
        if len(chosen)>=12: break
    counts['suitable']=len({x['client'] for _,x in candidates})
    return counts,chosen,memory

def journal(c):
    rows=c.execute("""SELECT segment,count(*) sent,sum(reply='open') opened,sum(reply='decline') declined,
       sum(record IS NOT NULL) booked,sum(outcome='attended') attended,sum(outcome='canceled') canceled,
       sum(push='accepted') pushes,sum(gross) gross FROM maya_invites WHERE sent IS NOT NULL GROUP BY segment""")
    return [dict(label=LABELS[row['segment']],**{k:row[k] or 0 for k in row.keys() if k!='segment'}) for row in rows]

# Public booking URLs carry only a fixed channel marker, never a client identifier.
BOOKING='https://n532637.yclients.com/company/503759/personal/select-services'
SOURCES={
    'community':('vk','social','community','https://vk.ru/ma13sthetic'),
    'vk':('vk','cpc','maya_local','https://ads.vk.com/'),
    'direct':('yandex','cpc','maya_local','https://direct.yandex.ru/'),
    'maps':('yandex_maps','organic','maya_card','https://yandex.ru/maps/org/20695024342/'),
    'local':('2gis','organic','maya_card','https://2gis.ru/stavropol/firm/70000001038177627'),
    'partner':('fitness','referral','maya_local',''),
}

def public_links(channel):
    source,medium,campaign,platform=SOURCES[channel]
    return dict(booking=f'{BOOKING}?utm_source={source}&utm_medium={medium}&utm_campaign={campaign}',platform=platform)


def booking_channel(raw):
    # Third party URLs are untrusted. Match only our exact form and a known combination.
    from urllib.parse import urlsplit,parse_qs
    if not isinstance(raw,str) or len(raw)>4096:return
    try:
        u=urlsplit(raw)
        if u.scheme!='https' or u.netloc!='n532637.yclients.com' or u.path.rstrip('/')!='/company/503759/personal/select-services':return
        q=parse_qs(u.query,keep_blank_values=True,max_num_fields=40)
    except ValueError:
        return
    fields=[q.get('utm_'+k,[]) for k in ('source','medium','campaign')]
    if any(len(values)!=1 for values in fields):return
    tags=tuple(values[0] for values in fields)
    return next((key for key,spec in SOURCES.items() if spec[:3]==tags),None)


def channel_report(yc,now):
    # On-demand, read-only. Count service records by visit date, not clicks or unique guests.
    start=now.date()-timedelta(days=27)
    rows={key:dict(booked=0,attended=0,paid=0,services=0) for key in SOURCES}
    total=marked=0
    try:
        for rec in ci._pages(yc,str(start),str(now.date())):
            if not ci.active(rec):continue
            services=ci.real_services(rec)
            when=ci.stamp(rec)
            if not services or not when or not start<=when.date()<=now.date():continue
            total+=1
            channel=booking_channel(rec.get('from_url'))
            if not channel:continue
            marked+=1
            bucket=rows[channel]
            bucket['booked']+=1
            if not ci.attended(rec) or when>now:continue
            bucket['attended']+=1
            if rec.get('paid_full') not in (1,'1'):continue
            bucket['paid']+=1
            bucket['services']+=ci.service_value_rub(services)
    except Exception as exc:
        log.warning('MAYA marketing read failed (%s)',type(exc).__name__)
        raise Stop('Не удалось сверить все записи YCLIENTS. Повторите проверку позже.',503) from None
    return dict(start=start.strftime('%d.%m.%Y'),until=now.strftime('%d.%m.%Y %H:%M'),channels=rows,total=total,unmarked=total-marked)



def ad_result(row):
    n=row['visits']
    margin=row['sales']-row['costs']
    return dict(day=datetime.fromtimestamp(row['created'],ci.TZ).strftime('%d.%m.%Y'),
        channel=CHANNELS[row['channel']],spend=row['spend'],visits=n,sales=row['sales'],
        margin=margin-row['spend'],cac=round(row['spend']/n) if n else None,
        cap=max(0,margin//n-row['target']) if n else None)

def ad_test(body,now):
    values=[body.get(k) for k in ('spend','visits','sales','costs','target')]
    key=body.get('token')
    channel=body.get('channel')
    if (not isinstance(channel,str) or channel not in CHANNELS or not isinstance(key,str)
        or not re.fullmatch(r'[\w-]{12,90}',key) or any(type(x)!=int or not 0<=x<=100000000 for x in values)
        or (not values[1] and values[2])):
        raise Stop('Проверьте канал, расходы и число новых гостей.',400)
    with db._db() as c:
        c.execute('INSERT OR IGNORE INTO maya_tests VALUES(?,?,?,?,?,?,?,?)',(key,channel,int(now.timestamp()),*values))
        row=c.execute('SELECT * FROM maya_tests WHERE token=?',(key,)).fetchone()
        if list(row)[3:]!=values or row['channel']!=channel: raise Stop()
        return ad_result(row)

def audience_size(c,now):
    # Unique contactable guests in the app, independent of whether a haircut is due.
    rows=c.execute("""SELECT DISTINCT u.id,u.phone_hash FROM clients u JOIN app_consent_events e
        ON e.client_id=u.id WHERE e.purpose='ads' AND e.decision=1 AND length(u.phone_hash)>0""").fetchall()
    return sum(bool(eligible(c,r[0],r[1],now,'due')) for r in rows)


def sample(now,force=False):
    day=now.date().isoformat()
    ts=int(now.timestamp())
    with db._db() as c:
        last=c.execute('SELECT sampled FROM maya_audience_day WHERE day=?',(day,)).fetchone()
        if not force and last and last[0]>ts-1800:return
        n=audience_size(c,now)
        c.execute("""INSERT INTO maya_audience_day VALUES(?,?,?,?) ON CONFLICT(day) DO UPDATE
            SET latest=excluded.latest,sampled=excluded.sampled WHERE excluded.sampled>=maya_audience_day.sampled""",
            (day,n,n,ts))
        first=c.execute('SELECT day,first_count FROM maya_audience_day WHERE day<=? ORDER BY day LIMIT 1',(day,)).fetchone()
        def change(days):
            prior=(now.date()-timedelta(days=days)).isoformat()
            row=c.execute('SELECT latest FROM maya_audience_day WHERE day=?',(prior,)).fetchone()
            return None if not row else n-row[0]
        return dict(available=n,start=first[0],delta=n-first[1],week=change(7),month=change(30))


def dashboard(yc,d,limit,owner,push):
    current,previous=period(d)
    free,unavailable=windows(yc,d)
    counts,leads,memory=audience(d,free,limit)
    ts=int(d.now.timestamp())
    slots=sum(w['capacity'] or 0 for w in free)
    estimate=sum((w['capacity'] or 0)*(w['price'] or 0) for w in free)
    choices=[]
    with db._db() as c:
        c.execute("DELETE FROM maya_invites WHERE sent IS NULL AND expires<=?",(ts,))
        for lead in leads:
            token=secrets.token_urlsafe(20)
            c.execute("""INSERT INTO maya_invites(token,owner,client,fingerprint,crm,staff,slot,segment,
                text_enc,consent_rev,created,expires) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (token,owner,lead['client'],lead['fp'],lead['crm'],lead['staff'],lead['slot'],lead['segment'],
                 crypto.encrypt(lead['text']),lead['revision'],ts,ts+900))
            choices.append(dict(token=token,**{k:lead[k] for k in
              ('master','name','slot','days','cycle','label','text','freed','price','segment','reason')}))
        stats=journal(c)
        inbox_data=offers.box(c,owner,d.now)
        trials=[ad_result(t) for t in c.execute('SELECT * FROM maya_tests ORDER BY created DESC,rowid DESC LIMIT 30')]
        channel_scores={r['channel']:r['net'] for r in c.execute("""SELECT channel,sum(sales-costs-spend) AS net
            FROM maya_tests GROUP BY channel""")}
    changes=staff_changes(d)
    plan=diagnosis(current,previous)
    actions=[]
    if choices:
        what=choices[0]
        actions.append(f"Проверьте приглашение на {what['slot'][11:]} · {what['master']}. Сначала предложите подходящее время без скидки.")
    elif free:
        actions.append('Для этих окон нет подходящих получателей. Опубликуйте свободное время в карточках салона.')
    else:
        actions.append('Подтверждённых окон пока нет. Проверьте ближайшие отмены и перезапись после визита.')
    if not choices and counts['eligible']==0:
        actions.append('Разместите QR-код приложения у стойки. Предложите гостям самим выбрать, получать ли приглашения на свободное время.')
    if current['repeat']<previous['repeat'] or counts['risk']:
        actions.append('Перед уходом предложите постоянным гостям следующую запись в их привычный срок.')
    if current['avg'] and previous['avg'] and current['avg']<previous['avg']:
        actions.append('Проверьте подсказки мастерам перед визитом. Предлагайте дополнение, только если оно помещается в график.')
    if current['new']<previous['new']:
        actions.append('Отдельно проверьте, сколько первичных гостей записалось с карт. Начните с бесплатных размещений.')
    if counts['lost']:
        actions.append('Тем, кто давно не был, предложите консультацию по форме стрижки. Стоимость бонуса сначала согласуйте.')
    channels=sorted(CHANNELS,key=lambda k:-channel_scores.get(k,0))
    first=next((x for x in free if x['minutes']>=30),None)
    if current['new']<previous['new'] and current['repeat']>=previous['repeat']:
        actions.append('Сверьте просмотры карточек и переходы в запись за те же 28 дней. Так можно отделить падение охвата от проблем с записью.')
    if changes and changes[0]['previous']>changes[0]['current']:
        row=changes[0]
        actions.append(f"Проверьте график · {row['master']}. Было визитов {row['previous']}, стало {row['current']}. Сначала сравните число смен и отпуска, затем возвраты.")
    if previous['repeat']>current['repeat']:
        actions.append('Сравните возвраты по мастерам в обзоре. Проверьте, изменились ли интервалы между стрижками до запуска акций.')
    money_step=(' Начните с приглашений в приложении без расходов на рекламу.' if choices else ' Начните с бесплатного размещения.')
    brief=(plan+f" За 28 полных дней было {current['visits']} визитов, за предыдущие 28 — {previous['visits']}. "
           +f"В группе риска {counts['risk']}, давно не были {counts['lost']}. "
           +(f"Ближайшее окно от 30 минут · {first['master']}, {first['day'][8:]}.{first['day'][5:7]} в {first['start']}. " if first else '')
           +actions[0]+(f' Полное заполнение типовых окон сегодня и завтра — ориентир {rub(estimate)} за услуги до расходов.' if slots else '')
           +money_step+(' '+IDEAS[channels[0]] if current['new']<previous['new'] else ''))
    review=strategy.view(d,current,previous)
    brief+=' '+review['action']
    return dict(strategy=review,reach=sample(d.now,True),current=current,previous=previous,diagnosis=plan,actions=actions,summary=brief,asof=d.asof,
       changes=changes,windows=free,unknown=unavailable,slots=slots,estimate=estimate,counts=counts,limit=limit,
       inbox=inbox_data,choices=choices,metrics=stats,memory=memory,ads=trials,push=push,
       ideas=[dict(channel=key,name=CHANNELS[key],tip=IDEAS[key],net=channel_scores.get(key),**public_links(key)) for key in channels])

def active_offer(c,ident,now,token=None):
    if ident.get('role')!='guest' or not ident.get('phone_linked') or not ident.get('session_token'): return
    state=consent._status(c,db,ident['client_id'])
    if not consent.permitted(c,db,ident['client_id'],'app',state): return
    row=c.execute("""SELECT * FROM maya_invites WHERE client=? AND fingerprint=? AND sent IS NOT NULL
          AND consent_rev=? AND slot>? AND record IS NULL AND outcome IS NULL
          AND coalesce(reply,'')!='decline' ORDER BY sent DESC LIMIT 1""",
          (ident['client_id'],ident['phone_hash'],state['revision'],now.strftime('%Y-%m-%dT%H:%M'))).fetchone()
    if row and (token is None or row['token']==token):
        prefs=c.execute('SELECT prefs FROM notify_prefs WHERE client_id=?',(ident['client_id'],)).fetchone()
        if prefs:
            settings={**db.NOTIFY_PREFS_DEFAULTS,**json.loads(prefs[0])}
            if not settings['marketing'] or not settings['freed_slot'] or row['segment']!='wait' and not settings['cycle']:return
        return row

def inbox(ident,now):
    try:
        with db._db() as c:
            r=active_offer(c,ident,now)
            if r: return dict(token=r['token'],staff=r['staff'],text=crypto.decrypt(r['text_enc']),slot=r['slot'])
    except Exception:
        log.warning('Invitation currently unavailable')

def respond(ident,body,now):
    if body.get('reply') not in ('open','other','decline') or not isinstance(body.get('token'),str): raise Stop()
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        r=active_offer(c,ident,now,body['token'])
        if not r: raise Stop('Время уже недоступно. Проверьте актуальный график.')
        c.execute('UPDATE maya_invites SET reply=? WHERE token=?',(body['reply'],r['token']))

def booking(ident,token,record,sid,iso,now):
    """Track only a new booking after opening the offer. Never block a completed booking."""
    if not isinstance(token,str) or not token or ci.number(record)<=0: return
    try:
        with db._db() as c:
            c.execute('BEGIN IMMEDIATE')
            r=active_offer(c,ident,now,token)
            if r and r['reply']=='open' and sid==r['staff'] and iso[:16]==r['slot']:
                c.execute("UPDATE maya_invites SET record=?,outcome='booked' WHERE token=?",(record,token))
    except Exception:
        log.warning('Could not attach invitation to visit')

def note_vacancy(staff,when):
    slot=when.strftime('%Y-%m-%dT%H:%M')
    now=datetime.now(ci.TZ)
    if slot_time(slot)>now:
        with db._db() as c:
            c.execute('INSERT OR IGNORE INTO maya_vacancies VALUES(?,?,?)',(staff,slot,int(now.timestamp())))

def observe(records,previous,now):
    """Attach to the existing YCLIENTS watcher. Never send from an event."""
    try:sample(now)
    except Exception:log.warning("Audience sample unavailable")
    occupied=set()
    current={}
    cancelled=set()
    for rec in records:
        when=ci.stamp(rec)
        if not when or not rec.get('id'): continue
        rid=ci.number(rec['id'])
        pair=(barber(rec),when.strftime('%Y-%m-%dT%H:%M'))
        current[rid]=rec
        if not ci.active(rec): cancelled.add(pair)
        else: occupied.add(pair)
    if not records and len(previous)>1:
        return previous
    seen_before=set(previous.values())
    for rid,pair in previous.items():
        if rid not in current or not ci.active(current[rid]) or pair not in occupied:
            cancelled.add(pair)
    ts=int(now.timestamp())
    point=now.strftime('%Y-%m-%dT%H:%M')
    with db._db() as c:
        c.execute("DELETE FROM maya_vacancies WHERE slot<=?",(point,))
        for sid,slot in occupied-set(previous.values()):
            c.execute("DELETE FROM maya_vacancies WHERE staff=? AND slot=?",(sid,slot))
        for sid,slot in cancelled-occupied:
            if slot>point and sid and (sid,slot) in seen_before:
                c.execute("INSERT OR IGNORE INTO maya_vacancies VALUES(?,?,?)",(sid,slot,ts))
        for row in c.execute("SELECT * FROM maya_invites WHERE sent IS NOT NULL AND sent>? AND outcome IS NOT 'closed'",(ts-30*86400,)).fetchall():
            rec=current.get(row['record'])
            if rec:
                update_outcome(c,row,rec,ts)
            elif not row['record'] and ((row['staff'],row['slot']) in occupied or row['slot']<=point):
                c.execute("UPDATE maya_invites SET outcome='closed' WHERE token=?",(row['token'],))
    return {rid:(barber(r),ci.stamp(r).strftime('%Y-%m-%dT%H:%M')) for rid,r in current.items() if ci.active(r)}

def update_outcome(c,row,rec,ts):
    if ci.number(rec.get('id'))!=row['record']: return
    if not ci.active(rec): state='canceled'
    elif customer(rec)!=row['crm']: state='unverified'
    elif ci.attended(rec): state='attended'
    else: state='booked'
    gross=sale(rec) if state=='attended' else 0
    offers.payment(c,row,rec,state,gross)
    if state!=row['outcome'] or gross!=row['gross']:
        c.execute("UPDATE maya_invites SET outcome=?,gross=?,checked=? WHERE token=?",
                  (state,gross,ts,row['token']))

def reconcile(yc,now):
    """Recheck moved or canceled records even when they disappeared from today's watch."""
    ts=int(now.timestamp())
    with db._db() as c:
        offers.morning(c,now)
        rows=c.execute("""SELECT * FROM maya_invites WHERE record IS NOT NULL AND sent>?
             AND coalesce(checked,0)<? ORDER BY coalesce(checked,0) LIMIT 12""",(ts-30*86400,ts-900)).fetchall()
    for row in rows:
        rec=yc.get_record(row['record'])
        if not rec or rec.get('error'): continue
        with db._db() as c:
            update_outcome(c,row,rec,ts)
            c.execute("UPDATE maya_invites SET checked=? WHERE token=?",(ts,row['token']))

def verify_crm(yc,row,now):
    if int(yc.company_id)!=ci.BRANCH: raise Stop()
    client=db.get_client(row['chat'])
    phone=(client or {}).get('phone')
    if not phone or crypto.hash_phone(phone)!=row['fingerprint']: raise Stop()
    if db.get_salon_admin_contact(phone=phone): raise Stop()
    cards=yc.find_all_clients_by_phone(phone)
    if len(cards)!=1 or ci.number(cards[0].get('id'))!=row['crm']: raise Stop('Не удалось однозначно определить гостя.')
    records=yc.get_all_client_records(row['crm'],raise_on_error=True)
    valid=[r for r in records if ci.active(r) and customer(r)==row['crm']]
    if not valid or any(not ci.stamp(r) or ci.stamp(r)>=now for r in valid):
        raise Stop('Есть новая запись или история изменилась. Обновите план.')
    last=max(valid,key=ci.stamp)
    if not ci.attended(last) or ci.stamp(last).date()==now.date(): raise Stop()
    days=(now.date()-ci.stamp(last).date()).days
    limit=ci.number(db.get_setting('club_return_limit_503759')) or ci.DEFAULT_LIMIT
    if (row['segment']=='lost' and days<limit) or (row['segment']=='risk' and not limit//2<=days<limit):
        raise Stop('Последний визит или порог возврата изменился. Обновите план.')
    if row['segment']=='due':
        dates=sorted({ci.stamp(r).date() for r in valid if ci.attended(r) and ci.real_services(r)},reverse=True)[:8]
        cycles=[(x-y).days for x,y in zip(dates,dates[1:]) if 10<=(x-y).days<=90]
        if len(cycles)<2 or not round(median(cycles))<=days<limit//2: raise Stop()
    if row['segment']!='wait' and barber(last)!=row['staff']: raise Stop()
    slot=row['slot']
    yc._clear_staff_day_caches(row['staff'],slot[:10])
    services=[int(s['id']) for s in ci.real_services(last) if ci.number(s.get('id'))>0]
    if not services or not any(s.get('time','')[:5]==slot[11:] and not s.get('error') for s in
            yc.get_available_slots(row['staff'],slot[:10],services)):
        raise Stop('Время уже занято или обычная услуга не помещается. Обновите план.')

def approved(yc,owner,token,channel,clock):
    if not isinstance(token,str) or len(token)>64: raise Stop()
    with db._db() as c:
        row=c.execute('SELECT * FROM maya_invites WHERE token=? AND owner=?',(token,owner)).fetchone()
        if not row: raise Stop()
        if row['sent']: return None
        now=clock()
        if row['expires']<=now.timestamp() or slot_time(row['slot'])<=now: raise Stop('Срок согласования истёк. Обновите план.')
        allowed=eligible(c,row['client'],row['fingerprint'],now,row['segment'],sending=True)
        if not allowed or allowed[0]!=row['consent_rev']:
            raise Stop('Проверьте согласие, частоту и часы отправки. Приглашать можно с 10 до 20 по Москве.')
    verify_crm(yc,dict(row,chat=allowed[1]),now)
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        guard=c.execute("SELECT sent FROM maya_invites WHERE token=?",(token,)).fetchone()
        if not guard: raise Stop()
        if guard[0]: return None
        now=clock()
        fresh=eligible(c,row['client'],row['fingerprint'],now,row['segment'],sending=True)
        if fresh!=allowed or row['expires']<=now.timestamp() or slot_time(row['slot'])<=now: raise Stop()
        if row['segment']=='wait' and not c.execute("SELECT 1 FROM slot_waitlist WHERE client_id=? AND staff_id=? AND slot_datetime=? AND notified_at IS NULL",
                    (row['client'],row['staff'],row['slot'])).fetchone(): raise Stop()
        if c.execute("""SELECT 1 FROM maya_invites WHERE sent IS NOT NULL AND staff=? AND slot=?
                          AND coalesce(reply,'')!='decline'""",(row['staff'],row['slot'])).fetchone():
            raise Stop('На это время уже есть приглашение.')
        c.execute("UPDATE maya_invites SET sent=?,push=? WHERE token=? AND sent IS NULL",
                  (int(now.timestamp()),'pending' if channel=='push' else 'off',token))
        offers.mint(c,token)
        c.execute("INSERT OR REPLACE INTO client_marketing_last(client_id,sent_at) VALUES(?,?)",(row['client'],db._now()))
    return allowed[1]

async def send(yc,owner,body,clock,push):
    channel=body.get('channel')
    if channel not in ('app','push') or channel=='push' and not push: raise Stop('Этот канал недоступен.',400)
    chat=await asyncio.to_thread(approved,yc,owner,body.get('token'),channel,clock)
    if chat and channel=='push':
        result='unknown'
        try:
            hits=await push(chat,title='Мужская Эстетика',body='В приложении есть приглашение на визит.',
                url='/app/?tab=book',tag='marketing-'+secrets.token_hex(10),data={'event':'marketing.invite'})
            result='accepted' if hits else 'unavailable'
        except Exception:
            log.warning('Web Push status unknown, no retries')
        with db._db() as c:
            c.execute("UPDATE maya_invites SET push=? WHERE token=?",(result,body['token']))
    with db._db() as c:
        row=c.execute('SELECT push,sent FROM maya_invites WHERE owner=? AND token=?',(owner,body['token'])).fetchone()
        return dict(sent=bool(row['sent']),push=row['push'],duplicate=not chat)

def overview():
    with db._db() as c:
        now=datetime.now(ci.TZ)
        until=(now+timedelta(days=1)).date().isoformat()+'T23:59'
        return c.execute("""SELECT count(*) FROM maya_vacancies v WHERE slot BETWEEN ? AND ?
            AND NOT EXISTS(SELECT 1 FROM maya_invites i WHERE i.sent IS NOT NULL AND i.staff=v.staff AND i.slot=v.slot)""",
            (now.strftime('%Y-%m-%dT%H:%M'),until)).fetchone()[0]

def draft():
    return strategy.request_model('deepseek-flash', {"groups":["due","lost"]}, draft=True)

def task(body,owner,now):
    from owner_ai import create_control_task
    channel=body.get('channel')
    if not isinstance(channel,str) or channel not in CHANNELS: raise Stop()
    result=create_control_task(title='Проверить канал · '+CHANNELS[channel],detail=IDEAS[channel],
        signal_key='growth-'+channel+'-'+now.date().isoformat(),signal_source='growth',
        owner_next_step='Через неделю занести фактические затраты и оплаченные визиты в Коммуникации.',
        assigned_to='owner',created_by=owner,due_in_days=7)
    if not result.get('ok'): raise Stop('Не удалось поставить задачу.')
    return dict(existing=bool(result.get('existing')),task_id=result['task_id'])

async def handle(body,ident,yc,index,clock,push):
    import master_maya
    import club_security
    if ident.get('role')!='owner' or not ident.get('session_token') or not master_maya.is_stas(ident.get('chat_id')):
        raise Stop('Нет доступа.',403)
    op=body.get('operation','plan')
    owner=ident['chat_id']
    if op in ('service_balances','service_balance_confirm'):
        import service_balances
        try:
            if op == 'service_balance_confirm':
                return dict(balances=await service_balances.confirm(body))
            return dict(balances=await service_balances.status())
        except service_balances.Conflict:
            raise Stop('Остаток уже изменился. Обновите данные.',409)
        except ValueError:
            raise Stop('Проверьте сумму и название сервиса.',400)
    # Old builds can still submit saved campaigns or unused confirmation tickets.
    # Reject them before consulting the vault, validating assets or starting work.
    if isinstance(op,str) and op.startswith(('campaign_', 'cabinet_')) and op not in ('campaign_history','cabinet_list'):
        raise Stop('В MAYA доступен только просмотр рекламы. Управляйте кампаниями в VK Рекламе или Яндекс Директе.',409)
    if op=='campaign_history':
        import maya_campaigns as campaigns
        try:
            return dict(campaign=await campaigns.handle(body,ident,clock))
        except campaigns.Invalid as error:
            raise Stop(str(error),409) from None
    if op=='ad_inquiry':
        import ad_performance
        if body.get('source')!='vk' or body.get('confirm') is not True:
            raise Stop('Подтвердите, что обращение пришло из рекламы VK.',400)
        try:
            return await asyncio.to_thread(ad_performance.register_inquiry,body.get('ad'),body.get('nonce'),clock())
        except ValueError:
            raise Stop('Проверьте номер объявления и срок действия ссылки.',400)
    if op=='ad_link':
        import ad_performance
        try:
            return dict(ref=ad_performance.link(body.get('source'),body.get('ad')))
        except ValueError:
            raise Stop('Проверьте номер объявления.',400)
    if op=='ad_performance':
        import ad_performance
        return dict(performance=await ad_performance.result(index,clock()))
    if op=='cabinet_list':
        import ad_cabinets
        return await ad_cabinets.handle(body,ident)
    now=clock()
    if op in ('dialogue','dialogue_history','dialogue_status','dialogue_web','dialogue_yclients','dialogue_push',
              'dialogue_plan','dialogue_plan_group','report_export','report_watch'):
        return await dialogue.handle(body,ident,yc,index,now,push)
    if op=='research_status':
        digest=body.get('snapshot')
        if not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest):
            raise Stop('Обновите план.',400)
        return await asyncio.to_thread(strategy.status,now,digest)
    if op=='strategy_view':
        directory=await index.get(now)
        return dict(strategy=await asyncio.to_thread(strategy.view,directory))
    if op=='channel_report':
        return dict(report=await asyncio.to_thread(channel_report,yc,now))
    if op=='crm_permissions':
        return dict(crm=await asyncio.to_thread(offers.permissions,yc,body.get('page',1)))
    if op=='delivery_status':
        await offers.refresh(owner,body.get('id'))
        with db._db() as c:return dict(inbox=offers.box(c,owner,now))
    if op=='chatpush_status':
        import chatpush_status
        return dict(chatpush=await chatpush_status.status())
    if op=='plan':
        directory=await index.get(now)
        limit=ci.number(db.get_setting('club_return_limit_503759')) or ci.DEFAULT_LIMIT
        return await asyncio.to_thread(dashboard,yc,directory,limit,owner,bool(push))
    if body.get('confirm') is not True: raise Stop('Требуется подтверждение руководителя.',400)
    if op in ('service','refuse','reviewed'):
        rid=body.get('id')
        if not isinstance(rid,str):raise Stop()
        if op=='service':
            await offers.service(yc,owner,body,clock)
        with db._db() as c:
            if op=='reviewed':
                c.execute("""UPDATE maya_replies SET reviewed=? WHERE id=? AND token IN
                    (SELECT token FROM maya_invites WHERE owner=?)""",
                    (int(now.timestamp()),rid,owner))
            if op=='refuse':
                c.execute("""UPDATE maya_requests SET status='refused' WHERE id=? AND status='pending'
                    AND token IN (SELECT token FROM maya_invites WHERE owner=?)""",(rid,owner))
            result=dict(inbox=offers.box(c,owner,now))
    elif op=='send':
        result=await send(yc,owner,body,clock,push)
    elif op=='task':
        result=task(body,owner,now)
    elif op=='ad':
        result=dict(result=ad_test(body,now))
    elif op=='draft':
        result=await asyncio.to_thread(draft)
    elif op in ('strategy','compare','compare_flash','track','market'):
        if op=='market':
            result=strategy.refresh(now)
        else:
            directory=await index.get(now)
            result=await strategy.execute(directory,op,body)
    else: raise Stop('Проверьте действие.',400)
    club_security.record(db,ident,'growth',op)
    return result
