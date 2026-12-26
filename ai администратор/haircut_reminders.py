"""Private reminders requested by the signed-in guest. No lists or arbitrary text."""
import asyncio
import contextlib
from datetime import date, datetime, timedelta
import logging
import re
import secrets

import app_consent
import club_security
import guest_push
import haircut_calendar as cal

REQUEST = "Прошу напоминать мне о стрижке в выбранные сроки и выбранным способом."
TITLE = "Напоминание о стрижке"
NOTICE = "Вы просили напомнить о стрижке сегодня."
EVENT = "haircut.requested"
LOG = logging.getLogger(__name__)


def install(db):
    with db._db() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS haircut_settings (
              cid INTEGER PRIMARY KEY, rev INTEGER NOT NULL, phone_hash TEXT, device TEXT,
              plan TEXT, days INTEGER, holiday TEXT, channel TEXT,
              state TEXT NOT NULL, due TEXT, wake INTEGER, notice_day TEXT, tag TEXT UNIQUE
            );
            CREATE INDEX IF NOT EXISTS haircut_wake ON haircut_settings(wake) WHERE wake IS NOT NULL;
            CREATE TABLE IF NOT EXISTS haircut_requests (
              cid INTEGER NOT NULL, rev INTEGER NOT NULL, action TEXT NOT NULL, recorded TEXT NOT NULL,
              device TEXT NOT NULL, wording TEXT, plan TEXT, days INTEGER, holiday TEXT, channel TEXT,
              PRIMARY KEY (cid, rev)
            );
            CREATE TABLE IF NOT EXISTS haircut_receipts (
              cid INTEGER NOT NULL, anchor TEXT NOT NULL, day TEXT NOT NULL,
              PRIMARY KEY (cid, anchor), UNIQUE(cid, day)
            );
            CREATE TRIGGER IF NOT EXISTS haircut_stop_account AFTER INSERT ON app_consent_events
              WHEN NEW.purpose='account' AND NEW.decision=0 BEGIN
                UPDATE haircut_settings SET state='off',wake=NULL,tag=NULL,notice_day=NULL,
                  rev=rev+1,phone_hash=NULL,device=NULL WHERE cid=NEW.client_id AND state<>'off';
              END;
            CREATE TRIGGER IF NOT EXISTS haircut_stop_identity AFTER UPDATE OF phone_hash,telegram_chat_id ON clients
              WHEN OLD.phone_hash IS NOT NEW.phone_hash OR OLD.telegram_chat_id IS NOT NEW.telegram_chat_id BEGIN
                UPDATE haircut_settings SET state='off',wake=NULL,tag=NULL,notice_day=NULL,
                  rev=rev+1,phone_hash=NULL,device=NULL WHERE cid=OLD.id AND state<>'off';
              END;
            CREATE TRIGGER IF NOT EXISTS haircut_remove AFTER DELETE ON clients BEGIN
                DELETE FROM haircut_settings WHERE cid=OLD.id;
                DELETE FROM haircut_requests WHERE cid=OLD.id;
                DELETE FROM haircut_receipts WHERE cid=OLD.id;
              END;
        """)


def _settings(c, cid):
    return c.execute("SELECT * FROM haircut_settings WHERE cid=?", (cid,)).fetchone()


def _in_app_text(db, cid):
    # A safe greeting only inside the unlocked profile. Never send a name to a push provider.
    name = str((db.get_client_by_id(cid) or {}).get('name') or '').strip()
    if re.fullmatch(r'[А-ЯЁA-Z][а-яёa-z]{1,26}(?:-[А-ЯЁA-Z][а-яёa-z]{1,16})?', name) and name not in ('Гость','Клиент','Пользователь'):
        return f"{name}, вы просили напомнить о стрижке сегодня."
    return NOTICE


def profile(db, cid, now):
    today = now.date()
    with db._db() as c:
        row = _settings(c, cid)
    enabled = bool(row and row['state'] != 'off')
    state = row['state'] if enabled else 'off'
    return dict(enabled=enabled, revision=row['rev'] if row else 0,
                today=today.isoformat(), earliest=(today+timedelta(days=1)).isoformat(),
                latest=(today+timedelta(days=366)).isoformat(), status=state,
                plan=row['plan'] if enabled else None, days=row['days'] if enabled else None,
                date=row['holiday'] if enabled else None, channel=row['channel'] if enabled else 'app',
                waiting=state == 'waiting', nextDate=row['due'] if state == 'scheduled' else None,
                notice=_in_app_text(db,cid) if enabled and row['notice_day'] == today.isoformat() else '')


def _device(open_db, db, chat, ref, token=''):
    if open_db and ref:
        try:
            for sub, session in guest_push.bound(open_db, db, chat, session=token):
                if club_security.digest(session) == ref:
                    return sub['endpoint'], session
        except Exception:
            LOG.warning('Reminder device unavailable')
    return None


def _check(body, today):
    plan, channel = body.get('plan'), body.get('channel')
    days, holiday = body.get('days'), body.get('date')
    if (body.get('requested') is not True or channel not in ('app', 'push')
            or ('days' in body) != (plan == 'days') or ('date' in body) != (plan == 'holiday')):
        raise ValueError
    when = cal.due_date(plan, days, holiday, None)
    if when and not today.isoformat() < when <= (today + timedelta(days=366)).isoformat():
        raise ValueError
    return plan, days, holiday, channel


async def handle(request, body, ident, db, yc, open_db, respond, now_fn):
    def fail(error, message, status=400):
        return respond(dict(ok=False, error=error, message=message), status=status)
    op = body.get('op')
    cid, chat, token = ident.get('client_id'), ident.get('chat_id'), ident.get('session_token')
    if (request.method != 'POST' or ident.get('role') != 'guest' or not cid or
            body.get('audience') != 'guest' or not guest_push.live(db, token, chat, cid)):
        return fail('guest_required', 'Откройте свой профиль гостя.', 403)
    if (op not in ('get', 'save', 'disable', 'dismiss') or
            any(k in body for k in ('client_id','chat_id','recipients','text','title','message','phone'))):
        return fail('bad_request', 'Проверьте действие.')
    ref = club_security.digest(token)
    now = now_fn().astimezone(cal.MSK)
    has_push = bool(_device(open_db, db, chat, ref, token))
    if op == 'save':
        if not ident.get('phone_linked') or not ident.get('phone_hash'):
            return fail('phone_required', 'Сначала подтвердите номер телефона.', 403)
        try:
            plan, days, holiday, channel = _check(body, now.date())
        except (TypeError, ValueError):
            return fail('invalid_choice', 'Выберите срок, способ и подтвердите своё решение.')
        if channel == 'push' and not has_push:
            return fail('push_required', 'Подключите уведомления на этом устройстве.', 409)
    if op != 'get':
        with db._db() as c:
            c.execute('BEGIN IMMEDIATE')
            row = _settings(c, cid)
            rev = row['rev'] if row else 0
            if type(body.get('revision')) is not int or body['revision'] != rev:
                return fail('changed', 'Настройки изменились. Откройте их ещё раз.', 409)
            rev += 1
            if op == 'dismiss':
                c.execute("UPDATE haircut_settings SET rev=?,notice_day=NULL,tag=NULL WHERE cid=? AND notice_day IS NOT NULL", (rev, cid))
            elif op == 'disable':
                c.execute("""UPDATE haircut_settings SET rev=?,state='off',wake=NULL,tag=NULL,
                          notice_day=NULL,device=NULL,phone_hash=NULL WHERE cid=?""", (rev, cid))
                if row:
                    c.execute("""INSERT INTO haircut_requests(cid,rev,action,recorded,device)
                              VALUES(?,?,?,?,?)""", (cid, rev, op, now.isoformat(), ref))
            else:
                if (not app_consent._status(c, db, cid)['ready'] or not c.execute(
                        'SELECT 1 FROM clients WHERE id=? AND phone_hash=? AND telegram_chat_id=?',
                        (cid, ident['phone_hash'], chat)).fetchone()):
                    return fail('changed', 'Обновите профиль.', 409)
                c.execute("""INSERT INTO haircut_requests(cid,rev,action,recorded,device,wording,plan,days,holiday,channel)
                          VALUES(?,?,?,?,?,?,?,?,?,?)""",
                          (cid, rev, op, now.isoformat(), ref, REQUEST, plan, days, holiday, channel))
                c.execute("""INSERT OR REPLACE INTO haircut_settings
                          (cid,rev,phone_hash,device,plan,days,holiday,channel,state,wake)
                          VALUES(?,?,?,?,?,?,?,?,'checking',?)""",
                          (cid, rev, ident['phone_hash'], ref, plan, days, holiday, channel, int(now.timestamp())+120))
        if op == 'save':
            # No notification is sent in response to a settings request.
            await _refresh(db, yc, cid, rev, now_fn)
    state = profile(db, cid, now_fn().astimezone(cal.MSK))
    state['hasPush'] = has_push
    return respond(dict(ok=True, haircutReminder=state))


def _active(c, db, row, chat):
    return (row and row['state'] != 'off' and app_consent._status(c, db, row['cid'])['ready']
            and c.execute("""SELECT 1 FROM clients WHERE id=? AND phone_hash=? AND telegram_chat_id=?""",
                          (row['cid'], row['phone_hash'], chat)).fetchone() is not None)


def allowed(db, chat, session, tag, now):
    """Revalidate at the delivery boundary, including a concurrent dismissal/opt-out."""
    with db._db() as c:
        row = c.execute('SELECT * FROM haircut_settings WHERE tag=?', (tag,)).fetchone()
        return bool(row and row['channel'] == 'push' and row['state'] == 'done'
                    and row['notice_day'] == now.date().isoformat() and 10 <= now.hour < 20
                    and row['device'] == club_security.digest(session) and _active(c, db, row, chat))


def _schedule(c, row, calendar, now, dispatch):
    today = now.date().isoformat()
    morning = now.replace(hour=10, minute=0, second=0, microsecond=0)
    next_check = morning if now < morning else morning + timedelta(days=1)
    due, tag = None, None
    if row['holiday'] and row['holiday'] < today:
        state = 'missed'
    elif calendar is None:
        state = 'unavailable'
        if 10 <= now.hour < 20:
            next_check = now + timedelta(minutes=30)
    else:
        due = cal.due_date(row['plan'], row['days'], row['holiday'], calendar['last_date'])
        if calendar['booked']:
            state = 'booked'
        elif not due or due < today or (due == today and now.hour >= 20):
            state = 'missed' if row['holiday'] else 'waiting'
        else:
            state = 'scheduled'
            anchor = 'date:' + due if row['holiday'] else 'cut:' + str(calendar['last_id'])
            if c.execute('SELECT 1 FROM haircut_receipts WHERE cid=? AND (anchor=? OR day=?)',
                         (row['cid'], anchor, due)).fetchone():
                state = 'done'
            elif due > today:
                next_check = datetime.combine(date.fromisoformat(due), morning.timetz())
            elif due == today and 10 <= now.hour < 20:
                if dispatch:
                    c.execute("INSERT INTO haircut_receipts(cid,anchor,day) VALUES(?,?,?)", (row['cid'], anchor, today))
                    tag = 'haircut-' + secrets.token_hex(16)
                    state = 'done'
                else:
                    next_check = now
    if row['holiday']:
        if row['holiday'] < today or (row['holiday'] == today and state in ('done', 'booked', 'missed')):
            next_check = None
        elif row['holiday'] > today:
            next_check = datetime.combine(date.fromisoformat(row['holiday']), morning.timetz())
    c.execute("""UPDATE haircut_settings SET state=?,due=?,wake=?,tag=?,notice_day=? WHERE cid=?""",
              (state, due, int(next_check.timestamp()) if next_check else None, tag, today if tag else None, row['cid']))
    return tag


async def _refresh(db, yc, cid, rev, now_fn, delivery=None):
    with db._db() as c:
        row = _settings(c, cid)
        if not row or row['rev'] != rev or row['state'] == 'off':
            return
        client = db.get_client_by_id(cid) or {}
        chat = client.get('telegram_chat_id')
        if not _active(c, db, row, chat):
            c.execute("UPDATE haircut_settings SET state='off',rev=rev+1,wake=NULL,notice_day=NULL,tag=NULL WHERE cid=? AND rev=?", (cid,rev))
            return
    now = now_fn().astimezone(cal.MSK)
    try:
        calendar = await asyncio.wait_for(asyncio.to_thread(cal.read, yc, client.get('phone'), now), timeout=15 if delivery else 5)
    except (cal.Unavailable, asyncio.TimeoutError):
        calendar = None
    now = now_fn().astimezone(cal.MSK)
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        row = _settings(c, cid)
        if not row or row['rev'] != rev or not _active(c, db, row, chat):
            return
        tag = _schedule(c, row, calendar, now, bool(delivery))
    if tag and row['channel'] == 'push':
        open_db, send = delivery
        device = _device(open_db, db, chat, row['device'])
        if device and allowed(db, chat, device[1], tag, now):
            # At most one attempt. The in-app notice remains if the device disappeared.
            await send(chat, title=TITLE, body=NOTICE, url='/app/?tab=card', tag=tag,
                       only_endpoint=device[0], only_session=device[1], data={'event': EVENT})


async def tick(db, yc, open_db, send, now_fn):
    now = now_fn().astimezone(cal.MSK)
    if not 10 <= now.hour < 20:
        return False
    stamp = int(now.timestamp())
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        due = c.execute("""SELECT cid,rev FROM haircut_settings WHERE wake<=?
                           ORDER BY wake,cid LIMIT 1""", (stamp,)).fetchone()
        if not due:
            return False
        c.execute("UPDATE haircut_settings SET wake=? WHERE cid=?", (stamp+300, due['cid']))
    await _refresh(db, yc, due['cid'], due['rev'], now_fn, (open_db, send))
    return True


def lifetime(db, yc, open_db, send, now_fn):
    async def run():
        while True:
            try:
                pending = await tick(db, yc, open_db, send, now_fn)
            except Exception as exc:
                LOG.warning('Reminder deferred: %s', type(exc).__name__)
                pending = False
            await asyncio.sleep(2 if pending else 60)

    async def manager(app):
        task = asyncio.create_task(run())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
    return manager
