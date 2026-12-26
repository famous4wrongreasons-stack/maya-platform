"""Private ad measurement. Read-only platform requests. Never export CRM identities."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from contextlib import suppress
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import json
import logging
import re
import time
from urllib.parse import parse_qs, urlsplit

import ad_cabinets as ads
import club_insights as ci
import database as db

log = logging.getLogger(__name__)
DAY = timedelta(days=1)
WINDOW = 28
PAID_NAMES = {'vk': 'VK Реклама', 'direct': 'Яндекс Директ'}
MANUAL_NAMES = {
    '2gis': '2ГИС',
    'yandex_maps': 'Яндекс Карты',
    'sarafan': 'Сарафан',
    'instagram': 'Instagram',
}
NAMES = {**PAID_NAMES, **MANUAL_NAMES}
TARGET = 'https://n532637.yclients.com/company/503759/personal/select-services'
DIRECT = 'https://api.direct.yandex.com/json/v5/'
ID = re.compile('[1-9][0-9]{0,18}')
DAILY_HOUR = 10
REPORT_SCHEMA = 3
ORIGINS = ('app', 'site', 'message', 'manual', 'link')
INQUIRY_WINDOW = 7 * 86400
INQUIRY_RETENTION = 45 * 86400
INQUIRY_REF = re.compile(r'msg\.([1-9][0-9]{0,18})\.([0-9a-f]{32})\.([0-9a-f]{32})')


def require(ok):
    if not ok:
        raise ValueError('incomplete')


def tag(url):
    """A tagged referrer is evidence for the source, not proof of a unique click."""
    if not isinstance(url, str) or len(url)>2048:
        return None
    try:
        u = urlsplit(url)
        # A campaign placed externally may land on the salon's own site. Count
        # it only if YCLIENTS kept the actual tagged landing page in from_url.
        booking = u.netloc=='n532637.yclients.com' and u.path.rstrip('/')==urlsplit(TARGET).path
        site = u.netloc=='malesthetic.pro' and u.path in ('','/')
        if u.scheme!='https' or not (booking or site):
            return None
        q = parse_qs(u.query, keep_blank_values=True, max_num_fields=24)
    except ValueError:
        return None
    if q.get('utm_medium')!=['cpc'] or q.get('utm_campaign')!=['maya_local']:
        return None
    src = q.get('utm_source')
    platform = 'vk' if src==['vk'] else 'direct' if src==['yandex'] else None
    content = q.get('utm_content', [''])
    if not platform or len(content)!=1:
        return None
    if not content[0]:return platform,''
    value=content[0][3:]
    return (platform,value) if content[0].startswith('ad_') and ID.fullmatch(value) else None


def digest(value):
    import config,hmac
    key=config.PII_ENCRYPTION_KEY
    if isinstance(key,str):key=key.encode()
    require(len(key)>=32)
    return hmac.digest(key,('maya/503759/ads/v1/'+value).encode(),'sha256').hex()


def link(source,ad):
    require(isinstance(source,str) and source in PAID_NAMES and isinstance(ad,str) and ID.fullmatch(ad))
    code=source+'.'+ad
    return code+'.'+digest('link/'+code)[:32]


def read_link(ref):
    import hmac
    if not isinstance(ref,str) or not re.fullmatch(r'(vk|direct)\.[1-9][0-9]{0,18}\.[0-9a-f]{32}',ref):
        return None
    src,ad,_=ref.split('.')
    return (src,ad) if hmac.compare_digest(link(src,ad),ref) else None


def _inquiry_ref(ad,nonce,created):
    code='msg.'+ad+'.'+nonce
    # The issue time is part of the signature but stays on the server. An old
    # URL does not revive if a previously purged nonce is registered again.
    return code+'.'+digest('message/'+code+'/'+str(created))[:32]


def register_inquiry(ad,nonce,now):
    """Owner-confirmed VK ad inquiry, with no chat content or contact details."""
    require(isinstance(ad,str) and ID.fullmatch(ad) and
            isinstance(nonce,str) and re.fullmatch('[0-9a-f]{32}',nonce))
    key=digest('inquiry/'+nonce)
    at=int(now.timestamp())
    with db._db() as c:
        c.execute('DELETE FROM maya_ad_inquiries WHERE created<?',(at-INQUIRY_RETENTION,))
        c.execute('INSERT OR IGNORE INTO maya_ad_inquiries(inquiry_key,ad,created) VALUES(?,?,?)',
                  (key,ad,at))
        row=c.execute('SELECT ad,created FROM maya_ad_inquiries WHERE inquiry_key=?',(key,)).fetchone()
        require(row and row[0]==ad and 0<=at-row[1]<INQUIRY_WINDOW)
        return {'ref':_inquiry_ref(ad,nonce,row[1])}


def _claim_inquiry(ref,record_id,day,now):
    import hmac
    match=INQUIRY_REF.fullmatch(ref)
    if not match or not ID.fullmatch(str(record_id)):
        return False
    ad,nonce,_=match.groups()
    key=digest('inquiry/'+nonce)
    booking=digest('booking/'+str(record_id))
    until=str(date.fromisoformat(str(day))+90*DAY)
    with db._db() as c:
        # Both the one-time claim and the immutable booking association commit
        # in one transaction, including when two worker processes race.
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT ad,created,booking_key FROM maya_ad_inquiries WHERE inquiry_key=?',
                      (key,)).fetchone()
        if (not row or row[0]!=ad or not 0<=int(now.timestamp())-row[1]<INQUIRY_WINDOW
                or not hmac.compare_digest(_inquiry_ref(ad,nonce,row[1]),ref)):
            return False
        if row[2] is not None:
            return row[2]==booking
        stored=_origin_ref(booking,'vk',ad,'message')
        if not c.execute('INSERT OR IGNORE INTO maya_ad_bookings VALUES(?,?,?)',
                         (booking,stored,until)).rowcount:
            return False
        c.execute('UPDATE maya_ad_inquiries SET booking_key=? WHERE inquiry_key=?',(booking,key))
        return True


def inquiries(start,end):
    """Cohort by inquiry date in Moscow, including bookings made later."""
    def midnight(day):
        return int(datetime.combine(day,datetime.min.time(),ci.TZ).timestamp())
    with db._db() as c:
        # Read-only preflight on an older database, before install() has run.
        if not c.execute("""SELECT 1 FROM sqlite_master
                            WHERE type='table' AND name='maya_ad_inquiries'""").fetchone():
            return dict(total=0,booked=0,ads=[])
        rows=c.execute('''SELECT ad, COUNT(*), COUNT(booking_key) FROM maya_ad_inquiries
                           WHERE created>=? AND created<? GROUP BY ad ORDER BY COUNT(*) DESC,ad''',
                       (midnight(start),midnight(end+DAY))).fetchall()
    return dict(total=sum(r[1] for r in rows),booked=sum(r[2] for r in rows),
                ads=[dict(id=ad,total=total,booked=booked) for ad,total,booked in rows])


def remember(ref,record_id,day,*,now=None):
    # Called only for a new guest booking, after YCLIENTS has committed it.
    try:
        if isinstance(ref,str) and ref.startswith('msg.'):
            return _claim_inquiry(ref,record_id,day,now or datetime.now(ci.TZ))
        evidence=read_link(ref)
        if evidence:
            return remember_source(evidence[0],record_id,day,evidence[1],'app')
    except Exception as e:
        log.warning('Ad reference unavailable (%s)',type(e).__name__)
    return False


def _valid_source(source,ad,via):
    return (isinstance(source,str) and source in NAMES and isinstance(ad,str)
            and (not ad or ID.fullmatch(ad)) and via in ('app','site','manual','message')
            and (source in PAID_NAMES or (via=='manual' and not ad))
            and (via!='message' or (source=='vk' and bool(ad)))
            and (via!='app' or bool(ad)))


def _origin_ref(key,source,ad,via):
    code='.'.join((via,source,ad))
    return code+'.'+digest('origin/'+key+'/'+code)[:32]


def _evidence(key,ref):
    """Read legacy signed app links or private, booking-bound evidence."""
    import hmac
    legacy=read_link(ref)
    if legacy:
        return (*legacy,'app')
    if not isinstance(ref,str) or ref.count('.')!=3:
        return None
    via,source,ad,signature=ref.split('.')
    if (_valid_source(source,ad,via) and re.fullmatch('[0-9a-f]{32}',signature)
            and hmac.compare_digest(_origin_ref(key,source,ad,via),ref)):
        return source,ad,via
    return None


def remember_source(source,record_id,day,ad='',via='manual'):
    """Internal only. Called after a confirmed booking, never on an ad click.

    Store no URL, click ID or guest identifier. Replaying a booking cannot
    replace earlier evidence or upgrade a manual declaration to an app link.
    """
    try:
        if not _valid_source(source,ad,via) or not ID.fullmatch(str(record_id)):
            return False
        key=digest('booking/'+str(record_id))
        ref=_origin_ref(key,source,ad,via)
        until=str(date.fromisoformat(str(day))+90*DAY)
        with db._db() as c:
            c.execute('INSERT OR IGNORE INTO maya_ad_bookings VALUES(?,?,?)',(key,ref,until))
            row=c.execute('SELECT ref FROM maya_ad_bookings WHERE booking_key=?',(key,)).fetchone()
            return bool(row and _evidence(key,row[0])==(source,ad,via))
    except Exception as e:
        log.warning('Ad reference unavailable (%s)',type(e).__name__)
        return False


def booking_refs(today,*,history=False):
    """Short-lived lookup by default. History is matched only to real YCLIENTS visits."""
    sql='SELECT booking_key,ref FROM maya_ad_bookings'
    if not history:
        sql+=' WHERE expires>=?'
    with db._db() as c:
        rows=c.execute(sql,() if history else (str(today),)).fetchall()
    result={}
    for key,ref in rows:
        evidence=_evidence(key,ref)
        if evidence:
            result[key]=evidence if history else evidence[:2]
    return result


def amount(raw):
    n = Decimal(str(raw))
    require(n.is_finite() and 0 <= n < 10**10)
    return int((n*100).quantize(Decimal(1),rounding=ROUND_HALF_UP))


def add(rows, ad, stamp, clicks, money, start, end):
    ad = str(ad)
    key = (ad, date.fromisoformat(stamp))
    require(ID.fullmatch(ad) and start<=key[1]<=end and key not in rows)
    require(re.fullmatch('[0-9]{1,12}',str(clicks)))
    rows[key] = int(clicks),amount(money)


def vk_stats(token, start, end):
    def get(path, **params):
        return ads.http('GET',ads.VK+path+'.json',token,params=params)
    profile = ads.http('GET','https://ads.vk.ru/api/v3/user.json',token,params={'fields':'currency'})
    ads.require(profile.get('currency')=='RUB','currency')
    ids=set()
    total=None
    for _ in range(10):
        page=get('banners',fields='id',limit=100,offset=len(ids),_status__in='active,blocked,deleted')
        if total is None:
            total=page['count']
        require(type(total) is int and total==page['count'] and 0<=total<=1000)
        for row in page['items']:
            ad=str(row['id'])
            require(ID.fullmatch(ad) and ad not in ids)
            ids.add(ad)
        if len(ids)==total:
            break
        require(page['items'])
    require(len(ids)==total)
    rows={}
    ordered=sorted(ids)
    for offset in range(0,len(ids),40):
        batch=ordered[offset:offset+40]
        result=get('statistics/banners/day',id=','.join(batch),date_from=str(start),date_to=str(end),
                   metrics='base',attribution='impression')
        seen=set()
        for item in result['items']:
            ad=str(item['id'])
            require(ad in batch and ad not in seen)
            seen.add(ad)
            for row in item['rows']:
                add(rows,ad,row['date'],row['base']['clicks'],row['base']['spent'],start,end)
            base=item['total']['base']
            pairs=[r for k,r in rows.items() if k[0]==ad]
            require(sum(x[0] for x in pairs)==int(base['clicks']) and
                    abs(sum(x[1] for x in pairs)-amount(base['spent']))<=len(pairs))
        require(seen==set(batch))
    return rows


def direct_stats(token,start,end):
    import requests
    clients=ads.http('POST',DIRECT+'clients',token,json={'method':'get','params':{'FieldNames':['Currency']}})
    currencies=clients['result']['Clients']
    ads.require(len(currencies)==1 and currencies[0]['Currency']=='RUB','currency')
    fields=['Date','AdId','Clicks','Cost']
    params={'SelectionCriteria':{'DateFrom':str(start),'DateTo':str(end)},'FieldNames':fields,
            'ReportName':f'MAYA-{start}-{end}','ReportType':'AD_PERFORMANCE_REPORT',
            'DateRangeType':'CUSTOM_DATE','Format':'TSV','IncludeVAT':'YES','IncludeDiscount':'NO'}
    headers={'Authorization':'Bearer '+token,'Accept-Language':'ru','processingMode':'auto',
             'skipReportHeader':'true','skipReportSummary':'true','returnMoneyInMicros':'false'}
    with requests.Session() as session:
        session.trust_env=False
        with session.post(DIRECT+'reports',headers=headers,json={'params':params},timeout=(3,12),
                          allow_redirects=False,stream=True) as res:
            if res.status_code!=200:
                raise ads.Failure({201:'pending',202:'pending',401:'rejected',403:'forbidden',429:'limited'}.get(res.status_code,'unavailable'))
            buf=bytearray()
            for part in res.iter_content(16384):
                buf.extend(part)
                require(len(buf)<=2_000_000)
    lines=buf.decode('utf-8-sig').splitlines()
    require(lines and lines[0].split('\t')==fields)
    rows={}
    for line in lines[1:]:
        stamp,ad,clicks,cost=line.split('\t')
        add(rows,ad,stamp,clicks,cost,start,end)
    return rows


def platform(source,start,end):
    try:
        data=ads.load(source)
        with ads._lock:
            token=ads.get_token(source,data)
        return 'ok',(vk_stats if source=='vk' else direct_stats)(token,start,end)
    except ads.Failure as e:
        return e.args[0],{}
    except Exception as e:
        log.warning('Ad statistics %s %s',source,type(e).__name__)
        return 'unavailable',{}


def paid_value(record):
    if record.get('paid_full') not in (1,'1'):
        return None
    services=ci.real_services(record)
    if not services or any(s.get('cost') is None for s in services):
        return None
    try:
        return sum(amount(s['cost']) for s in services)
    except (ArithmeticError,ValueError):
        return None


def _label(rid,tagged,refs):
    ref=refs.get(digest('booking/'+str(rid))) if refs else None
    if not ref:
        return (tagged,'link') if tagged else (None,None)
    source,ad=ref[:2]
    via=ref[2] if len(ref)==3 else 'app'
    if tagged:
        # A conflicting provider or ad number is ambiguous. Never let an
        # inferred fallback overwrite an explicit tag from another provider.
        if tagged[0]!=source or (ad and tagged[1] and tagged[1]!=ad):
            return None,None
        ad=ad or tagged[1]
    return (source,ad),via


def collect(directory, records, end, refs=None, *, archive_before=None):
    """Build one acquisition per known guest. Same-day services aren't a return."""
    contacts=directory.data['contacts']
    first={}
    lookup={}
    for key,guest in directory.people.items():
        for rid,_,_,stamp,*_ in guest['past']:
            lookup[rid]=key
            day=date.fromisoformat(stamp[:10])
            first[key]=min(first.get(key,day),day)
    booked=[]
    daily=defaultdict(list)
    seen=set()

    def attend(rid,guest,day,label,via,paid):
        if lookup.get(rid)!=guest or guest not in first:
            guest=None
        who=('guest',guest) if guest is not None else ('unlinked',rid)
        daily[who,day].append((label,via,paid))

    for r in records:
        rid=ci.number(r.get('id'))
        require(rid>0 and rid not in seen)
        seen.add(rid)
        if not ci.active(r) or not ci.real_services(r):
            continue
        stamp=ci.stamp(r)
        require(stamp)
        day=stamp.date()
        if day>end:
            continue
        cid=ci.number((r.get('client') or {}).get('id') or r.get('client_id'))
        guest=ci._group_key(cid,contacts[str(cid)]) if cid and str(cid) in contacts else None
        label,via=_label(rid,tag(r.get('from_url')),refs)
        booked.append((day,label,via))
        if ci.attended(r):
            attend(rid,guest,day,label,via,paid_value(r))

    if archive_before is not None:
        receipts=directory.data.get('receipts',{})
        for rid,_,_,stamp,done,*_ in directory.data['events']:
            # Live pages take precedence for moved, deleted or corrected rows.
            if rid in seen or not done or stamp[:10]>=archive_before.isoformat():
                continue
            day=date.fromisoformat(stamp[:10])
            if day>end:
                continue
            paid,tagged=receipts.get(str(rid),(None,None))
            label,via=_label(rid,tuple(tagged) if tagged else None,refs)
            attend(rid,lookup.get(rid),day,label,via,paid)

    visits=[]
    sources={}
    for (who,day),items in sorted(daily.items(),key=lambda v:v[0][1]):
        known=who[0]=='guest'
        labels={r[0] for r in items}
        label=next(iter(labels)) if len(labels)==1 else None
        # Mixed-origin same-day services may have one consistent provider and
        # ad. Count the day once, conservatively marking manual evidence first.
        origins=[r[1] for r in items]
        via=('manual' if 'manual' in origins else origins[0]) if label else None
        full=all(r[2] is not None for r in items)
        sales=sum(r[2] for r in items if r[2] is not None)
        new=known and day==first[who[1]]
        if new and full and sales and label:
            sources[who]=label
        acquired=sources.get(who)
        visits.append((day,who,known,label,new,acquired,full,sales,via,origins))
    return booked,visits


def _origins():
    return {via:dict(bookings=0,paid=0,sales=0) for via in ORIGINS}


def _keys(label):
    if label:
        yield (label[0],None)
        if label[1]:yield label


def lifetime(prepared,end,complete):
    """All paid days of customers with a known, first-ever paid arrival.

    This is distinct from current-period link revenue. A later click from a
    different channel doesn't move the customer or duplicate lifetime sales.
    """
    def empty():
        return dict(new=0,firstSales=0,repeaters=0,returns=0,returnSales=0,sales=0,
                    unknown=0,byOrigin=_origins())
    buckets=defaultdict(empty)
    summary=empty()
    unmarked=unlinked=missing=0
    repeaters=set()
    start=None
    for day,who,known,label,new,acquired,full,sales,via,origins in prepared[1]:
        if start is None:start=day
        if not known:unlinked+=1
        if not full:missing+=1
        if new and full and sales and not label:unmarked+=1
        source=acquired or (label if new else None)
        if not source:continue
        groups=[summary]+[buckets[k] for k in _keys(source)]
        if not full:
            for b in groups:b['unknown']+=1
            continue
        if not sales:continue
        for b in groups:
            b['sales']+=sales
            if new:
                b['new']+=1
                b['firstSales']+=sales
                for origin in origins:b['byOrigin'][origin]['bookings']+=1
                b['byOrigin'][via]['paid']+=1
                b['byOrigin'][via]['sales']+=sales
            else:
                b['returns']+=1
                b['returnSales']+=sales
                if who not in repeaters:b['repeaters']+=1
        if not new:repeaters.add(who)
    channels=[]
    for src in NAMES:
        b_src=buckets.get((src,None))
        if src in MANUAL_NAMES and not (b_src and (b_src['new'] or b_src['sales'] or b_src['unknown'] or b_src['returns'])):
            continue
        ads_data=[dict(b,id=ad) for (key,ad),b in buckets.items() if key==src and ad]
        ads_data.sort(key=lambda b:(-b['sales'],b['id']))
        channels.append(dict(buckets[src,None],source=src,ads=ads_data))
    return dict(start=str(start) if start else None,end=str(end),summary=summary,
                channels=channels,partial=not complete,unmarked=unmarked,unlinked=unlinked,missing=missing)


def measure(prepared,stats,start,end):
    """Visit-date accounting. Count first visits and spend in the same calendar window."""
    booked,visits=prepared
    def empty():
        return dict(bookings=0,attended=0,unknown=0,paid=0,sales=0,new=0,returns=0,returnSales=0,repeaters=0,
                    clicks=0,spend=0,firstSales=0,byOrigin=_origins())
    buckets=defaultdict(empty)
    seen=set()
    by_origin=_origins()
    by_day={str(start+i*DAY):0 for i in range((end-start).days+1)}
    complete=all(stats[src][0]=='ok' for src in PAID_NAMES)
    ad_days={day:dict(day=day,sales=None,spend=0 if complete else None) for day in by_day}
    overall=dict(sales=0,unknown=0,unlinked=0,unmarked=0,paid=0,bookings=0,tagged=0,linked=0)
    for day,label,via in booked:
        if start<=day<=end:
            overall['bookings']+=1
            overall['tagged']+=int(bool(label))
            overall['linked']+=int(via in ('app','site'))
            if label:
                by_origin[via]['bookings']+=1
                ad_days[str(day)]['sales']=0
            for k in _keys(label):
                buckets[k]['bookings']+=1
                buckets[k]['byOrigin'][via]['bookings']+=1
    for day,who,known,label,new,acquired,full,sales,via,_ in visits:
        if not start<=day<=end:continue
        overall['sales']+=sales
        by_day[str(day)]+=sales
        overall['unknown']+=int(not full)
        overall['unlinked']+=int(not known)
        overall['unmarked']+=int(not label)
        for k in _keys(label):
            buckets[k]['attended']+=1
            buckets[k]['unknown']+=int(not full)
        if not full or sales<=0:continue
        overall['paid']+=1
        if label:
            ad_days[str(day)]['sales']+=sales
            by_origin[via]['paid']+=1
            by_origin[via]['sales']+=sales
        for k in _keys(label):
            b=buckets[k]
            b['byOrigin'][via]['paid']+=1
            b['byOrigin'][via]['sales']+=sales
            b['paid']+=1
            b['sales']+=sales
            if new:
                b['new']+=1
                b['firstSales']+=sales
        if acquired and not new:
            for k in _keys(acquired):
                b=buckets[k]
                b['returns']+=1
                b['returnSales']+=sales
                if (k,who) not in seen:
                    b['repeaters']+=1
                    seen.add((k,who))
    channels=[]
    paid_channels=[]
    for src in PAID_NAMES:
        state,rows=stats[src]
        for (ad,day),(clicks,cost) in rows.items():
            if start<=day<=end and (clicks or cost):
                if complete:ad_days[str(day)]['spend']+=cost
                for k in _keys((src,ad)):
                    buckets[k]['clicks']+=clicks
                    buckets[k]['spend']+=cost
        def finish(key):
            b=buckets[key]
            if state!='ok':
                b['spend']=b['clicks']=None
            spend=b['spend']
            b['cac']=round(spend/b['new']) if spend and b['new'] else None
            b['balance']=b['sales']-spend if spend is not None and b['paid'] else None
            b['roas']=round(100*b['sales']/spend,1) if spend and b['paid'] else None
            return dict(b,id=key[1])
        channel=finish((src,None))
        ads_data=[finish(k) for k in tuple(buckets) if k[0]==src and k[1]]
        ads_data.sort(key=lambda b:-(b['spend'] or 0))
        entry=dict(channel,source=src,state=state,ads=ads_data)
        channels.append(entry)
        paid_channels.append(entry)
    for src in MANUAL_NAMES:
        b_src=buckets.get((src,None))
        if not (b_src and (b_src['bookings'] or b_src['attended'] or b_src['paid'] or b_src['returns'])):
            continue
        manual_entry=dict(b_src,id=None,source=src,state='manual',ads=[],
                          spend=None,clicks=None,cac=None,balance=None,roas=None)
        channels.append(manual_entry)
    # Only attributed paid-cabinet visits count towards the paid advertising ROAS headline.
    # A provider outage doesn't erase YCLIENTS evidence or turn unreported costs into zero.
    summary={field:sum(c[field] for c in paid_channels) for field in (
        'bookings','attended','unknown','paid','new','sales','repeaters','returns','returnSales')}
    if not summary['bookings']:summary['sales']=None
    for field in ('spend','clicks'):
        summary[field]=sum(c[field] for c in paid_channels) if complete else None
    spend=summary['spend']
    # Don't combine known revenues with an untracked second paid channel.
    measured=complete and summary['paid'] and all(not c['spend'] or c['paid'] for c in paid_channels)
    summary['balance']=summary['sales']-spend if measured else None
    summary['cac']=round(spend/summary['new']) if measured and spend and summary['new'] else None
    summary['roas']=round(100*summary['sales']/spend,1) if measured and spend else None
    return dict(start=str(start),end=str(end),overall=overall,channels=channels,series=list(by_day.values()),
                summary=summary,byOrigin=by_origin,adSeries=list(ad_days.values()))


def capacity(yc,d):
    import owner_growth
    windows,missing=owner_growth.windows(yc,d)
    people={}
    for w in windows:
        if w['minutes']<60:continue
        p=people.setdefault(w['staff'],dict(master=w['master'],hours=0,first=w['day'],time=w['start']))
        p['hours']+=w['minutes']//60
    return dict(people=sorted(people.values(),key=lambda p:-p['hours']),missing=missing)


def advice(period,room):
    """Internal comparison, not a profit threshold. Never change a campaign here."""
    moves=[]
    for c in period['channels']:
        if c['state']!='ok': continue
        for a in c['ads']:
            if not a['spend']:
                a['signal']='no_cost'
            elif not a['bookings']:
                a['signal']='check_link'
            elif not a['new']:
                a['signal']='no_new'
            elif a['new']<5 or a['clicks']<30:
                a['signal']='sample'
            elif a['firstSales']<a['spend']:
                a['signal']='high_cost'
            else:
                a['signal']='measure'
        eligible=[a for a in c['ads'] if a['signal'] in ('measure','high_cost')]
        if len(eligible)<2 or not room['people'] or room['missing']:continue
        if any(sum(x[k] for x in c['ads'])!=c[k] for k in ('bookings','spend')):continue
        cheap=min(eligible,key=lambda a:a['cac'])
        dear=max(eligible,key=lambda a:a['cac'])
        if not cheap['cac'] or dear['cac']<cheap['cac']*1.5 or cheap['firstSales']<=cheap['spend']:continue
        dear['signal']='expensive'
        moves.append(dict(source=c['source'],donor=dear['id'],recipient=cheap['id'],
                          old=dear['cac'],target=cheap['cac'],test=dear['spend']//10))
    return moves


def compute(yc,d,now,refs=None):
    end=now.date()-DAY
    start=end-DAY*(WINDOW-1)
    require(d.day==now.date() and 0<=now.timestamp()-d.data['updated']<900)
    require(0<=now.timestamp()-d.data['full']<2*86400)
    # Recent bookings also include not-yet-attended rows. The encrypted full
    # snapshot supplies older completed receipts without another history pull.
    cutoff=end-89*DAY
    records=ci._pages(yc,str(cutoff),str(end))
    refs=booking_refs(now.date(),history=True) if refs is None else refs
    data=collect(d,records,end,refs,archive_before=cutoff)
    history=lifetime(data,end,d.data.get('receipt_scan',False))
    stats={src:platform(src,start,end) for src in PAID_NAMES}
    yesterday=measure(data,stats,end,end)
    period=measure(data,stats,start,end)
    yesterday['inquiries']=inquiries(end,end)
    period['inquiries']=inquiries(start,end)
    try:
        room=capacity(yc,d)
    except Exception:
        room={'people':[],'missing':1}
    moves=advice(period,room)
    return dict(schema=REPORT_SCHEMA,asof=now.strftime('%d.%m %H:%M'),yesterday=yesterday,
                period=period,lifetime=history,room=room,moves=moves)


def install(c):
    c.execute("""CREATE TABLE IF NOT EXISTS maya_ad_inquiries(
        inquiry_key TEXT PRIMARY KEY, ad TEXT NOT NULL, created INTEGER NOT NULL,
        booking_key TEXT UNIQUE)""")
    c.execute("""CREATE TABLE IF NOT EXISTS maya_ad_bookings(
        booking_key TEXT PRIMARY KEY, ref TEXT NOT NULL, expires TEXT NOT NULL)""")
    c.execute('''CREATE TABLE IF NOT EXISTS maya_ad_days(
        day TEXT PRIMARY KEY, generated INTEGER NOT NULL, summary TEXT NOT NULL,
        notified INTEGER)''')


def save(report,now,directory=None):
    import pii_crypto
    encoded=pii_crypto.encrypt(json.dumps(report,ensure_ascii=False,separators=(',',':')))
    require(encoded)
    # Keep the proof of a first visit for the lifetime of the matching CRM
    # appointment. Expired cancellations are pruned only after a complete sync.
    stale=[]
    if directory and directory.data.get('receipt_scan'):
        with db._db() as c:
            stale={k for k, in c.execute('SELECT booking_key FROM maya_ad_bookings WHERE expires<?',
                                         (str(now.date()),))}
        if stale:
            for rid,_,_,stamp,done,*_ in directory.data['events']:
                if done or stamp[:10]>=str(now.date()):
                    stale.discard(digest('booking/'+str(rid)))
                if not stale:break
    with db._db() as c:
        c.execute('''INSERT INTO maya_ad_days(day,generated,summary) VALUES(?,?,?)
            ON CONFLICT(day) DO UPDATE SET generated=excluded.generated,summary=excluded.summary
            WHERE excluded.generated>=maya_ad_days.generated''',
            (report['yesterday']['end'],int(now.timestamp()),encoded))
        if stale:
            c.executemany('DELETE FROM maya_ad_bookings WHERE booking_key=? AND expires<?',
                          ((k,str(now.date())) for k in stale))
        c.execute('DELETE FROM maya_ad_inquiries WHERE created<?',(int(now.timestamp())-INQUIRY_RETENTION,))
        c.execute('DELETE FROM maya_ad_days WHERE day<?',(str(now.date()-DAY*90),))


def last(now):
    import pii_crypto
    with db._db() as c:
        row=c.execute('SELECT generated,summary FROM maya_ad_days WHERE day=?',(str(now.date()-DAY),)).fetchone()
    if row is None:return None,None
    report=json.loads(pii_crypto.decrypt(row[1]))
    # Never reuse a legacy all-salon series as an advertising chart.
    if report.get('schema')!=REPORT_SCHEMA:return None,None
    return row[0],report


_jobs={}
async def refresh(index,now):
    d=await index.get(now,require_receipts=True)
    result=await asyncio.to_thread(compute,index.yc,d,now)
    await asyncio.to_thread(save,result,now,d)
    return result


async def result(index,now):
    # Don't duplicate external calls for two devices. Let long reads finish outside HTTP timeouts.
    day=now.date()
    for key in list(_jobs):
        if key!=day and _jobs[key].done():_jobs.pop(key)
    stamp,report=await asyncio.to_thread(last,now)
    # Refresh after the morning cutoff even if the owner opened the report at 09:59.
    cutoff=now.replace(hour=DAILY_HOUR,minute=0,second=0,microsecond=0).timestamp()
    if report and 0<=now.timestamp()-stamp<900 and not stamp<cutoff<=now.timestamp() and (now.timestamp()-stamp<95 or not any(c['state']=='pending' for c in report['period']['channels'])):
        return {'state':'ready','report':report}
    job=_jobs.get(day)
    if job and job.done() and not job.cancelled() and job.exception() is not None:
        if time.monotonic()-job.started<60:
            return {'state':'stale','report':report} if report else {'state':'unavailable'}
    if job is None or job.done():
        job=_jobs[day]=asyncio.create_task(refresh(index,now))
        job.started=time.monotonic()
        job.add_done_callback(lambda t: None if t.cancelled() else t.exception())
    try:
        return {'state':'ready','report':await asyncio.wait_for(asyncio.shield(job),4)}
    except asyncio.TimeoutError:
        return {'state':'loading'}
    except Exception as error:
        log.warning('Ad measurement delayed (%s)',type(error).__name__)
        return {'state':'stale','report':report} if report else {'state':'unavailable'}


# Optional, private delivery. A marker in the locked report, never money on the lock screen.
DAILY_PUSH=False


async def notify(push,day):
    if not DAILY_PUSH or not push:return
    import config,master_maya
    owners={int(uid) for uid in config.FOUNDER_IDS if master_maya.is_stas(uid)}
    if len(owners)!=1:return
    with db._db() as c:
        taken=c.execute('UPDATE maya_ad_days SET notified=? WHERE day=? AND notified IS NULL',
                        (int(time.time()),day)).rowcount
    if taken:
        await push(owners.pop(),'MAYA · Отчёт готов','Откройте «Реклама и окупаемость» в MAYA CEO.',
                   url='/app/?tab=chat',tag='maya-ad-'+day,data={'event':'maya.ad.summary'})


async def daily(index,now,push):
    morning=now.replace(hour=DAILY_HOUR,minute=0,second=0,microsecond=0)
    if now<morning:return min(300,max(1,(morning-now).total_seconds()))
    if now.hour>=21:return 300
    stamp,report=await asyncio.to_thread(last,now)
    if not report or stamp<morning.timestamp() or (
            now.timestamp()-stamp>95 and any(c['state']=='pending' for c in report['period']['channels'])):
        state=await result(index,now)
        if state['state']!='ready':return 90
        report=state['report']
        if datetime.fromtimestamp((await asyncio.to_thread(last,now))[0],ci.TZ).hour<DAILY_HOUR:
            return 120
    if any(c['state']=='pending' for c in report['period']['channels']) and now.hour<DAILY_HOUR+1:return 120
    await notify(push,report['yesterday']['end'])
    return 3600


def monitor(index,push):
    async def run():
        await asyncio.sleep(55)
        while True:
            try:
                delay=await daily(index,datetime.now(ci.TZ),push)
            except Exception as e:
                log.warning('Ad report delayed (%s)',type(e).__name__)
                delay=600
            await asyncio.sleep(delay)
    async def renew():
        await asyncio.sleep(35)
        while True:
            # Independent of salon data and reports. Avoid competing with booking requests.
            await asyncio.to_thread(ads.maintain_vk)
            await asyncio.sleep(300)
    async def lifetime(app):
        tasks=[asyncio.create_task(run()),asyncio.create_task(renew())]
        try:yield
        finally:
            for task in tasks:task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    return lifetime
