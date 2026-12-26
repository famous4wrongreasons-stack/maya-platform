"""Synthetic menus only. No salon records or network."""
from datetime import datetime, timedelta
from email.message import Message
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

import competitor_prices as cp

NOW = datetime(2026, 12, 17, 18, 0)
OB = '''<title>OldBoy в Ставрополе</title><span>OLDBOY<br>BARBERSHOP&nbsp;Ставрополь - ул. Космонавтов, д. 2</span>'''
BP = '''<title>Barber Project в Ставрополе</title><div>г. Ставрополь, ул. Ленина, 380</div>'''


def oldboy(title='Стрижка мужская', rate='1670'):
    return f'<tr class="price-table__row"><td class="price-table__service">{title}</td><td class="price-table__price">{rate}</td></tr>'


def project(title='Мужская Стрижка', rate='1 480 ₽'):
    return f'''<div class="price__item"><div><span class="price__icon-plus">+</span>
    <h4 class="price__item-title">{title}</h4></div><span class="price__price">{rate}</span></div>'''


def pokoroche():
    tabs = ('Руководитель', 'ТОП-барбер', 'Старший барбер', 'Барбер')
    html = '<title>Покороче в Ставрополе</title><span>ул. Ломоносова, 63</span><select class="t395__select">'
    html += ''.join(f'<option value="{idx}">{level}</option>' for idx,level in enumerate(tabs))
    html += '</select>'
    for idx,price in enumerate([2550, 2250, 1950, 1650, 300]):
        html += f'<div class="t-rec" id="rec{idx}">'
        cells = ['Мужская стрижка', '60 мин/', f'{price} ₽', 'Детская стрижка', '60 мин/', '900 ₽']
        html += ''.join(f'<div class="tn-atom">{x}</div>' for x in cells) + '</div>'
    return html


class PublicMenus(TestCase):
    def setUp(self):
        self.cache = patch.object(cp, '_cache', {})
        self.cache.start()
        self.addCleanup(self.cache.stop)

    def test_stable_source_codes(self):
        self.assertEqual(cp.tariff_code('https://barber-project.ru/'), 'П1')
        self.assertEqual(cp.tariff_code('https://oldboybarbershop.com/stavropol'), 'П2')
        self.assertEqual(cp.tariff_code('https://pokoroche26.ru/uslugi'), 'П3')
        self.assertIsNone(cp.tariff_code('https://barber-project.ru/other'))
        self.assertIsNone(cp.tariff_code('https://unknown.example/'))

    def test_oldboy_exact_noncombo(self):
        page = OB + oldboy('Стрижка детская', '800') + oldboy('Стрижка мужская + борода', '2600') + oldboy()
        self.assertEqual(cp._parse('OldBoy', page), [1670])
        self.assertFalse(cp._parse('OldBoy', page.replace('д. 2', 'д. 20')))
        self.assertFalse(cp._parse('OldBoy', page + oldboy()))
        self.assertFalse(cp._parse('OldBoy', OB + '<script>' + oldboy() + '</script>'))

    def test_project_row_and_branch(self):
        page = BP + project('Укладка', '600 ₽') + project('Стрижка машинкой', '800 ₽') + project()
        self.assertEqual(cp._parse('Barber Project', page), [1480])
        self.assertFalse(cp._parse('Barber Project', page.replace('380', '381')))
        self.assertFalse(cp._parse('Barber Project', page.replace('Ставропол', 'Пятигорск')))
        self.assertFalse(cp._parse('Barber Project', page.replace('Мужская Стрижка', 'Мужская Стрижка по акции')))
        self.assertFalse(cp._parse('Barber Project', page.replace('1 480 ₽', '')))
        self.assertFalse(cp._parse('Barber Project', page.replace('1 480 ₽', '1 480 ₽<s>2 300 ₽</s>')))

    def test_by_category_no_orphans(self):
        page = pokoroche()
        self.assertEqual(cp._parse('Покороче', page), [1650,1950,2250,2550])
        for change in [('rec1','rec7'),('60 мин/', '15 мин/'),('Ломоносова', 'Чехова'),
                       ('Мужская стрижка', 'Стрижка машинкой')]:
            self.assertFalse(cp._parse('Покороче',page.replace(*change,1)))

    def test_no_ranges_discounts_or_partial_groups(self):
        for price in ('от 850 ₽', '900-1800 ₽', '1 600 ₽ по акции', '1 700 ₽*', '700', '10 00 ₽'):
            with self.subTest(price=price), patch.object(cp,'_cache',{}), patch.object(cp,'_read',side_effect={
                'Покороче':pokoroche().replace('2250 ₽',price),
                'Barber Project':BP + project(rate=price),
                'OldBoy':OB + oldboy(rate='от 800') }.__getitem__):
                self.assertEqual(cp.verified_haircuts(NOW), [])

    def test_cache_and_independent_failures(self):
        def read(name):
            if name=='OldBoy':
                raise TimeoutError()
            if name=='Barber Project':
                return BP + project()
            return pokoroche()
        with patch.object(cp,'_read',side_effect=read) as get, patch.object(cp,'monotonic',return_value=10) as clock:
            cp.prefetch_haircuts(NOW)
            result = cp.verified_haircuts(NOW)
            self.assertEqual(len(result),2)
            self.assertEqual(get.call_count,3)
            self.assertEqual(result[0],dict(name='Barber Project',url='https://barber-project.ru/',
                             checked_msk='17.12.2026 18:00',prices_rub=[1480]))
            result[0]['prices_rub'].clear()
            clock.return_value += 901
            self.assertEqual(cp.verified_haircuts(NOW+timedelta(minutes=15))[0]['prices_rub'], [1480])
            self.assertEqual(get.call_count,4)
            clock.return_value += 43200
            get.side_effect = TimeoutError
            self.assertEqual(cp.verified_haircuts(NOW+timedelta(hours=13)),[])
            self.assertEqual(get.call_count,7)

    def test_https_only_same_host_limited(self):
        html = '<html></html>'
        for status, mime, size, expect in [(200,'text/html',len(html),html),(302,'text/html',len(html),''),
                                            (200,'application/json',len(html),''),(200,'text/html',cp._MAX+1,'')]:
            resp=BytesIO(html.encode())
            resp.status,resp.headers,resp.length=status,Message(),0
            resp.headers['Content-Type']=mime
            resp.headers['Content-Length']=str(size)
            resp.getheader=resp.headers.get
            with patch.object(cp,'HTTPSConnection') as connection:
                connection.return_value.getresponse.return_value=resp
                self.assertEqual(cp._read('OldBoy'),expect)
                self.assertEqual(connection.call_args.args,('oldboybarbershop.com',))
                req=connection.return_value.request
                self.assertEqual(req.call_count,1)
                self.assertEqual(req.call_args.args,('GET','/stavropol'))
                self.assertNotIn('Authorization',req.call_args.kwargs['headers'])
