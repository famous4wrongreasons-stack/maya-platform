"""Guest device bindings. A browser permission never grants marketing consent."""
import contextlib
import json
import re
from datetime import datetime
import app_consent
import club_security

WEB = re.compile(r'https://(?:web\.push\.apple\.com/|fcm\.googleapis\.com/(?:fcm/send|wp)/|(?:[a-z0-9-]+\.)?push\.services\.mozilla\.com/wpush/v[12]/)[A-Za-z0-9_:.=-]{8,4096}')


def web_subscription(sub):
    endpoint = sub.get('endpoint')
    keys = sub.get('keys')
    if not isinstance(endpoint, str) or not WEB.fullmatch(endpoint) or not isinstance(keys, dict):
        raise ValueError
    pair = {}
    for key, n in [('p256dh', 87), ('auth', 22)]:
        value = keys.get(key)
        if not isinstance(value, str) or not re.fullmatch('[a-zA-Z0-9_-]{%d}' % n, value):
            raise ValueError
        pair[key] = value
    return dict(endpoint=endpoint, keys=pair)


def live(db, token, chat, cid=None):
    import config
    if not token or not chat or chat in getattr(config, 'FOUNDER_IDS', []):
        return False
    with db._db() as c:
        match = c.execute("""SELECT u.id FROM clients u JOIN web_sessions s ON
             (s.chat_id=u.telegram_chat_id OR (coalesce(s.chat_id,0)=0 AND
              s.phone_hash=u.phone_hash AND length(s.phone_hash)>0 AND
              (SELECT count(*) FROM clients WHERE phone_hash=s.phone_hash)=1))
             WHERE s.token=? AND s.revoked=0 AND s.expires_at>=?
             AND coalesce(s.staff_id,0)=0 AND u.telegram_chat_id=?
             AND NOT EXISTS(SELECT 1 FROM me_staff_devices WHERE ref=?)
             AND NOT EXISTS(SELECT 1 FROM masters_telegram WHERE telegram_chat_id=u.telegram_chat_id AND is_active=1)
             AND NOT EXISTS(SELECT 1 FROM admins WHERE telegram_user_id=u.telegram_chat_id)
             LIMIT 2""", (token, club_security.stamp(), chat, club_security.digest(token))).fetchall()
        return (len(match)==1 and (cid is None or match[0][0]==cid)
                and app_consent._status(c, db, match[0][0])['ready'])


def remove(open_db, chat, token, endpoint):
    with contextlib.closing(open_db()) as c, c:
        c.execute("""DELETE FROM master_push_subscriptions WHERE staff_id IS NULL AND
                    telegram_chat_id=? AND session_token=? AND endpoint=?""", (chat,token,endpoint))


def bound(open_db, db, chat, endpoint='', session=''):
    with contextlib.closing(open_db()) as c:
        rows = c.execute("""SELECT subscription_json,endpoint,session_token FROM master_push_subscriptions
            WHERE staff_id IS NULL AND telegram_chat_id=? AND length(session_token)>0
            AND (?='' OR endpoint=?) AND (?='' OR session_token=?)""",
            (chat,endpoint,endpoint,session,session)).fetchall()
    for raw, address, token in rows:
        if not live(db, token, chat):
            continue
        try:
            sub = json.loads(raw)
            if not isinstance(sub,dict) or sub.get('endpoint')!=address:
                continue
            if not address.startswith('fcm:'):
                sub = web_subscription(sub)
            else:
                import native_fcm
                if sub != native_fcm.subscription(sub.get('token'),sub.get('binding'),0):
                    continue
            yield sub, token
        except (ValueError, TypeError):
            continue


async def handle(request, body, ident, mode, db, open_db, sender, respond):
    def fail(reason, status=400):
        return respond(dict(ok=False, error=reason), status=status)
    session, chat = ident['session_token'], ident['chat_id']
    if (request.method!='POST' or not open_db or body.get('audience')!='guest'
        or not ident.get('client_id') or not live(db,session,chat,ident['client_id'])):
        return fail('guest_session_required',403)
    if mode in ('native_bind','subscribe'):
        try:
            if mode=='native_bind':
                import native_fcm
                sub = native_fcm.subscription(body.get('fcm_token'),body.get('binding'),0)
            else:
                if not isinstance(body.get('subscription'),dict):
                    raise ValueError
                sub = web_subscription(body['subscription'])
        except ValueError:
            return fail('invalid_subscription')
        endpoint = sub['endpoint']
        with contextlib.closing(open_db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            old = c.execute('SELECT staff_id,telegram_chat_id FROM master_push_subscriptions WHERE endpoint=?',
                            (endpoint,)).fetchone()
            if old and (old[0] is not None or old[1]!=chat):
                return fail('device_in_use',409)
            now = datetime.now().isoformat(timespec='seconds')
            c.execute("""DELETE FROM master_push_subscriptions WHERE staff_id IS NULL
                AND telegram_chat_id=? AND session_token=? AND endpoint<>?""",(chat,session,endpoint))
            c.execute("""INSERT INTO master_push_subscriptions(staff_id,telegram_chat_id,endpoint,
                subscription_json,user_agent,created_at,updated_at,session_token) VALUES(NULL,?,?,?,?,?,?,?)
                ON CONFLICT(endpoint) DO UPDATE SET session_token=excluded.session_token,
                subscription_json=excluded.subscription_json,updated_at=excluded.updated_at""",
                (chat,endpoint,json.dumps(sub),request.headers.get('User-Agent','')[:256],now,now,session))
        return respond(dict(ok=True,subscribed=True))
    if mode not in ('unsubscribe','test','status'):
        return fail('invalid_mode')
    android = body.get('android') is True
    endpoint = str(body.get('endpoint') or '')
    with contextlib.closing(open_db()) as c:
        row = c.execute("""SELECT endpoint FROM master_push_subscriptions WHERE staff_id IS NULL
                        AND telegram_chat_id=? AND session_token=? LIMIT 1""",(chat,session)).fetchone()
    native = bool(row and row[0].startswith('fcm:'))
    active = bool(row and (native if android else (not native and row[0]==endpoint)))
    if mode=='status':
        return respond(dict(ok=True, subscribed=active, devices_count=int(active), native=native and active))
    if mode=='unsubscribe':
        if row:
            remove(open_db,chat,session,row[0])
        return respond(dict(ok=True, subscribed=False))
    if not active or body.get('this_device') is not True:
        return fail('no_active_devices',409)
    if not sender:
        return fail('push_sender_unavailable',503)
    sent = await sender(chat, title='Мужская Эстетика', body='Уведомления на этом устройстве работают.',
                        url='/app/?tab=card', tag='guest-test', data={'event':'push.test'},
                        only_endpoint=row[0], only_session=session)
    return respond(dict(ok=True,sent=sent)) if sent else fail('no_active_devices',409)
