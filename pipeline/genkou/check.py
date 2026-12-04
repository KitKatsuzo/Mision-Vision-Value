"""言行の照合：会社の言葉のテーマごとに、うそをつけない公表の事実を集め、プログラムで判定する。

判定
  match  言行一致    良い事実があり、悪い事実がない
  gap    ズレ        悪い事実があり、良い事実がない
  mixed  一部ズレ    良い事実と悪い事実の両方がある
  avg    同業並み    事実はあるが、良くも悪くもない
  none   開示なし    確かめる事実が出ていない
  hard   面接で確認  数字で確かめにくいテーマ
"""
from . import bench, mvv

EVIDENCE = {
    'care': (['tenure', 'overtime', 'paid_leave', 'salary'], ['働き方・休み', '給与・待遇']),
    'diverse': (['female_mgr', 'male_leave'], ['女性活躍・育休']),
    'grow': ([], ['育成・スキル', 'デジタル']),
    'challenge': (['growth'], ['新規事業', 'デジタル', '海外']),
    'society': ([], ['地域・社会', '環境']),
}
SRC = {'overtime': '職場情報（gBizINFO）', 'paid_leave': '職場情報（gBizINFO）'}
GOOD, BAD = 60, 30  # 同業内の位置（0〜100、高いほど良い）
PROMISE_GOOD, PROMISE_BAD = {'kept'}, {'late', 'gone'}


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
    for i, p in enumerate((rec.get('history') or {}).get('promises') or []):
        if not set(p.get('tags') or []) & set(tags):
            continue
        good = 1 if p['verdict'] in PROMISE_GOOD else -1 if p['verdict'] in PROMISE_BAD else 0
        facts.append({'kind': 'promise', 'k': p['text'], 'p': i, 'val': p['verdict'], 'src': '有価証券報告書', 'at': p['src'], 'good': good})
    g = sum(1 for f in facts if f['good'] > 0)
    w = sum(1 for f in facts if f['good'] < 0)
    v = 'none' if not facts else 'match' if g and not w else 'gap' if w and not g else 'mixed' if g and w else 'avg'
    return {'v': v, 'facts': facts}


def company(rec):
    ths = []
    for w in (rec.get('mvv') or {}).get('words') or []:
        for t in w['themes']:
            if t not in ths:
                ths.append(t)
    return {t: theme(rec, t) for t in ths}
