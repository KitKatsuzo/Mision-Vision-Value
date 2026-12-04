"""EDINET：コードリスト（業種・上場区分）、書類一覧（有価証券報告書の目録）、CSVの取得。"""
import csv
import datetime as dt
import io
import json
import time
import zipfile

from . import net

API = 'https://api.edinet-fsa.go.jp/api/v2'
CODELIST = 'https://disclosure2dl.edinet-fsa.go.jp/searchdocument/codelist/Edinetcode.zip'
SLEEP = 1.0  # EDINETに負荷をかけないよう、1回ごとに1秒あける


def load_codelist():
    """上場している内国法人の一覧を返す。[{edinet, name, kana, industry, sec, jcn}]"""
    _, body = net.get(CODELIST)
    z = zipfile.ZipFile(io.BytesIO(body))
    name = next(n for n in z.namelist() if n.lower().endswith('.csv'))
    text = z.read(name).decode('cp932', errors='replace')
    rows = list(csv.reader(io.StringIO(text)))
    head_i = next(i for i, r in enumerate(rows[:5]) if r and 'ＥＤＩＮＥＴコード' in r[0])
    head = rows[head_i]
    col = {h: i for i, h in enumerate(head)}
    def g(r, k):
        i = col.get(k)
        return r[i].strip() if i is not None and i < len(r) else ''
    out = []
    for r in rows[head_i + 1:]:
        if not r or not g(r, 'ＥＤＩＮＥＴコード'):
            continue
        if g(r, '上場区分') != '上場' or '内国法人' not in g(r, '提出者種別'):
            continue
        sec = g(r, '証券コード')
        out.append({
            'edinet': g(r, 'ＥＤＩＮＥＴコード'), 'name': g(r, '提出者名'), 'kana': g(r, '提出者名（ヨミ）'),
            'industry': g(r, '提出者業種'), 'sec': sec[:4] if sec else '', 'jcn': g(r, '提出者法人番号'),
        })
    return out


def scan_index(state, key, start, end, deadline):
    """日付ごとの書類一覧を読み、有価証券報告書（国内会社）を目録に入れる。

    state = {'scanned': [日付...の最大と最小], 'docs': {edinet: {periodEnd: [docID, submitDateTime]}}}
    途中で時間切れになっても、読んだ日付までは保存される。
    """
    docs = state.setdefault('docs', {})
    done = set(state.setdefault('days', []))
    d = end
    n = 0
    while d >= start:
        ds = d.isoformat()
        if ds not in done:
            if time.time() > deadline:
                break
            _, body = net.get(f'{API}/documents.json?date={ds}&type=2&Subscription-Key={key}')
            j = json.loads(body)
            for x in j.get('results') or []:
                if x.get('docTypeCode') != '120' or x.get('ordinanceCode') != '010' or x.get('formCode') != '030000':
                    continue
                if x.get('csvFlag') != '1' or x.get('withdrawalStatus') not in (None, '0'):
                    continue
                e, pe = x.get('edinetCode'), x.get('periodEnd')
                if not e or not pe:
                    continue
                cur = docs.setdefault(e, {}).get(pe)
                if not cur or cur[1] < (x.get('submitDateTime') or ''):
                    docs[e][pe] = [x['docID'], x.get('submitDateTime') or '']
            # 今日と昨日は後で増えるので「読んだ」に入れない
            if (end - d).days >= 2:
                done.add(ds)
            n += 1
            time.sleep(SLEEP)
        d -= dt.timedelta(days=1)
    state['days'] = sorted(done)
    return n


def fetch_csv_zip(key, doc_id):
    h, body = net.get(f'{API}/documents/{doc_id}?type=5&Subscription-Key={key}')
    time.sleep(SLEEP)
    if 'json' in (h.get('Content-Type') or h.get('content-type') or ''):
        raise RuntimeError(f'CSVを取得できません: {doc_id}')
    return body
