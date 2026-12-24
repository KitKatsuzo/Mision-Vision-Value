"""言行の照合：会社の言葉のテーマごとに、うそをつけない公表の事実を集め、プログラムで判定する。

判定
  match  言行一致    良い事実があり、悪い事実がない
  gap    ズレ        悪い事実があり、良い事実がない
  mixed  一部ズレ    良い事実と悪い事実の両方がある
  avg    同業並み    事実はあるが、良くも悪くもない
  none   開示なし    確かめる事実が出ていない
  hard   面接で確認  数字で確かめにくいテーマ
"""
import datetime as dt
import re

from . import bench, mvv

EVIDENCE = {
    'care': (['tenure', 'overtime', 'paid_leave', 'salary'], ['働き方・休み', '給与・待遇']),
    'diverse': (['female_mgr', 'male_leave'], ['女性活躍・育休']),
    'grow': ([], ['育成・スキル', 'デジタル']),
    'challenge': (['growth'], ['新規事業', 'デジタル', '海外']),
    'society': ([], ['地域・社会', '環境']),
}
SRC = {'overtime': '職場情報（gBizINFO）', 'paid_leave': '職場情報（gBizINFO）'}
# 国などの認定・表彰と、それで確かめられるテーマ（gBizINFO の届出・認定情報と表彰情報）
CERTS = [
    (re.compile(r'健康経営'), ['care']),
    (re.compile(r'安全衛生優良'), ['care']),
    (re.compile(r'くるみん'), ['care', 'diverse']),
    (re.compile(r'えるぼし'), ['diverse']),
    (re.compile(r'ユースエール|若者雇用'), ['grow', 'care']),
    (re.compile(r'もにす|障害者雇用'), ['diverse']),
    (re.compile(r'地域未来牽引|地域貢献|地域'), ['society']),
    (re.compile(r'イノベーション|ベンチャー|J-Startup|新事業|DX認定|攻めのIT経営'), ['challenge']),
]
GOOD, BAD = 60, 30  # 同業内の位置（0〜100、高いほど良い）
PROMISE_GOOD, PROMISE_BAD = {'kept'}, {'late'}


def _fmt(k, v):
    unit = bench.ITEMS[k][2]
    if k == 'salary':
        return f'{v / 10000:,.0f}万円'
    return f'{v:g}{unit}'


def theme(rec, th):
    if th in mvv.HARD:
        return {'v': 'hard', 'facts': []}
    items, tags = EVIDENCE.get(th, ([], []))
    facts = []
    b = rec.get('bench') or {}
    end = (rec.get('latest') or {}).get('end', '')
    for k in items:
        x = b.get(k)
        if not x:
            continue
        pos = x.get('pos')
        good = 0 if pos is None else (1 if pos >= GOOD else -1 if pos <= BAD else 0)
        facts.append({'kind': 'metric', 'k': bench.ITEMS[k][0], 'item': k, 'val': _fmt(k, x['value']),
                      'avg': _fmt(k, x['avg']) if x.get('avg') is not None else None, 'pos': pos, 'n': x.get('n'),
                      'src': SRC.get(k, '有価証券報告書'), 'at': end, 'good': good})
    for a in current_certs(rec):
        if th in a['themes']:
            facts.append({'kind': 'cert', 'k': a['title'], 'val': '認定' if a.get('category') != '表彰' else '表彰',
                          'src': 'gBizINFO' + (f"（{a['by']}）" if a.get('by') else ''), 'at': a['date'], 'good': 1})
    for i, p in enumerate((rec.get('history') or {}).get('promises') or []):
        if not set(p.get('tags') or []) & set(tags):
            continue
        good = 1 if p['verdict'] in PROMISE_GOOD else -1 if p['verdict'] in PROMISE_BAD else 0
        facts.append({'kind': 'promise', 'k': p['text'], 'p': i, 'val': p['verdict'], 'src': '有価証券報告書', 'at': p['src'], 'good': good})
    g = sum(1 for f in facts if f['good'] > 0)
    w = sum(1 for f in facts if f['good'] < 0)
    v = 'none' if not facts else 'match' if g and not w else 'gap' if w and not g else 'mixed' if g and w else 'avg'
    return {'v': v, 'facts': facts}


def current_certs(rec):
    """今有効な認定・表彰（期限切れは除く。期限の書かれていないものは4年以内）と、確かめられるテーマ。"""
    today = rec.get('updated') or dt.date.today().isoformat()
    old = str(int(today[:4]) - 4) + today[4:]
    out, seen = [], set()
    for a in rec.get('certs') or []:
        if (a.get('until') and a['until'] < today) or (not a.get('until') and not a.get('perm') and a.get('date', '') < old):
            continue
        ths = sorted({t for p, ts in CERTS if p.search(a['title']) for t in ts})
        key = re.sub(r'[0-9０-９]{4}|（.*?）|\(.*?\)', '', a['title'])
        if ths and key not in seen:
            seen.add(key)
            out.append({**a, 'themes': ths})
    return out


def company(rec):
    ths = []
    for w in (rec.get('mvv') or {}).get('words') or []:
        for t in w['themes']:
            if t not in ths:
                ths.append(t)
    return {t: theme(rec, t) for t in ths}
