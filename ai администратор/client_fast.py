"""Short reads for the authenticated text chat. No actions or shared guest state."""
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import BoundedSemaphore

import maya_slots

SECONDS = 4.0  # Leave time for saving and delivery to the phone.
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix='admin-read')
_CAPACITY = BoundedSemaphore(8)


class Elapsed(Exception):
    """No more read budget. A late read may finish, but cannot trigger a second turn."""


def remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise Elapsed
    return left


def bounded(deadline, function, *args, **kwargs):
    """Only for isolated reads and model inference. No queue of abandoned requests."""
    if deadline is None:
        return function(*args, **kwargs)
    if not _CAPACITY.acquire(timeout=remaining(deadline)):
        raise Elapsed
    def work():
        remaining(deadline)
        return function(*args, **kwargs)
    try:
        task = _POOL.submit(work)
    except BaseException:
        _CAPACITY.release()
        raise
    task.add_done_callback(lambda _: _CAPACITY.release())
    try:
        result = task.result(timeout=remaining(deadline))
        # A completed future can be observed after the caller's deadline.
        remaining(deadline)
        return result
    except (Elapsed, TimeoutError):
        task.cancel()
        raise Elapsed from None


def read(deadline, dispatch, *args):
    scope = maya_slots.admin_parallel_reads.set(True)
    until = maya_slots.admin_read_until.set(deadline - .1)
    try:
        return dispatch(*args)
    finally:
        maya_slots.admin_read_until.reset(until)
        maya_slots.admin_parallel_reads.reset(scope)


def normalize(text):
    return ' '.join(text.casefold().replace('ё', 'е').strip(' .!?,').split())


def simple(text):
    q = normalize(text)
    if q in ('здравствуйте','привет','доброе утро','добрый вечер','добрый день','привет майя','майя привет'):
        return 'Здравствуйте! Подобрать вам время для стрижки или подсказать по услугам?'
    if q in ('адрес','где вы','где вы находитесь','какой у вас адрес','ваш адрес','подскажите адрес','где находится барбершоп'):
        return 'Мы в Ставрополе, на улице Лермонтова, 343. Ждём вас каждый день с 10:00 до 21:00.'
    if q in ('режим работы','до скольки вы работаете','до скольких вы работаете','часы работы','когда вы открываетесь','какой у вас график работы'):
        return 'Мы работаем ежедневно с 10:00 до 21:00. Подобрать удобное время?'
    return None


_SERVICES = {
    'стрижка': 'Мужская стрижка', 'мужская стрижка': 'Мужская стрижка',
    'детская стрижка': 'Детская стрижка', 'моделирование бороды': 'Моделирование бороды',
    'оформление бороды': 'Моделирование бороды', 'борода': 'Моделирование бороды',
}
_SLOT_WORDS = set(('какие какие-нибудь какое какой кто есть ли свободны свободен свободно свободное '
                   'свободные свободный доступные доступно время места место окна окон окно окошки окошко '
                   'слоты слот на у к во в и или для из мастеров мастера мастер всех любой любого '
                   'покажи покажите подскажи подскажите пожалуйста мне можно все утром днем вечером').split())
_BOOK_SEARCH = re.compile(r'\b(?:(?:я )?(?:хочу|хотел(?:а)? бы|могу ли я)|можно(?: ли)?(?: мне)?) записаться\b')
_SERVICE_PHRASES = (
    (r'\b(?:мужскую |мужская )?стрижк[ау]\b', 'Мужская стрижка'),
    (r'\b(?:оформление|моделирование) бороды\b','Моделирование бороды'),
)


def booking_search(text):
    """A request to look for an appointment, never permission to modify one."""
    q = normalize(text)
    return bool(_BOOK_SEARCH.search(q) and not re.search(
        r'\b(?:не|нет|вместо|уже|отмен\w*|перен\w*|перепис\w*|измен\w*|помен\w*|'
        r'запиши\w*|запись|записи|подтверд\w*|оплат\w*)\b', q))


def matching_windows(windows, text):
    """Never present a different service as the requested one on a timeout."""
    q = normalize(text)
    expected = []
    for expr, title in _SERVICE_PHRASES:
        if re.search(expr, q):
            expected.append(title)
            q = re.sub(expr, ' ', q, count=1)
    if not expected or re.search(
            r'детск|бород|стриж|ножниц|фейд|уклад|брить|машинк|тониров|уход|эпиляц|камуфляж|комплекс', q):
        return []
    return [row for row in windows if row.get('services') == expected]


def plan(question, recent, domain, days, date_re, masters, forms):
    """Only unambiguous self-contained questions. Preserve the model for follow-ups."""
    q = normalize(question)
    previous = normalize(' '.join(item['content'] for item in recent[-2:]))
    if len(q)>140 or not q or '[' in q:
        return None
    if domain == 'service_catalog':
        match = re.fullmatch(r'(?:сколько стоит|цена на|стоимость|цена) (.+)', q)
        if not match:
            return None
        key = re.sub(r'стрижк[уи]$', 'стрижка', match[1]).replace('мужскую ', 'мужская ').replace('мужской ', 'мужская ')
        if key in _SERVICES and not re.search(r'\b(?:к|у|мастер\w*)\b', previous):
            return ('price', _SERVICES[key], [('get_services', {})])
        return None
    if not days or len(days)>2 or len(days)!=len(set(days)):
        return None
    plain = ' '.join(date_re.sub(' ',q).replace(',',' ').split())
    if domain == 'staff_schedule' and re.fullmatch(r'кто (?:из мастеров )?(?:работает|на смене)(?: и)?', plain):
        return ('shifts', None, [('who_works', {'dates':days})])
    looking = booking_search(q)
    if domain != 'booking_availability':
        return None
    if looking:
        plain = _BOOK_SEARCH.sub(' ', plain, count=1)
    service = None
    for expr, title in _SERVICE_PHRASES:
        if re.search(expr,plain):
            service=title
            plain = re.sub(expr,' ',plain,count=1)
            break
    words = set(plain.split())
    matches = [name for name in masters if words & forms(name)]
    if looking and (not service or words & {'утром', 'днем', 'вечером'}):
        return None
    if len(matches)>1 or not (looking or words.intersection({'окна','окно','окошки','окошко','слоты','слот','время','места','место','свободен','свободны'})):
        return None
    args = {}
    if matches:
        args['staff_name'] = matches[0]
        words -= forms(matches[0])
    elif previous and (re.search(r'\b(?:нему|него|мастеру|мастера)\b', previous)
                       or any(set(re.findall(r'[\w-]+',previous)) & forms(n) for n in masters)):
        return None
    if words - _SLOT_WORDS or (not service and re.search(r'бород|детск|ножниц|фейд|уклад|брить|машинк|тониров|уход|эпиляц|камуфляж|комплекс',previous)):
        return None
    args['service_names'] = [service or 'Мужская стрижка']
    return ('slots',None,[('get_available_slots',dict(args,date=d)) for d in days])


def price(title, catalog):
    if not isinstance(catalog,list):
        return None
    found=[row for row in catalog if isinstance(row,dict) and normalize(str(row.get('title')))==normalize(title)]
    if len(found)!=1:
        return None
    row=found[0]
    low=row.get('price_min',row.get('price'))
    high=row.get('price_max',low)
    if any(type(n) not in (float,int) or not 0<n<1000000 or n!=int(n) for n in (low,high)) or low!=high:
        return None
    return f'{title} — {int(low):,} ₽. Подобрать удобное время?'.replace(',', ' ')


def shifts(data, dates, label):
    days=data.get('days') if isinstance(data,dict) else None
    if not days or {day.get('date') for day in days}!=set(dates):
        return None
    lines=[]
    for day in days:
        names=[row.get('name') for row in day.get('working', [])]
        if not names or not all(names) or day.get('unknown'):
            return None
        lines.append(label(day['date']) + (' работает ' if len(names)==1 else ' работают ') + ', '.join(names) + '.')
    return '\n'.join(lines)+'\nПосмотреть свободные окна?'


def unavailable(domain):
    if domain in {'booking_availability','staff_schedule','service_catalog'}:
        return ('Пока не удалось сверить данные с салоном. Вы можете посмотреть услуги и свободное время в онлайн-записи.',
                None, {'kind':'widget','widget':'book'})
    if domain == 'client_bookings':
        return ('Не успела проверить ваши визиты. Их можно посмотреть в разделе «Мои записи».',
                None, {'kind':'widget','widget':'mybookings'})
    return 'Не успела получить точный ответ. Попробуйте, пожалуйста, чуть позже.',None,None
