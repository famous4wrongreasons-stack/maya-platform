"""Private CEO monitoring. The worker has no model, notification or action dispatcher."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
import secrets
from time import monotonic

import club_insights as ci
import database as db
import owner_watch_time as clock
import owner_watch_reports as reports

log=logging.getLogger(__name__)


def install(c):
    c.executescript("""
        CREATE TABLE IF NOT EXISTS ceo_watch_tasks(
          id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL, state TEXT NOT NULL,
          revision INTEGER NOT NULL DEFAULT 1, spec TEXT NOT NULL, memory TEXT,
          due INTEGER, attempt INTEGER NOT NULL DEFAULT 0, lease INTEGER NOT NULL DEFAULT 0,
          token TEXT, created INTEGER NOT NULL, origin TEXT NOT NULL,
          UNIQUE(owner,origin));
        CREATE INDEX IF NOT EXISTS ceo_watch_due ON ceo_watch_tasks(state,due,lease);
        CREATE TABLE IF NOT EXISTS ceo_watch_runs(
          task INTEGER NOT NULL, revision INTEGER NOT NULL, due INTEGER NOT NULL,
          finished INTEGER NOT NULL, outcome TEXT NOT NULL, result TEXT NOT NULL,
          PRIMARY KEY(task,revision,due));
        CREATE TABLE IF NOT EXISTS ceo_watch_off(owner INTEGER PRIMARY KEY);
    """)
    import owner_watch_metrics
    owner_watch_metrics.install(c)


def enabled(c,owner):
    return not c.execute('SELECT 1 FROM ceo_watch_off WHERE owner=?',(owner,)).fetchone()


def has_active(owner):
    with db._db() as c:
        return enabled(c,owner) and bool(c.execute(
            "SELECT 1 FROM ceo_watch_tasks WHERE owner=? AND state='active' LIMIT 1",(owner,)).fetchone())


def resume_due(c,row,s,now):
    due=clock.first(s,now)
    if due and c.execute("SELECT 1 FROM ceo_watch_runs WHERE task=? AND revision=? AND due=?",
                         (row['id'],row['revision'],int(due.timestamp()))).fetchone():
        due=clock.following(s,due,now)
    return due


def insert(c,owner,s,now,origin):
    import owner_dialogue as od
    due=clock.first(s,now)
    if not due or not enabled(c,owner):
        raise ValueError('not scheduled')
    return c.execute("""INSERT INTO ceo_watch_tasks(owner,state,spec,due,created,origin)
                    VALUES (?,'active',?,?,?,?)""",
        (owner,od.pack(s),int(due.timestamp()),int(now.timestamp()),origin)).lastrowid


def _claim(now):
    import master_maya
    stamp=int(now.timestamp())
    with db._db() as c:
        due=c.execute("""SELECT * FROM ceo_watch_tasks WHERE state='active' AND due<=? AND lease<=?
                 AND owner NOT IN (SELECT owner FROM ceo_watch_off) ORDER BY due,id LIMIT 16""",
                 (stamp,stamp)).fetchall()
    for row in due:
        if not master_maya.is_stas(row['owner']):
            continue
        nonce=secrets.token_hex(16)
        with db._db() as c:
            cur=c.execute("""UPDATE ceo_watch_tasks SET token=?,lease=?,attempt=attempt+1
                WHERE id=? AND state='active' AND revision=? AND due=? AND lease<=?
                AND owner NOT IN (SELECT owner FROM ceo_watch_off)""",
                (nonce,stamp+240,row['id'],row['revision'],row['due'],stamp))
            if cur.rowcount:
                return dict(dict(row),token=nonce,attempt=row['attempt']+1)


def _finish(job,now,s,result,*,failure=False,skip=False):
    import master_maya
    import owner_dialogue as od
    owner=job['owner']
    if not master_maya.is_stas(owner):
        return
    due=datetime.fromtimestamp(job['due'],ci.TZ)
    stamp=int(now.timestamp())
    nxt=clock.following(s,due,now) if s else None
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        args=(job['id'],owner,job['revision'],job['due'],job['token'])
        where="id=? AND owner=? AND revision=? AND due=? AND token=? AND state='active'"
        if not enabled(c,owner) or not c.execute('SELECT 1 FROM ceo_watch_tasks WHERE '+where,args).fetchone():
            return
        if failure and job['attempt']<3:
            c.execute('UPDATE ceo_watch_tasks SET lease=?,token=NULL WHERE '+where,
                      (stamp+300,*args))
            return
        memory=job['memory']
        if failure or skip:
            text=('Не удалось сверить данные. Повторю по расписанию.' if nxt else
                  'Не удалось сверить данные до завершения поручения.')
            if skip:
                text='Проверка пропущена. На момент восстановления расписание уже изменилось.'
            latest=c.execute('SELECT outcome FROM ceo_watch_runs WHERE task=? AND revision=? ORDER BY due DESC LIMIT 1',
                             (job['id'],job['revision'])).fetchone()
            result=dict(body=text,notify=(not latest or latest[0]!='missing') and not s.get('quiet_missing'),data={})
            outcome='missing'
        else:
            memory=od.pack(result.get('memory',{}))
            outcome='reported' if result['notify'] else 'quiet'
        # A single transaction both consumes the lease and records the private message.
        state='active' if nxt else 'done'
        c.execute('UPDATE ceo_watch_tasks SET state=?,due=?,memory=?,lease=0,token=NULL,attempt=0 WHERE '+where,
                  (state,int(nxt.timestamp()) if nxt else None,memory,*args))
        task=job['id']
        title=f"Поручение №{task} · {due:%d.%m %H:%M} МСК"
        payload=dict(body=result['body'],data=result['data'])
        c.execute('INSERT INTO ceo_watch_runs VALUES (?,?,?,?,?,?)',
                 (task,job['revision'],job['due'],stamp,outcome,od.pack(payload)))
        if result['notify']:
            message=dict(reply=title+'\n'+result['body'],scheduled_day=str(now.date()),watch_task=task)
            c.execute('DELETE FROM maya_dialogue WHERE owner=? AND created<?',(owner,stamp-od.MAX_AGE))
            c.execute("INSERT INTO maya_dialogue VALUES(?,?,?,'done',?)",
                      (owner,job['token'],stamp,od.pack(message)))


async def _one(index,job,now):
    started=monotonic()
    def current():
        return now+timedelta(seconds=monotonic()-started)

    import owner_dialogue as od
    s=od.unpack(job['spec'])
    due=datetime.fromtimestamp(job['due'],ci.TZ)
    key=s['metric']
    if (due.date()<now.date() and (key in reports.SCHEDULE or key.startswith('balance_'))) or (
            s.get('until') and str(now.date())>s['until']):
        await asyncio.to_thread(_finish,job,now,s,None,skip=True)
        return
    try:
        d=None
        if not key.startswith(('ad_','balance_')):
            d=await asyncio.wait_for(index.get(now,require_payments=key in ('revenue','initiative')),timeout=45)
            if (d.day!=now.date() or d.data.get('branch')!=ci.BRANCH
                    or not -60<=now.timestamp()-float(d.data['updated'])<=600):
                raise ValueError('stale source')
        result=await asyncio.wait_for(asyncio.to_thread(
            reports.assess,s,index.yc,d,due,now,od.unpack(job['memory'])),timeout=100)
    except Exception as exc:
        if isinstance(exc,ValueError) and str(exc)=='no_shifts' and key in reports.SCHEDULE:
            result=dict(body='В выбранном периоде нет рабочих смен.',notify=s['test']=='always',data={},memory={})
        else:
            log.warning('CEO watch read incomplete (%s)',type(exc).__name__)
            await asyncio.to_thread(_finish,job,current(),s,None,failure=True)
            return
    await asyncio.to_thread(_finish,job,current(),s,result)


async def tick(index,now):
    if str(getattr(index.yc,'company_id',''))!=str(ci.BRANCH) or now.tzinfo is None:
        return
    now=now.astimezone(ci.TZ)
    started=monotonic()
    for _ in range(12):
        current=now+timedelta(seconds=monotonic()-started)
        job=await asyncio.to_thread(_claim,current)
        if not job:
            break
        try:
            await _one(index,job,current)
        except Exception as exc:
            log.warning('CEO watch postponed (%s)',type(exc).__name__)


async def run(index):
    while True:
        try:
            await tick(index,datetime.now(ci.TZ))
        except Exception as exc:
            log.warning('CEO watch tick postponed (%s)',type(exc).__name__)
        await asyncio.sleep(max(1,60-datetime.now(ci.TZ).second))
