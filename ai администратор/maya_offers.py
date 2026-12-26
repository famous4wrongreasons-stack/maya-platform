"""Guest passes, consent review, service deliveries and private reply routing."""
import asyncio
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timedelta
import club_insights as ci
import database as db
import owner_growth as gr
import pii_crypto as pc

ROUTES={'whatsapp':'whatsapp','telegram':'tdlib'}
HOOK_TYPES={'whatsapp_incoming_msg':'whatsapp','tdlib_incoming_msg':'telegram'}
PD='is_personal_data_processing_allowed'
ADS='is_newsletter_allowed'
BASE='https://api.chatpush.ru/api/v1/'
APP='https://malesthetic.pro/app/?tab=book'
PAGE=10

def install(c):
    c.executescript("""
      CREATE TABLE IF NOT EXISTS maya_pass(
        token TEXT PRIMARY KEY REFERENCES maya_invites(token), digest TEXT UNIQUE NOT NULL,
        code_enc TEXT NOT NULL, actor INTEGER, used INTEGER, visit INTEGER UNIQUE);
      CREATE TABLE IF NOT EXISTS maya_paid(
        token TEXT PRIMARY KEY REFERENCES maya_invites(token), visit INTEGER UNIQUE, amount INTEGER, day TEXT);
      CREATE TABLE IF NOT EXISTS maya_requests(
        id TEXT PRIMARY KEY, token TEXT UNIQUE REFERENCES maya_invites(token), channel TEXT,
        created INTEGER, status TEXT, claimed INTEGER, delivery TEXT UNIQUE, ref TEXT UNIQUE, session_ref TEXT);
      CREATE TABLE IF NOT EXISTS maya_replies(
        id TEXT PRIMARY KEY, token TEXT, channel TEXT, intent TEXT, received INTEGER, text_enc TEXT, reviewed INTEGER);
      CREATE TABLE IF NOT EXISTS maya_stops(
        fingerprint TEXT PRIMARY KEY, channel TEXT, received INTEGER);
      CREATE TABLE IF NOT EXISTS maya_mornings(day TEXT PRIMARY KEY, summary TEXT);
    """)

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def mint(c,token):
    code='MI-'+secrets.token_hex(16).upper()
    c.execute('INSERT INTO maya_pass(token,digest,code_enc) VALUES(?,?,?)',(token,digest(code),pc.encrypt(code)))

def permissions(yc,page=1):
    """Query the active branch. Never turn a CRM flag into a new app consent."""
    if int(yc.company_id)!=ci.BRANCH or type(page)!=int or not 1<=page<=10000: raise gr.Stop()
    def search(fields,p=1):
        result=yc._post(f'company/{ci.BRANCH}/clients/search',dict(page=p,page_size=PAGE,
            fields=['id'],filters=[dict(type=k,state=dict(value=True)) for k in fields]))
        if not isinstance(result,dict) or result.get('error'): raise gr.Stop('YCLIENTS не вернул выборку.')
        return int(result['meta']['total_count']),result['data']
    total=search([])[0]
    pd=search([PD])[0]
    ads,cards=search([ADS],page)
    rows=[]
    for item in cards:
        cid=int(item['id'])
        card=yc.get_client(cid)
        a=(card or {}).get('client_agreements') or {}
        if (not card or card.get('id')!=cid or a.get('client_id')!=cid or
                a.get('salon_id')!=ci.BRANCH or a.get('company_id')!=ci.BRANCH or a.get(ADS) is not True):
            raise gr.Stop('Данные YCLIENTS изменились. Повторите проверку.')
        name,fp,last=ci._contact(card)
        with db._db() as c:
            linked=bool(fp) and c.execute('SELECT count(*) FROM clients WHERE phone_hash=?',(fp,)).fetchone()[0]==1
            stopped=bool(fp and c.execute('SELECT 1 FROM maya_stops WHERE fingerprint=?',(fp,)).fetchone())
        rows.append(dict(id=cid,name=short_name(name),last=last,linked=linked,personal=a.get(PD) is True,stopped=stopped))
    if len(rows)!=max(0,min(PAGE,ads-(page-1)*PAGE)) or len(set(x['id'] for x in rows))!=len(rows):
        raise gr.Stop('YCLIENTS вернул неполную страницу. Повторите проверку.')
    return dict(total=total,personal=pd,ads=ads,rows=rows,page=page,more=ads>page*PAGE)

def short_name(value):
    name=str(value or '').split()
    return name[0][:32] if name and not re.search(r'[\d@]',name[0]) else 'Гость'

def guest_row(c,ident,now):
    if ident.get('role')!='guest' or not ident.get('phone_linked') or not ident.get('session_token'):return
    row=c.execute("""SELECT i.*,p.code_enc,p.digest,p.used,q.status,q.channel,q.id request FROM maya_invites i
        JOIN maya_pass p USING(token) LEFT JOIN maya_requests q USING(token)
        WHERE i.client=? AND i.fingerprint=? AND i.sent IS NOT NULL AND i.slot>=?
        AND coalesce(i.reply,'')!='decline' AND coalesce(i.outcome,'') NOT IN ('unverified','canceled')
        ORDER BY i.sent DESC LIMIT 1""",
        (ident['client_id'],ident['phone_hash'],now.date().isoformat())).fetchone()
    if row:
        if row['record']:return row
        consent=gr.consent._status(c,db,ident['client_id'])
        if (row['outcome']=='closed' and consent['ready'] and consent['ads'] and
                consent['revision']==row['consent_rev']):return row
        if gr.active_offer(c,ident,now,row['token']):return row

def pass_info(ident,now):
    with db._db() as c:
        r=guest_row(c,ident,now)
        if r:return dict(code=pc.decrypt(r['code_enc']),ref=r['digest'][:12].upper(),slot=r['slot'],booked=bool(r['record']),
            used=bool(r['used']),status=r['status'],channel=r['channel'],text=pc.decrypt(r['text_enc']) if not r['record'] else None)

def match(rec,row):
    if not rec or rec.get('error') or not ci.active(rec) or not ci.stamp(rec):return False
    return (ci.number(rec.get('company_id',ci.BRANCH))==ci.BRANCH and gr.customer(rec)==row['crm'] and
        gr.barber(rec)==row['staff'] and ci.stamp(rec).strftime('%Y-%m-%dT%H:%M')==row['slot'] and
        ci.number(rec.get('id'))>0 and (not row['record'] or ci.number(rec.get('id'))==row['record']))

def authorize_card(yc,row):
    if int(yc.company_id)!=ci.BRANCH:raise gr.Stop()
    card=yc.get_client(row['crm'])
    if not card or ci.number(card.get('id'))!=row['crm'] or ci._contact(card)[1]!=row['fingerprint']:
        raise gr.Stop('Данные гостя изменились. Сверьте карточку в YCLIENTS.')
    return card

def scan(yc,ident,body,now):
    if not ident.get('session_token') or ident.get('role') not in ('owner','admin'):raise gr.Stop('Нет доступа.',403)
    code=body.get('code')
    if not isinstance(code,str) or not re.fullmatch('MI-[A-F0-9]{32}',code):raise gr.Stop('Проверьте код приглашения.',400)
    confirm=body.get('mode')=='gift_offer_confirm'
    with db._db() as c:
        row=c.execute("""SELECT i.*,p.used FROM maya_pass p JOIN maya_invites i USING(token)
              WHERE p.digest=? AND i.sent IS NOT NULL""",(digest(code),)).fetchone()
    if not row or row['slot'][:10]<now.date().isoformat() or row['reply']=='decline' or row['outcome'] in ('unverified','canceled'):
        raise gr.Stop('Приглашение недоступно или срок истёк.')
    card=authorize_card(yc,row)
    name,_,last=ci._contact(card)
    records=[yc.get_record(row['record'])] if row['record'] else yc.get_all_client_records(row['crm'],raise_on_error=True)
    matches=[r for r in records if match(r,row)]
    visit=int(matches[0]['id']) if len(matches)==1 else None
    today=row['slot'][:10]==now.date().isoformat()
    used=bool(row['used'])
    if confirm:
        if used or not today or not visit or body.get('confirm') is not True or body.get('visit')!=visit:
            raise gr.Stop('Нужен один совпадающий визит сегодня и неиспользованный код.')
        with db._db() as c:
            c.execute('BEGIN IMMEDIATE')
            recent=c.execute('SELECT * FROM maya_invites WHERE token=?',(row['token'],)).fetchone()
            if (recent['reply']=='decline' or recent['outcome'] in ('unverified','canceled')
                or recent['record'] not in (None,visit)
                or c.execute('SELECT 1 FROM maya_invites WHERE record=? AND token<>?',(visit,row['token'])).fetchone()
                or c.execute('UPDATE maya_pass SET actor=?,used=?,visit=? WHERE token=? AND used IS NULL',
                    (ident['chat_id'],int(now.timestamp()),visit,row['token'])).rowcount!=1):
                raise gr.Stop('Проверьте визит. Повторная отметка невозможна.')
            c.execute('UPDATE maya_invites SET record=? WHERE token=?',(visit,row['token']))
            gr.update_outcome(c,dict(recent,record=visit),matches[0],int(now.timestamp()))
            used=True
    return dict(name=short_name(name),last=last,text=pc.decrypt(row['text_enc']),slot=row['slot'],
        visit=visit,used=used,today=today,can_confirm=bool(today and visit and not used))

def payment(c,row,rec,state,gross):
    if state=='attended' and rec.get('paid_full') in (1,'1') and ci.stamp(rec):
        c.execute('INSERT OR REPLACE INTO maya_paid VALUES(?,?,?,?)',
            (row['token'],row['record'],gross,ci.stamp(rec).date().isoformat()))
    elif state!='attended' or 'paid_full' in rec:
        c.execute('DELETE FROM maya_paid WHERE token=?',(row['token'],))

def stats(c,day=None):
    suffix=' AND substr(i.slot,1,10)=?' if day else ''
    result=c.execute("""SELECT count(DISTINCT CASE WHEN i.outcome='attended' THEN i.crm END) guests,
          count(DISTINCT CASE WHEN i.segment='lost' AND i.outcome='attended' THEN i.crm END) returns,
          count(p.used) scans, count(a.visit) paid, coalesce(sum(a.amount),0) amount,
          coalesce(sum(i.reply='other'),0) other
          FROM maya_invites i LEFT JOIN maya_pass p USING(token) LEFT JOIN maya_paid a USING(token)
          WHERE i.sent IS NOT NULL"""+suffix,(day,) if day else ()).fetchone()
    return dict(result)

def morning(c,now):
    today=now.date().isoformat()
    yesterday=(now.date()-timedelta(days=1)).isoformat()
    ts=int(now.timestamp())
    c.execute("DELETE FROM maya_replies WHERE received<?",(ts-30*86400,))
    c.execute("UPDATE maya_requests SET status='expired' WHERE status='pending' AND created<?",(ts-86400,))
    c.execute("UPDATE maya_requests SET status='unknown' WHERE status='sending' AND claimed<?",(ts-120,))
    if now.hour>=9:
        # Recompute the previous day's numbers on late settlements/cancellations.
        data=stats(c,yesterday)
        data['sent']=c.execute("SELECT count(*) FROM maya_invites WHERE date(sent,'unixepoch','+3 hours')=?",(yesterday,)).fetchone()[0]
        c.execute("INSERT OR REPLACE INTO maya_mornings VALUES(?,?)",(today,json.dumps(data)))
    row=c.execute('SELECT day,summary FROM maya_mornings ORDER BY day DESC LIMIT 1').fetchone()
    return dict(day=row[0],**json.loads(row[1])) if row else None

def request_link(ident,body,now):
    channel=body.get('channel')
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        r=guest_row(c,ident,now)
        if not r or r['used'] or not r['record'] or body.get('code')!=pc.decrypt(r['code_enc']):raise gr.Stop()
        if channel=='cancel' and r['status']=='pending':
            c.execute("UPDATE maya_requests SET status='canceled' WHERE id=?",(r['request'],))
            return
        if r['outcome']!='booked' or gr.slot_time(r['slot'])<=now or channel not in ('telegram','whatsapp') or body.get('confirm') is not True or r['status']:
            raise gr.Stop('Проверьте способ получения. Запрос возможен один раз.')
        if c.execute('SELECT 1 FROM maya_stops WHERE fingerprint=?',(r['fingerprint'],)).fetchone():
            raise gr.Stop('Сообщения отключены. Покажите QR в приложении.')
        c.execute("""INSERT INTO maya_requests(id,token,channel,created,status,ref,session_ref)
            VALUES(?,?,?,?,'pending',?,?)""",(secrets.token_hex(16),r['token'],channel,int(now.timestamp()),
            secrets.token_hex(4).upper(),digest(ident['session_token'])))

def service_text(ref):
    return ('По вашему запросу ссылка на QR к записи в «Мужской Эстетике» — '+APP+
        ' Откройте профиль под своим номером. Для ответа укажите #'+ref+'. Отключить сообщения — СТОП.')

def box(c,owner,now):
    summary=morning(c,now)
    requests=[]
    for r in c.execute("""SELECT q.id,q.ref,q.channel,q.status,i.slot,i.crm FROM maya_requests q
        JOIN maya_invites i USING(token) WHERE i.owner=? AND i.slot>=? AND i.outcome IN ('booked','attended')
        AND q.status NOT IN ('canceled','expired','refused') ORDER BY q.status='pending' DESC,q.created DESC LIMIT 30""",
        (owner,now.date().isoformat())):
        requests.append(dict(r,text=service_text(r['ref'])))
    replies=[dict(id=r['id'],crm=r['crm'],channel=r['channel'],intent=r['intent'],slot=r['slot'],
        text=pc.decrypt(r['text_enc'])) for r in c.execute("""SELECT a.*,i.crm,i.slot FROM maya_replies a
        JOIN maya_invites i ON i.token=a.token
        WHERE i.owner=? AND a.reviewed IS NULL ORDER BY a.received DESC LIMIT 30""",(owner,))]
    return dict(morning=summary,requests=requests,replies=replies,stats=stats(c),
        stops=c.execute('SELECT count(*) FROM maya_stops').fetchone()[0])

async def provider(method,path,payload=None):
    import aiohttp
    import chatpush_status as cp
    headers={'Authorization':'Bearer '+cp._load(),'Accept':'application/json'}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),trust_env=False) as s:
        async with s.request(method,BASE+path,headers=headers,**({'json':payload} if payload else {}),
                allow_redirects=False,ssl=True) as resp:
            if resp.status not in (200,201):return {}
            data=bytearray()
            async for block in resp.content.iter_chunked(8192):
                data.extend(block)
                if len(data)>65536:return {}
            return json.loads(data)

def pending(c,owner,rid,now):
    r=c.execute("""SELECT i.*,q.id request,q.ref,q.channel,q.created requested FROM maya_requests q
        JOIN maya_invites i USING(token) JOIN clients u ON u.id=i.client AND u.phone_hash=i.fingerprint
        JOIN maya_pass p USING(token) WHERE q.id=? AND i.owner=? AND q.status='pending'
        AND i.outcome='booked' AND p.used IS NULL AND NOT EXISTS
        (SELECT 1 FROM maya_stops s WHERE s.fingerprint=i.fingerprint)""",(rid,owner)).fetchone()
    if (not r or r['requested']<=now.timestamp()-86400 or gr.slot_time(r['slot'])<=now
            or not 10<=now.hour<20 or not gr.consent._status(c,db,r['client'])['ready']):
        raise gr.Stop('Проверьте запрос, визит и время. Отправка доступна с 10 до 20 по Москве.')
    return r

async def service(yc,owner,body,clock):
    import chatpush_status as cp
    rid=body.get('id')
    if not isinstance(rid,str) or body.get('confirm') is not True:raise gr.Stop()
    with db._db() as c:
        r=pending(c,owner,rid,clock())
    channel=r['channel']
    if channel!=body.get('channel') or channel not in ROUTES:raise gr.Stop()
    status=await cp.status()
    if status.get(channel)!='connected' or status.get('state')!='checked':raise gr.Stop('Канал недоступен.')
    card=await asyncio.to_thread(authorize_card,yc,r)
    rec=await asyncio.to_thread(yc.get_record,r['record'])
    phone=re.sub(r'\D','',str(card['phone']))
    if len(phone)==10:phone='7'+phone
    if phone.startswith('8'):phone='7'+phone[1:]
    if not re.fullmatch('7[0-9]{10}',phone) or not match(rec,r) or ci.attended(rec):raise gr.Stop()
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        if dict(pending(c,owner,rid,clock()))!=dict(r):raise gr.Stop()
        c.execute("UPDATE maya_requests SET status='sending',claimed=? WHERE id=?",(int(clock().timestamp()),rid))
    status='unknown'
    delivery=None
    try:
        result=await provider('POST','delivery',dict(phone=phone,text=service_text(r['ref']),
            dispatch_routing=[ROUTES[channel]],external_id=rid))
        did=(result.get('delivery') or {}).get('id')
        if did and re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',str(did)):
            delivery=str(did)
            status='accepted'
    except Exception:
        pass # No retry on an ambiguous delivery.
    with db._db() as c:
        c.execute("UPDATE maya_requests SET status=?,delivery=? WHERE id=?",(status,delivery,rid))
    return dict(status=status)

async def refresh(owner,rid):
    with db._db() as c:
        q=c.execute("""SELECT delivery FROM maya_requests JOIN maya_invites USING(token)
            WHERE id=? AND owner=? AND delivery IS NOT NULL""",(rid,owner)).fetchone()
    if not q:raise gr.Stop()
    data=(await provider('GET','delivery/'+q[0])).get('delivery') or {}
    if str(data.get('id'))!=q[0]:raise gr.Stop('Статус не подтверждён.')
    status={2:'delivered',16:'read'}.get(ci.number(data.get('status')))
    if status:
        with db._db() as c:
            c.execute("UPDATE maya_requests SET status=? WHERE id=? AND status!='read'",(status,rid))

def hook_key():
    from config import PII_ENCRYPTION_KEY
    key=PII_ENCRYPTION_KEY
    if not key:raise ValueError()
    return hmac.new(key.encode() if isinstance(key,str) else key,b'maya/chatpush/incoming/v1',hashlib.sha256).hexdigest()

def incoming(ev,now):
    """Accept only private text. Keep explicit opt-outs hashed. No raw payloads or LLM."""
    channel=HOOK_TYPES.get(ev.get('type'))
    if not channel:return
    p=ev['payload']
    m=p['new_message'] if channel=='whatsapp' else p
    if (m.get('direction')!='incoming' or p.get('delivery_id') or m.get('is_group')
        or (channel=='telegram' and m.get('chat_type')!='person')
        or '@g.us' in str(m.get('chat_id',''))):return
    msg=m['message']
    phone=str(m.get('chat_phone' if channel=='whatsapp' else 'sender_phone_number',''))
    if not re.fullmatch(r'\+?\d{10,15}',phone) or not msg.get('id') or not isinstance(msg.get('text'),str):return
    text=msg['text'].strip()
    fp=pc.hash_phone(phone)
    ts=int(now.timestamp())
    at=int(msg.get('timestamp') or 0)
    if at>10**12:at//=1000
    if not text or not fp or not ts-86400<=at<=ts+300:return
    mid=digest(channel+'|'+fp+'|'+str(msg['id']))
    with db._db() as c:
        command=re.sub(r'#[0-9a-fA-F]{8,12}\b','',text).strip()
        if re.fullmatch(r'(стоп|stop|отписаться|отписка|отпишите меня|не пишите(?: мне)?(?: больше)?|не присылайте рекламу)[.! ]*',command,re.I):
            c.execute('BEGIN IMMEDIATE')
            c.execute('INSERT OR IGNORE INTO maya_stops VALUES(?,?,?)',(fp,channel,ts))
            for acct in c.execute("SELECT id FROM clients WHERE phone_hash=?",(fp,)).fetchall():
                gr.consent.withdraw_ads(c,acct[0],"chatpush_stop",mid[:32])
            c.execute("""UPDATE maya_requests SET status='canceled' WHERE status='pending' AND
                token IN (SELECT token FROM maya_invites WHERE fingerprint=?)""",(fp,))
            return
        ref=re.findall(r'#([0-9A-F]{8}|[0-9A-F]{12})\b',text,re.I)
        if len(ref)!=1 or len(text)>800:return
        if len(ref[0])==12:
            # This guest opened a personal chat from the pass. The reference cannot redeem the pass.
            rows=c.execute("""SELECT i.token FROM maya_pass p JOIN maya_invites i USING(token)
                WHERE p.digest LIKE ? AND i.fingerprint=? AND i.sent BETWEEN ? AND ?
                AND coalesce(i.reply,'')!='decline' AND i.slot>=?""",
                (ref[0].lower()+'%',fp,at-3*86400,at+5,now.date().isoformat())).fetchall()
            row=rows[0] if len(rows)==1 else None
        else:
            row=c.execute("""SELECT i.token FROM maya_requests q JOIN maya_invites i USING(token)
                WHERE q.ref=? AND i.fingerprint=? AND q.channel=? AND q.claimed BETWEEN ? AND ?
                AND q.status IN ('accepted','delivered','read')""",
                (ref[0].upper(),fp,channel,at-3*86400,at+5)).fetchone()
        if not row:return
        intent='other' if re.search('перен|другое время|позже',text,re.I) else (
            'decline' if re.search('не надо|не приду|отмен|не сейчас',text,re.I) else
            'booking' if re.search('запиш|запис',text,re.I) else 'review')
        c.execute('INSERT OR IGNORE INTO maya_replies VALUES(?,?,?,?,?,?,NULL)',
            (mid,row['token'],channel,intent,ts,pc.encrypt(text)))

async def hook(request):
    from aiohttp import web
    if not hmac.compare_digest(request.headers.get('X-Maya-Answer','').encode('utf8','replace'),hook_key().encode()):
        return web.Response(status=404)
    try:
        buf=bytearray()
        async for part in request.content.iter_chunked(8192):
            buf.extend(part)
            if len(buf)>65536:return web.Response(status=200)
        await asyncio.to_thread(incoming,json.loads(buf),datetime.now(ci.TZ))
    except (TypeError,ValueError,KeyError,AttributeError,RecursionError,OverflowError):
        pass
    except Exception:
        return web.Response(status=503)
    return web.Response(status=200)
