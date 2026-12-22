"""健康経営優良法人（大規模法人部門）の認定法人一覧を読む。

一覧は健康経営優良法人認定事務局（ACTION!健康経営）が公開している Excel（.xlsx）。
追加のライブラリを使わずに読むため、xlsx（中身は zip と XML）を標準ライブラリで開く。

一覧は「どの法人を載せるか」を決めるためだけに使う。サイトに出す認定の根拠は、
gBizINFO（経済産業省など）の届出・認定情報から取る。
"""
import io
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

from . import net

# 2026年版（令和8年3月9日発表、5月12日時点）。新しい版が出たら環境変数 KENKO_LIST_URL で差し替える
DEFAULT_URL = 'https://kenko-keiei.jp/wp-content/uploads/2026/05/nintei2026_daikibo20260512.xlsx'
NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}


def _norm(s):
    return unicodedata.normalize('NFKC', str(s or '')).strip()


def _col(ref):
    n = 0
    for ch in re.match(r'[A-Z]+', ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx(data):
    """→ {シート名: [[セルの文字列...], ...]}"""
    z = zipfile.ZipFile(io.BytesIO(data))
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si', NS):
            shared.append(''.join(t.text or '' for t in si.iter('{%s}t' % NS['m'])))
    wb = ET.fromstring(z.read('xl/workbook.xml'))
    rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
    target = {r.get('Id'): r.get('Target') for r in rels}
    out = {}
    for sh in wb.find('m:sheets', NS):
        rid = sh.get('{%s}id' % NS['r'])
        path = target.get(rid, '')
        path = path.lstrip('/') if path.startswith('/') else 'xl/' + path
        if path not in z.namelist():
            continue
        rows = []
        for row in ET.fromstring(z.read(path)).iter('{%s}row' % NS['m']):
            cells = {}
            for c in row.findall('m:c', NS):
                t, v = c.get('t'), c.find('m:v', NS)
                if t == 's' and v is not None:
                    val = shared[int(v.text)]
                elif t == 'inlineStr':
                    val = ''.join(x.text or '' for x in c.iter('{%s}t' % NS['m']))
                else:
                    val = v.text if v is not None else ''
                cells[_col(c.get('r'))] = val or ''
            if cells:
                rows.append([cells.get(i, '') for i in range(max(cells) + 1)])
        out[sh.get('name')] = rows
    return out


def _jcn(v):
    """法人番号（13桁）。Excel が数値として持っていると 1.23E+12 などになるので直す。"""
    s = _norm(v).replace(',', '')
    if re.fullmatch(r'\d+(\.0+)?', s):
        s = s.split('.')[0]
    elif re.fullmatch(r'\d(\.\d+)?[eE]\+?\d+', s):
        s = str(int(float(s)))
    return s if re.fullmatch(r'\d{13}', s) else ''


def parse(sheets):
    """→ [{name, jcn, pref, city, industry, white500}]（法人番号か名前で重複をまとめる）"""
    out, seen = [], {}
    for sname, rows in sheets.items():
        hi = next((i for i, r in enumerate(rows[:15]) if any('法人名' in _norm(c) for c in r)), None)
        if hi is None:
            continue
        head = [_norm(c) for c in rows[hi]]
        def find(*keys):
            return next((i for i, h in enumerate(head) if any(k in h for k in keys) and '共に' not in h), None)
        ci = {'name': find('認定法人名', '法人名'), 'jcn': find('法人番号'), 'pref': find('都道府県'),
              'city': find('市区町村', '所在地'), 'industry': find('業種')}
        white = 'ホワイト' in _norm(sname)
        for r in rows[hi + 1:]:
            g = lambda k: _norm(r[ci[k]]) if ci[k] is not None and ci[k] < len(r) else ''
            name = g('name')
            if not name or name.startswith('No') or '認定法人' in name:
                continue
            jcn = _jcn(r[ci['jcn']]) if ci['jcn'] is not None and ci['jcn'] < len(r) else ''
            key = jcn or name
            if key in seen:
                seen[key]['white500'] |= white
                continue
            item = {'name': name, 'jcn': jcn, 'pref': g('pref'), 'city': g('city'), 'industry': g('industry'), 'white500': white}
            seen[key] = item
            out.append(item)
    return out


def load(url=None):
    _, body = net.get(url or DEFAULT_URL)
    return parse(read_xlsx(body))
