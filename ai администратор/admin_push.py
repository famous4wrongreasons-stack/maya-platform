"""Salon administrators. Operational schedule events only, one binding per session."""
import asyncio
import contextlib
from datetime import datetime
import hashlib
import json
import logging
import time

log = logging.getLogger(__name__)


def binding_id(identity):
    # The shared registry reserves NULL for guests and positive ids for masters.
    # This key is local to the push registry. It is never a YCLIENTS identity.
    if identity['role'] == 'admin':
        sid = int(identity.get('admin_staff_id') or 0)
        return -sid if sid > 0 else None
    return identity['staff_id']


def live(db, token, chat, key):
    import app_consent
    import business_rules
    import club_security as guard
    import pii_crypto
    if not token or not chat or key >= 0 or not guard.live_push(db, token, -key):
        return False
    with db._db() as c:
        row = c.execute("""SELECT u.id, s.email_enc FROM web_sessions s
            JOIN me_staff_devices d ON d.ref=? AND d.actor=? AND d.role='admin' AND d.sid=?
            JOIN clients u ON u.telegram_chat_id=? AND
                (s.chat_id=u.telegram_chat_id OR (coalesce(s.chat_id,0)=0
                 AND s.phone_hash=u.phone_hash AND length(s.phone_hash)>0 AND
                 (SELECT count(*) FROM clients WHERE phone_hash=s.phone_hash)=1))
            WHERE s.token=? AND s.revoked=0 AND coalesce(s.staff_id,0)=0
            AND NOT EXISTS (SELECT 1 FROM masters_telegram
                 WHERE telegram_chat_id=u.telegram_chat_id AND is_active=1)""",
            (guard.digest(token), guard.digest(f'actor/admin/{chat}'), -key, chat, token)).fetchone()
        if not row or not app_consent._status(c, db, row['id'])['ready']:
            return False
    phone = (db.get_client(chat) or {}).get('phone') or ''
    email = (pii_crypto.decrypt(row['email_enc']) or '').strip().lower() if row['email_enc'] else ''
    contact = db.get_salon_admin_contact(phone=phone, email=email)
    if not contact and not (chat > 0 and db.is_admin(chat)):
        return False
    return -key == int((contact or {}).get('yclients_staff_id') or business_rules.ADMIN_STAFF_ID)


async def handle(body, ident, mode, sub, endpoint, db, open_db, sender, respond):
    key, chat, token = binding_id(ident), int(ident['chat_id']), ident['session_token']
    scope = (key, chat, token)
    if not key or not token or not live(db, token, chat, key):
        return respond(dict(ok=False, error='forbidden'), status=403)
    if mode in ('subscribe', 'android_bind', 'native_bind'):
        if mode != 'native_bind':
            import guest_push
            try:
                sub = guest_push.web_subscription(sub)
                if endpoint != sub['endpoint']:
                    raise ValueError()
            except ValueError:
                return respond(dict(ok=False, error='invalid_subscription'), status=400)
        stamp = datetime.now().isoformat(timespec='seconds')
        with contextlib.closing(open_db()) as c, c:
            saved = c.execute("""INSERT INTO master_push_subscriptions
                (staff_id,telegram_chat_id,session_token,endpoint,subscription_json,user_agent,created_at,updated_at)
                VALUES (?,?,?,?,?,'admin',?,?) ON CONFLICT(endpoint) DO UPDATE SET
                session_token=excluded.session_token, subscription_json=excluded.subscription_json,
                updated_at=excluded.updated_at WHERE staff_id=excluded.staff_id
                AND telegram_chat_id=excluded.telegram_chat_id""",
                (*scope, endpoint, json.dumps(sub), stamp, stamp))
            if not saved.rowcount:
                return respond(dict(ok=False, error='device_in_use',
                    message='Сначала отключите уведомления в предыдущем аккаунте.'), status=409)
            c.execute("""DELETE FROM master_push_subscriptions WHERE session_token=? AND endpoint<>?""",
                      (token, endpoint))
        return respond(dict(ok=True, subscribed=True, native=mode=='native_bind'))
    if mode not in ('unsubscribe', 'status', 'test'):
        return respond(dict(ok=False, error='invalid_mode'), status=400)
    with contextlib.closing(open_db()) as c, c:
        if mode == 'unsubscribe':
            c.execute("""DELETE FROM master_push_subscriptions WHERE staff_id=?
                      AND telegram_chat_id=? AND session_token=?""", scope)
            return respond(dict(ok=True, subscribed=False))
        row = c.execute("""SELECT endpoint,subscription_json FROM master_push_subscriptions
                        WHERE staff_id=? AND telegram_chat_id=? AND session_token=?
                        AND (endpoint=? OR ?=1) LIMIT 1""",
                        (*scope, endpoint, int(body.get('android') is True))).fetchone()
        if mode == 'status':
            count = c.execute("""SELECT count(*) FROM master_push_subscriptions
                            WHERE staff_id=? AND telegram_chat_id=?""", scope[:2]).fetchone()[0]
            return respond(dict(ok=True, subscribed=bool(row), devices_count=count,
                                native=bool(row and row['endpoint'].startswith('fcm:'))))
    if not row:
        return respond(dict(ok=False, error='no_active_devices',
                            message='Сначала подключите этот телефон.'), status=409)
    if not sender:
        return respond(dict(ok=False, error='push_sender_unavailable'), status=503)
    sent = await sender([json.loads(row['subscription_json'])], key,
                        title='Мужская Эстетика · Проверка Push',
                        body='Уведомления о записях подключены на этом устройстве.',
                        tag='admin-test', data={'event':'push.test'}, only_endpoint=row['endpoint'])
    return respond(dict(ok=bool(sent), sent=sent), status=200 if sent else 409)


_TITLES = {'record.create':'Новая запись', 'record.update':'Запись изменена',
           'record.transfer':'Смена мастера', 'record.delete':'Запись отменена'}
_recent = {}
_tasks = set()


async def notify(db, open_db, sender, event, rid, staff, raw, signature, now):
    """No customer, phone, note, service or visit identifier in the payload."""
    dt = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    dt = dt.astimezone(now.tzinfo) if dt.tzinfo else dt.replace(tzinfo=now.tzinfo)
    if dt < now.replace(second=0, microsecond=0) or event not in _TITLES:
        return 0
    stamp = time.monotonic()
    digest = hashlib.sha256(str((event, staff, dt, signature)).encode()).digest()
    last, previous = _recent.get(rid, (0, None))
    if previous == digest and stamp-last < 120:
        return 0
    if len(_recent) >= 1024:
        _recent.pop(next(iter(_recent)))
    _recent[rid] = (stamp, digest)
    with contextlib.closing(open_db()) as c:
        rows = c.execute("""SELECT staff_id,telegram_chat_id,subscription_json,session_token,endpoint
                            FROM master_push_subscriptions WHERE staff_id<0""").fetchall()
    sent = 0
    date = dt.date().isoformat()
    for row in rows:
        try:
            key = row['staff_id']
            if not live(db, row['session_token'], row['telegram_chat_id'], key):
                continue
            sub = json.loads(row['subscription_json'])
            if sub.get('endpoint') != row['endpoint']:
                continue
            sent += await sender([sub], key, title=_TITLES[event],
                body=f'График салона · {dt:%d.%m в %H:%M}', url='/app/?tab=schedule&date='+date,
                tag='admin-'+hashlib.sha256(str(rid).encode()).hexdigest()[:16],
                data={'event':event,'date':date})
        except Exception as exc:
            log.warning('Admin notification skipped: %s', type(exc).__name__)
    return sent


def enqueue(*args):
    async def run():
        try:
            await notify(*args)
        except Exception as exc:
            log.warning('Admin notification unavailable: %s', type(exc).__name__)
    task = asyncio.create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
