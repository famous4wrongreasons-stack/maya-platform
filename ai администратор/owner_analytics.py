"""Owner-only report planning. Untrusted chat text can request reads, never actions."""
from __future__ import annotations

from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re

import club_insights as ci
from maya_strategy import dates_back

DAY=timedelta(days=1)
MONTHS='январ феврал март апрел ма июн июл август сентябр октябр ноябр декабр'.split()
MON=r'\b(?:январ[ьяеёмю]*|феврал[ьяеёмю]*|марта?|марте|мартом|апрел[ьяеёмю]*|ма[йяею]|маем|ию[нл][ьяеёмю]*|август[аеу]?|августом|(?:сент|окт|но|дек)[ая]бр[ьяеёмю]*)\b'
YOY=r'\b(?:год (?:к|на) год[у]?|г/г|yoy|год назад|прошлогод\w*|годом (?:ранее|раньше)|год к прошлому|к тому же периоду прошлого года|(?:с|со|к|чем|относительно|против|за аналогичный период|в сравнении с|по сравнению с|по отношению к|в сравнении со)\s+(?:(?:тем же|аналогичным|этим же|таким же|таким|тем|за тот же)\s+)?(?:(?:период\w*|дат\w*|месяц\w*|дн\w*|числ\w*)\s+)?(?:в\s+)?(?:прошл|предыдущ|минувш)\w*\s+год\w*|(?:год|этот год|с начала года) с прошлым)\b'
PREV=r'\b(?:предыдущ\w* (?:равн\w* )?(?:период|отрез|интервал)|(?:к|с|относительно|против|чем)\s+(?:прошл|предыдущ)\w*\s+(?:месяц|недел|квартал)|месяц к месяцу|недел\w* к неделе|квартал к кварталу)'
CHANGE=r'\b(?:сравн\w*|динамик\w*|измен\w*|просе[лд]\w*|просад\w*|падени\w*|упал\w*|снизил\w*|снижени\w*|рост\w*|вырос\w*|раст[еу]\w*|прибавил\w*|разниц\w*|отста\w*|хуже|лучше|потерял\w*|плюс|минус)\b'
FIN=r'\b(?:выруч\w*|касс[аыуе]|зарплат\w*|начислен\w*|оборот\w*|сертификат\w*|товар\w*|абонемент\w*)\b'
GUEST=r'\b(?:гост(?:ей|и|ях|ям|я|ь)|клиент\w*|уникальн\w*|повтор\w*|новичк\w*|вернувш\w*)\b'
FULL=r'\b(?:все (?:цифры|параметры|метрики|показатели)|по всем (?:параметрам|показателям|метрикам)|полн\w* (?:отчет|разбор|анализ|аналитик\w*|сводк\w*)|комплексн\w* анализ|всю аналитику)\b'
KPI=r'\b(?:визит\w*|посещ\w*|показател\w*|средн\w* чек\w*|чек[аиу]?|сумм\w* услуг|стоимост\w* услуг|оплачен\w* услуг|явк\w*|аналитик\w*|отработан\w* час\w*|объем\w* услуг)\b'
TEAM=r'\b(?:по (?:всем )?(?:мастерам|барберам|сотрудникам)|у (?:каждого|кого)|кажд\w* мастер\w*|все мастера|по каждому|кто (?:из |больше|сильнее))'
SALON=r'\b(?:весь салон|по (?:всему )?салону|по (?:всему )?филиалу|в целом|общая (?:картина|сумма)|все вместе|салон в целом)\b'
OTHER=r'\b(?:реклам\w*|бюджет\w*|конкурент\w*|запиши\w*|запуст\w*|рассыл\w*|отправ\w*|удали\w*|приглас\w*|приглашени\w*|забронируй|подкаст\w*|прогноз\w*|скидк\w*|цены|прайс\w*|ваканс\w*|погод\w*|настро[ий]\w*|завтра|стратеги\w*|свободн\w*|отмен\w*|окн\w*|лист ожидания|новост\w*)\b'
SHORT=r'(?:да|хочу|да хочу|давай|давай посмотрим|ок|покажи(?: точные цифры)?|проверь|проверь еще раз|перепроверь|точно|пересчитай|не верю|ты ошиблась|неправильно|покажи цифры|подробнее|покажи подробнее|а в цифрах|в цифрах|какой рост|точные цифры|да покажи|а подробнее)'
WEEKDAYS=('понедельник','вторник','сред','четверг','пятниц','суббот','воскресен')

class Clarify(ValueError):
    pass

def shift_month(day,offset):
    y,m=divmod(day.year*12+day.month-1+offset,12)
    return date(y,m+1,min(day.day,monthrange(y,m+1)[1]))

def month_end(day):
    return day.replace(day=monthrange(day.year,day.month)[1])

def explicit_dates(q,today):
    tokens=re.findall(r'(?<!\d)(?:20\d\d-\d\d-\d\d|\d{1,2}[./]\d{1,2}(?:[./](?:20)?\d\d)?)(?!\d)',q)
    if len(tokens)>2:raise Clarify('Назови один интервал и базу сравнения, например «1–15 декабря 2026 к прошлому году».')
    def convert(v):
        if '-' in v:return date.fromisoformat(v)
        dd,mm,*yy=re.split('[./]',v)
        year=int(yy[0]) if yy else today.year
        return date(year+2000 if year<100 else year,int(mm),int(dd))
    if tokens:
        days=list(map(convert,tokens))
        if len(days)==1:
            first=re.search(r'(?:с\s+)?(\d{1,2})\s*(?:по|[–—-])\s*'+re.escape(tokens[0]),q)
            if first:days.insert(0,days[0].replace(day=int(first[1])))
        return days[0],days[-1]

def calendar_window(q,today,kind,prev):
    """Return the target window and calendar unit. A named month beats model dates."""
    raw=explicit_dates(q,today)
    if raw:return raw[0],raw[1],'dates',None
    names=list(re.finditer(MON,q))
    years=[int(v) for v in re.findall(r'(?<!\d)20\d{2}(?!\d)',q)]
    if len(years)==1 and years[0]!=today.year and re.search(r'\b(?:этот|текущий|нынешний|этим|текущим|нынешним)(?: год\w*)?\b',q):
        years.append(today.year)
    back=None
    quarter=re.search(r'\b([1-4]|перв\w*|втор\w*|трет\w*|четверт\w*)\s*(?:-?й\s+)?квартал',q)
    if names:
        def mon(m):
            return next(i for i,part in enumerate(MONTHS,1) if m[0].startswith(part))
        spans=[]
        for m in names:
            mm=mon(m)
            yr=re.match(r'\s+(20\d\d)\b',q[m.end():])
            yyyy=int(yr[1]) if yr else today.year-int(mm>today.month)
            if not yr and len(names)>1 and re.match(r'\s+прошлого года',q[m.end():]):yyyy=today.year-1
            if len(names)==1 and years and not kind=='year' and not yr:yyyy=years[0]
            lo=date(yyyy,mm,1)
            days=re.search(r'(?<!\d)(\d{1,2})(?:\s*(?:по|до|[–—-])\s*(\d{1,2}))?\s*$',q[:m.start()])
            hi=min(today,month_end(lo))
            if days:
                start,finish=int(days[1]),int(days[2] or days[1])
                if re.search(r'(?:\bпо|\bдо)\s*$',q[:m.start()-len(days[0])]):start=1
                lo=lo.replace(day=start)
                hi=lo.replace(day=finish)
            spans.append((lo,hi))
        if len(names)>2:raise Clarify('Какие два месяца сопоставить?')
        if len(names)==2:
            if re.fullmatch(r'\s*(?:по|до|[–—-])\s*',q[names[0].end():names[1].start()]) and not re.search(r'сравн',q):
                return spans[0][0],spans[1][1],'dates',None
            if spans[0]!=spans[1]:
                back,target=sorted(spans)
                if target[1]==today and target[0].day==1 and back[0].day==1:
                    back=(back[0],back[1].replace(day=min(back[1].day,today.day)))
                return target[0],target[1],'month',back
        lo,hi=spans[-1]
        if len(set(years))==2 and len(names)==1:
            lo=date(max(years),lo.month,lo.day)
            hi=min(today,month_end(lo))
            back=(lo.replace(year=min(years)),dates_back(hi,lo.year-min(years)))
        if re.search(r'\b(?:за|в)\s+прошл\w*\s+'+MON,q) and not re.search(r'сравн|год к году',q) and not years:
            lo=date(today.year-1,lo.month,1)
            hi=month_end(lo)
        return lo,hi,'month' if lo.day==1 and hi==min(today,month_end(lo)) else 'dates',back
    span=re.search(r'\b(?:за\s+)?(?:последн\w*\s+)?(\d{1,3})\s*(?:полн\w* )?(дн|ден|недел|месяц)',q)
    if span:
        n=int(span[1])
        end=today if 'включая сегодня' in q else today-DAY
        if span[2]=='месяц':return shift_month(end+DAY,-n),end,'dates',None
        return end-(n*(7 if span[2]=='недел' else 1)-1)*DAY,end,'dates',None
    for word,offset in [('позавчера',2),('вчера',1),('сегодня',0)]:
        if re.search(r'\b'+word+r'\b',q) and not re.search(r'(?:с начала|по сегодня)',q):
            return today-offset*DAY,today-offset*DAY,'day',None
    if re.search(r'\bнедел',q):
        lo=today-timedelta(days=today.weekday())
        if re.search(r'(?:за|в)\s+(?:прошл|предыдущ)\w* неделю',q):return lo-7*DAY,lo-DAY,'week',None
        return lo,today,'week',None
    if quarter or 'квартал' in q:
        n=int(quarter[1]) if quarter and quarter[1].isdigit() else (next(i for i,k in enumerate(('перв','втор','трет','четверт'),1) if quarter[1].startswith(k)) if quarter else (today.month-1)//3+1)
        lo=date(years[0] if years else today.year,3*n-2,1)
        if re.search(r'за (?:предыдущ|прошл)\w* квартал',q):lo=shift_month(lo,-3)
        return lo,min(today,shift_month(lo,3)-DAY),'quarter',None
    if re.search(r'\bмесяц',q):
        if prev and re.fullmatch(r'(?:а )?(?:с|к|относительно) (?:прошл|предыдущ)\w* месяц\w*',q):
            return date.fromisoformat(prev['start']),date.fromisoformat(prev['end']),'month',None
        lo=today.replace(day=1)
        if re.search(r'(?:за|в)\s+(?:прошл|предыдущ)\w* меся',q):return shift_month(lo,-1),lo-DAY,'month',None
        return lo,today,'month',None
    if years:
        if len(set(years))>2:raise Clarify('Какие два года сравнить?')
        hi=min(today,date(max(years),12,31))
        lo=date(max(years),1,1)
        if len(set(years))==2:back=(date(min(years),1,1),dates_back(hi,max(years)-min(years)))
        return lo,hi,'year',back
    if re.search(r'\b(?:за прошлый год|в прошлом году|за предыдущий год)\b',q) and kind!='year':
        return date(today.year-1,1,1),date(today.year-1,12,31),'year',None
    if re.search(r'\b(?:с начала года|в этом году|в текущем году|за (?:этот |весь |текущий )?год|этот год|по году|за оба года|за 12 месяцев)\b',q):
        return today.replace(month=1,day=1),today,'year',None
    if prev:return date.fromisoformat(prev['start']),date.fromisoformat(prev['end']),prev.get('unit','dates'),None
    if kind=='year':return today.replace(month=1,day=1),today,'year',None
    return today-28*DAY,today-DAY,'dates',None

def pair(lo,hi,kind,unit,custom=None):
    if custom:left,right=custom
    elif kind=='year':left,right=dates_back(lo,1),dates_back(hi,1)
    elif kind=='month' or (kind!='equal' and unit in ('month','quarter')):
        n=3 if unit=='quarter' and kind!='month' else 1
        left=shift_month(lo,-n)
        right=lo-DAY if hi==month_end(hi) and lo.day==1 else shift_month(hi,-n)
    elif unit=='week' and kind!='equal':left,right=lo-7*DAY,hi-7*DAY
    else:left,right=lo-(hi-lo)-DAY,lo-DAY
    if not left<=right<lo<=hi or (hi-lo).days>1095:
        raise Clarify('Уточни даты двух периодов. Нужны два непересекающихся интервала, сначала более ранний.')
    return ((left,right),(lo,hi))


def comparison(q):
    names=[w[0][:3] for w in re.finditer(MON,q)]
    if re.search(PREV,q):
        return 'equal' if re.search(r'период|отрез|интервал',q) else 'calendar'
    if (re.search(YOY,q) or len(names)==2 and names[0]==names[1] or
        re.search(r'\b(?:прошл|предыдущ)\w* '+MON,q) or
        re.search(r'(?:сравн\w*|к|за|чем|с)\s+.*(?:прошл\w*|предыдущ\w*) год\w*',q) and not re.search(r'\b(?:за прошлый год|в прошлом году)\b',q)):
        return 'year'
    return ''

def hour_filter(q,f):
    if re.search(r'без (?:ограничений|фильтр)|все дни|всю неделю|по всем дням',q):f['weekday']=0
    if re.search(r'без (?:ограничений|фильтр)|за (?:весь|целый) день|все часы',q):f.update(hour=0,until=24)
    days=[i for i,x in enumerate(WEEKDAYS,1) if re.search(r'\b(?:по |в |во )?'+x+r'(?:ам|а|е|у|ям|ье|ям|ье|ы|и|ьям)?\b',q)]
    if len(days)>1:raise Clarify('Для фильтра по дню недели выбери один день или всю неделю.')
    if days:f['weekday']=days[0]
    rng=re.search(r'\b(?:с|после)\s+(\d{1,2})(?::(\d\d))?\s*(?:до|–|—)\s*(\d{1,2})(?::(\d\d))?(?!\d)',q)
    if rng and (':' in rng[0] or 'час' in q or not re.search(MON,q)):
        if any(v not in (None,'00') for v in [rng[2],rng[4]]):raise Clarify('Сравнить могу по полным часам. Какие часы взять?')
        f.update(hour=int(rng[1]),until=int(rng[3]))
    else:
        match=re.search(r'\bпосле\s+(\d{1,2}|пяти|шести|семи|восьми)(?::(\d\d))?(?!\d)',q)
        if match:
            if match[2] not in (None,'00'):raise Clarify('Выбери начало по полному часу.')
            h=match[1]
            f.update(hour=int(h) if h.isdigit() else dict(пяти=17,шести=18,семи=19,восьми=20)[h],until=24)
    if not (0<=f['hour']<f['until']<=24 and 0<=f['weekday']<=7):raise Clarify('Уточни часы и день недели.')

def resolve(text,context,d,labels,plan=None):
    """Resolve explicit user choices before inference and carry only the active report."""
    q=ci.normalized(text).strip('.!? ,')
    if not q or re.search(OTHER,q):return
    if re.search(r'\b(?:кино|фильм|путешеств|футбол|рецепт|песн|видео|сериал|машин|отпуск)\w*',q):return
    hist=context.get('history') or []
    last=hist[-1] if hist else {}
    prior=context.get('filters') or {}
    active=bool(set(last.get('tools',[])) & {'visits','staff','payroll','finance'} and prior.get('start') and prior.get('end'))
    old=prior if active else {}
    tags=list(dict.fromkeys(re.findall(r'\bМ\d+\b',text)))
    yoy=comparison(q)
    timed=bool(re.search(MON+r'|\b(?:месяц\w*|недел\w*|квартал\w*|год\w*|20\d\d|сегодня|вчера|позавчера|\d+ (?:полн\w* )?дн\w*)\b|\d+[./]\d+',q))
    change=bool(re.search(CHANGE,q) or yoy)
    stats=bool(re.search(KPI,q))
    guests=bool(re.search(GUEST,q))
    money=bool(re.search(FIN,q))
    full=bool(re.search(FULL,q))
    team=bool(re.search(TEAM,q))
    salon=bool(re.search(SALON,q))
    short=bool(re.fullmatch(SHORT,q))
    calendar_compare=bool(timed and change and re.search(MON+r'|год к году|(?:прошл\w*|предыдущ\w*)\s+(?:год|месяц|недел|квартал)|сравни (?:за |этот |текущий )?(?:20\d\d|месяц|квартал|недел)',q))
    analytic=stats or guests or money or team or salon or tags or full or calendar_compare
    # Keep general conversations and requests for action out of this read path.
    p=plan or {}
    toolset=set(p.get('tools',[]))
    planned=bool(toolset and toolset<={'visits','staff','finance','payroll','history'} and toolset!={'history'})
    if re.search(r'\b(?:как вернуть|как увеличить|что делать|как поднять|напиши|посоветуй|предложи|как привлечь|как улучшить|давай поговорим|сценарий|иде[ия]|придумай|прогноз\w*|предполож\w*|как закончит\w*|еще не дошл\w*|должн\w* (?:еще )?посетит\w*|до конца месяца|приложени\w*|прилодени\w*|зарегистрир\w*|с согласи\w*)\b',q) and not full:return
    if re.search(r'\b(?:стрижек|стрижки|стрижкам|бороды|по услугам|только стрижк\w*|загрузк\w*|конверс\w*|себестоимост\w*|чист\w* прибыл\w*|рентабельност\w*|неявк\w*)\b',q):
        if (active or change) and (analytic or timed):
            raise Clarify('Для этого показателя нужен отдельный источник. Из состоявшихся визитов могу сопоставить число визитов, гостей, сумму услуг, оплату и средний чек.')
        return
    if re.search(r'\b(?:возвращаемост\w*|удержани\w*|ушедш\w*|потерянн\w*|риск\w*)\b',q) and not full:return
    if not analytic and not planned and not change and not short and timed and not re.search(
            r'^(?:а |теперь |покажи |посмотри |за |в |с |на |по |к |тогда |и |только )*(?:'+MON+r'|(?:эт\w* |прошл\w* |текущ\w* )?(?:год|квартал|месяц|недел)|сегодня|вчера|начал[ао] |20\d\d|\d{1,2}\b)',q):return
    follow=active and (short or (len(q)<155 and (change or analytic or timed or re.search(r'\b(?:точн\w* цифр|пересчитай|перепроверь|это точно|откуда цифр|ты ошиб|по пятниц|без фильтр|а после)\w*',q))))
    if not (full or change and (analytic or active or re.search(r'\b(?:мы|нас|меня|салон)\b',q))
            or timed and (stats or guests or money or tags or team)
            or follow and (old.get('report') or change or timed or short or tags or money or stats)
            or planned and (p.get('comparison') in ('year','previous') or change or p.get('follow') and old.get('report'))):
        return
    if not (analytic or active or planned) and re.search(r'почему|причин',q):return
    if not tags and not active and not (stats or full or team or salon or money or guests or planned or calendar_compare or re.search(r'\b(?:мы|у нас|меня)\b',q)):return
    if any(t not in labels.values() for t in tags):raise Clarify('Уточни имя мастера.')
    if p.get('barber') and not tags and p['barber'] not in labels.values():raise Clarify('Для какого мастера посчитать?')
    # Recover an old chat where a year-on-year request was stored as November vs December.
    if active and not old.get('report') and not yoy:
        prev_questions=' '.join(ci.normalized(h.get('question','')) for h in hist[-4:] if set(h.get('tools',[]))&{'visits','staff'})
        if comparison(prev_questions)=='year':
            yoy='year'
            if not timed and not old.get('comparison')=='year':
                y=date.fromisoformat(old['end'])
                if y.year==d.day.year-1 and y.month==d.day.month:old=dict(old,start=str(d.day.replace(day=1)),end=str(d.day),unit='month')
        if short and re.search(MON,ci.normalized(last.get('reply',''))):
            offer=ci.normalized(last.get('reply','')).split('если хочешь')[-1]
            if 'прошл' in offer and re.search(MON,offer):
                q=re.search(MON,offer)[0]
                yoy='year'
                timed=True
    prior_kind=old.get('comparison')
    kind=yoy or (prior_kind if follow and prior_kind in ('year','calendar','equal') else '')
    if not kind and p.get('comparison')=='year':kind='year'
    if not kind and p.get('comparison')=='previous':kind='equal'
    if not kind and active and not timed and old.get('start','').endswith('-01-01'):kind='year'
    if not kind and not timed and not active and (change or full):kind='year'
    if not kind and re.search(r'\b(?:год|года|году|годом|20\d\d)\b',q) and not re.search(MON,q):kind='year'
    if not kind and 'год' in q and 'с прошлым' in q:kind='year'
    kind=kind or 'calendar'
    if re.search(r'\b(?:все время|всю историю|за последние \d+ лет)\b',q):
        raise Clarify('Укажи конкретный год или период для сопоставления.')
    if not timed and planned and p.get('start') and p.get('end') and not follow and not yoy:
        lo,hi,unit,custom=date.fromisoformat(p['start']),date.fromisoformat(p['end']),'dates',None
    else:
        target=old if follow else {}
        if 'без фильтров' in q and full and 'с начала года' in q:target={}
        if yoy=='year' and not old.get('report') and target and old['end'][:4]!=str(d.day.year):target={}
        lo,hi,unit,custom=calendar_window(q,d.day,kind,target)
    if lo>hi or hi>d.day or lo<date(2010,1,1):raise Clarify('Уточни прошедшие даты. Будущие визиты в сравнение не входят.')
    if not timed and follow and not yoy and old.get('report') and old.get('base_start'):
        custom=date.fromisoformat(old['base_start']),date.fromisoformat(old['base_end'])
    if custom and custom[0].year!=lo.year and custom[0].month==lo.month:kind='year'
    span=pair(lo,hi,kind,unit,custom)
    if not tags and not (salon or team):
        if follow:tags=old.get('tags') or ([old['barber']] if old.get('barber') else [])
        if not tags and p.get('barber'):tags=[p['barber']]
    if not (salon or team or re.search(r'\bМ\d+\b',text)) and re.search(r'\b(?:у меня|по мне|я просел|моя просадка)\b',q):
        tags=[labels[1461615]] if 1461615 in labels else []
    if any(t not in labels.values() for t in tags):raise Clarify('Мастер изменился в справочнике, уточни имя.')
    if follow and not (salon or tags):team=team or old.get('team',False)
    if re.search(r'\b(?:чист\w* прибыл\w*|чистыми)\b',q):raise Clarify('Для чистой прибыли нужны аренда, расходники и налоги. Могу показать выручку по кассе и маржу после зарплаты мастеров.')
    want_margin=bool(re.search(r'\b(?:прибыл\w*|потбыл\w*|марж\w*)\b',q))
    metric='overview'
    if want_margin:
        metric='margin'
    elif not (full or change and not (stats or guests or money)):
        if money:metric='payroll' if re.search('зарплат|начислен',q) else 'finance'
        elif guests:metric='guests'
        elif 'чек' in q:metric='ticket'
        elif 'оплачен' in q:metric='paid'
        elif 'услуг' in q:metric='services'
        elif 'визит' in q or 'посещ' in q:metric='count'
        elif follow:metric=old.get('metric','overview')
    if not money and not full and (short or (follow and not stats and not guests)):metric=old.get('metric',metric)
    if guests and re.search(r'\bнов\w* (?:гост|клиент)',q):metric='new'
    if guests and re.search(r'\b(?:повторн|вернувш|постоянн)\w* (?:гост|клиент)',q):metric='repeat'
    if re.search(r'отработан\w* час\w*|длительност\w* визит',q):metric='minutes'
    if planned and not (stats or guests or money or full) and toolset.intersection(('finance','payroll')):metric='payroll' if 'payroll' in toolset else 'finance'
    f=dict(start=str(lo),end=str(hi),base_start=str(span[0][0]),base_end=str(span[0][1]),
           unit=unit,comparison=kind,report=True,metric=metric,barber=tags[0] if len(tags)==1 else '',tags=tags,
           team=team or 'staff' in toolset and not tags,full=full or bool(short and old.get('full')))
    for key,v in [('hour',0),('until',24),('weekday',0)]:
        f[key]=old.get(key,v) if follow and key not in (p.get('reset') or []) else v
        if planned and type(p.get(key)) is int and p[key]!=v:f[key]=p[key]
    hour_filter(q,f)
    return f


def windows(f):
    return ((date.fromisoformat(f['base_start']),date.fromisoformat(f['base_end'])),
            (date.fromisoformat(f['start']),date.fromisoformat(f['end'])))

def selected(ts,f,limits,at):
    """The same population and cut-off for every indicator, including guest counts."""
    day=ts[:10]
    i=int(day>=limits[1][0])
    left,right=limits[i]
    if not left<=day<=right or (at and day==right and ts[11:16]>at):return None
    if not f['hour']<=int(ts[11:13])<f['until']:return None
    if f['weekday'] and date.fromisoformat(day).isoweekday()!=f['weekday']:return None
    return i

def visit_rows(d,f,labels):
    limits=[tuple(map(str,x)) for x in windows(f)]
    at=d.now.strftime('%H:%M') if f['end']==str(d.day) else ''
    wanted=set(f['tags'])
    groups=defaultdict(lambda:[Counter(),Counter()])
    seen=defaultdict(set)
    first={}
    days=defaultdict(set)
    ids=set()
    contacts=d.data.get('contacts',{})
    keys={}
    payments=d.data.get('payments',{})
    earliest=None
    clock=d.now.strftime('%Y-%m-%d %H:%M')
    for rid,cid,sid,ts,done,minutes,gross in d.data['events']:
        if not done or ts>clock:continue
        if rid in ids:raise Clarify('В данных есть повторные записи. Не буду считать их дважды, нужна сверка с YCLIENTS.')
        ids.add(rid)
        if earliest is None or ts[:10]<earliest:earliest=ts[:10]
        master=labels.get(sid,'Другие мастера')
        if cid not in keys:
            card=contacts.get(str(cid)) if cid else None
            keys[cid]=ci._group_key(cid,card) if card else None
        guest=keys[cid]
        i=selected(ts,f,limits,at)
        for scope in ('',master):
            if guest is not None:
                index=scope,guest
                if index not in first or first[index]>ts:first[index]=ts
            if i is None or wanted and master not in wanted:continue
            row=groups[scope][i]
            row['count']+=1
            row['services']+=gross
            if minutes and minutes>0:
                row['minutes']+=minutes
                row['duration_known']+=1
            days[scope,i].add(ts[:10])
            paid=payments.get(str(rid))
            if paid in (0,1):row['known']+=1
            if paid==1:row['paid']+=gross
            if guest is not None:seen[scope,i].add(guest)
            else:row['unlinked']+=1
    if not earliest or earliest>limits[0][0]:
        raise Clarify('За ранний период история YCLIENTS неполная. Процент изменения посчитать надёжно нельзя.'+(' Доступны визиты с '+display(date.fromisoformat(earliest))+'.' if earliest else ''))
    if wanted or f.get("team"):
        for key in wanted or labels.values():groups[key]
    groups['']
    for scope,pair_data in groups.items():
        for i,r in enumerate(pair_data):
            people=seen[scope,i]
            r['unique']=len(people)
            r['new']=sum(first[scope,g][:10]>=limits[i][0] for g in people)
            r['repeat']=len(people)-r['new']
            r['days']=len(days[scope,i])
            r['ticket']=Decimal(r['services'])/r['count'] if r['count'] else None
            if r['known']!=r['count']:r['paid']=None
            if r['duration_known']!=r['count']:r['minutes']=None
            if r['unlinked'] and not people:
                for k in ('unique','new','repeat'):r[k]=None
    return groups

def display(day):return day.strftime('%d.%m.%Y')
def interval(t):return display(t[0]) if t[0]==t[1] else display(t[0])+'–'+display(t[1])
def fmt(value):
    return format(int(Decimal(value).quantize(Decimal('1'),rounding=ROUND_HALF_UP)),',').replace(',',' ')

def percent(a,b):
    if a is None or b is None:return 'нет данных'
    if not a:return 'без изменений' if not b else 'нет базы для процента'
    n=(Decimal(b)-Decimal(a))*100/Decimal(a)
    if not n:return '0%'
    value=abs(n).quantize(Decimal('.1'),rounding=ROUND_HALF_UP)
    return ('+' if n>0 else '−')+(str(value).replace('.',',') if value else '<0,1')+'%'

METRICS={'count':'Визиты','services':'Сумма услуг','ticket':'Средний чек','paid':'Оплаченные услуги',
         'unique':'Уникальные гости','new':'Новые гости','repeat':'Вернувшиеся гости',
         'days':'Дни с визитами','minutes':'Минуты по записям',
         'total_revenue':'Выручка','service_revenue':'Услуги по кассе','goods_revenue':'Товары',
         'certificate_revenue':'Сертификаты','abonement_revenue':'Абонементы','salary':'Начислено','margin_after_salary':'Маржа после ЗП мастеров'}
MONEY={'services','ticket','paid','total_revenue','service_revenue','goods_revenue','certificate_revenue','abonement_revenue','salary','margin_after_salary'}

def line(k,rows,name=None):
    a,b=(r.get(k,0) for r in rows)
    if a is None or b is None:return ''
    unit=' ₽' if k in MONEY else ''
    return f'{name or METRICS[k]} {fmt(a)}{unit} → {fmt(b)}{unit} ({percent(a,b)})'

def conclusion(rows,metric):
    k={'overview':'count','guests':'unique'}.get(metric,metric)
    a,b=(r.get(k,0) for r in rows)
    if a is None or b is None:return 'Для выбранного показателя не хватает данных за один из периодов.'
    if not a and not b:return METRICS[k]+' · в обоих периодах ноль.'
    if a==b:return METRICS[k]+' · без изменений.'
    if abs(a-b)<1:return METRICS[k]+' · изменение меньше рубля ('+percent(a,b)+').'
    unit=' ₽' if k in MONEY else ''
    msg=METRICS[k]+' · '+('снижение' if b<a else 'рост')+' на '+fmt(abs(b-a))+unit+' ('+percent(a,b)+').'
    if k=='count' and a and b:
        s0,s1=(r['services'] for r in rows)
        if b<a and s1*a>s0*b:
            msg+=' Рост среднего чека '+('частично смягчил падение суммы услуг.' if s1<s0 else 'компенсировал снижение числа визитов.')
        elif b>a and s1*a<s0*b:msg+=' При этом средний чек снизился.'
    return msg

def scope_title(f):
    fields=[' · '.join(f['tags']) or ('По мастерам' if f.get('team') else 'Весь салон')]
    if f['weekday']:fields.append(['','пн','вт','ср','чт','пт','сб','вс'][f['weekday']])
    if f['hour'] or f['until']!=24:fields.append(f"{f['hour']:02d}:00–{f['until']:02d}:00")
    return ' · '.join(fields)

def heading(span,d,f):
    basis='Год к году' if span[0]==tuple(dates_back(day,1) for day in span[1]) else 'Сравнение периодов'
    at=(' · до '+d.now.strftime('%H:%M')+' МСК в последний день обоих периодов') if span[1][1]==d.day else ''
    return interval(span[0])+' → '+interval(span[1])+' · '+basis+' · '+scope_title(f)+at

def cash(yc,d,f,labels):
    """Read both sides with the same existing ledger calculation. Never infer payments."""
    from club_api import calculate_period_finance
    span=windows(f)
    if f['hour'] or f['weekday'] or f['until']!=24:
        raise Clarify('Для кассы и начислений нужны целые даты без фильтра по часам или дням недели.')
    if any((end-start).days>=31 for start,end in span):
        raise Clarify('Для сверки с финансовым отчётом выбери период до 31 дня. Сумма услуг по визитам считается отдельно.')
    notes=[]
    if span[1][1]==d.day:
        if any(start==end for start,end in span):
            raise Clarify('День ещё не завершён. Для сравнения кассы нужны закрытые дни.')
        span=tuple((start,end-DAY) for start,end in span)
        notes.append('Касса сравнивается по полным дням. Последний день исключён из обоих периодов.')
    data=[calculate_period_finance(yc,str(a),str(b),now_dt=d.now) for a,b in span]
    payroll=f['metric']=='payroll'
    margin_mode=f['metric']=='margin'
    keys=['total_revenue','service_revenue','goods_revenue','certificate_revenue','abonement_revenue']
    if margin_mode:
        keys=['total_revenue','service_revenue','salary','margin_after_salary']
    if f['tags'] or f['team']:
        keys=['salary'] if payroll else ['service_revenue']
        names=f['tags'] or list(labels.values())
        def values(report,name):
            item=report['by_staff_id'][next(i for i,n in labels.items() if n==name)]
            return dict(service_revenue=item['gross'],salary=item['salary'])
        if len(names)==1:
            rows=[values(r,names[0]) for r in data]
            lines=[line(k,rows) for k in keys]
        else:
            lines=[line(keys[0],[values(r,name) for r in data],name) for name in names]
        notes.append('По мастерам показаны '+('начисления.' if payroll else 'только привязанные к мастеру оплаты услуг.'))
    else:
        if payroll:keys=['salary']
        rows=[dict(r,salary=r.get('hired_salary_total'),
                   margin_after_salary=(int(r['total_revenue'])-int(r['hired_salary_total'])) if (r.get('total_revenue') is not None and r.get('hired_salary_total') is not None) else None)
              for r in data]
        if not all(k in r and r[k] is not None for r in rows for k in keys):raise Clarify('По кассе получены неполные данные.')
        lines=[line(k,rows) for k in keys]
        if payroll:notes.append('Сумма начислений наёмным мастерам.')
        if margin_mode:notes.append('Маржа посчитана как выручка по кассе минус начисленная ЗП наёмных мастеров (без учёта аренды, расходников и налогов).')
    return '\n'.join([heading(span,d,f),*lines,*notes])

def render(yc,d,f,labels):
    metric=f['metric']
    if metric in ('finance','payroll','margin'):
        try:return cash(yc,d,f,labels)
        except Clarify as err:
            if 'до 31 дня' not in str(err) or metric in ('payroll','margin'):raise
            notice=str(err)
        except Exception:raise Clarify('Не удалось сверить финансовый отчёт по обоим периодам. Нет подтверждённых цифр.') from None
    else:notice=''
    groups=visit_rows(d,f,labels)
    rows=groups[f['barber']]
    notes=[]
    if notice:notes.append(notice)
    if metric=='finance':metric='overview'
    main={'guests':'unique','overview':'count'}.get(metric,metric)
    fields=['count','services','ticket','paid']
    if metric in ('guests','new','repeat') or f['full']:fields+=['unique','new','repeat']
    if f['full'] or metric=='minutes':fields+=['days','minutes']
    if main in fields:fields=[main]+[k for k in fields if k!=main]
    if f['team'] or len(f['tags'])>1:
        names=f['tags'] or sorted((s for s in groups if s),key=lambda name:groups[name][1]['count']-groups[name][0]['count'])
        if f['team'] and not f['tags']:names+=[v for v in labels.values() if v not in names]
    else:names=[]
    if not any(r['count'] for r in rows):notes.append('За оба периода нет состоявшихся визитов с услугами по этим условиям.')
    if any(r['unlinked'] for r in rows) and 'unique' in fields:
        notes.append('Визиты без карточки гостя входят в сумму услуг, но исключены из подсчёта гостей.')
    if 'unique' in fields:
        notes.append('Гость учитывается один раз за период. Новый — первый визит в истории '+('к этому мастеру.' if f['barber'] else 'салона.'))
    if any(r['paid'] is None for r in rows):notes.append('Оплаченные услуги не сравниваю, часть отметок об оплате отсутствует.')
    if any(not r['count'] for r in rows):notes.append('Средний чек можно сравнить только при наличии визитов с обеих сторон.')
    if f['full'] or metric=='minutes':notes.append('Учитываю дни с визитами и длительность самих записей. Для загрузки нужны также часы смен.')
    body=[conclusion(rows,metric),'',heading(windows(f),d,f)]
    body.extend(value for k in fields if (value:=line(k,rows)))
    if names:
        splits=['count','services','ticket','paid','unique','new','repeat'] if f['full'] else [main]
        for k in splits:
            values=[line(k,groups[n],n) for n in names]
            if any(values):
                body.append('По мастерам · '+METRICS[k].lower())
                body.extend(x for x in values if x)
        if 'unique' in splits:notes.append('Один гость может посещать нескольких мастеров. Для каждого мастера первый визит считается отдельно.')
    if d.now.timestamp()-float(d.data.get('updated',0))>900:notes.append('Обновление YCLIENTS задерживается. Срез визитов на '+d.asof+' МСК.')
    return '\n'.join(body+notes)


# The live owner agent enters here with structured values. Legacy resolve()
# remains for replaying historical report fixtures only, never for routing.
def tool_date(value):
    try:
        parsed = date.fromisoformat(value)
        if str(parsed) != value or not 2010 <= parsed.year <= 2099:
            raise ValueError
        return parsed
    except (TypeError, ValueError):
        raise Clarify('Уточни дату в формате ГГГГ-ММ-ДД.') from None


def report_range(start_date, end_date, today):
    lo, hi = tool_date(start_date), tool_date(end_date)
    if hi > today and hi <= month_end(today):
        hi = today
    if not lo <= hi <= today:
        raise Clarify('Для отчёта нужны прошедшие даты или текущий месяц по сегодня.')
    return lo, hi


def _metrics(row):
    result = dict(visits=row['count'], services_rub=row['services'],
                  average_check_rub=None, paid_services_rub=row['paid'],
                  unique_guests=row['unique'], new_guests=row['new'],
                  returning_guests=row['repeat'], unlinked_visits=row['unlinked'],
                  visit_days=row['days'], minutes=row['minutes'])
    if row['ticket'] is not None:
        result['average_check_rub'] = int(row['ticket'].quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    return result


VISIT_FOCUS = dict(overview='count', visits='count', guests='unique', new='new',
                   repeat='repeat', services='services', ticket='ticket', paid='paid',
                   days='days', minutes='minutes')
_GUEST_FIELDS = {'unique': 'уникальных клиентов', 'new': 'новых клиентов',
                 'repeat': 'вернувшихся клиентов'}


def _leaders(groups, codes, i, key):
    # A tie at zero or a missing identity is not a winner.
    best = max((groups[c][i][key] or 0 for c in codes), default=0)
    return [c for c in codes if groups[c][i][key] == best] if best > 0 else []


def _master_lines(groups, codes, key):
    names = sorted(codes, key=lambda c: (groups[c][1][key] is None, -(groups[c][1][key] or 0)))
    lines = ['По мастерам · ' + METRICS[key].lower()]
    for code in names:
        value = line(key, groups[code], code)
        if not value:
            # A missing baseline should not hide today's identified guests.
            before, after = (r[key] for r in groups[code])
            unit = ' ₽' if key in MONEY else ''
            def show(n):
                return 'нет данных' if n is None else fmt(n) + unit
            value = f'{code} {show(before)} → {show(after)}'
        lines.append(value)
    return lines


def _guest_headline(groups, codes, key):
    winners = _leaders(groups, codes, 1, key)
    if not winners:
        if any(groups[c][1]['unlinked'] for c in codes):
            return 'По привязанным карточкам лидера определить не удалось.'
        return 'За выбранный период нет ' + _GUEST_FIELDS[key] + ' у этих мастеров.'
    count = fmt(groups[winners[0]][1][key])
    title = 'Лидер' if len(winners) == 1 else 'Первое место делят'
    amount = count if len(winners) == 1 else 'по ' + count
    return f'{title} {", ".join(winners)} · {METRICS[key].lower()} — {amount} по привязанным карточкам.'


def compare_visit_metrics(d, labels, start_date, end_date, compare_to='previous',
                          group_by_master=False, staff_code=None,
                          weekday=None, hour_from=None, hour_to=None, metric='overview'):
    """One indexed pass. Same identity and same Moscow cut-off for every KPI."""
    lo, hi = report_range(start_date, end_date, d.day)
    if metric not in VISIT_FOCUS:
        raise Clarify('Уточни показатель для сравнения.')
    main = VISIT_FOCUS[metric]
    if compare_to not in ('previous', 'year') or staff_code is not None and staff_code not in labels.values():
        raise Clarify('Проверь базу сравнения и код мастера.')
    begin = 0 if hour_from is None else hour_from
    end = 24 if hour_to is None else hour_to
    if not 0 <= begin < end <= 24 or weekday is not None and not 1 <= weekday <= 7:
        raise Clarify('Уточни часы и день недели.')
    (left, right), _ = pair(lo, hi, 'year' if compare_to == 'year' else 'equal', 'dates')
    notes = []
    if right - left != hi - lo:
        # Keep the end-of-window cut-off aligned across February 29.
        left = right - (hi - lo)
        notes.append('Из-за високосного года начало базы сдвинуто для одинакового числа дней.')
    f = dict(start=str(lo), end=str(hi), base_start=str(left), base_end=str(right),
             comparison=compare_to, weekday=weekday or 0, hour=begin, until=end,
             barber=staff_code or '', tags=[staff_code] if staff_code else [],
             team=group_by_master and not staff_code, metric=metric, full=True, report=True)
    groups = visit_rows(d, f, labels)
    rows = groups[f['barber']]
    codes = tuple(labels.values())
    if end_date != str(hi):
        notes.append('Будущие дни исключены из факта.')
    if any(r['unlinked'] for r in rows):
        notes.append('Визиты без привязанной карточки исключены только из подсчёта гостей.')
    if f['team']:
        notes.append('За период гость учитывается один раз у каждого посещённого мастера и один раз в салоне. '
                     'Новые у мастера — впервые у него, в салоне — впервые в салоне.')
        if 'Другие мастера' in groups and 'Другие мастера' not in codes:
            notes.append('Визиты вне списка мастеров входят только в итог салона.')
    if any(r['paid'] is None for r in rows):
        notes.append('Часть отметок об оплате отсутствует.')
    if d.now.timestamp() - float(d.data.get('updated', 0)) > 900:
        notes.append('Обновление задерживается. Срез YCLIENTS на ' + d.asof + ' МСК.')
    def side(i, span):
        values = dict(start_date=str(span[0]), end_date=str(span[1]), **_metrics(rows[i]))
        if f['team']:
            values['by_master'] = {code:_metrics(groups[code][i]) for code in codes}
            values['guest_leaders'] = _leaders(groups, codes, i, 'unique')
        return values
    fields = ('count', 'services', 'ticket', 'paid', 'unique', 'new', 'repeat')
    card = []
    if f['team'] and main in _GUEST_FIELDS:
        card.append(_guest_headline(groups, codes, main))
    card.append(heading(windows(f), d, f))
    order = [main] + [k for k in fields if k != main]
    if main in _GUEST_FIELDS:
        order = [main, 'count']
    card.extend(v for k in order if (v := line(k, rows)))
    if f['team']:
        card.extend(_master_lines(groups, codes, main))
    card.extend(notes)
    return dict(source='YCLIENTS · состоявшиеся визиты с услугами, не касса',
                staff_code=staff_code, compare_to=compare_to,
                weekday=weekday, hour_from=begin, hour_to=end,
                last_day_cutoff_msk=d.now.strftime('%H:%M') if hi == d.day else None,
                baseline=side(0,(left,right)), current=side(1,(lo,hi)), notes=notes,
                change_percent={k:percent(rows[0][k], rows[1][k]) for k in fields},
                _filters=f, _card='\n'.join(card))

