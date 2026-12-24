"""gBizINFO：職場情報（残業・有給・女性管理職）、法人の基本情報、国などの届出・認定と表彰を、法人番号で取る。

職場情報の項目名は公開資料から推測している部分があるため、見つけた項目名を state/gbiz_keys.json に記録する。
"""
import unicodedata
import json
import re
import time

from . import net

API = 'https://api.info.gbiz.go.jp/hojin/v2/hojin'
PICK = {
    'overtime': re.compile(r'overtime', re.I),
    'paid_leave': re.compile(r'paid.*(leave|holiday|vacation).*(rate|ratio|acquisition|percent)|(annual|paid)_?leave.*rate', re.I),
}
# 男女の内訳を含む項目も見る指標（上場していない会社は、これが女性管理職比率の唯一の手がかり）
PICK_GENDER = {
    'female_mgr': re.compile(r'(ratio|rate|percent).*female.*(manag|executive)|female.*(manag).*(ratio|rate|percent)', re.I),
}


def _flat(o, out, key=''):
    if isinstance(o, dict):
        for k, v in o.items():
            _flat(v, out, k)
    elif isinstance(o, list):
        for v in o:
            _flat(v, out, key)
    elif o not in (None, ''):
        out.append((key, o))
    return out


def workplace(token, jcn, seen_keys):
    if not token or not jcn:
        return {}
    try:
        _, body = net.get(f'{API}/{jcn}/workplace', headers={'X-hojinInfo-api-token': token, 'Accept': 'application/json'})
    except RuntimeError:
        return {}
    finally:
        time.sleep(0.5)
    j = json.loads(body)
    pairs = _flat(j.get('hojin-infos') or [], [])
    out = {}
    for k, v in pairs:
        seen_keys.add(k)
        for name, pat in PICK.items():
            if name not in out and pat.search(k) and 'female' not in k.lower() and 'male' not in k.lower():
                try:
                    out[name] = float(v)
                except (TypeError, ValueError):
                    pass
        for name, pat in PICK_GENDER.items():
            if name not in out and pat.search(k):
                try:
                    out[name] = float(v)
                except (TypeError, ValueError):
                    pass
    return out


# ── 健康経営優良法人など、上場していない会社のための情報 ──
H = lambda token: {'X-hojinInfo-api-token': token, 'Accept': 'application/json'}
WAIT = 0.6


def _get(token, path):
    try:
        _, body = net.get(f'{API}/{path}', headers=H(token))
    except RuntimeError:
        return {}
    finally:
        time.sleep(WAIT)
    infos = json.loads(body).get('hojin-infos') or []
    return infos[0] if infos else {}


def _s(v):
    return '' if v in (None, 'Null', 'null') else str(v).strip()


def basic(token, jcn):
    """法人の基本情報：名前・所在地・ホームページ・従業員数・業種・事業概要。"""
    j = _get(token, jcn) if token and jcn else {}
    if not j:
        return {}
    ind = j.get('industry') or []
    return {'name': _s(j.get('name')), 'kana': _s(j.get('kana')), 'location': _s(j.get('location')),
            'url': _s(j.get('company_url')), 'employees': _s(j.get('employee_number')),
            'industry': '、'.join(_s(x) for x in ind) if isinstance(ind, list) else _s(ind),
            'summary': _s(j.get('business_summary'))[:300]}


def _acts(items, date_keys):
    out = []
    for x in items or []:
        if not isinstance(x, dict):
            continue
        title = _s(x.get('title'))
        if not title:
            continue
        date = next((_s(x.get(k)) for k in date_keys if _s(x.get(k))), '')
        out.append({'title': title, 'date': date[:10], 'category': _s(x.get('category')), 'target': _s(x.get('target'))[:80],
                    'until': _s(x.get('expiration_date'))[:10], 'by': _s(x.get('government_departments'))})
    return out


def certifications(token, jcn):
    """国などの届出・認定（健康経営優良法人・くるみん・えるぼし・ユースエール・安全衛生優良企業など）と表彰。"""
    if not token or not jcn:
        return []
    c = _get(token, f'{jcn}/certification')
    m = _get(token, f'{jcn}/commendation')
    acts = _acts(c.get('certification'), ('date_of_approval', 'date')) + _acts(m.get('commendation'), ('date_of_commendation', 'date'))
    seen, out = set(), []
    for a in sorted(acts, key=lambda a: a['date'], reverse=True):
        k = (a['title'], a['date'])
        if k not in seen:
            seen.add(k)
            out.append(a)
    return clean(out)[:40]


# 入札の資格・業の免許や登録・届出は「働く場所としての認定」ではないので載せない
NOT_CERT = re.compile(r'競争参加資格|物品の(製造|販売|買受け)|役務の提供|免許|登録|届出|許可|指定|資格|リスト|機関投資家|経営革新等支援機関|広域的処理|発行者')
PERMANENT = re.compile(r'くるみん|えるぼし')  # くるみん・えるぼしには有効期限がない（gBizINFOに日付も無いことが多い）


def clean(certs):
    """認定・表彰の名前をそろえ（全角→半角）、働く場所の認定でないものを落とす。
    日付が空でも、分類の欄に年だけ入っていることがある（くるみん）ので、それを日付にする。"""
    out, seen = [], set()
    for a in certs or []:
        t = unicodedata.normalize('NFKC', str(a.get('title') or '')).strip()
        if not t or NOT_CERT.search(t):
            continue
        a = {**a, 'title': t}
        cat = unicodedata.normalize('NFKC', str(a.get('category') or '')).strip()
        if re.fullmatch(r'(19|20)\d\d', cat):
            a['category'] = ''
            a['date'] = a.get('date') or cat
        if 'DX認定' in t and not a.get('until') and re.match(r'\d{4}-\d\d-\d\d', a.get('date', '')):
            a['until'] = str(int(a['date'][:4]) + 2) + a['date'][4:]  # DX認定の有効期間は2年
        if PERMANENT.search(t):
            a['perm'] = True
        k = (t, a.get('date', ''))
        if k not in seen:
            seen.add(k)
            out.append(a)
    return sorted(out, key=lambda a: a.get('date', ''), reverse=True)
