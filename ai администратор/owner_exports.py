"""In-memory output of the owner's already verified summaries. No file handles from prompts."""
from __future__ import annotations

from io import BytesIO
from math import isfinite
from pathlib import Path
import re
from threading import RLock
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

_INK, _LIME, _MUTED, _WHITE = '191A1D', 'DCFA00', '616369', 'FFFFFF'
_LOCK = RLock()
_FONTS = ('MayaReportRegular', 'MayaReportBold')
_PATHS = (('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
           '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
          ('/Library/Fonts/Inter-Regular.ttf', '/Library/Fonts/Inter-SemiBold.ttf'),
          ('/System/Library/Fonts/Supplemental/Arial.ttf',
           '/System/Library/Fonts/Supplemental/Arial Bold.ttf'))


def _check(report):
    def word(s, limit):
        if (type(s) is not str or len(s) > limit or
                re.search(r'[\x00-\x08\x0b-\x1f\ud800-\udfff\ufffe\uffff\u202a-\u202e\u2066-\u2069]', s)):
            raise ValueError('invalid_report_text')
        return ' '.join(s.split())
    def array(a, minimum, maximum):
        if type(a) not in (list, tuple) or not minimum <= len(a) <= maximum:
            raise ValueError('invalid_report_shape')
        return a
    def number(n):
        if type(n) not in (int, float) or abs(n) >= 10**15 or not isfinite(n):
            raise ValueError('invalid_report_number')
        return n
    if type(report) is not dict or type(report.get('chart')) is not dict:
        raise ValueError('invalid_report')
    c = report['chart']
    title = word(report.get('title'), 140)
    heads = [word(h, 75) for h in array(report.get('headers'), 2, 10)]
    if not title or not all(heads):
        raise ValueError('empty_report_header')
    rows = [[word(v, 140) if type(v) is str else None if v is None else number(v)
             for v in array(row, len(heads), len(heads))] for row in array(report.get('rows'), 0, 25)]
    labels = [word(s, 90) for s in array(c.get('labels'), 0, 25)]
    vals = [None if n is None else number(n) for n in array(c.get('values'), len(labels), len(labels))]
    if any(n is not None and n < 0 for n in vals) or not all(labels):
        raise ValueError('invalid_chart')
    notes = [word(s, 400) for s in array(report.get('notes', []), 0, 8)]
    if None in vals or any(None in row for row in rows):
        notes.append('Прочерк означает, что данных нет.')
    return dict(title=title, subtitle=word(report.get('subtitle', ''), 220), headers=heads,
                rows=rows, notes=notes, chart=dict(title=word(c.get('title'), 120), labels=labels,
                    values=vals, unit=word(c.get('unit', ''), 14)))


def _print(v):
    if v is None:
        return '—'
    if type(v) is str:
        return v
    if type(v) is int or v.is_integer():
        return f'{int(v):,}'.replace(',', ' ')
    # Show small values in scientific notation instead of truncating them to zero.
    if abs(v)<0.0001:
        return f'{v:.3g}'.replace('.', ',')
    return f'{v:,.4f}'.replace(',', ' ').replace('.', ',').rstrip('0').rstrip(',')


def _fonts():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    paths = next((pair for pair in _PATHS if all(Path(f).is_file() for f in pair)), None)
    if not paths:
        raise RuntimeError('missing_cyrillic_fonts')
    for name, path in zip(_FONTS, paths):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, path))
    return paths


def _width(s, size, bold=False):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    return stringWidth(s, _FONTS[int(bold)], size)


def _wrap(text, width, size, bold=False):
    lines, line = [], ''
    for part in text.split():
        trial = (line+' '+part).strip()
        if _width(trial, size, bold) <= width:
            line = trial
            continue
        if line:
            lines.append(line)
        line = ''
        for char in part:
            if _width(line+char, size, bold) > width:
                lines.append(line)
                line = ''
            line += char
    return lines+[line]


class _Page:
    """Fixed logical coordinates. Text commands use a top-left origin."""
    def __init__(self, width, height, dark=False):
        self.w, self.h, self.items, self.dark = width, height, [], dark
        self.rect(0, 0, width, height, _INK if dark else _WHITE)
        self.rect(28, 26, 12, 12, _LIME if dark else _INK)
        self.text(48, 25, 'MAYA CEO', 11, _WHITE if dark else _INK, True)
        self.text(width-28, 25, 'МУЖСКАЯ ЭСТЕТИКА', 10, 'C8CACF' if dark else _MUTED, True, True)

    def rect(self, x, y, w, h, color):
        self.items.append(('rect', x, y, w, h, color))

    def text(self, x, y, text, sz, color, bold=False, right=False):
        if right:
            x -= _width(text, sz, bold)
        self.items.append(('text', x, y, text, sz, color, bold))

    def lines(self, x, y, lines, sz, color, bold=False, right=False):
        for s in lines:
            self.text(x, y, s, sz, color, bold, right)
            y += 1.28*sz
        return y

    def header(self, r):
        size = 23 if self.w < 700 else 27
        y = self.lines(28, 58, _wrap(r['title'], self.w-64, size, True),
                       size, _WHITE if self.dark else _INK, True)
        subtitle = _wrap(r['subtitle'], self.w-64, 13)
        if len(subtitle)==2 and ' · ' in r['subtitle']:
            fields = r['subtitle'].split(' · ')
            variants = [(' · '.join(fields[:i]), ' · '.join(fields[i:])) for i in range(1,len(fields))]
            balanced = min(variants, key=lambda pair: max(_width(s,13) for s in pair))
            if all(_width(s,13)<=self.w-64 for s in balanced):
                subtitle = balanced
        return self.lines(28, y+6, subtitle, 13, 'C8CACF' if self.dark else _MUTED)+18


def _chart(r, w, h):
    pages = []
    c = r['chart']
    peak = max([100 if c['unit']=='%' else 1] + [v for v in c['values'] if v is not None])

    def page():
        p = _Page(w, h, True)
        pages.append(p)
        y = p.header(r)
        p.rect(28, y, w-56, 1, '45464B')
        y = p.lines(28, y+16, _wrap(c['title'], w-66, 16, True), 16, _LIME, True)
        return p, y+17

    p, y = page()
    if not c['values']:
        y = p.lines(28, y, ['Нет подтверждённых данных'], 16, _WHITE)
    portrait = h > w
    size = 18 if portrait else 15
    pad = 42 if portrait else 28
    height = 10 if portrait else 7
    for label, v in zip(c['labels'], c['values']):
        value = _print(v) + (' '+c['unit'] if v is not None and c['unit'] else '')
        lines = _wrap(label, w-80-_width(value, size, True), size)
        if h and y+len(lines)*size*1.28+pad > h-31:
            p, y = page()
        p.text(w-28, y, value, size, _WHITE, True, True)
        y = p.lines(28, y, lines, size, _WHITE)
        p.rect(28, y+6, w-56, height, '414349')
        if v:
            p.rect(28, y+6, (w-56)*v/peak, height, _LIME)
        y += pad
    p.cursor = y
    if not h:
        p.h = int(y+25)
        p.items[0] = ('rect', 0, 0, w, p.h, _INK)
    return pages


def _note(p, y, lines, i, font_size=14):
    p.text(28, y+15, f'{i:02}', 12, _LIME if p.dark else _MUTED, True)
    return p.lines(58, y+15, lines, font_size, 'E7E9EF' if p.dark else _INK)


def _detail(r, w, h, notes):
    pages = []
    y = h
    portrait = h > w
    # Balance repeated groups so a trailing column is never orphaned.
    from math import ceil
    limit = 3 if w < 700 else 5
    count = len(r['headers']) - 1
    step = ceil(count / ceil(count / limit))
    def page():
        p = _Page(w, h)
        pages.append(p)
        return p, p.header(r)

    for first in range(1, len(r['headers']), step):
        cols = [0, *range(first, min(first+step, len(r['headers'])))]
        widths = [min(190, (w-56)*(0.30 if portrait else 0.36))]
        widths.extend([(w-56-widths[0])/(len(cols)-1)]*(len(cols)-1))
        def size(head):
            return (13 if head else 15) if portrait else (12 if head else 13)
        def layout(values, head=False):
            font_size = size(head)
            lines = [_wrap(_print(values[col]), width-18, font_size, head or col==0)
                     for col, width in zip(cols, widths)]
            return lines, max(len(v) for v in lines)*1.28*font_size+18
        def row(p, y, lines, height, color, head=False):
            p.rect(28, y, w-56, height, color)
            x = 28
            for i, (cell, width) in enumerate(zip(lines, widths)):
                p.lines(x+width-10 if i else x+9, y+9, cell, size(head),
                        _INK, head or not i, bool(i))
                x += width
            return y+height
        def table():
            p, y = page()
            return p, row(p, y, *layout(r['headers'], True), _LIME, True)

        # Keep adjacent column groups on one page when the entire block fits.
        head = layout(r['headers'], True)
        needed = head[1]+sum(layout(data)[1] for data in r['rows'])
        if pages and r['rows'] and y+28+needed <= h-42:
            y = row(p, y+28, *head, _LIME, True)
        else:
            p, y = table()
        if not r['rows']:
            y = p.lines(28, y+12, ['Нет строк для отчёта'], 14, _MUTED)
        for i, data in enumerate(r['rows']):
            lines, height = layout(data)
            if y+height > h-42:
                p, y = table()
                if y+height > h-42:
                    raise ValueError('report_row_too_tall')
            y = row(p, y, lines, height, 'F0F2F3' if i%2==0 else 'FAFAFA')
    remaining = sum(15+len(lines)*14*1.28 for _,lines in notes)
    if len(notes)>1 and y+remaining > h-42:
        # Keep short methodology notes together instead of orphaning a final line.
        y = h
    for i, lines in notes:
        if y+len(lines)*14*1.28+15 > h-42:
            p, y = page()
            p.rect(28, y, w-56, 38, _LIME)
            p.text(37, y+9, 'Как читать отчёт', 15, _INK, True)
            y += 42
        y = _note(p, y, lines, i)
    return pages


def _pages(r, w, h):
    pages = _chart(r,w,h)
    notes = [(i,_wrap(s,w-96,14)) for i,s in enumerate(r['notes'],1)]
    p = pages[-1]
    while h>w and notes and p.cursor+15+len(notes[0][1])*14*1.28 < h-44:
        i,lines = notes.pop(0)
        if i==1:
            p.rect(28, p.cursor, w-56, 1, '45464B')
        p.cursor = _note(p, p.cursor, lines, i)
    pages += _detail(r,w,h,notes)
    for i,p in enumerate(pages,1):
        p.text(w-28, h-24, f'{i:02} / {len(pages):02}', 10, 'C8CACF' if p.dark else _MUTED, True, True)
    return pages


def _pdf(r):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.colors import HexColor
    buf = BytesIO()
    w, h = 560, 788
    c = Canvas(buf, pagesize=(w,h), pageCompression=1, invariant=1)
    c.setTitle(r['title'])
    c.setAuthor('MAYA CEO')
    for p in _pages(r,w,h):
        for kind, x, y, *values in p.items:
            if kind=='text':
                s, size, color, bold = values
                c.setFillColor(HexColor('#'+color))
                c.setFont(_FONTS[int(bold)], size)
                c.drawString(x, h-y-size, s)
            else:
                width, height, color = values
                c.setFillColor(HexColor('#'+color))
                c.rect(x, h-y-height, width, height, stroke=0, fill=1)
        c.showPage()
    c.save()
    return buf.getvalue()


def _png(r, paths):
    from PIL import Image, ImageDraw, ImageFont
    p = _chart(r, 500, 0)[0]
    image = Image.new('RGB', (2*p.w, 2*p.h), '#'+_INK)
    draw, fonts = ImageDraw.Draw(image), {}
    for kind, x, y, *values in p.items:
        if kind=='text':
            s, size, color, bold = values
            if (size,bold) not in fonts:
                fonts[size,bold] = ImageFont.truetype(paths[int(bold)], 2*size)
            draw.text((2*x,2*y+2*size), s, fill='#'+color, font=fonts[size,bold], anchor='ls')
        else:
            width, height, color = values
            draw.rectangle((2*x,2*y,2*x+max(1,2*width)-1,2*y+max(1,2*height)-1), fill='#'+color)
    buf = BytesIO()
    image.save(buf, format='PNG')
    return buf.getvalue()

# OOXML. The server does not require Excel or PowerPoint packages. Internal
# relationships are all static; no macros, formulas, links or remote resources.
_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_XL = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
_PPT = ('xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        f'xmlns:r="{_REL}"')


def _rels(*pairs):
    return ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+
            ''.join(f'<Relationship Id="rId{i}" Type="{_REL}/{kind}" Target="{file}"/>'
                    for i,(kind,file) in enumerate(pairs,1))+'</Relationships>')


def _package(main, types, files):
    files['_rels/.rels'] = _rels(('officeDocument',main))
    files['[Content_Types].xml'] = (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'+
        ''.join(f'<Override PartName="/{name}" ContentType="application/vnd.openxmlformats-officedocument.{kind}+xml"/>'
                for name,kind in types.items())+'</Types>')
    buf = BytesIO()
    with ZipFile(buf,'w',compression=ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, (_XML+text).encode('utf-8'))
    return buf.getvalue()


def _styles():
    fonts = ''.join('<font>'+('<b/>' if bold else '')+
                    f'<sz val="{size}"/><color rgb="FF{rgb}"/><name val="Arial"/></font>'
                    for bold,size,rgb in [(False,11,_INK),(True,16,_WHITE),(True,11,_INK),(False,11,_MUTED)])
    fills = ''.join(f'<fill><patternFill patternType="solid"><fgColor rgb="FF{rgb}"/>'
                    '<bgColor indexed="64"/></patternFill></fill>' for rgb in [_INK,_LIME,'F1F3F5'])
    xfs = ''.join(f'<xf numFmtId="0" fontId="{font}" fillId="{fill}" borderId="0" xfId="0" '
                  'applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
                  for font,fill in [(0,0),(1,2),(2,3),(0,4),(3,0)])
    return (f'<styleSheet xmlns="{_XL}"><fonts count="4">{fonts}</fonts><fills count="5">'
            '<fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
            f'{fills}</fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            f'<cellXfs count="5">{xfs}</cellXfs><cellStyles count="1">'
            '<cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def _sheet(r, chart):
    c = r['chart']
    heads = ['Показатель', c['unit'] or 'Значение'] if chart else r['headers']
    rows = list(zip(c['labels'], c['values'])) if chart else r['rows']
    last = chr(64+len(heads))
    widths = [max(19, min(44, max(len(_print(val)) for val in col)+4))
              for col in zip(heads, *rows)]
    widths[0] = max(widths[0], 34)
    if len(heads) < 4:
        widths[0] = max(widths[0], 55)
    cols = ''.join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
                   for i,w in enumerate(widths,1))
    records, spans = [], []
    def add(vals, style, minimum=25, merge=False):
        row = len(records)+1
        cells = []
        height = minimum
        if merge:
            spans.append(f'<mergeCell ref="A{row}:{last}{row}"/>')
        for i, val in enumerate(vals):
            key = f'{chr(65+i)}{row}'
            start = f'<c r="{key}" s="{style}"'
            if type(val) in (int,float):
                cells.append(start+f' t="n"><v>{val}</v></c>')
            else:
                text = _print(val)
                wrap_at = int((sum(widths) if merge else widths[i])*(0.57 if style==1 else 0.78))
                height = max(height,(1+len(text)//wrap_at)*(25 if style==1 else 18)+8)
                # inlineStr keeps values starting with =,+,-,@ literal. Escape
                # Excel's own "_xNNNN_" notation in addition to XML syntax.
                literal = re.sub(r'_(?=x[0-9A-Fa-f]{4}_)', '_x005F_', escape(text))
                cells.append(start+f' t="inlineStr"><is><t>{literal}</t></is></c>')
        records.append(f'<row r="{row}" ht="{height}" customHeight="1">{"".join(cells)}</row>')
    add(['MAYA CEO   /   '+(c['title'] if chart else r['title'])], 1, 40, True)
    add([r['subtitle']], 4, 26, True)
    add(heads, 2, 36)
    for i, row in enumerate(rows):
        add(row, 3 if i%2==0 else 0)
    if not rows:
        add(['Нет подтверждённых данных'], 4, 30, True)
    for note in r['notes']:
        add([note], 4, 28, True)
    bars = ''
    if chart and rows:
        maximum = max([100 if c['unit']=='%' else 1]+[v for v in c['values'] if v is not None])
        bars = (f'<conditionalFormatting sqref="B4:B{len(rows)+3}"><cfRule type="dataBar" priority="1">'
                f'<dataBar minLength="0" maxLength="95"><cfvo type="num" val="0"/><cfvo type="num" val="{maximum}"/>'
                '<color rgb="FFB1CD00"/></dataBar></cfRule></conditionalFormatting>')
    return (f'<worksheet xmlns="{_XL}"><sheetViews><sheetView workbookViewId="0" showGridLines="0">'
            '<pane ySplit="3" topLeftCell="A4" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
            f'<cols>{cols}</cols><sheetData>{"".join(records)}</sheetData>'
            f'<mergeCells count="{len(spans)}">{"".join(spans)}</mergeCells>{bars}</worksheet>')


def _xlsx(r):
    main = 'xl/workbook.xml'
    types = {main:'spreadsheetml.sheet.main','xl/styles.xml':'spreadsheetml.styles'}
    files = {main:(f'<workbook xmlns="{_XL}" xmlns:r="{_REL}"><sheets>'
                   '<sheet name="Данные" sheetId="1" r:id="rId1"/>'
                   '<sheet name="Диаграмма" sheetId="2" r:id="rId2"/></sheets></workbook>'),
             'xl/styles.xml':_styles(),
             'xl/_rels/workbook.xml.rels':_rels(('worksheet','worksheets/sheet1.xml'),
                 ('worksheet','worksheets/sheet2.xml'),('styles','styles.xml'))}
    for i in (1,2):
        path = f'xl/worksheets/sheet{i}.xml'
        files[path] = _sheet(r, i==2)
        types[path] = 'spreadsheetml.worksheet'
    return _package(main, types, files)


def _solid(rgb):
    return f'<a:solidFill><a:srgbClr val="{rgb}"/></a:solidFill>'


def _theme():
    colors = [_INK,_WHITE,'32343A','F6F7F9',_LIME,'B3C22C','2E8291','6B75B4','FA884B','86243B','0072A8','673185']
    names = ['dk1','lt1','dk2','lt2',*(f'accent{i}' for i in range(1,7)),'hlink','folHlink']
    scheme = ''.join(f'<a:{k}><a:srgbClr val="{v}"/></a:{k}>' for k,v in zip(names, colors))
    fonts = ''.join(f'<a:{f}Font><a:latin typeface="Arial"/><a:ea typeface=""/><a:cs typeface=""/></a:{f}Font>'
                    for f in ('major','minor'))
    fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    line = '<a:ln w="12700">'+fill+'<a:prstDash val="solid"/></a:ln>'
    effect = '<a:effectStyle><a:effectLst/></a:effectStyle>'
    return (f'<a:theme {_PPT} name="MAYA"><a:themeElements><a:clrScheme name="MAYA">{scheme}</a:clrScheme>'
            f'<a:fontScheme name="MAYA">{fonts}</a:fontScheme><a:fmtScheme name="MAYA">'
            f'<a:fillStyleLst>{fill*3}</a:fillStyleLst><a:lnStyleLst>{line*3}</a:lnStyleLst>'
            f'<a:effectStyleLst>{effect*3}</a:effectStyleLst><a:bgFillStyleLst>{fill*3}</a:bgFillStyleLst>'
            '</a:fmtScheme></a:themeElements></a:theme>')


def _shape(n, cmd):
    kind, x, y, *values = cmd
    text = ''
    if kind=='text':
        s, size, rgb, bold = values
        width, height = max(2, _width(s, size, bold)+4), 1.32*size
        fill = '<a:noFill/>'
        text = ('<p:txBody><a:bodyPr wrap="none" lIns="0" rIns="0" tIns="0" bIns="0" anchor="t">'
                '<a:noAutofit/></a:bodyPr><a:lstStyle/><a:p><a:pPr algn="l"><a:buNone/></a:pPr><a:r>'
                f'<a:rPr lang="ru-RU" sz="{int(size*100)}" b="{int(bold)}">{_solid(rgb)}'
                f'<a:latin typeface="Arial"/></a:rPr><a:t>{escape(s)}</a:t></a:r></a:p></p:txBody>')
    else:
        width, height, rgb = values
        fill = _solid(rgb)
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{n}" name="MAYA {n}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{round(x*12700)}" y="{round(y*12700)}"/>'
            f'<a:ext cx="{round(width*12700)}" cy="{round(height*12700)}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{fill}<a:ln><a:noFill/></a:ln></p:spPr>{text}</p:sp>')


def _pptx(r):
    pages = _pages(r, 960, 540)
    main = 'ppt/presentation.xml'
    master = 'ppt/slideMasters/slideMaster1.xml'
    layout = 'ppt/slideLayouts/slideLayout1.xml'
    types = {main:'presentationml.presentation.main', master:'presentationml.slideMaster',
             layout:'presentationml.slideLayout','ppt/theme/theme1.xml':'theme'}
    group = ('<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/>'
             '<p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>')
    end = '</p:spTree></p:cSld>'
    colors = ' '.join(f'{key}="{key}"' for key in [*(f'accent{i}' for i in range(1,7)),'hlink','folHlink'])
    files = {
        'ppt/theme/theme1.xml':_theme(),
        master:(f'<p:sldMaster {_PPT}>{group}{end}<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" {colors}/>'
                '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>'),
        layout:f'<p:sldLayout {_PPT} type="blank" preserve="1">{group}{end}</p:sldLayout>',
        'ppt/slideLayouts/_rels/slideLayout1.xml.rels':_rels(('slideMaster','../slideMasters/slideMaster1.xml')),
        'ppt/slideMasters/_rels/slideMaster1.xml.rels':_rels(('slideLayout','../slideLayouts/slideLayout1.xml'),
                                                          ('theme','../theme/theme1.xml'))}
    links = [('slideMaster','slideMasters/slideMaster1.xml')]
    ids = []
    for i, page in enumerate(pages,1):
        path = f'slides/slide{i}.xml'
        links.append(('slide', path))
        ids.append(f'<p:sldId id="{255+i}" r:id="rId{i+1}"/>')
        types['ppt/'+path] = 'presentationml.slide'
        shapes = ''.join(_shape(n,cmd) for n,cmd in enumerate(page.items,2))
        files['ppt/'+path] = f'<p:sld {_PPT}>{group}{shapes}{end}</p:sld>'
        files[f'ppt/slides/_rels/slide{i}.xml.rels'] = _rels(('slideLayout','../slideLayouts/slideLayout1.xml'))
    files['ppt/_rels/presentation.xml.rels'] = _rels(*links)
    files[main] = (f'<p:presentation {_PPT}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/>'
                   f'</p:sldMasterIdLst><p:sldIdLst>{"".join(ids)}</p:sldIdLst>'
                   '<p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
    return _package(main, types, files)


def render(report, fmt):
    """All strings are plain text. Formats and paths cannot be supplied by generated code."""
    data = _check(report)
    if fmt=='xlsx':
        return _xlsx(data)
    if fmt not in ('pdf', 'pptx', 'png'):
        raise ValueError('unsupported_report_format')
    # Serialize font registration and ReportLab's per-document subset state.
    with _LOCK:
        paths = _fonts()
        if fmt=='png':
            return _png(data, paths)
        return _pdf(data) if fmt=='pdf' else _pptx(data)
