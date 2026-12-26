"""Owner-only staff sessions. Session secrets, contacts and message text never enter responses or audit events."""
from datetime import datetime, timedelta
from pathlib import Path
import hashlib
import json
import logging
import re
import sqlite3
import time

log = logging.getLogger(__name__)
STAFF = ('owner', 'master', 'admin')
MAX_DAYS = 7
IDLE_HOURS = 48
STATUS = Path('/run/malesthetic-health/checks.json')
def install(db):
    with db._db() as c:
        c.executescript("""
          CREATE TABLE IF NOT EXISTS me_staff_devices(
            ref TEXT PRIMARY KEY, actor TEXT NOT NULL, role TEXT NOT NULL,
            sid INTEGER NOT NULL, platform TEXT NOT NULL, first_seen TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS me_staff_blocks(
            actor TEXT PRIMARY KEY, role TEXT NOT NULL, sid INTEGER NOT NULL, changed TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS me_staff_log(
            id INTEGER PRIMARY KEY, stamp TEXT NOT NULL, role TEXT NOT NULL, sid INTEGER NOT NULL,
            kind TEXT NOT NULL, info TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS me_staff_log_ts ON me_staff_log(stamp);
        """)
        c.execute("DELETE FROM me_staff_devices WHERE first_seen<?",((datetime.now()-timedelta(days=90)).isoformat(),))
        c.execute("DELETE FROM me_staff_log WHERE stamp<?",((datetime.now()-timedelta(days=90)).isoformat(),))

def digest(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:32]

def staff_identity(ident):
    role = ident['role']
    sid = int(ident.get('staff_id') or ident.get('admin_staff_id') or 0)
    uid = ident['chat_id'] if role == 'admin' else sid
    return digest(f'actor/{role}/{uid}'),sid

def platform(ua):
    ua = str(ua or '').lower()
    if 'iphone' in ua or 'ipad' in ua or 'malestheticios' in ua:return 'iPhone / iPad'
    if 'android' in ua:return 'Android'
    if 'windows' in ua:return 'Windows'
    if 'macintosh' in ua:return 'Mac'
    if 'linux' in ua:return 'Linux'
    return 'Приложение'

def stamp():
    return datetime.now().isoformat(timespec='seconds')

def event(c,role,sid,kind,info=''):
    c.execute('INSERT INTO me_staff_log(stamp,role,sid,kind,info) VALUES(?,?,?,?,?)',
              (stamp(),role,int(sid or 0),kind,info[:96]))

def record(db,ident,kind,info=''):
    if not ident or ident.get('role') not in STAFF:return
    try:
        with db._db() as c:event(c,ident['role'],staff_identity(ident)[1],kind,info)
    except sqlite3.Error:
        log.warning('Staff event storage unavailable')

def observe(db, ident, ua):
    if not ident or ident['role'] not in STAFF:return 'ok'
    key,sid=staff_identity(ident)
    token=ident.get('session_token')
    ref=digest(token)
    role=ident['role']
    with db._db() as c:
        if role!='owner' and c.execute('SELECT 1 FROM me_staff_blocks WHERE actor=?',(key,)).fetchone():
            if token:c.execute('UPDATE web_sessions SET revoked=1 WHERE token=?',(token,))
            return 'blocked'
        if not token:return 'ok'
        row=c.execute('SELECT created_at FROM web_sessions WHERE token=? AND revoked=0 AND expires_at>=?',(token,stamp())).fetchone()
        if not row:return 'blocked'
        device=platform(ua)
        old=c.execute('SELECT actor,platform FROM me_staff_devices WHERE ref=?',(ref,)).fetchone()
        if old and old[0]==key:
            if old[1]!=device and device!='Приложение':
                c.execute('UPDATE me_staff_devices SET platform=? WHERE ref=?',(device,ref))
            return 'ok'
        c.execute('INSERT OR REPLACE INTO me_staff_devices VALUES(?,?,?,?,?,?)',(ref,key,role,sid,device,stamp()))
        cap=(datetime.now()+timedelta(days=MAX_DAYS)).isoformat(timespec='seconds')
        c.execute('UPDATE web_sessions SET expires_at=MIN(expires_at,?) WHERE token=?',(cap,token))
        recent = row[0] >= (datetime.now()-timedelta(minutes=5)).isoformat(timespec='seconds')
        event(c,role,sid,'login' if recent else 'seen',device)
        return 'login' if recent else 'ok'

def active(c, owner_sid):
    # Include previous sessions linked to an employee, even before their next visit.
    rows=c.execute("""SELECT w.token,w.created_at,w.last_seen_at,w.expires_at,
        coalesce(nullif(w.staff_id,0),m.yclients_staff_id,0) sid
        FROM web_sessions w LEFT JOIN masters_telegram m
        ON m.telegram_chat_id=w.chat_id AND m.is_active=1
        WHERE w.revoked=0 AND w.expires_at>=?
        ORDER BY w.last_seen_at DESC""",(stamp(),)).fetchall()
    devices={r['ref']:r for r in c.execute("SELECT * FROM me_staff_devices")}
    for row in rows:
        ref=digest(row['token'])
        saved=devices.get(ref)
        if saved:
            role,sid,key,agent=saved['role'],saved['sid'],saved['actor'],saved['platform']
        else:
            sid=int(row['sid'] or 0)
            if not sid:continue
            role='owner' if sid==owner_sid else 'master'
            key=digest(f'actor/{role}/{sid}')
            agent='До обновления'
        yield row['token'],dict(ref=ref,actor=key,role=role,sid=sid,platform=agent,
            created=row['created_at'],last=row['last_seen_at'] or row['created_at'],expires=row['expires_at'])

def directory(owner_sid):
    from club_api import CLUB_MASTER_IDS
    return [dict(actor=digest(f'actor/master/{sid}'),sid=sid,role='master')
            for sid in CLUB_MASTER_IDS if sid and sid!=owner_sid]

def change(db, ident, owner_sid, operation, target):
    if operation not in ('revoke','block','unblock') or not re.fullmatch('[0-9a-f]{32}',target):
        raise ValueError('bad_operation')
    tokens=[]
    with db._db() as c:
        c.execute("BEGIN IMMEDIATE")
        entries=list(active(c,owner_sid))
        if operation=='unblock':
            saved=c.execute('SELECT * FROM me_staff_blocks WHERE actor=?',(target,)).fetchone()
            if not saved:raise ValueError('unknown')
            c.execute('DELETE FROM me_staff_blocks WHERE actor=?',(target,))
            event(c,'owner',owner_sid,operation,str(saved['sid']))
            return []
        chosen=[(tok,d) for tok,d in entries if (d['ref'] if operation=='revoke' else d['actor'])==target]
        item=chosen[0][1] if chosen else None
        if operation=='block' and not item:
            item=next((d for d in directory(owner_sid) if d['actor']==target),None)
        if not item or any(tok==ident.get('session_token') for tok,d in chosen):
            raise ValueError('self_or_unknown')
        if operation=='block':
            if item['role']=='owner' or item['sid']==owner_sid:raise ValueError('owner')
            c.execute('INSERT OR REPLACE INTO me_staff_blocks VALUES(?,?,?,?)',(target,item['role'],item['sid'],stamp()))
        for token,device in chosen:
            c.execute('UPDATE web_sessions SET revoked=1 WHERE token=?',(token,))
            tokens.append(token)
        event(c,'owner',owner_sid,operation,str(item['sid']))
    return tokens

def summary(db,ident,owner_sid):
    with db._db() as c:
        cutoff=(datetime.now()-timedelta(hours=IDLE_HOURS)).isoformat(timespec='seconds')
        devices=[dict(d,current=bool(tok==ident.get('session_token'))) for tok,d in active(c,owner_sid)
                 if d['last']>=cutoff]
        blocks=[dict(row) for row in c.execute('SELECT actor,sid,role FROM me_staff_blocks ORDER BY changed DESC')]
        logrows=[dict(row) for row in c.execute('SELECT stamp,role,sid,kind,info FROM me_staff_log ORDER BY id DESC LIMIT 60')]
        tools=[dict(row) for row in c.execute('SELECT ts,tool,allowed FROM tool_audit ORDER BY id DESC LIMIT 20')
               if re.fullmatch('[a-zA-Z_0-9.]{1,70}',row['tool'] or '')]
    health={}
    try:
        if time.time()-STATUS.stat().st_mtime<1800:
            metrics=json.loads(STATUS.read_text())
            health={k:int(metrics[k]) for k in ('backup','failures','hourly','password_logins','checked')}
    except (OSError,KeyError,ValueError,TypeError):pass
    return dict(ok=True,devices=devices,directory=directory(owner_sid),blocks=blocks,events=logrows,tools=tools,health=health,
                time_offset=int(datetime.now().astimezone().utcoffset().total_seconds()//60))

def session_allowed(c, row):
    """Enforce local staff restrictions in every session reader, including non-club chats."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='me_staff_devices'").fetchone():
        return True
    saved=c.execute("SELECT actor,role,sid FROM me_staff_devices WHERE ref=?",(digest(row['token']),)).fetchone()
    sid=row['staff_id']
    if not sid and row['chat_id']:
        master=c.execute("SELECT yclients_staff_id FROM masters_telegram WHERE telegram_chat_id=? AND is_active=1",
                         (row['chat_id'],)).fetchone()
        if master:sid=master[0]
    keys=[digest(f"actor/admin/{row['chat_id']}")]
    if saved:keys.append(saved['actor'])
    if sid:keys.append(digest(f'actor/master/{sid}'))
    if any(c.execute('SELECT 1 FROM me_staff_blocks WHERE actor=?',(actor,)).fetchone() for actor in keys):
        return False
    if not (saved or sid):return True
    cutoff=(datetime.now()-timedelta(hours=IDLE_HOURS)).isoformat(timespec='seconds')
    if (row['last_seen_at'] or row['created_at']) < cutoff:return False
    cap=(datetime.now()+timedelta(days=MAX_DAYS)).isoformat(timespec='seconds')
    if row['expires_at']>cap:
        c.execute('UPDATE web_sessions SET expires_at=? WHERE token=?',(cap,row['token']))
    return True

def live_push(db, token, sid):
    # Reading a subscription must never keep its session alive.
    if not token or not sid:
        return False
    with db._db() as c:
        row = c.execute("""SELECT w.revoked,w.expires_at,w.last_seen_at,w.created_at,d.sid,d.actor
            FROM web_sessions w LEFT JOIN me_staff_devices d ON d.ref=?
            WHERE w.token=?""",(digest(token),token)).fetchone()
        if not row or row['revoked'] or row['expires_at'] < stamp():
            return False
        if row['sid'] and row['sid'] != int(sid):
            return False
        if (row['last_seen_at'] or row['created_at']) < (datetime.now()-timedelta(hours=IDLE_HOURS)).isoformat(timespec='seconds'):
            return False
        return not c.execute("SELECT 1 FROM me_staff_blocks WHERE actor IN (?,?)",
                             (row['actor'],digest(f'actor/master/{sid}'))).fetchone()
