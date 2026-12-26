"""App gift orders. Separate from legacy bot certificates and their single-use code path."""
import asyncio
import base64
import contextlib
import hashlib
import json
import logging
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

import database as db
import pii_crypto as crypto
import yukassa_api as yk

MSK = timezone(timedelta(hours=3))
STAFF = {'gift_list','gift_lookup','gift_visits','gift_charge','gift_redeem_full','gift_confirm','gift_sent','gift_manual','gift_owner_issue'}
PUBLIC = {'gift_view','gift_pdf'}
BUYER = {'gift_options','gift_create','gift_status','gift_retry','gift_mine','gift_resume'}
OFFER_FACE, OFFER_PRICE = 2000, 100
OWNER_FACE = 5000
MAIL = re.compile(r"[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,24}")
LOG = logging.getLogger(__name__)


class Error(Exception):
    def __init__(self, message, status=400):
        self.status = status
        super().__init__(message)


def now():
    return int(time.time())


def stamp(t):
    return datetime.fromtimestamp(t, MSK).strftime('%d.%m.%Y %H:%M') if t else ''


def hashed(s):
    return hashlib.sha256(s.encode()).hexdigest()


def get(sql, args=()):
    with db._db() as con:
        return con.execute(sql, args).fetchone()


def info(r):
    return json.loads(crypto.decrypt(r['details']))


def phone(s):
    if re.fullmatch(r'\+?[\d ()-]+', s):
        d = re.sub(r'\D', '', s)
        if re.fullmatch('[78]?[0-9]{10}', d):
            return '+7' + d[-10:]
    return ''


def field(body, key, limit=140):
    s = body.get(key, '')
    if not isinstance(s, str) or len(s) > limit or any(ord(c) < 32 for c in s.strip().replace('\n',' ')):
        raise Error('Проверьте поля формы.')
    return s.strip()


def req(body):
    rid = field(body,'request_id',100)
    if not re.fullmatch('[a-zA-Z0-9_-]{12,100}',rid):
        raise Error('Повторите действие из приложения.')
    return rid


def install():
    with db._db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS app_gifts(
          oid TEXT PRIMARY KEY, buyer INTEGER NOT NULL, rid TEXT NOT NULL,
          details TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL, code_hash TEXT UNIQUE NOT NULL,
          total INTEGER NOT NULL CHECK(total IN (2000,3000,5000)),
          balance INTEGER NOT NULL CHECK(balance BETWEEN 0 AND total),
          created INTEGER NOT NULL, due INTEGER NOT NULL, issued INTEGER, expires INTEGER,
          pay_id TEXT UNIQUE, checkout TEXT, state TEXT NOT NULL DEFAULT 'pending',
          delivery TEXT NOT NULL DEFAULT 'waiting', attempted INTEGER, sent INTEGER, sender INTEGER,
          next_check INTEGER NOT NULL DEFAULT 0, UNIQUE(buyer,rid));
        CREATE INDEX IF NOT EXISTS app_gifts_due ON app_gifts(state,delivery,due);
        -- One explicit authorization across all logins. Never replenish at startup.
        CREATE TABLE IF NOT EXISTS app_gift_grants(
          slot INTEGER PRIMARY KEY CHECK(slot=1), owner INTEGER NOT NULL,
          created INTEGER NOT NULL, oid TEXT UNIQUE REFERENCES app_gifts(oid),
          issued INTEGER, CHECK((oid IS NULL)=(issued IS NULL)));
        CREATE TABLE IF NOT EXISTS app_gift_charges(
          id INTEGER PRIMARY KEY, oid TEXT NOT NULL REFERENCES app_gifts(oid),
          actor INTEGER NOT NULL, staff_label TEXT, rid TEXT NOT NULL, visit INTEGER NOT NULL UNIQUE,
          rub INTEGER NOT NULL CHECK(rub>0), remaining INTEGER NOT NULL CHECK(remaining>=0),
          created INTEGER NOT NULL, checked INTEGER, checker INTEGER, UNIQUE(actor,rid));
        CREATE INDEX IF NOT EXISTS app_gift_history ON app_gift_charges(oid);
        -- A final redemption has no YCLIENTS visit or reconciliation step.
        CREATE TABLE IF NOT EXISTS app_gift_full_redemptions(
          oid TEXT PRIMARY KEY NOT NULL REFERENCES app_gifts(oid),
          actor INTEGER NOT NULL, staff_label TEXT NOT NULL, rid TEXT NOT NULL,
          rub INTEGER NOT NULL CHECK(rub>0), created INTEGER NOT NULL, UNIQUE(actor,rid));
        """)
        # NULL preserves the original face-value price for all existing orders.
        con.execute('BEGIN IMMEDIATE')
        if 'offer_price' not in {col[1] for col in con.execute('PRAGMA table_info(app_gifts)')}:
            con.execute("""ALTER TABLE app_gifts ADD COLUMN offer_price INTEGER
                           CHECK(offer_price IS NULL OR (total=2000 AND offer_price=100))""")
        # One reservation across all logins and workers. Only a cancellation frees it.
        con.execute("""CREATE UNIQUE INDEX IF NOT EXISTS app_gifts_one_offer ON app_gifts(offer_price)
                       WHERE offer_price IS NOT NULL AND state!='canceled'""")


def offer_owner(ident):
    import master_maya
    return bool(ident.get('role')=='owner' and ident.get('session_token')
                and master_maya.is_stas(ident.get('chat_id')))


def grant_owner_gift(owner_id):
    """Local deployment only. A repeat install must never reset a used entitlement."""
    import master_maya
    if type(owner_id) is not int or not master_maya.is_stas(owner_id):
        raise PermissionError('owner_required')
    with db._db() as con:
        con.execute('BEGIN IMMEDIATE')
        con.execute('INSERT INTO app_gift_grants(slot,owner,created) VALUES(1,?,?) ON CONFLICT(slot) DO NOTHING',
                    (owner_id,now()))
        row=con.execute('SELECT owner,oid FROM app_gift_grants WHERE slot=1').fetchone()
        if row['owner']!=owner_id:
            raise PermissionError('owner_mismatch')
        return row['oid'] is None


def _available(con,buyer):
    return bool(con.execute('SELECT 1 FROM app_gift_grants WHERE slot=1 AND owner=? AND oid IS NULL',
                            (buyer,)).fetchone())


def complimentary_for(ident):
    if offer_owner(ident):
        with db._db() as con:
            if _available(con,ident['chat_id']):
                return dict(amount=OWNER_FACE,price=0)
    return None


def _expires(issued):
    start=datetime.fromtimestamp(issued,MSK).replace(hour=0,minute=0,second=0)
    try:
        end=start.replace(year=start.year+1)
    except ValueError:
        end=start.replace(year=start.year+1,day=28)
    return int((end+timedelta(days=1)).timestamp())


def issue_owner_gift(body,ident):
    # This route is in STAFF for the standard financial unlock at the HTTP boundary.
    if not offer_owner(ident):
        raise Error('Предложение недоступно.',403)
    if (body.get('confirm') is not True or type(body.get('amount')) is not int or body['amount']!=OWNER_FACE
            or type(body.get('expected_price')) is not int or body['expected_price']!=0
            or body.get('kind')!='gift' or body.get('channel')!='share'
            or field(body,'when') or field(body,'contact')):
        raise Error('Подтвердите бесплатный подарок на 5 000 ₽ в магазине.')
    buyer=ident['chat_id']
    rid=req(body)
    details=dict(kind='gift',channel='share',contact='',receipt='',name=field(body,'name',60),
                 greeting=field(body,'greeting',240))
    if not details['name']:
        raise Error('Укажите имя получателя.')
    with db._db() as con:
        con.execute('BEGIN IMMEDIATE')
        grant=con.execute('SELECT oid FROM app_gift_grants WHERE slot=1 AND owner=?',(buyer,)).fetchone()
        if not grant:
            raise Error('Предложение недоступно.',403)
        previous=con.execute('SELECT * FROM app_gifts WHERE buyer=? AND rid=?',(buyer,rid)).fetchone()
        if grant['oid'] is not None:
            if previous and previous['oid']==grant['oid'] and previous['state']=='complimentary':
                saved=info(previous)
                if all(saved.get(k)==v for k,v in details.items()):
                    return dict(order=summary(previous))
            raise Error('Подарок уже оформлен. Откройте «Мои сертификаты».',409)
        if previous:
            raise Error('Заказ изменился. Откройте магазин заново.',409)
        oid='G2-'+secrets.token_hex(12).upper()
        details.update(token=secrets.token_urlsafe(32),code='ME-'+secrets.token_hex(8).upper())
        issued=now()
        con.execute("""INSERT INTO app_gifts(oid,buyer,rid,details,token_hash,code_hash,total,balance,
                       created,due,issued,expires,state,delivery)
                       VALUES(?,?,?,?,?,?,?,?,?,0,?,?,'complimentary','share')""",
                    (oid,buyer,rid,crypto.encrypt(json.dumps(details)),hashed(details['token']),
                     hashed(details['code']),OWNER_FACE,OWNER_FACE,issued,issued,_expires(issued)))
        if con.execute("""UPDATE app_gift_grants SET oid=?,issued=?
                          WHERE slot=1 AND owner=? AND oid IS NULL""",(oid,issued,buyer)).rowcount!=1:
            raise Error('Подарок уже оформлен.',409)
        order=summary(con.execute('SELECT * FROM app_gifts WHERE oid=?',(oid,)).fetchone())
        if not order.get('url') or not order['valid']:
            raise Error('Не удалось проверить ссылку на подарок.',503)
        return dict(order=order)


def reservation(con):
    return con.execute("SELECT * FROM app_gifts WHERE offer_price IS NOT NULL AND state!='canceled'").fetchone()


def abandoned(order):
    # No checkout URL was ever issued to the buyer. Never time out a linked payment.
    return (order and order['state']=='pending' and not order['pay_id']
            and not order['checkout'] and now()-order['created']>3600)


def offer_for(ident):
    if not offer_owner(ident):
        return None
    with db._db() as con:
        order=reservation(con)
    offer=dict(amount=OFFER_FACE,price=OFFER_PRICE)
    if not order or abandoned(order):
        return offer
    if order['buyer']==ident['chat_id'] and order['state']=='pending':
        offer['pending']=summary(order)
        return offer
    return None


def public(r):
    d = info(r)
    return dict(amount=r['total'], balance=r['balance'], code=d['code'], name=d['name'],
                greeting=d['greeting'], issued=stamp(r['issued'])[:10], expires=stamp(r['expires']-1)[:10] if r['expires'] else '',
                expired=now() >= r['expires'])


def link(r):
    return 'https://malesthetic.pro/app/gift.html#' + info(r)['token']


def summary(r, staff=False):
    d = info(r)
    active = r['state'] in ('paid','complimentary')
    due = active and r['due'] <= now()
    valid = due and r['balance']>0 and r['expires']>now()
    status = ('scheduled' if active and not due else r['delivery']) if active else r['state']
    price=0 if r['state']=='complimentary' else r['offer_price'] or r['total']
    out = dict(oid=r['oid'], amount=r['total'], price=price, balance=r['balance'], delivery=status,
               channel=d['channel'], name=d['name'], kind=d['kind'], due=stamp(r['due']),
               issued=stamp(r['issued']), expires=stamp(r['expires']-1)[:10] if r['expires'] else '',valid=valid,
               sent=stamp(r['sent']), expired=active and now()>=r['expires'])
    # Never put a bearer link or a recipient contact in staff reports.
    if valid and not staff and (d['kind']=='self' or status in ('share','manual','failed','draft','uncertain','undelivered')):
        out['url']=link(r)
    if not staff and status=='pending' and r['pay_id'] and r['checkout']:
        out['resumable']=True
    return out


def setup(body, ident):
    amount=body.get('amount')
    if type(amount)!=int or amount not in (2000,3000,5000):
        raise Error('Выберите номинал из списка.')
    kind=field(body,'kind')
    if kind not in ('self','gift'):
        raise Error('Выберите, кому предназначен сертификат.')
    # Do not accept an old form promising automatic or scheduled delivery.
    if field(body,'channel') not in ('','share') or field(body,'contact') or field(body,'when'):
        raise Error('Теперь вы сами отправляете ссылку на подарок. Обновите приложение и откройте магазин заново.')
    name=field(body,'name',60) if kind=='gift' else str(ident.get('display_name') or 'Гость')[:60]
    if not name:
        raise Error('Укажите имя получателя.')
    profile=phone(ident.get('phone') or '') if ident.get('phone_linked') else ''
    receipt=field(body,'receipt') or profile or (ident.get('email') or '')
    if not MAIL.fullmatch(receipt) and not phone(receipt):
        raise Error('Укажите ваш телефон или почту для чека.')
    details=dict(name=name,channel='share',kind=kind,contact='',receipt=receipt,
                 greeting=field(body,'greeting',240) if kind=='gift' else '')
    return amount,0,details


async def create(body,ident):
    buyer=ident['chat_id']
    rid=req(body)
    amount,due,d=setup(body,ident)
    expected=body.get('expected_price',amount)
    eligible=amount==OFFER_FACE and offer_owner(ident)
    owner_present=amount==OWNER_FACE and d['kind']=='gift' and offer_owner(ident)
    if type(expected)!=int or (expected!=amount and not (eligible and expected==OFFER_PRICE)):
        raise Error('Цена недоступна. Откройте магазин заново.',409)
    if not yk.gifts_enabled():
        raise Error('Оплата сертификатов временно недоступна.',503)
    with db._db() as con:
        con.execute('BEGIN IMMEDIATE')
        if owner_present and _available(con,buyer):
            raise Error('Для вас есть бесплатный подарок. Обновите приложение и выберите «Оформить за 0 ₽».',409)
        r=con.execute('SELECT * FROM app_gifts WHERE buyer=? AND rid=?',(buyer,rid)).fetchone()
        if r:
            existing=info(r)
            if (amount,due,expected)!=(r['total'],r['due'],r['offer_price'] or r['total']) or any(existing.get(k)!=v for k,v in d.items()):
                raise Error('Заказ изменился. Откройте магазин заново.',409)
        else:
            price=None
            if eligible:
                offer=reservation(con)
                if abandoned(offer):
                    con.execute("UPDATE app_gifts SET state='canceled' WHERE oid=?",(offer['oid'],))
                    offer=None
                if not offer:
                    price=OFFER_PRICE
                elif offer['state']=='pending':
                    raise Error('Разовый заказ уже создан. Откройте «Мои сертификаты».',409)
            if expected!=(price or amount):
                raise Error('Цена изменилась. Откройте магазин заново и проверьте сумму.',409)
            if con.execute('SELECT count(*) FROM app_gifts WHERE buyer=? AND created>?',(buyer,now()-600)).fetchone()[0]>=8:
                raise Error('Слишком много заказов. Повторите через несколько минут.',429)
            oid='G2-'+secrets.token_hex(12).upper()
            d['token']=secrets.token_urlsafe(32)
            d['code']='ME-'+secrets.token_hex(8).upper()
            con.execute("""INSERT INTO app_gifts(oid,buyer,rid,details,token_hash,code_hash,total,balance,created,due,offer_price)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                        (oid,buyer,rid,crypto.encrypt(json.dumps(d)),hashed(d['token']),hashed(d['code']),amount,0,now(),due,price))
            r=con.execute('SELECT * FROM app_gifts WHERE oid=?',(oid,)).fetchone()
    return await checkout(r)


async def checkout(r):
    oid=r['oid']
    price=r['offer_price'] or r['total']
    if r['state']!='pending':
        raise Error('Проверьте заказ в разделе «Мои сертификаты».',409)
    if r['checkout']:
        return dict(order_id=oid,price=price,confirmation_url=crypto.decrypt(r['checkout']))
    if r['pay_id'] or now()-r['created']>3600:
        raise Error('Требуется проверка платежа. Обратитесь к администратору.',409)
    receipt=info(r)['receipt']
    description='Электронный сертификат · Мужская Эстетика'
    if r['offer_price']:
        description+=' · номинал 2 000 ₽, разовая скидка'
    try:
        payment=await yk.create_payment(amount_rub=price,description=description,
              return_url='https://malesthetic.pro/app/?order_type=cert&order_id='+oid,
              customer_phone=phone(receipt),customer_email=receipt if MAIL.fullmatch(receipt) else '',
              metadata={'gift_id':oid}, idempotence_key='gift-'+oid)
        url=payment['confirmation_url']
        if not payment['id'] or urlsplit(url).scheme!='https' or not urlsplit(url).hostname:
            raise ValueError()
    except Exception:
        raise Error('Не удалось открыть оплату. Повторите попытку с теми же данными.',502)
    with db._db() as con:
        con.execute("""UPDATE app_gifts SET pay_id=?,checkout=?,next_check=?
                       WHERE oid=? AND pay_id IS NULL AND state='pending'""",
                    (payment['id'],crypto.encrypt(url),now()+10,oid))
        saved=con.execute('SELECT pay_id,state FROM app_gifts WHERE oid=?',(oid,)).fetchone()
        if saved['pay_id']!=payment['id'] or saved['state']!='pending':
            raise Error('Проверьте заказ в разделе «Мои сертификаты».',409)
    return dict(order_id=oid,price=price,confirmation_url=url)


async def reconcile(pid,live,bot):
    r=get('SELECT * FROM app_gifts WHERE pay_id=?',(pid,))
    if not r:
        return False
    if not live or live.get('id')!=pid:
        raise Error('Не удалось подтвердить платёж.',502)
    status=live.get('status')
    if status=='succeeded':
        try:
            money=live['amount']
            verified=(live.get('paid') is True and money['currency']=='RUB'
                      and Decimal(money['value'])==(r['offer_price'] or r['total'])
                      and live['metadata']['gift_id']==r['oid'] and not live.get('test'))
        except (KeyError,ValueError,InvalidOperation,TypeError):
            verified=False
        if not verified:
            raise Error('Данные платежа не совпали. Обратитесь к администратору.',409)
        refunded=Decimal(str((live.get('refunded_amount') or {}).get('value','0')))
        with db._db() as con:
            if refunded>0:
                con.execute("UPDATE app_gifts SET state='review' WHERE oid=?",(r['oid'],))
                return True
            issued=now()
            con.execute("""UPDATE app_gifts SET state='paid',delivery='share',issued=?,expires=?,balance=total,checkout=NULL
                           WHERE oid=? AND state='pending'""",(issued,_expires(issued),r['oid']))
    elif status=='canceled':
        with db._db() as con:
            con.execute("UPDATE app_gifts SET state='canceled',checkout=NULL WHERE pay_id=? AND state='pending'",(pid,))
    return True


async def worker(app):
    while True:
        await asyncio.sleep(30)
        try:
            with db._db() as con:
                pending=con.execute("""SELECT pay_id,created FROM app_gifts WHERE state='pending' AND pay_id IS NOT NULL
                                       AND next_check<=? AND created>? ORDER BY next_check LIMIT 12""",(now(),now()-7*86400)).fetchall()
            for pid,created in pending:
                with db._db() as con:
                    con.execute("UPDATE app_gifts SET next_check=? WHERE pay_id=?",(now()+(60 if now()-created<900 else 1800),pid))
                try:
                    await reconcile(pid,await yk.get_payment_status(pid),None)
                except Exception:
                    LOG.warning('Gift status check deferred')
        except Exception:
            LOG.warning('Gift queue unavailable')


async def lifetime(app):
    task=asyncio.create_task(worker(app))
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def gift_pdf(data):
    from pathlib import Path
    from io import BytesIO
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.colors import HexColor
    from cert_pdf import _qr_image, FONT_MONO, FONT_REGULAR
    buf=BytesIO()
    scale=100/25.4*72/900
    c=Canvas(buf,pagesize=(900*scale,540*scale))
    c.setTitle('Мужская Эстетика | Подарочный сертификат')
    for side in ('front','back'):
        path=Path(__file__).with_name('gift-%d-%s.jpg'%(data['amount'],side))
        c.scale(scale,scale)
        c.drawImage(str(path),0,0,900,540)
        c.setFillColor(HexColor('#242424'))
        if side=='back':
            c.drawImage(_qr_image(data['code']),610,148,229,229)
            c.setFont(FONT_MONO,26)
            c.drawString(96,215,data['code'])
            c.setFont(FONT_REGULAR,16)
            c.drawString(96,189,'Выпущен '+data['issued']+'   /   до '+data['expires'])
            c.setFont(FONT_MONO,16)
            c.drawRightString(830,36,'№ '+data['code'][-8:])
        else:
            name=' '.join(data['name'].split()).upper()[:34]
            c.setFont(FONT_MONO,19)
            c.drawString(59,98,name)
        c.showPage()
    c.save()
    return base64.b64encode(buf.getvalue()).decode('ascii')



def visit_data(record):
    if (not record or record.get('deleted') or record.get('is_deleted') or
            str(record.get('attendance'))=='-1' or str(record.get('company_id') or '503759')!='503759'):
        return None
    today=datetime.now(MSK).date().isoformat()
    when=str(record.get('datetime') or record.get('date') or '')
    if when[:10]!=today:
        return None
    try:
        price=int(sum(Decimal(str(s.get('cost') if s.get('cost') is not None else s.get('price',0)))
                      for s in record.get('services') or []))
        if price<=0:
            return None
        return dict(id=int(record['id']),time=when[11:16],price=price,
                    name=str((record.get('client') or {}).get('name') or 'Гость')[:55],
                    master=str((record.get('staff') or {}).get('name') or '')[:55])
    except (TypeError,InvalidOperation,ValueError,KeyError):
        return None


def charge(r,body,ident,visit):
    rub=body.get('rub')
    actor=ident['chat_id']
    rid=req(body)
    if type(rub)!=int or not 0<rub<=visit['price'] or body.get('visit')!=visit['id']:
        raise Error('Сумма должна быть в пределах стоимости услуг визита.')
    with db._db() as con:
        con.execute('BEGIN IMMEDIATE')
        if con.execute('SELECT 1 FROM app_gift_full_redemptions WHERE actor=? AND rid=?',(actor,rid)).fetchone():
            raise Error('Данные запроса уже изменились.',409)
        old=con.execute('SELECT * FROM app_gift_charges WHERE actor=? AND rid=?',(actor,rid)).fetchone()
        if old:
            if (old['oid'],old['visit'],old['rub'])!=(r['oid'],visit['id'],rub):
                raise Error('Данные запроса уже изменились.',409)
            return dict(remaining=old['remaining'],charge_id=old['id'],duplicate=True)
        if con.execute('SELECT 1 FROM app_gift_charges WHERE visit=?',(visit['id'],)).fetchone():
            raise Error('По этому визиту уже было списание. Проверьте журнал.',409)
        if not con.execute("""UPDATE app_gifts SET balance=balance-? WHERE oid=? AND state IN ('paid','complimentary')
                     AND due<=? AND expires>? AND balance>=? AND balance=?""",
                     (rub,r['oid'],now(),now(),rub,body.get('balance'))).rowcount:
            raise Error('Сертификат недоступен или изменился остаток. Повторите проверку.',409)
        remain=con.execute('SELECT balance FROM app_gifts WHERE oid=?',(r['oid'],)).fetchone()[0]
        idx=con.execute("""INSERT INTO app_gift_charges(oid,actor,staff_label,rid,visit,rub,remaining,created)
                      VALUES(?,?,?,?,?,?,?,?)""",(r['oid'],actor,crypto.encrypt(ident.get('display_name') or ident['role']),
                      rid,visit['id'],rub,remain,now())).lastrowid
        return dict(remaining=remain,charge_id=idx,duplicate=False)


def redeem_full(r,body,ident):
    actor=ident['chat_id']
    rid=req(body)
    expected=body.get('balance')
    if 'rub' in body or 'visit' in body or type(expected)!=int or not 0<expected<=r['total']:
        raise Error('Для полного погашения подтвердите весь остаток без визита.')
    with db._db() as con:
        con.execute('BEGIN IMMEDIATE')
        old=con.execute('SELECT oid,rub FROM app_gift_full_redemptions WHERE actor=? AND rid=?',(actor,rid)).fetchone()
        if old:
            if (old['oid'],old['rub'])!=(r['oid'],expected):
                raise Error('Данные запроса уже изменились.',409)
            return dict(kind='full',rub=old['rub'],remaining=0,duplicate=True)
        if con.execute('SELECT 1 FROM app_gift_charges WHERE actor=? AND rid=?',(actor,rid)).fetchone():
            raise Error('Данные запроса уже изменились.',409)
        at=now()
        # Copy the actual balance into the journal under the same write lock.
        inserted=con.execute("""INSERT INTO app_gift_full_redemptions(oid,actor,staff_label,rid,rub,created)
            SELECT oid,?,?,?,balance,? FROM app_gifts
            WHERE oid=? AND state IN ('paid','complimentary') AND due<=? AND expires>? AND balance>0 AND balance=?""",
            (actor,crypto.encrypt(ident.get('display_name') or ident['role']),rid,at,r['oid'],at,at,expected))
        if not inserted.rowcount:
            raise Error('Сертификат недоступен или изменился остаток. Проверьте код заново.',409)
        con.execute('UPDATE app_gifts SET balance=0 WHERE oid=?',(r['oid'],))
        return dict(kind='full',rub=expected,remaining=0,duplicate=False)


def ledger(body):
    page=body.get('page',0)
    if type(page)!=int or not 0<=page<100000:
        raise Error('Проверьте номер страницы.')
    with db._db() as con:
        totals=dict(con.execute("""SELECT count(CASE WHEN state='paid' THEN 1 END) AS sold,
                              count(CASE WHEN state='complimentary' THEN 1 END) AS complimentary,
                              coalesce(sum(CASE WHEN state='paid' THEN coalesce(offer_price,total) ELSE 0 END),0) AS sales,
                              coalesce(sum(balance),0) AS balance
                              FROM app_gifts WHERE state IN ('paid','complimentary')""").fetchone())
        if not totals['complimentary']:
            del totals['complimentary']
        rows=con.execute("""SELECT * FROM app_gifts WHERE state IN ('paid','complimentary','review')
                 ORDER BY issued DESC,oid LIMIT 20 OFFSET ?""",
                 (page*20,)).fetchall()
        history=con.execute("""SELECT id,oid,staff_label,visit,rub,remaining,created,checked,'visit' AS kind
                              FROM app_gift_charges
                            UNION ALL
                              SELECT NULL,oid,staff_label,NULL,rub,0,created,NULL,'full'
                              FROM app_gift_full_redemptions
                            ORDER BY created DESC,kind,id DESC,oid LIMIT 20 OFFSET ?""",
                            (page*20,)).fetchall()
    return dict(totals=dict(totals),page=page,more=max(len(rows),len(history))==20,
                orders=[summary(r,True) for r in rows],
                history=[dict(id=h['id'],kind=h['kind'],visit=h['visit'],rub=h['rub'],balance=h['remaining'],
                         actor=crypto.decrypt(h['staff_label']),created=stamp(h['created']),
                         oid=h['oid'],checked=stamp(h['checked'])) for h in history])


async def handle(mode,body,ident,yc,bot):
    if mode in PUBLIC:
        token=field(body,'token',43)
        row=get("SELECT * FROM app_gifts WHERE token_hash=? AND state IN ('paid','complimentary') AND due<=?",(hashed(token),now()))
        if not row or len(token)!=43:
            raise Error('Сертификат недоступен. Проверьте ссылку.',404)
        data=public(row)
        if mode=='gift_pdf':
            if not data['balance'] or data['expired']:
                raise Error('Сертификат недействителен.',409)
            return dict(pdf=await asyncio.to_thread(gift_pdf,data))
        return dict(gift=data)
    if mode in STAFF and ident['role'] not in ('owner','admin'):
        raise Error('Нет доступа.',403)
    if mode=='gift_options':
        result=dict(ready=yk.gifts_enabled(),delivery='share',offer=offer_for(ident))
        complimentary=complimentary_for(ident)
        if complimentary:result['complimentary']=complimentary
        return result
    if mode=='gift_owner_issue':
        return issue_owner_gift(body,ident)
    if mode=='gift_resume':
        price=body.get('expected_price')
        if type(price)!=int or price not in (OFFER_PRICE,2000,3000,5000) or (price==OFFER_PRICE and not offer_owner(ident)):
            raise Error('Нет доступа к заказу.',403)
        if not yk.gifts_enabled():
            raise Error('Оплата сертификатов временно недоступна.',503)
        oid=field(body,'oid',40)
        def pending():
            return get("""SELECT * FROM app_gifts WHERE oid=? AND buyer=? AND coalesce(offer_price,total)=?
                          AND state='pending' AND (offer_price IS NOT NULL OR pay_id IS NOT NULL)""",
                       (oid,ident['chat_id'],price))
        r=pending()
        if r and r['pay_id']:
            live=await yk.get_payment_status(r['pay_id'])
            await reconcile(r['pay_id'],live,bot)
            if live.get('status')!='pending':
                raise Error('Статус платежа изменился. Откройте «Мои сертификаты».',409)
            r=pending()
        if not r:
            raise Error('Проверьте заказ в разделе «Мои сертификаты».',409)
        return await checkout(r)
    if mode=='gift_create':
        return await create(body,ident)
    if mode=='gift_mine':
        with db._db() as con:
            rows=con.execute("""SELECT * FROM app_gifts WHERE buyer=? AND (state IN ('paid','complimentary','review')
                               OR (state='pending' AND pay_id IS NOT NULL AND created>?)) ORDER BY created DESC LIMIT 80""",
                             (ident['chat_id'],now()-86400)).fetchall()
        return dict(orders=[summary(r) for r in rows])
    if mode in ('gift_status','gift_retry'):
        oid=field(body,'oid',40)
        def order():
            return get("SELECT * FROM app_gifts WHERE oid=? AND buyer=?",(oid,ident['chat_id']))
        r=order()
        if not r:
            raise Error('Заказ не найден.',404)
        if mode=='gift_retry':
            raise Error('Ссылка на сертификат доступна в разделе «Мои» после оплаты.',409)
        elif r['state']=='pending' and r['pay_id']:
            pid=r['pay_id']
            await reconcile(pid,await yk.get_payment_status(pid),None)
        r=order()
        return dict(status=r['state'],is_active=r['state'] in ('paid','complimentary'),order=summary(r),amount=r['total'])
    if mode=='gift_list':
        if ident['role']!='owner':
            raise Error('Итоги доступны руководителю.',403)
        return ledger(body)
    # Compatibility with cached versions of the staff screen.
    if mode=='gift_manual':
        return dict(orders=[])
    if mode=='gift_sent':
        raise Error('Покупатель сам передаёт ссылку на сертификат.',409)
    if mode=='gift_confirm':
        with db._db() as con:
            if not con.execute("""UPDATE app_gift_charges SET checked=?,checker=? WHERE id=? AND checked IS NULL
                                AND (actor=? OR ?='owner')""",(now(),ident['chat_id'],body.get('id'),ident['chat_id'],ident['role'])).rowcount:
                raise Error('Проверьте запись в журнале.',409)
        return {}
    if mode=='gift_visits':
        day=datetime.now(MSK).date().isoformat()
        raw=await asyncio.to_thread(yc.get_company_records,day,day,raise_on_error=True)
        return dict(visits=sorted([v for v in map(visit_data,raw) if v],key=lambda x:x['time']))
    if mode in ('gift_lookup','gift_charge','gift_redeem_full'):
        code=field(body,'code',40).upper()
        r=get("SELECT * FROM app_gifts WHERE code_hash=? AND state IN ('paid','complimentary') AND due<=?",(hashed(code),now()))
        if not r:
            raise Error('Активный сертификат приложения не найден.',404)
        if mode=='gift_lookup':
            return dict(gift=public(r))
        if mode=='gift_charge':
            record_id=body.get('visit')
            if type(record_id)!=int or record_id<=0:
                raise Error('Выберите визит.')
            v=visit_data(await asyncio.to_thread(yc.get_record,record_id))
            if not v or v['id']!=record_id:
                raise Error('Визит отменён, перенесён или недоступен.',409)
        if r['state']=='complimentary':
            if (r['total']!=OWNER_FACE or r['pay_id'] is not None or not get(
                    'SELECT 1 FROM app_gift_grants WHERE slot=1 AND owner=? AND oid=? AND issued=?',
                    (r['buyer'],r['oid'],r['issued']))):
                raise Error('Выпуск подарка не подтверждён.',409)
        else:
            pid=r['pay_id']
            live=await yk.get_payment_status(pid)
            if not live or live.get('status')!='succeeded':
                raise Error('Платёж не подтверждён.',409)
            await reconcile(pid,live,bot)
        if mode=='gift_redeem_full':
            return redeem_full(r,body,ident)
        return charge(r,body,ident,v)
    raise Error('Неизвестное действие.')

