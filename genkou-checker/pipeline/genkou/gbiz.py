"""gBizINFO（職場情報）：月平均の残業時間と有給休暇の取得率を、法人番号で取る。

職場情報の項目名は公開資料から推測している部分があるため、見つけた項目名を state/gbiz_keys.json に記録する。
"""
import json
import re
import time

from . import net

API = 'https://api.info.gbiz.go.jp/hojin/v2/hojin'
PICK = {
    'overtime': re.compile(r'overtime', re.I),
    'paid_leave': re.compile(r'paid.*(leave|holiday|vacation).*(rate|ratio|acquisition|percent)|(annual|paid)_?leave.*rate', re.I),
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
    return out
