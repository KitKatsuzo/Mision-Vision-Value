"""有価証券報告書のCSV（XBRLから変換したもの）から、数値と文章を取り出す。"""
import html
import io
import re
import zipfile

# 数値の項目：要素IDの末尾で探す（会社や年によって前後に付く語が違うので正規表現）
METRICS = {
    'salary': (r'AverageAnnualSalary.*Employees', 'employee'),
    'tenure': (r'AverageLengthOfServiceYears.*Employees', 'employee'),
    'age': (r'AverageAgeYears.*Employees', 'employee'),
    'employees': (r'^NumberOfEmployees$', 'employee'),
    'female_mgr': (r'RatioOfFemaleEmployeesInManagerialPositions', 'ratio'),
    'male_leave': (r'(?=.*(Ratio|Rate|Percentage|Proportion))(?=.*Male)(?=.*Childcare)', 'ratio'),
    'wage_gap': (r'DifferenceInWagesBetweenMaleAndFemaleEmployeesAllWorkers', 'ratio'),
    'roe': (r'RateOfReturnOnEquity.*SummaryOfBusinessResults', 'summary'),
    'equity_ratio': (r'EquityToAssetRatio.*SummaryOfBusinessResults', 'summary'),
}
# 要素IDで見つからないときは、項目名でも探す
NAMES = {
    'male_leave': r'男性.*育児休業.*(率|割合)',
    'female_mgr': r'管理職に占める女性',
    'wage_gap': r'男女の賃金の差異.*全労働者',
}
REVENUE_ID = re.compile(r'SummaryOfBusinessResults')
REVENUE_NAME = re.compile(r'^(売上高|営業収益|売上収益|経常収益|営業収入|収益合計)')
TEXTS = re.compile(r'経営方針|経営環境|対処すべき課題|サステナビリティ|人的資本|指標及び目標|指標と目標')
YEAR = {'CurrentYear': 0, 'Prior1Year': 1, 'Prior2Year': 2, 'Prior3Year': 3, 'Prior4Year': 4}


def read_rows(zip_bytes):
    z = zipfile.ZipFile(io.BytesIO(zip_bytes))
    rows = []
    for name in z.namelist():
        if not re.search(r'XBRL_TO_CSV/jpcrp.*\.csv$', name):
            continue
        raw = z.read(name)
        text = raw.decode('utf-16') if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else raw.decode('utf-8', errors='replace')
        lines = [l.split('\t') for l in text.splitlines() if l.strip()]
        if not lines:
            continue
        head = [c.strip('"') for c in lines[0]]
        ix = {h: i for i, h in enumerate(head)}
        iE, iN, iC, iV = ix.get('要素ID', 0), ix.get('項目名', 1), ix.get('コンテキストID', 2), ix.get('値', len(head) - 1)
        for l in lines[1:]:
            l = [c.strip('"') for c in l]
            if len(l) <= max(iE, iN, iC, iV):
                continue
            rows.append({'id': l[iE].split(':')[-1], 'name': l[iN], 'ctx': l[iC], 'value': l[iV]})
    return rows


def to_text(v):
    v = re.sub(r'<(script|style)[\s\S]*?</\1>', ' ', v, flags=re.I)
    v = re.sub(r'<br\s*/?>|</(p|div|li|h\d|tr|td)>', '\n', v, flags=re.I)
    v = html.unescape(re.sub(r'<[^>]+>', ' ', v))
    v = re.sub(r'[ \t　]+', ' ', v)
    return re.sub(r'\n\s*\n+', '\n', v).strip()


def num(v):
    try:
        return float(str(v).replace(',', ''))
    except ValueError:
        return None


def _year(ctx):
    m = re.match(r'(CurrentYear|Prior\dYear)', ctx)
    return YEAR.get(m.group(1)) if m else None


def extract(zip_bytes):
    """{'metrics': {key: value}, 'history': {key: {years_ago: value}}, 'texts': [{label, text}]}"""
    rows = read_rows(zip_bytes)
    metrics, history, texts = {}, {}, []
    best = {}  # key -> 優先度（提出会社の値を優先）
    for r in rows:
        y = _year(r['ctx'])
        nonc = 'NonConsolidated' in r['ctx']
        for key, (pat, kind) in METRICS.items():
            if not re.search(pat, r['id']) and not (key in NAMES and re.search(NAMES[key], r['name'])):
                continue
            v = num(r['value'])
            if v is None or y is None:
                continue
            if kind == 'ratio' and abs(v) <= 1.5:
                v = round(v * 100, 2)  # 0.093 → 9.3（%）
            if kind == 'summary':
                if key in ('roe', 'equity_ratio') and abs(v) <= 1.5:
                    v = round(v * 100, 2)
                rank = 2 if not nonc else 1  # 業績は連結を優先
                if history.setdefault(key, {}).get(y, (None, -1))[1] < rank:
                    history[key][y] = (v, rank)
                continue
            if y != 0:
                continue
            rank = 2 if nonc or 'ReportingCompany' in r['id'] + r['ctx'] else 1  # 従業員の指標は提出会社を優先
            if best.get(key, -1) < rank:
                best[key], metrics[key] = rank, v
        if REVENUE_ID.search(r['id']) and REVENUE_NAME.search(r['name']) and y is not None:
            v = num(r['value'])
            if v is not None:
                rank = 2 if 'NonConsolidated' not in r['ctx'] else 1
                if history.setdefault('revenue', {}).get(y, (None, -1))[1] < rank:
                    history['revenue'][y] = (v, rank)
        if r['id'].endswith('TextBlock') and TEXTS.search(r['name']) and r['value'] and ('FilingDate' in r['ctx'] or _year(r['ctx']) == 0):
            t = to_text(r['value'])
            if t and not any(x['text'] == t for x in texts):
                texts.append({'label': re.sub(r'\s*\[テキストブロック\]', '', r['name']), 'text': t})
    hist = {k: {y: v for y, (v, _) in d.items()} for k, d in history.items()}
    for k in ('roe', 'equity_ratio', 'revenue'):
        if k in hist and 0 in hist[k]:
            metrics[k] = hist[k][0]
    return {'metrics': metrics, 'history': hist, 'texts': texts}


# 転勤・福利厚生の記載（数値がないので、原文の短い抜き出しで示す）
FLAGS = {
    'reloc': re.compile(r'[^。\n]{0,40}(勤務地限定|地域限定|エリア(総合)?職|転居を伴う(異動|転勤)|転勤(のない|なし|を伴わない)|勤務地を(選|限定))[^。\n]{0,40}'),
    'benefit': re.compile(r'[^。\n]{0,40}(住宅手当|家賃補助|社宅|独身寮|退職金|確定拠出年金|持株会)[^。\n]{0,40}'),
}


def flags(texts):
    out = {}
    for k, pat in FLAGS.items():
        hits = []
        for t in texts:
            for m in pat.finditer(t['text']):
                s = m.group(0).strip()
                if s not in hits:
                    hits.append(s)
        if hits:
            out[k] = hits[:3]
    return out
