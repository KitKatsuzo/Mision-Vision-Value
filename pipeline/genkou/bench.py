"""業界の中での位置：東証33業種（EDINETの提出者業種）ごとに、各項目の位置を出す。"""
import statistics

# (表示名, 良い方向, 単位)
ITEMS = {
    'salary': ('平均年間給与', 'up', '円'),
    'overtime': ('月平均の残業時間', 'down', '時間'),
    'tenure': ('平均勤続年数', 'up', '年'),
    'paid_leave': ('有給休暇の取得率', 'up', '%'),
    'female_mgr': ('女性管理職比率', 'up', '%'),
    'male_leave': ('男性の育休取得率', 'up', '%'),
    'growth': ('5年間の売上・営業収益の伸び', 'up', '%'),
}
MIN_N = 5  # これより少ないと位置を出さない


def growth(hist):
    r = (hist or {}).get('revenue') or {}
    old = max((y for y in r if r[y]), default=None)
    if old is None or old == 0 or 0 not in r or not r[old] or r[old] <= 0:
        return None
    return round((r[0] / r[old] - 1) * 100, 1)


def clean(k, v):
    """ありえない値を直す・除く。年収は千円単位のものを円に直し、200万円未満・3,000万円超は取り違えとして除く。"""
    if not isinstance(v, (int, float)):
        return None
    if k == 'salary':
        if 2000 <= v <= 30000:
            v = v * 1000
        if not 2_000_000 <= v <= 30_000_000:
            return None
    return v


def compute(companies):
    """companies: [{'edinet','industry','metrics':{...}}] → {edinet: {item: {'value','pos','n','top'}}}"""
    by_ind = {}
    for c in companies:
        by_ind.setdefault(c['industry'], []).append(c)
    out = {c['edinet']: {} for c in companies}
    for ind, cs in by_ind.items():
        for k, (_, d, _) in ITEMS.items():
            vals = [(c['edinet'], clean(k, c['metrics'].get(k))) for c in cs]
            vals = [(e, v) for e, v in vals if v is not None]
            n = len(vals)
            # 比べる基準は平均ではなく中央値（外れ値に引っぱられないように）。キー名は 'avg' のまま
            avg = round(statistics.median(v for _, v in vals), 1) if n >= MIN_N else None
            for e, v in vals:
                if n < MIN_N:
                    out[e][k] = {'value': v, 'n': n}
                    continue
                worse = sum(1 for _, w in vals if (w < v if d == 'up' else w > v))
                same = sum(1 for _, w in vals if w == v) - 1
                pos = round((worse + same / 2) / (n - 1) * 100)
                out[e][k] = {'value': v, 'pos': pos, 'n': n, 'top': max(1, 100 - pos), 'avg': avg}
    return out
