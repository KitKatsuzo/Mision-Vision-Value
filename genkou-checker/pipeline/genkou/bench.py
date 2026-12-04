"""業界の中での位置：東証33業種（EDINETの提出者業種）ごとに、各項目の位置を出す。"""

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


def compute(companies):
    """companies: [{'edinet','industry','metrics':{...}}] → {edinet: {item: {'value','pos','n','top'}}}"""
    by_ind = {}
    for c in companies:
        by_ind.setdefault(c['industry'], []).append(c)
    out = {c['edinet']: {} for c in companies}
    for ind, cs in by_ind.items():
        for k, (_, d, _) in ITEMS.items():
            vals = [(c['edinet'], c['metrics'].get(k)) for c in cs if isinstance(c['metrics'].get(k), (int, float))]
            n = len(vals)
            avg = round(sum(v for _, v in vals) / n, 1) if n >= MIN_N else None
            for e, v in vals:
                if n < MIN_N:
                    out[e][k] = {'value': v, 'n': n}
                    continue
                worse = sum(1 for _, w in vals if (w < v if d == 'up' else w > v))
                same = sum(1 for _, w in vals if w == v) - 1
                pos = round((worse + same / 2) / (n - 1) * 100)
                out[e][k] = {'value': v, 'pos': pos, 'n': n, 'top': max(1, 100 - pos), 'avg': avg}
    return out
