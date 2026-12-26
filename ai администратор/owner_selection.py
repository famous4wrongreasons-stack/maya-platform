"""Owner-only, per-turn references. Neither storage handles nor guest keys are model inputs."""
from __future__ import annotations
import copy
from datetime import date
import re
import owner_sandbox_cohorts as store

PUSH = ('inspect_push_audience','propose_push_broadcast')
VISITS = 'check_group_visits'
METRICS = ('compare_visit_metrics','analyze_guest_loyalty','analyze_guest_flow')
GROUP_TOOLS = (*METRICS, *PUSH, 'query_guest_cohort','analyze_cohort_slice','run_analytics_python','manage_called_guests',VISITS)
REFERENCE = re.compile(
    r'(?ix)(?:\b(?:эти[хм]?|те[хм]|те|всем|исходных|первоначальных)\s*|'
    r'\b(?:из|среди|для|по|у)\s+(?:всех\s+|(?:той\s+)?групп[ые]\s+из\s+)?)(\d{1,6})(?!\d|'
    r'\s*(?:[./]\d|₽|%|руб|дн|визит|раз|мастер|барбер|месяц|недел|лет|год|январ|феврал|март|апрел|ма[йя]|ию[нл]|август|сентябр|октябр|ноябр|декабр))')
_POINTER = re.compile(r'(?i)\b(?:(?:из|для|среди|по|у|кому из|сколько из)\s+(?:них\b|этих\b|тех\b|этим\b|тем\b|списка\b)|'
                      r'(?:они|их)\s+(?:принес|принос|пришл|были|ходил|потрат|оставил|записа|визит|чек|выруч)|(?:сколько|когда)\s+они\b|'
                      r'эти[хм]?\s+(?:гост|клиент|человек|люд)|(?:эт|то|данн|прошл|полученн)\w*\s+(?:спис[ок]|групп|выборк)|'
                      r'(?:открой|покажи|выведи|дай)\s+(?:этот\s+|тот\s+|последн\w*\s+|полученн\w*\s+|весь\s+)?спис(?:ок|ком)\b|'
                      r'оставш\w*|из них|скольким из|им\s+(?:можно|пуш|отправ|напис)|(?:напиш|отправ|покаж|сдела)\w*\s+им\b)|'
                      r'^(?:ну\s+|давай\s+|пожалуйста\s+)?(?:открой|покажи|выведи|дай)\s+(?:их|список|гостей|клиентов)[.!?\s]*$')
_QUICK_OPEN = re.compile(
    r'(?i)^(?:ну\s+|давай\s+|пожалуйста\s+|можешь\s+)?(?:открой|покажи|выведи|дай)'
    r'(?:\s+(?:мне|этот|тот|последний|полученный|весь|его|это))*\s+(?:список|их|гостей|клиентов)[.!?\s]*$'
)
_WHOLE = re.compile(r'(?i)\b(?:(?:в целом |снова )?по (?:салону|базе)\b|(?:вс[яею]|всей|полной|всему)\s+(?:баз|салон|приложен)|(?:по|во)\s+всем[у]?\s+(?:салон|приложен|гост|клиент)|с нуля|нов\w* (?:выборк|групп|список)|заново по баз)')
_OUTREACH = re.compile(r'(?i)\b(?:пуш\w*|push\w*|рассыл\w*|рекламн\w* согласи\w*|согласи\w* на (?:уведомлен|реклам)|можно (?:отправить|написать))')
_SEND_CLAIM = re.compile(
    r'(?i)(?:\b(?:пуш\w*|push\w*|рассыл\w*|получател\w*|согласи\w*)\b[^.!?]{0,60}\d\s*(?:чел|гост|клиент|адрес|получател)|'
    r'\d\s*(?:чел|гост|клиент|адрес|получател)[^.!?]{0,60}\b(?:пуш\w*|push\w*|рассыл\w*|согласи\w*)|'
    r'(?:можем|можно|предлагаю|давай|готов\w*)\s+(?:им\s+)?(?:напис|отправ|разосл)\w*[^.!?]{0,45}(?:пуш|push|им\b|всем|гост|клиент|\d))')
_FOLLOW = re.compile(r'(?i)^(?:а\s+)?(?:сколько|кто|кому|скольким|теперь|остал|отфильтру|убери|исключ|оставь|проверь|разбей|покажи из|давай|да\b|перепроверь)')
_ERROR = 'Не удалось подтвердить состав этой группы. Открой исходную выборку заново. Подставлять других гостей не буду.'
_NO_GROUP = 'В прошлом ответе не было подтверждённого списка гостей. По каким условиям собрать группу для проверки?'
_DISCUSS = ('Владелец обсуждает идею. Ответь прямо на его вопрос, учти названные им препятствия и предложи '
            'практичный вариант. Не подменяй совет проверкой пушей, не называй непроверенные размеры групп '
            'и не обещай, что гости получат сообщение.')
_PUSH_FOLLOW = re.compile(r'(?i)^(?:а\s+)?(?:да(?:вай)?\b|подготовь|отправь|покажи|кому\b|скольк|скольким|проверь|сделай|для них\b)')
_IDEA = re.compile(r'(?i)\b(?:как\b|что если|иде[яию]|посоветуй|придумай|вариант\w*|стоит ли|почему|объясни|без (?:пуш|push|рассыл))')
_TARGET = re.compile(r'(?i)\b(?:кому|кого|сколько|скольким|проверь|посчитай|покажи|подготовь|отправь|разошли|выведи|получател\w*|охват\w*)\b')
_UNVERIFIED_PUSH = re.compile(r'(?i)(?:получателей\s+(?:для\s+)?(?:пуш\w*|push\w*)?\s*нет|'
    r'нет\s+(?:доступных\s+)?получателей|рассылка не подготовлена|в исходной группе\s*[—:-]\s*\d|'
    r'никому (?:нельзя|не получится) (?:отправить|написать)|(?:отправила|разослала|подготовила) (?:пуш|рассыл))')

class Missing(ValueError):
    pass

def old_entry(req):
    # Also recover the still-live lists created before this release.
    cf=(req or {}).get('context_filters') or {}
    if store.valid_token(cf.get('sandbox_token')):
        return dict(token=cf['sandbox_token'],count=req['context_count'],kind='list',python=True)

def _reference(q):
    for m in REFERENCE.finditer(q):
        # Numbers with only a preposition (e.g. «по 10») need an explicit person unit.
        if re.search(r'(?i)список\s+$',q[:m.start()]):continue
        if not re.search(r'(?i)(?:эти|тех|тем|всем|групп|исходн|первоначальн)',m[0]) and not re.match(
                r'\s*(?:гост|клиент|человек|людей|постоян|кто|сколько|кому|уже|какие|подход|можно|пуш)',q[m.end():],re.I):
            continue
        return int(m[1])

def _entries(turn):
    return [e for e in turn.get('selections',[]) if isinstance(e,dict) and store.valid_token(e.get('token')) and type(e.get('count')) is int]

def _day_visit_schema():
    return dict(type='function',function=dict(name=VISITS,description=(
        'Проверить, кто из выбранной группы уже приходил в период. Только состоявшиеся визиты, '
        'уникальные гости. Без staff_code проверяет весь салон. Можно показать пришедших или остальных.'),
        parameters=dict(type='object',additionalProperties=False,required=['start_date','end_date'],properties={
            'start_date':{'type':'string','maxLength':10},'end_date':{'type':'string','maxLength':10},
            'staff_code':{'type':'string','maxLength':5},
            'show':{'type':'string','enum':['visited','absent','counts']}})))

class Session:
    def __init__(self,context,python):
        self.q=context['question'].strip()
        self.python=python
        self.refs={}
        self.resolved={}
        self.new=[]
        self.count=None
        self.report=None
        self.audience=None
        self.checked=False
        self.incomplete=False
        self.refresh_failed=False
        self.failure=None
        self.active=None
        self.plan_code=None
        self.requested=_reference(self.q)
        self.whole=bool(_WHOLE.search(self.q))
        self.pointer=bool(_POINTER.search(self.q))
        if self.pointer:self.whole=False
        self.outreach=bool(_OUTREACH.search(self.q))
        self.requires_check=bool(self.outreach or self.requested is not None or re.search(r'(?i)сколько|прове[рь]|приходи|визит|пришл|ходил|записа[нл]|посчита|покажи|выведи',self.q))
        self.focus=None
        self.outreach_context=False
        hist=context.get('history') or []
        last=hist[-1] if hist else {}
        # A previous calculation is not permission to re-run it on a different topic.
        self.discuss=bool(_IDEA.search(self.q) and not _TARGET.search(self.q))
        if self.discuss:self.requires_check=False
        self.push_request=bool(not self.discuss and (self.outreach or re.search(
            r'(?i)\b(?:уведомлени\w*|получател\w*|оповещени\w*|разошли|разослать)', self.q)))
        if (not self.outreach and _PUSH_FOLLOW.search(self.q) and not self.discuss
                and _OUTREACH.search(str(last.get('question','')))
                and any(x.get('name') in PUSH for x in last.get('reads',[]) if isinstance(x,dict))):
            self.push_request=True
        for i,t in enumerate(reversed(hist)):
            if i<3 and any(x.get('name') in PUSH for x in t.get('reads',[]) if isinstance(x,dict)):
                self.outreach_context=True
            for entry in reversed(_entries(t)):
                if len(self.refs)>=24 and self.requested!=entry['count']:continue
                self.refs['G'+str(len(self.refs)+1)]=entry
                # G1 means newest stored snapshot, not necessarily what the last
                # message was about. Never infer identity from a count in prose.
                if i==0 and len(self.refs)==1 and entry.get('focus',True):
                    if entry.get('kind') not in PUSH or 'focus' in entry or _OUTREACH.search(str(t.get('question',''))):
                        self.focus='G1'
        self.forced=None
        self.subgroup_hint=None
        self.legacy_list=False
        self.legacy_filter=None
        if self.requested is not None:
            matches=[r for r,e in self.refs.items() if e['count']==self.requested]
            if not matches and not python and not self.outreach and re.search(r'(?i)\bспис(?:ок|ка|ку)\b',self.q):
                # A pre-feature retention offer contains no identities. It may only open
                # a clearly labelled NEW read-only directory for an unambiguous status.
                self.legacy_list=True
                for turn in reversed(hist[-5:]):
                    prior=str(turn.get('reply',''))
                    if turn.get('selections') or str(self.requested) not in prior:continue
                    found=re.findall(r'(?i)(потерян\w*|риска|недавн\w* визит)\b[^.!?\d]{0,80}?(?<!\d)'+str(self.requested)+r'(?!\d)',prior)
                    if not found and re.search(r'(?i)из этих\s*'+str(self.requested)+r'(?!\d)',prior):
                        found=re.findall(r'(?i)(потерян\w*|риска|недавн\w* визит)\b',prior)
                    if len(found)==1:
                        self.legacy_filter='lost' if found[0].lower().startswith('потерян') else 'risk' if found[0].lower()=='риска' else 'active'
                    break
            elif not matches:
                if python and not self.pointer:
                    # Do not block when owner mentions a count (e.g. "44 клиентам давшим согласие" or "из 180 человек")
                    # without an exact matching saved card: let Python/push tools verify the exact audience on the server.
                    self.subgroup_hint=self.requested
                else:
                    self.failure=f'В истории нет подтверждённого списка на {self.requested} чел. '
                    if self.refs:self.failure+='Последняя выборка содержит '+str(self.refs['G1']['count'])+' чел. '
                    self.failure+='Каких гостей проверить?'
            else:
                self.forced=matches[0]
                if len(matches)>1:
                    try:
                        first=self._load(self.forced)
                        if any(self._load(r)!=first for r in matches[1:] if store.resolve(503759,self.refs[r]['token']) is not None):
                            self.failure='Нашла несколько разных групп такого размера. Уточни, какую из них открыть.'
                    except Missing:
                        self.failure=_ERROR
        elif self.pointer:
            self.forced=self.focus
        # Advice does not depend on having a frozen recipient list. Analytics
        # in Python mode can reconstruct any subgroup from history; strict binding
        # remains mandatory for Push outreach and non-sandbox flows.
        if python:
            # Free AI mode with Python sandbox: never block turns before the model,
            # never throw "no confirmed list" stubs. Keep G1/G2 refs purely as helpful context.
            self.failure = None
            self.unbound = False
            self.clarify = False
        else:
            strict_bind = (self.pointer and (self.push_request or self.outreach)) or not python
            self.unbound=bool(strict_bind and (self.pointer or self.requested is not None) and not self.forced and not self.legacy_list)
            if self.discuss and self.failure:
                self.unbound=True
                self.forced=self.failure=None
            self.clarify=bool(self.unbound and (self.push_request or self.requires_check))

    def redirect(self,name):
        if self.python:
            return None
        # Return a tool observation, not a chat reply. Let the model continue
        # with the user's question, without reading or publishing an unrelated list.
        if name in PUSH and not self.push_request:
            return _DISCUSS
        if self.unbound and name in (*GROUP_TOOLS,'get_app_audience_and_consents','get_management_report'):
            return 'Состав обсуждаемой группы не установлен. '+_DISCUSS

    def needs_advice_retry(self,answer):
        if self.python:
            return False
        return (self.discuss or self.unbound) and not self.audience and bool(
            _UNVERIFIED_PUSH.search(answer) or _SEND_CLAIM.search(answer))

    def quick_open_ref(self):
        if self.failure or self.legacy_list or self.outreach or not _QUICK_OPEN.match(self.q):
            return None
        ref = self.forced or self.focus or ('G1' if 'G1' in self.refs else None)
        if not ref:
            return None
        entry = self.refs.get(ref)
        if not entry or (entry.get('python') and not self.python):
            return None
        return ref

    def save_context(self,context,out):
        if self.new:
            # Only the final presented result can be referred to implicitly.
            # Any verified guest selection (with or without an immediately opened card)
            # stays focused so "Открой список" or follow-up filters work on the next turn.
            self.new[-1]['focus']=bool(out.get('directory_request') or self.audience or self.report or self.count is not None)
            context['selections']=self.new
        elif self.forced and self.checked:
            # A scoped metric or visit count still refers to the same members.
            context['selections']=[dict(self.refs[self.forced],focus=True)]

    def _load(self,ref):
        entry=self.refs.get(ref)
        if not entry or (entry.get('python') and not self.python):raise Missing(_ERROR)
        if ref not in self.resolved:
            keys=store.resolve(503759,entry['token'])
            if keys is None or len(keys)!=entry['count'] or len(set(keys))!=len(keys):raise Missing(_ERROR)
            self.resolved[ref]=frozenset(keys)
        self.plan_code=entry.get('master')
        return self.resolved[ref]

    def add_tools(self,tools):
        if not self.refs:return tools
        result=[]
        for t in [*tools,_day_visit_schema()]:
            if t['function']['name'] in GROUP_TOOLS:
                t=copy.deepcopy(t)
                t['function']['parameters']['properties']['within_group']={
                    'type':'string','enum':[*self.refs,'current','all'],
                    'description':'Сохранённая группа G1, G2… или current для результата предыдущего шага. all только для нового запроса по салону.'}
            result.append(t)
        return result

    def prompt(self):
        import json
        if self.unbound:return '\nСписок по последнему ответу не закреплён. '+_DISCUSS
        if not self.refs:return ''
        refs={k:{'size':v['count'],'kind':v['kind']} for k,v in self.refs.items()}
        return ('\nГруппы в этом диалоге, от последней к более ранним — '+json.dumps(refs,ensure_ascii=False)+
                '. В уточнениях используй within_group. Для проверки состоявшихся визитов за период вызывай check_group_visits. '
                'Фильтры применяются внутри указанного состава, не повторяй прежние фильтры без необходимости. '
                'Не называй служебные обозначения групп в тексте. Для нового независимого расчёта по салону выбирай all. '
                'Если вопрос о доступности Push, обязательно вызови inspect_push_audience. '
                +(f'Владелец уточняет по подгруппе (~{self.subgroup_hint} чел.) из предыдущего ответа — восстанови её через run_analytics_python (из подходящей сохранённой группы или with within_group="all" по тем же условиям из переписки) и ответь по точным цифрам.' if self.subgroup_hint else
                  'Исходная группа вопроса — '+self.forced+'.' if self.forced else
                  'Ранние списки не относятся автоматически к этой теме.' if not self.focus else ''))

    def choose(self,name,ref):
        if name not in GROUP_TOOLS:return None
        if self.python:
            # Free AI mode: never block the model with _NO_GROUP / _ERROR stubs.
            # Honor explicit valid group refs (G1/G2/current), otherwise run freely on the full salon base.
            if ref == 'current':
                return self.active
            if ref and ref != 'all' and ref in self.refs:
                try:
                    return self._load(ref)
                except Missing:
                    return None
            if ref == 'all':
                return None
            if self.forced and (self.pointer or name == VISITS) and not self.subgroup_hint:
                try:
                    return self._load(self.forced)
                except Missing:
                    return None
            return None
        if self.failure:raise Missing(self.failure)
        if self.unbound:raise Missing(_NO_GROUP)
        if self.legacy_list:
            if name!='query_guest_cohort' or not self.legacy_filter:raise Missing(_ERROR)
            return None
        if name in PUSH and self.refresh_failed:
            raise Missing('Не удалось обновить визиты и записи. Получателей пуша не подтверждаю.')
        if name in PUSH and self.incomplete:raise Missing(_ERROR)
        if self.forced:
            if (ref=='current' or name in PUSH) and self.active is not None:
                if not self.active<=self._load(self.forced):raise Missing(_ERROR)
                return self.active
            return self._load(self.forced)
        if ref=='current' or (self.active is not None and name in (*PUSH,*METRICS) and ref in (None,'all')):
            if self.active is None:raise Missing(_ERROR)
            return self.active
        if self.whole:return None
        if not self.focus:
            if name==VISITS or (not self.python and (ref not in (None,'all') or (name in PUSH and (self.refs or self.outreach_context)))):
                raise Missing(_NO_GROUP)
        elif (name in PUSH and not self.subgroup_hint) or name==VISITS or (_FOLLOW.search(self.q) and ref is None and not self.subgroup_hint):
            if not ref or ref=='all' and (name in PUSH or name==VISITS):ref=self.focus
        if ref and ref!='all':return self._load(ref)
        if name==VISITS or (self.pointer and not self.python):raise Missing(_ERROR)
        return None

    def remember(self,request,keys,kind,*,python=False):
        entry=dict(token=request['context_filters']['sandbox_token'],count=len(keys),kind=kind,python=python)
        if self.plan_code:entry['master']=self.plan_code
        self.new.append(entry)
        self.active=frozenset(keys)
        self.count=len(keys)
        self.checked=True

    def directory(self,d,scope,*,events=False):
        if scope is None:return d
        from owner_sandbox_data import guest_keys
        people=dict(zip(guest_keys(d.people.values()),d.people.items()))
        if not scope<=people.keys():raise Missing(_ERROR)
        scoped=copy.copy(d)
        scoped.people={key:g for k,(key,g) in people.items() if k in scope}
        if events:
            # Visit KPIs are computed from raw events, loyalty from the people index.
            # Restrict both, including linked cards, payments and derived counters.
            from club_insights import Directory
            ids={cid for guest in scoped.people.values() for cid in guest['cids']}
            data=dict(d.data)
            data['contacts']={cid:v for cid,v in d.data['contacts'].items() if int(cid) in ids}
            data['events']=[row for row in d.data['events'] if row[1] in ids]
            rids={str(row[0]) for row in data['events']}
            data['payments']={rid:v for rid,v in d.data.get('payments',{}).items() if str(rid) in rids}
            if 'event_services' in d.data:
                data['event_services']={rid:v for rid,v in d.data.get('event_services',{}).items() if str(rid) in rids}
            scoped=Directory(data,d.now,d.staff)
            if len(scoped.people)!=len(scope):raise Missing(_ERROR)
        return scoped

    def visits(self,d,labels,args,scope):
        if scope is None:raise Missing(_ERROR)
        first,last=map(date.fromisoformat,(args['start_date'],args['end_date']))
        if first>last or first>d.day:raise ValueError('invalid period')
        last=min(last,d.day)
        sid=None
        if 'staff_code' in args:
            sid=next((k for k,v in labels.items() if v==args['staff_code']),None)
            if not sid:raise ValueError('master')
        from owner_sandbox_data import guest_keys
        linked=dict(zip(guest_keys(d.people.values()),d.people.values()))
        if not scope<=linked.keys():raise Missing(_ERROR)
        present=[k for k in linked if k in scope and any((not sid or e[2]==sid) and str(first)<=e[3][:10]<=str(last) for e in linked[k]['past'])]
        seen=set(present)
        missing=[k for k in linked if k in scope and k not in seen]
        show=args.get('show','counts')
        data=dict(group_size=len(scope),start_date=str(first),end_date=str(last),visited_count=len(seen),absent_count=len(missing))
        who=' у '+d.master(sid) if sid else ' в салоне'
        self.report=(f'С {first:%d.%m.%Y} по {last:%d.%m.%Y} из группы в {len(scope)} чел. '
                     f'визит{who} состоялся у {len(seen)}. Без визита за этот период — {len(missing)}.')
        self.checked=True
        return data, (present if show=='visited' else missing if show=='absent' else None)

    def push(self,data,scope):
        n=data['scope_count']
        v=data['visit_matched_count']
        c=data['consented_count']
        p=data['with_active_push_device_count']
        if not (0<=p<=c<=v<=n and p==data['matched_recipients_count'] and (scope is None or len(scope)==n)):
            raise Missing('Количество гостей не совпало при проверке. Повтори расчёт. Рассылку не готовила.')
        source='В исходной группе' if scope is not None else 'В базе салона'
        self.audience=(f'{source} — {n} чел. По визитам и записям подходят {v}. '
                       f'Согласие в приложении есть у {c} из них.\n\n'
                       + (f'Пуш доступен для {p} чел.' if p else 'Получателей для пуша нет.'))
        self.checked=True

    def safe_answer(self,answer,out):
        if self.python:
            # Free AI mode: never clobber Gemini's real answer into a robotic stub.
            if answer and answer.strip():
                return answer
            if self.audience:
                return self.audience + (' Перед отправкой проверь текст и подтверди рассылку на карточке.' if out.get('push_action') else '')
            if self.report:
                return self.report
            if self.count is not None:
                return f'Проверила список. Совпадений — {self.count}.' if self.count else 'В этой выборке совпадений нет.'
            return answer
        if self.failure:return self.failure
        if self.legacy_list and self.count is not None:
            return 'Состав старой группы не сохранился. Это новый список на текущую дату. '+(answer if answer and str(self.count) in answer else f'Сейчас в нём {self.count} чел.')
        if self.audience and self.push_request:
            if out.get('push_action'):
                return self.audience+' Перед отправкой проверь текст и подтверди рассылку на карточке.'
            if (_IDEA.search(self.q) and answer and not re.search(r'\d',answer)
                    and not _SEND_CLAIM.search(answer) and not _UNVERIFIED_PUSH.search(answer)):
                return self.audience+'\n\n'+answer
            return self.audience+' Рассылка не подготовлена.'
        if self.report:return self.report
        if _SEND_CLAIM.search(answer) and (self.outreach or self.refs or self.checked):
            return 'Доступность пушей для этой группы не проверена. Рассылка не подготовлена.'
        if self.forced and self.requires_check and not self.checked:
            return 'Не удалось проверить именно эту группу. Её состав не меняла.'
        if self.count is not None:
            # Do not accept a number for the guest list simply because it also occurs in the question.
            counts=[]
            for m in re.finditer(r'(?i)(?<![\d.,])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)\s*(?:чел(?:овек\w*)?|гост(?:ь|я|ей)|клиент\w*|получател\w*)\b',answer):
                if re.search(r'(?i)\b(?:из|среди)\s+(?:этих\s+|тех\s+)?$',answer[:m.start()]):continue
                counts.append(int(''.join(m[1].split())))
            counts.extend(int(x) for x in re.findall(r'(?i)\b(?:нашла|нашлось|найдено|подходят|совпадений|осталось|получателей|отобрала)\s*[—–:-]?\s*(\d+)',answer))
            wrong_count = bool(counts) and (self.count not in counts if self.count else any(n != 0 for n in counts))
            if not answer or wrong_count or (not self.count and re.search('нашла|вывела|доступн[ыо]|выбрала',answer,re.I)):
                return f'Проверила список. Совпадений — {self.count}.' if self.count else 'В этой выборке совпадений нет.'
        return answer
