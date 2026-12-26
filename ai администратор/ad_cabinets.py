"""Read-only campaign and report access. Encrypted connections are maintained separately."""
import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import stat
import sys
import tempfile
import threading
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

VAULT = Path('/var/lib/malesthetic-ads')
VK = 'https://ads.vk.ru/api/v2/'
YA = 'https://api.direct.yandex.com/json/v501/campaigns'
YA_CLIENTS = 'https://api.direct.yandex.com/json/v5/clients'
VK_READ = (
    VK+'ad_plans.json', VK+'banners.json', VK+'statistics/banners/day.json', VK+'packages.json',
    'https://ads.vk.ru/api/v3/user.json', 'https://ads.vk.ru/api/v1/urls/',
)
FIELDS = 'id,name,status,budget_limit_day,budget_limit,updated'
PAGE = 10
PROVIDERS = ('vk','direct')
_lock = threading.Lock()


class Failure(Exception):
    pass


def require(ok, code='unexpected'):
    if not ok:
        raise Failure(code)


def cipher(provider):
    from config import PII_ENCRYPTION_KEY
    root = base64.urlsafe_b64decode(PII_ENCRYPTION_KEY)
    require(len(root)==32, 'storage')
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
               info=('maya/ad-cabinets/v1/'+provider).encode()).derive(root)
    return Fernet(base64.urlsafe_b64encode(key))


def credentials(provider, data):
    require(isinstance(data,dict) and provider in PROVIDERS, 'invalid')
    keys = {'client_id','client_secret'} if provider=='vk' else {'token'}
    require(set(data)==keys, 'invalid')
    for key,value in data.items():
        require(isinstance(value,str) and re.fullmatch(r'[!-~]{1,4096}',value), 'invalid')
        if key=='client_id':
            require(re.fullmatch(r'[A-Za-z0-9_.~-]{1,256}',value),'invalid')
    return data


def vault_path(provider):
    require(provider in PROVIDERS, 'invalid')
    d = VAULT.lstat()
    require(stat.S_ISDIR(d.st_mode) and d.st_uid==os.geteuid() and
            stat.S_IMODE(d.st_mode)==0o700, 'storage')
    return VAULT / (provider+'.enc')


def load(provider):
    try:
        path = vault_path(provider)
        fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as f:
            st = os.fstat(fd)
            require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and
                    stat.S_IMODE(st.st_mode)==0o600 and st.st_size<=32768,'storage')
            return credentials(provider,json.loads(cipher(provider).decrypt(f.read(32769))))
    except FileNotFoundError:
        raise Failure('missing')
    except Exception:
        raise Failure('storage')


def store_new(provider, data):
    path = vault_path(provider)
    enc = cipher(provider).encrypt(json.dumps(credentials(provider,data)).encode())
    fd,name = tempfile.mkstemp(dir=VAULT)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(enc)
            f.flush()
            os.fsync(f.fileno())
        os.link(name,path)
    except FileExistsError:
        raise Failure('exists')
    finally:
        os.unlink(name)


def _grant_error(status,raw):
    """Normalize only known VK errors. Never surface a response body."""
    try:
        obj=json.loads(raw)
        err=obj.get("error",obj)
        code=err.get('code') if isinstance(err,dict) else err
        msg=err.get('message','') if isinstance(err,dict) else obj.get('error_description','')
        description=(str(code)+' '+str(msg)).lower()
        if status==403 and ('token' in description or 'токен' in description) and any(
                x in description for x in ['limit','maximum','too many','exceeded','лимит','превыш','слишком']):
            return 'vk_token_limit'
        if code in ('invalid_client','revoked_token','invalid_grant','invalid_user','invalid_token'):
            return 'rejected'
    except (TypeError,ValueError,AttributeError):
        pass
    return {400:'invalid',401:'rejected',403:'forbidden',429:'limited'}.get(status,'unavailable')


def allowed_request(method,url,kwargs):
    # Direct uses POST even for reads. Never allow a second body or method override.
    if method=='GET':
        return (set(kwargs)=={'params'} and isinstance(kwargs['params'],dict)
                and (url in VK_READ or re.fullmatch(re.escape(VK)+r'ad_plans/[1-9][0-9]{0,18}\.json',url) is not None))
    if method!='POST':
        return False
    if url==VK+'oauth2/token.json':
        data=kwargs.get('data')
        if set(kwargs)!={'data'} or not isinstance(data,dict):
            return False
        keys={'client_id','client_secret','grant_type'}
        return ((data.get('grant_type')=='client_credentials' and set(data)==keys) or
                (data.get('grant_type')=='refresh_token' and set(data)==keys|{'refresh_token'}))
    body=kwargs.get('json')
    return (url in (YA,YA_CLIENTS) and set(kwargs)=={'json'} and isinstance(body,dict)
            and set(body)=={'method','params'} and body['method']=='get' and isinstance(body['params'],dict))


def http(method,url,token=None,**kwargs):
    require(allowed_request(method,url,kwargs),'read_only')
    import requests
    headers = {'Accept':'application/json','Accept-Language':'ru','Accept-Encoding':'identity'}
    if token:
        headers['Authorization'] = 'Bearer '+token
    try:
        with requests.Session() as s:
            s.trust_env = False
            with s.request(method,url,headers=headers,allow_redirects=False,timeout=(3,6),
                           stream=True,**kwargs) as r:
                if r.status_code!=200:
                    if url==VK+'oauth2/token.json':
                        head=next(r.iter_content(8192),b'')
                        raise Failure(_grant_error(r.status_code,head))
                    raise Failure({400:'invalid',401:'rejected',403:'forbidden',404:'missing_item',
                                   429:'limited'}.get(r.status_code,'unavailable'))
                raw = bytearray()
                for chunk in r.iter_content(8192):
                    raw.extend(chunk)
                    require(len(raw)<=512*1024)
                body = json.loads(raw)
                require(isinstance(body,dict))
                if 'error' in body:
                    error = body.get('error')
                    code = error.get('error_code') if isinstance(error,dict) else None
                    raise Failure({53:'rejected',58:'forbidden',506:'limited'}.get(code,'provider'))
                return body
    except Failure:
        raise
    except Exception:
        raise Failure('unavailable') from None


def vk_session_path():
    """Only the rotating session and its lock live in the service's writable directory."""
    try:
        vault = vault_path('vk').parent
        runtime = vault / 'vk-runtime'
        try:
            st = runtime.lstat()
        except FileNotFoundError:
            # Installations predating the separate directory and local fixtures.
            return vault / 'vk-session.enc'
        require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and
                stat.S_IMODE(st.st_mode) == 0o700, 'storage')
        return runtime / 'vk-session.enc'
    except OSError:
        raise Failure('storage') from None


def _vk_read(path,codec):
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as stream:
            s=os.fstat(fd)
            require(stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and
                    stat.S_IMODE(s.st_mode)==0o600 and s.st_size<=32768,'storage')
            obj=json.loads(codec.decrypt(stream.read(32769)))
            require(isinstance(obj,dict) and isinstance(obj['fp'],str) and
                    isinstance(obj['until'],int) and isinstance(obj['access'],str) and
                    isinstance(obj['refresh'],str),'storage')
            return obj
    except FileNotFoundError:
        return None
    except Exception:
        raise Failure('storage') from None


def _vk_commit(path,codec,session):
    blob=codec.encrypt(json.dumps(session,separators=(',',':')).encode())
    fd,name=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as buf:
            buf.write(blob)
            buf.flush()
            os.fsync(buf.fileno())
        os.replace(name,path)
        parent=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(parent)
        finally:os.close(parent)
    finally:
        try:os.unlink(name)
        except FileNotFoundError:pass


def get_token(provider,data,*,initial=False):
    if provider=='direct':
        return data['token']
    # Authorization shared by the account view, daily reports and restarts.
    # Never retry a failed refresh by issuing a second client grant.
    import fcntl
    require(provider=='vk','invalid')
    path=vk_session_path()
    fp=fingerprint(credentials(provider,data))
    codec=cipher('vk-session')
    try:
        fd=os.open(path.with_suffix('.lock'),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        with os.fdopen(fd,'rb+') as lock:
            st=os.fstat(lock.fileno())
            require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and
                    stat.S_IMODE(st.st_mode)==0o600,'storage')
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise Failure('limited') from None
            prior=_vk_read(path,codec)
            now=int(time.time())
            body=dict(data,grant_type='client_credentials')
            if prior is None:
                require(initial,'rejected')
            else:
                require(prior['fp']==fp,'storage')
                if prior['until']>now+prior.get('lead',120):
                    return prior['access']
                require(prior['refresh'],'rejected')
                if prior.get('blocked'):
                    raise Failure('rejected')
                if prior.get('retry_at',0)>now:
                    if prior['until']>now+30:
                        return prior['access']
                    raise Failure('limited')
                body.update(grant_type='refresh_token',refresh_token=prior['refresh'])
            try:
                response=http('POST',VK+'oauth2/token.json',data=body)
            except Failure as exc:
                if prior:
                    paused=exc.args[0] in ('rejected','invalid','forbidden','vk_token_limit')
                    prior.update(blocked=paused,retry_at=now+300)
                    _vk_commit(path,codec,prior)
                    if not paused and prior['until']>now+30:
                        return prior['access']
                raise
            access=response.get('access_token')
            refresh=response.get('refresh_token') or (prior['refresh'] if prior else '')
            ttl=str(response.get('expires_in',''))
            require(isinstance(access,str) and re.fullmatch('[!-~]{1,4096}',access),'rejected')
            require(isinstance(refresh,str) and re.fullmatch('[!-~]{0,4096}',refresh),'rejected')
            require(re.fullmatch('[0-9]{1,9}',ttl) and int(ttl)>120,'rejected')
            session=dict(fp=fp,access=access,refresh=refresh,until=now+int(ttl),lead=min(1800,int(ttl)//4))
            _vk_commit(path,codec,session)
            return access
    except Failure:raise
    except Exception:raise Failure('storage') from None


def maintain_vk():
    # Renew only an explicitly established session. Never issue a grant from a timer.
    if not _lock.acquire(blocking=False):
        return 'busy'
    try:
        session=_vk_read(vk_session_path(),cipher('vk-session'))
        if session is None:return 'missing'
        if session.get('blocked'):return 'rejected'
        if session['until']>time.time()+session.get('lead',120):return 'current'
        get_token('vk',load('vk'))
        return 'checked'
    except Failure as error:
        return error.args[0]
    except Exception:
        return 'unavailable'
    finally:
        _lock.release()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


def money(value, currency, divisor=1):
    if value is None:
        return None
    try:
        n = Decimal(str(value))
        require(n.is_finite() and abs(n)<10**23)
        if n<=0:
            return None
        return format(n/divisor,'f').replace('.',',')+' '+currency
    except (InvalidOperation,ValueError):
        raise Failure('unexpected')


def campaign(provider,row):
    require(isinstance(row,dict))
    vk = provider=='vk'
    cid = row.get('id' if vk else 'Id')
    require(type(cid) is int and 0<cid<2**63)
    name = row.get('name' if vk else 'Name')
    require(isinstance(name,str) and 0<len(name)<=2048)
    state = row.get('status' if vk else 'State')
    require(isinstance(state,str))
    if vk:
        label = {'active':'Активна','blocked':'Остановлена','deleted':'Удалена'}.get(state)
        daily = money(row.get('budget_limit_day'),'в валюте кабинета')
        total = money(row.get('budget_limit'),'в валюте кабинета')
    else:
        label = {'ON':'Включена','SUSPENDED':'Остановлена','OFF':'Нет показов',
                 'ENDED':'Завершена','ARCHIVED':'В архиве','CONVERTED':'Преобразована'}.get(state)
        status = row.get('Status')
        if status!='ACCEPTED':
            label = {'DRAFT':'Черновик','MODERATION':'На модерации','REJECTED':'Отклонена'}.get(status,'Проверьте в Директе')
        currency = row.get('Currency')
        require(isinstance(currency,str) and re.fullmatch('[A-Z]{3}',currency))
        limit = row.get('DailyBudget') or {}
        require(isinstance(limit,dict))
        daily = money(limit.get('Amount'),currency,1000000)
        total = None
    return dict(id=str(cid),name=name,status=label or 'Уточните в кабинете',
                day=daily,total=total,action=None)


def read(provider,token,page=0,cid=None):
    offset = page*PAGE
    if provider=='vk':
        if cid:
            rows = [http('GET',VK+'ad_plans/'+cid+'.json',token,params={'fields':FIELDS})]
            more = False
        else:
            data = http('GET',VK+'ad_plans.json',token,
                        params={'fields':FIELDS,'limit':PAGE,'offset':offset})
            rows = data.get('items')
            require(type(data.get('count')) is int and isinstance(rows,list))
            more = bool(rows) and data['count']>offset+len(rows)
    else:
        params = {'SelectionCriteria':{'Ids':[int(cid)]} if cid else {},
                  'FieldNames':['Id','Name','Status','State','Currency','DailyBudget'],
                  'Page':{'Limit':PAGE,'Offset':offset}}
        data = http('POST',YA,token,json={'method':'get','params':params}).get('result')
        require(isinstance(data,dict))
        rows = data.get('Campaigns')
        more = bool(data.get('LimitedBy'))
    require(isinstance(rows,list) and len(rows)<=PAGE)
    items = [campaign(provider,row) for row in rows]
    require(len({r['id'] for r in items})==len(items))
    if cid:
        require(len(items)==1 and items[0]['id']==cid,'changed')
        return items[0]
    return dict(items=items,page=page,more=more)


def run(body,session):
    provider = body.get('provider')
    require(provider in PROVIDERS and isinstance(session,str) and session,'invalid')
    require(body.get('operation')=='cabinet_list','read_only')
    page = body.get('page',0)
    require(type(page) is int and 0<=page<100000,'invalid')
    key = get_token(provider,load(provider))
    return dict(state='checked',readOnly=True,**read(provider,key,page))


def dispatch(body,session):
    if not _lock.acquire(blocking=False):
        return dict(state='busy')
    try:
        return run(body,session)
    except Failure as error:
        return dict(state=error.args[0])
    except Exception:
        return dict(state='unavailable')
    finally:
        _lock.release()


async def handle(body,ident):
    import master_maya
    require(ident.get('role')=='owner' and ident.get('session_token') and master_maya.is_stas(ident.get('chat_id')), 'forbidden')
    return dict(cabinet=await asyncio.to_thread(dispatch,body,ident.get('session_token')))


def provision(payload):
    provider = payload.get('provider')
    data = credentials(provider,payload.get('credentials'))
    path = vault_path(provider)
    if path.exists():
        raise Failure('exists')
    read(provider,get_token(provider,data,initial=True))
    store_new(provider,data)
    return 'checked'


if __name__=='__main__':
    import contextlib
    logging.disable(logging.CRITICAL)
    state = 'invalid'
    with contextlib.redirect_stdout(sys.stderr):
        try:
            if sys.argv[1:]==['connect']:
                state = provision(json.loads(sys.stdin.buffer.read(16385)))
        except Failure as error:
            state = error.args[0]
        except Exception:
            state = 'storage'
    print(json.dumps({'state':state}))
