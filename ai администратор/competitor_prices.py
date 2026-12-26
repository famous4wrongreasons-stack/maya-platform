"""Public Stavropol menus. Only fixed rates in matching service rows leave this module."""
from concurrent.futures import ThreadPoolExecutor, wait
from html.parser import HTMLParser
from http.client import HTTPSConnection
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit
import re

_SITES = {
    'Barber Project': 'https://barber-project.ru/',
    'OldBoy': 'https://oldboybarbershop.com/stavropol',
    'Покороче': 'https://pokoroche26.ru/uslugi',
}
_CODES = {_SITES['Barber Project']: 'П1', _SITES['OldBoy']: 'П2', _SITES['Покороче']: 'П3'}
_MAX = 1_600_000
_pool = ThreadPoolExecutor(max_workers=len(_SITES), thread_name_prefix='prices')
_lock = Lock()
_cache = {}
_jobs = {}


def tariff_code(url):
    """Fixed references survive missing rows, reorderings and follow-up questions."""
    return _CODES.get(url) if isinstance(url, str) else None


def _read(name):
    url = urlsplit(_SITES[name])
    # No cookies, proxy credentials, redirects, executable content or user parameters.
    client = HTTPSConnection(url.hostname, timeout=3)
    deadline = monotonic() + 5
    try:
        client.request('GET', url.path or '/', headers={'Accept': 'text/html', 'User-Agent': 'MAYA/1.0'})
        with client.getresponse() as response:
            if (response.status != 200 or response.headers.get_content_type() != 'text/html'
                    or response.getheader('Content-Encoding', 'identity') != 'identity'
                    or int(response.getheader('Content-Length', '0')) > _MAX):
                return ''
            buf = bytearray()
            while len(buf) <= _MAX and monotonic() < deadline:
                block = response.read1(min(65536, _MAX + 1 - len(buf)))
                if not block:
                    if response.length or not buf.rstrip().lower().endswith(b'</html>'):
                        return ''
                    return buf.decode('utf-8')
                buf.extend(block)
            return ''
    finally:
        client.close()


class _Menu(HTMLParser):
    """Retain only visible text and parent context. No script or metadata matches."""
    def __init__(self):
        super().__init__()
        self.stack = []
        self.texts = set()
        self.title = ''
        self.rows = []
        self.tabs = {}
        self.panels = {}

    def handle_starttag(self, tag, attrs):
        if tag in ('area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'):
            return
        if len(self.stack) > 100:
            raise ValueError('unexpected layout')
        d = dict(attrs)
        self.stack.append((tag, set((d.get('class') or '').split()), d))

    def handle_endtag(self, tag):
        for pos in range(len(self.stack)-1, -1, -1):
            if self.stack[pos][0] == tag:
                del self.stack[pos:]
                return

    def handle_data(self, raw):
        if not self.stack or len(raw) > 500 or not raw.strip():
            return
        if any(t in ('script','style','noscript','template') or 'hidden' in a for t,_,a in self.stack):
            return
        text = ' '.join(raw.casefold().split())
        tag, cls, attrs = self.stack[-1]
        if tag == 'title':
            self.title = text
            return
        self.texts.add(text)
        for parent, classes, data in reversed(self.stack):
            if ((parent == 'tr' and 'price-table__row' in classes) or
                    (parent == 'div' and 'price__item' in classes)):
                if not self.rows or self.rows[-1][0] is not data:
                    self.rows.append((data, []))
                self.rows[-1][1].append((cls, text))
                return
            if parent == 'select' and 't395__select' in classes and tag == 'option':
                self.tabs[text] = 'rec' + attrs['value']
                return
            if parent == 'div' and 't-rec' in classes and 'tn-atom' in cls:
                self.panels.setdefault(data['id'], []).append(text)
                return


def _amount(label, bare=False):
    if re.fullmatch(r'(?:[1-9][0-9]{2,4}|[1-9][0-9]? [0-9]{3})' + ('' if bare else ' ?₽'), label):
        return int(label.replace(' ', '').rstrip('₽'))
    raise ValueError('not a fixed rate')


def _parse(name, html):
    if name not in _SITES:
        return []
    menu = _Menu()
    menu.feed(html)
    menu.close()
    if name.casefold() not in menu.title or 'ставропол' not in menu.title:
        return []
    if name == 'Покороче':
        if 'ул. ломоносова, 63' not in menu.texts or set(menu.tabs) != {
                'руководитель', 'топ-барбер', 'старший барбер', 'барбер'}:
            return []
        # Tilda's select points to the live panels. Ignore detached, obsolete copies.
        if len(set(menu.tabs.values())) != len(menu.tabs):
            return []
        prices = []
        for panel in menu.tabs.values():
            cells = menu.panels.get(panel, [])
            if (len(cells) < 4 or cells[:2] != ['мужская стрижка', '60 мин/']
                    or cells[3] != 'детская стрижка' or cells.count('мужская стрижка') != 1):
                return []
            prices.append(_amount(cells[2]))
        return sorted(prices)
    old = name == 'OldBoy'
    if old:
        if 'oldboy' not in menu.texts or 'barbershop ставрополь - ул. космонавтов, д. 2' not in menu.texts:
            return []
        service, field, price = 'стрижка мужская', 'price-table__service', 'price-table__price'
    else:
        if 'г. ставрополь, ул. ленина, 380' not in menu.texts:
            return []
        service, field, price = 'мужская стрижка', 'price__item-title', 'price__price'
    found = []
    for _, row in menu.rows:
        cells = [(c,t) for c,t in row if not c.intersection({'price__icon-plus','price__icon-min'})]
        if any(field in c and t == service for c,t in cells):
            if (len(cells) != 2 or field not in cells[0][0] or price not in cells[1][0]):
                return []
            found.append(_amount(cells[1][1], bare=old))
    return found if len(found) == 1 else []


def _refresh(name, stamp):
    try:
        rates = tuple(_parse(name, _read(name)))
    except Exception:
        # A changed page or a timeout must never turn into a lower bound or a zero.
        rates = ()
    with _lock:
        _cache[name] = (monotonic() + (43200 if rates else 900), stamp, rates)
        _jobs.pop(name, None)


def prefetch_haircuts(now):
    """Start the refresh alongside the catalogue read. One in-flight GET per site."""
    stamp = now.strftime('%d.%m.%Y %H:%M')
    with _lock:
        for name in _SITES:
            if name not in _jobs and _cache.get(name, (0,))[0] <= monotonic():
                _jobs[name] = _pool.submit(_refresh, name, stamp)
        return tuple(_jobs.values())


def verified_haircuts(now):
    """Bound waiting independently of slow sites. Never return expired rates."""
    jobs = prefetch_haircuts(now)
    if jobs:
        wait(jobs, timeout=1.8)
    with _lock:
        result = []
        for name, url in _SITES.items():
            expiry, checked, prices = _cache.get(name, (0, '', ()))
            if prices and expiry > monotonic():
                result.append(dict(name=name, url=url, checked_msk=checked, prices_rub=list(prices)))
        return result
