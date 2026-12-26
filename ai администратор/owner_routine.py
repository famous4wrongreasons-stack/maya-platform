"""Daily, opt-in owner chat. No model, customer delivery or CRM mutation in this job."""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from datetime import datetime, timedelta

import club_insights as ci
import database as db

LOG=logging.getLogger(__name__)


def install(c):
    import owner_watch
    owner_watch.install(c)
    c.execute("""CREATE TABLE IF NOT EXISTS maya_ceo_watch(
        owner INTEGER PRIMARY KEY, enabled INTEGER NOT NULL, changed INTEGER NOT NULL,
        completed TEXT, lease_until INTEGER NOT NULL DEFAULT 0, lease TEXT, attempt INTEGER NOT NULL DEFAULT 0,
        attempt_day TEXT)""")


def active(owner):
    with db._db() as c:
        row=c.execute('SELECT enabled FROM maya_ceo_watch WHERE owner=?',(owner,)).fetchone()
    return bool(row and row[0])


def set_watch(owner,enabled):
    import master_maya
    if type(enabled) is not bool or not master_maya.is_stas(owner):
        raise PermissionError('owner_required')
    with db._db() as c:
        c.execute("""INSERT INTO maya_ceo_watch(owner,enabled,changed) VALUES(?,?,?)
          ON CONFLICT(owner) DO UPDATE SET enabled=excluded.enabled, changed=excluded.changed,
          lease_until=0,lease=NULL WHERE enabled<>excluded.enabled""",(owner,int(enabled),int(time.time())))
    return dict(active=enabled)


def _due(now):
    if now.hour<9:return []
    with db._db() as c:
        return [r[0] for r in c.execute('''SELECT owner FROM maya_ceo_watch WHERE enabled=1 AND
            (completed IS NULL OR completed<?) AND lease_until<=?''',(str(now.date()),int(now.timestamp())))]


def _claim(owner,now):
    import master_maya
    if now.hour<9 or not master_maya.is_stas(owner):return
    stamp=int(now.timestamp())
    today=str(now.date())
    nonce=secrets.token_hex(16)
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        out=c.execute("""UPDATE maya_ceo_watch SET lease=?,lease_until=?,
            attempt=CASE WHEN attempt_day=? THEN attempt+1 ELSE 1 END,attempt_day=?
            WHERE enabled=1 AND owner=? AND lease_until<=? AND (completed IS NULL OR completed<?)""",
            (nonce,stamp+300,today,today,owner,stamp,today))
        if out.rowcount:
            return nonce,c.execute('SELECT attempt FROM maya_ceo_watch WHERE owner=?',(owner,)).fetchone()[0]


def _publish(owner,nonce,now,answer):
    import master_maya
    import owner_dialogue as od
    if not master_maya.is_stas(owner):return False
    # Allow only the private analytics result. No task/action payload is ever copied.
    payload={'reply':answer['reply'],'scheduled':True,'scheduled_day':str(now.date())}
    if '_studio' in answer:payload['_studio']=answer['_studio']
    stamp=int(now.timestamp())
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        cur=c.execute('''UPDATE maya_ceo_watch SET completed=?,lease=NULL,lease_until=0
                      WHERE owner=? AND enabled=1 AND lease=? AND attempt_day=?''',
                      (str(now.date()),owner,nonce,str(now.date())))
        if not cur.rowcount:return False
        c.execute("DELETE FROM maya_dialogue WHERE owner=? AND created<?",(owner,stamp-od.MAX_AGE))
        c.execute("INSERT INTO maya_dialogue VALUES(?,?,?,'done',?)",(owner,nonce,stamp,od.pack(payload)))
    return True


async def tick(index,now):
    if str(getattr(index.yc,'company_id',''))!=str(ci.BRANCH) or now.tzinfo is None:return
    now=now.astimezone(ci.TZ)
    for owner in await asyncio.to_thread(_due,now):
        job=await asyncio.to_thread(_claim,owner,now)
        if not job:continue
        nonce,attempt=job
        try:
            import owner_studio
            d=await asyncio.wait_for(index.get(now),timeout=40)
            if d.day!=now.date():raise ValueError('stale_day')
            limit=ci.number(db.get_setting('club_return_limit_503759')) or ci.DEFAULT_LIMIT
            result=await asyncio.wait_for(asyncio.to_thread(owner_studio.plan_reply,index.yc,d,owner,limit),timeout=65)
            if not result['_studio']['facts']['complete'] and attempt<3:continue
            result['reply']='Утренний план · '+now.strftime('%d.%m.%Y')+'\n\n'+result['reply']
        except Exception as exc:
            LOG.warning('Owner plan unavailable (%s)',type(exc).__name__)
            if attempt<3:continue
            result={'reply':'Утренний план · '+now.strftime('%d.%m.%Y')+'\n\nНе удалось проверить расписание. '
                            'Повтори запрос «Загрузка на 14 дней» в быстрых вопросах.'}
        await asyncio.to_thread(_publish,owner,nonce,now,result)


async def run(index):
    import owner_watch
    await asyncio.gather(_daily(index),owner_watch.run(index))


async def _daily(index):
    # One timer per service process. SQLite lease handles restarts and overlapping workers.
    while True:
        now=datetime.now(ci.TZ)
        try:
            await tick(index,now)
        except Exception as exc:
            LOG.warning('Owner report check postponed (%s)',type(exc).__name__)
        now=datetime.now(ci.TZ)
        target=now.replace(hour=9,minute=0,second=0,microsecond=0)
        if now>=target:target=(now+timedelta(minutes=1)).replace(second=0,microsecond=0)
        await asyncio.sleep(max(.5,(target-now).total_seconds()))
