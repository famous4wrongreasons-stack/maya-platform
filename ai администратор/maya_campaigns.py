"""Owner-only read access to past ad activity and connection diagnostics.

No launch, confirmation, upload, budget or provider mutation queue remains.
"""
import asyncio
import json
import time

import ad_cabinets as ads
import ad_performance as metrics
import database as db

COMMUNITY='https://vk.com/ma13sthetic'


class Invalid(Exception): pass

def need(value,message='Проверь параметры кампании.'):
    if not value: raise Invalid(message)

def number(value,low,high):
    return type(value) is int and low<=value<=high

def token(provider):
    creds=ads.load(provider)
    with ads._lock:
        key=ads.get_token(provider,creds)
    return key,ads.fingerprint(creds)

def vk_info(key,p):
    url=ads.http('GET','https://ads.vk.ru/api/v1/urls/',key,params={'url':COMMUNITY})
    need('vk_group' in url['url_types'] and not url.get('has_bad_landing') and number(url['id'],1,2**63-1),
         'VK не подтвердил сообщество. Проверь ссылку в кабинете.')
    package=3127 if p['objective']=='message' else 3122
    rows=ads.http('GET',ads.VK+'packages.json',key,params={'_id__in':'3122,3127','fields':'id,status'})['items']
    need(any(r['id']==package and r['status']=='active' for r in rows),'Выбери другую цель сообщества. Этот формат недоступен.')
    return dict(url=url['id'],package=package)

def verify(provider,p):
    key,account=token(provider)
    ads.read(provider,key)
    if provider=='direct':
        result=ads.http('POST',metrics.DIRECT+'clients',key,json={'method':'get','params':{'FieldNames':['Currency']}})
        rows=result['result']['Clients']
        need(len(rows)==1 and rows[0].get('Currency')=='RUB','Кабинет Директа должен быть в рублях.')
        return dict(account=account)
    profile=ads.http('GET','https://ads.vk.ru/api/v3/user.json',key,params={'fields':'currency'})
    need(profile.get('currency')=='RUB','Кабинет VK должен быть в рублях.')
    return dict(account=account,**vk_info(key,p))


def unpack(raw):
    import pii_crypto
    return json.loads(pii_crypto.decrypt(raw))

def verify_all(p):
    accounts={}
    for src in p['channels']:
        need(src in ads.PROVIDERS)
        try:accounts[src]=verify(src,p)
        except Invalid:raise
        except ads.Failure as exc:
            # Use only internal categories. Never send provider responses or credentials to the chat.
            reason=exc.args[0] if exc.args else None
            if src=='vk':
                message={
                    'storage':'MAYA не может открыть сессию VK на сервере. Нужна проверка настроек сервера.',
                    'missing':'Подключи кабинет VK Рекламы в настройках MAYA.',
                    'rejected':'VK отклонил доступ. Проверь подключение кабинета в MAYA.',
                    'forbidden':'У подключения MAYA недостаточно прав в VK Рекламе. Проверь доступ к кабинету.',
                    'limited':'Кабинет VK временно занят или достигнут лимит запросов. Повтори проверку через минуту.',
                    'unavailable':'Не удалось связаться с VK Рекламой. Повтори проверку через минуту.'
                }.get(reason,'Не удалось проверить кабинет VK или параметры сообщества. Повтори проверку позже.')
                raise Invalid(message+' Объявление не отправлено.') from None
            raise Invalid('Директ не подтвердил доступ к кабинету. Повтори проверку позже.') from None
        except Exception:
            raise Invalid('MAYA не смогла проверить данные кабинета '+metrics.NAMES[src]+'. Объявление не отправлено.') from None
    return accounts

def history(owner):
    t=int(time.time())
    with db._db() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='maya_ad_launches'").fetchone():
            return []
        rows=c.execute("""SELECT job,accepted,state,content,progress FROM maya_ad_launches
            WHERE owner=? AND accepted>=? ORDER BY accepted DESC,rowid DESC LIMIT 15""",(owner,t-180*86400)).fetchall()
    items=[]
    for row in rows:
        progress=unpack(row['progress'])
        if row['state']=='working' and t-row['accepted']>240:
            for st in progress.values():
                if st['state']=='working':st['state']='uncertain'
        plan=unpack(row['content'])['plan']
        items.append(dict(job=row['job'],accepted=row['accepted'],progress=progress,plan=plan))
    return items

async def handle(body,ident,clock):
    import master_maya
    need(ident.get('role')=='owner' and ident.get('session_token') and master_maya.is_stas(ident.get('chat_id')),'Нет доступа.')
    need(body.get('operation')=='campaign_history','В MAYA доступен только просмотр рекламы.')
    owner=metrics.digest('owner/'+str(ident['chat_id']))
    return dict(items=await asyncio.to_thread(history,owner),readOnly=True)
