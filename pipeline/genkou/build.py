"""データ作成の本体。GitHub Actions から毎日動かす（途中で時間切れになっても、次の回に続きから進む）。

  python -m genkou.build --out ../docs/data --state state

環境変数
  EDINET_API_KEY     必須
  GEMINI_API_KEY     理念の言葉と約束の抜き出しに使う（無ければ、理念はルールで抜き出し、約束の追跡は作らない）
  ANTHROPIC_API_KEY  GEMINI_API_KEY の代わりに Claude を使う場合
  GBIZ_TOKEN         健康経営優良法人（上場していない会社）を載せるのに必須。上場企業では残業時間・有給取得率に使う
  KENKO_LIST_URL     健康経営優良法人（大規模法人部門）の一覧 Excel のアドレス（初期値は2026年版）
  WHITE_MAX          1回で読む健康経営優良法人の数（初期値 500）。gBizINFO と公式サイトを読むので時間がかかる
  MODEL              使うモデル（初期値 gemini-flash-latest）
  TIME_BUDGET_MIN    1回で動く時間（分、初期値 320）
  MAX_AI_COMPANIES   1回でAIにかける会社の数（初期値 300）
  YEARS              追跡する期数（初期値 5）
  ONLY               テスト用：EDINETコードをカンマ区切りで指定すると、その会社だけ
"""
import argparse
import collections
import datetime as dt
import json
import os
import re
import time

from . import wikidata, ai, bench, check, edinet, extract, gbiz, mvv, promises, site, white


def log(*a):
    print(dt.datetime.now().strftime('%H:%M:%S'), *a, flush=True)


def jload(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def jsave(path, obj, compact=False):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, separators=(',', ':') if compact else None, indent=None if compact else 1)
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--state', required=True)
    ap.add_argument('--today')
    a = ap.parse_args(argv)
    key = os.environ.get('EDINET_API_KEY') or ''
    if not key:
        raise SystemExit('EDINET_API_KEY が設定されていません')
    aicfg = ai.config()
    ai.reset()
    gtoken = os.environ.get('GBIZ_TOKEN') or ''
    years = int(os.environ.get('YEARS') or 5)
    max_ai = int(os.environ.get('MAX_AI_COMPANIES') or 300)
    only = set(filter(None, (os.environ.get('ONLY') or '').split(',')))
    start_t = time.time()
    deadline = start_t + float(os.environ.get('TIME_BUDGET_MIN') or 320) * 60
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    cdir = os.path.join(a.out, 'c')
    os.makedirs(cdir, exist_ok=True)
    os.makedirs(a.state, exist_ok=True)

    # 1. 上場会社の一覧（業種つき）
    listed = edinet.load_codelist()
    if only:
        listed = [c for c in listed if c['edinet'] in only]
    log('上場会社', len(listed))

    # 2. 有価証券報告書の目録（新しい日付から順に読む）
    ipath = os.path.join(a.state, 'doc_index.json')
    index = jload(ipath, {})
    n = edinet.scan_index(index, key, today - dt.timedelta(days=365 * years + 120), today, deadline - 40 * 60)
    jsave(ipath, index, compact=True)
    log('書類一覧を読んだ日数', n, '／目録の会社数', len(index.get('docs', {})))

    gkeys_path = os.path.join(a.state, 'gbiz_keys.json')
    gkeys = set(jload(gkeys_path, []))
    docs = index.get('docs', {})

    # 3. 業界の中での位置に使う数値と、理念の言葉（最新の報告書だけ）
    recs, mvv_ai = {}, 0
    for c in listed:
        e = c['edinet']
        path = os.path.join(cdir, e + '.json')
        rec = jload(path, None)
        ends = sorted(docs.get(e, {}))
        if not ends:
            if rec:
                recs[e] = rec
            continue
        le = ends[-1]
        doc_id, sub = docs[e][le]
        old = (rec or {}).get('mvv') or {}
        want_ai = aicfg and not ai.STATS['stopped'] and old.get('by') in ('rule', 'fail') and mvv_ai < max_ai
        outdated = old.get('v') != mvv.VERSION  # 抜き出し方が変わった会社は読み直す
        if rec and rec.get('latest', {}).get('doc') == doc_id and not outdated and not want_ai:
            rec.update({k: c[k] for k in ('name', 'kana', 'industry', 'sec', 'jcn')})
            recs[e] = rec
            continue
        if time.time() > deadline - 25 * 60:
            if rec:
                recs[e] = rec
            continue
        try:
            x = extract.extract(edinet.fetch_csv_zip(key, doc_id))
        except Exception as err:  # 1社の失敗で全体を止めない
            log('取得できません', e, err)
            if rec:
                recs[e] = rec
            continue
        use_ai = aicfg if aicfg and mvv_ai < max_ai and not ai.STATS['stopped'] else None
        mv = mvv.extract(x['texts'], c['name'], use_ai)
        mvv_ai += 1 if use_ai else 0
        mv.update({'doc': doc_id, 'end': le})
        m = dict(x['metrics'])
        g = bench.growth(x['history'])
        if g is not None:
            m['growth'] = g
        m.update(gbiz.workplace(gtoken, c['jcn'], gkeys))
        rec = {**(rec or {}), **{k: c[k] for k in ('edinet', 'name', 'kana', 'industry', 'sec', 'jcn')},
               'latest': {'end': le, 'doc': doc_id, 'submitted': sub[:10]}, 'metrics': m,
               'flags': extract.flags(x['texts']), 'mvv': mv, 'updated': today.isoformat()}
        recs[e] = rec
        jsave(path, rec)
    log('数値をそろえた会社', len(recs), '／理念をAIで読もうとした会社', mvv_ai, '／AI', ai.summary())

    # 4. 約束の追跡（AI）：まだの会社、または新しい報告書が出た会社から
    todo = []
    for e, rec in recs.items():
        ends = sorted(docs.get(e, {}))[-years:]
        if len(ends) < 2:
            continue
        dkey = ','.join(docs[e][x][0] for x in ends)
        if (rec.get('history') or {}).get('docs_key') != dkey:
            todo.append((0 if not rec.get('history') else 1, e, ends, dkey))
    todo.sort()
    done_ai = 0
    for _, e, ends, dkey in todo:
        if not aicfg or ai.STATS['stopped'] or done_ai >= max_ai or time.time() > deadline - 15 * 60:
            break
        rec = recs[e]
        try:
            periods, series = [], {}
            for pe in ends:
                doc_id = docs[e][pe][0]
                x = extract.extract(edinet.fetch_csv_zip(key, doc_id))
                periods.append({'end': pe, 'doc': doc_id, 'texts': x['texts']})
                for k, v in x['metrics'].items():
                    series.setdefault(k, {})[pe] = v
                if pe == ends[-1]:  # 業績は最新の報告書に5期分ある
                    for k, hy in x['history'].items():
                        for y, v in hy.items():
                            if y < len(ends):
                                series.setdefault(k, {}).setdefault(ends[-1 - y], v)
            got = promises.ask_ai(aicfg, rec['name'], periods)
            ps, vs = promises.judge(got, periods, series)
        except Exception as err:
            log('約束の追跡に失敗', e, err)
            done_ai += 1  # 失敗も1回と数える（失敗が続いても時間を使い切らないように）
            continue
        rec['history'] = {
            'docs_key': dkey, 'periods': [{'end': p['end'], 'doc': p['doc']} for p in periods],
            'series': {k: sorted(v.items()) for k, v in series.items() if k in promises.KNOWN or k in ('age',)},
            'promises': ps, 'values': vs, 'model': aicfg['model'], 'built': today.isoformat(),
        }
        jsave(os.path.join(cdir, e + '.json'), rec)
        done_ai += 1
    log('約束の追跡をした会社', done_ai, '／残り', max(0, len(todo) - done_ai))

    # 4.5 健康経営優良法人（大規模法人部門）：上場していない会社も載せる
    wpath = os.path.join(a.state, 'white.json')
    wst = jload(wpath, {})
    wurl = os.environ.get('KENKO_LIST_URL') or white.DEFAULT_URL
    wmax = int(os.environ.get('WHITE_MAX') or 500)
    if gtoken:
        if wst.get('url') != wurl or wst.get('loaded', '') < (today - dt.timedelta(days=7)).isoformat():
            try:
                wst.update({'url': wurl, 'list': white.load(wurl), 'loaded': today.isoformat()})
            except Exception as err:
                log('健康経営優良法人の一覧を読めません', err)
        year = (re.search(r'(20\d\d)', wurl) or [None, ''])[1]
        by_jcn = {r.get('jcn'): e for e, r in recs.items() if r.get('jcn')}
        done = wst.setdefault('done', {})
        items = [x for x in wst.get('list') or [] if x.get('jcn')]
        log('健康経営優良法人', len(wst.get('list') or []), '／法人番号あり', len(items))
        # 前に読んだ会社のデータを読み込む
        for x in items:
            k = 'J' + x['jcn']
            if x['jcn'] not in by_jcn and k not in recs:
                r0 = jload(os.path.join(cdir, k + '.json'), None)
                if r0:
                    recs[k] = r0
        reader, wdone, wai = site.Reader(), 0, 0
        for x in sorted(items, key=lambda x: done.get(x['jcn'], '')):
            if wdone >= wmax or time.time() > deadline - 10 * 60:
                break
            have = ('J' + x['jcn']) in recs or (x['jcn'] in by_jcn and recs[by_jcn[x['jcn']]].get('kenko'))
            retry_ai = aicfg and not ai.STATS['stopped'] and ((recs.get('J' + x['jcn']) or {}).get('mvv') or {}).get('by') in ('rule', 'fail')
            if have and not retry_ai and done.get(x['jcn'], '') > (today - dt.timedelta(days=30)).isoformat():
                continue  # 30日以内に読んだ会社は読み直さない（データが消えていれば読み直す）
            jcn = x['jcn']
            hk = {'year': year, 'w500': bool(x.get('white500')), 'list': f'健康経営優良法人{year}（大規模法人部門）'}
            listed_cert = {'title': hk['list'] + ('・ホワイト500' if hk['w500'] else ''), 'date': f'{year}-03-09' if year else '',
                           'until': f'{int(year) + 1}-03-31' if year else '', 'by': '日本健康会議・経済産業省', 'category': '認定'}
            try:
                certs = gbiz.certifications(gtoken, jcn)
                if not any('健康経営' in c['title'] and year in c['title'] for c in certs):
                    certs = [listed_cert] + certs  # gBizINFO にまだ載っていなければ、認定法人一覧の公表を使う
                if jcn in by_jcn:  # 上場企業：有価証券報告書のデータに、認定を足す
                    e = by_jcn[jcn]
                    recs[e].update({'certs': certs, 'kenko': hk})
                    jsave(os.path.join(cdir, e + '.json'), recs[e])
                else:
                    k = 'J' + jcn
                    path = os.path.join(cdir, k + '.json')
                    rec = recs.get(k) or {}
                    b = gbiz.basic(gtoken, jcn)
                    old = rec.get('mvv') or {}
                    want = aicfg and not ai.STATS['stopped'] and wai < max_ai
                    if old.get('v') == mvv.VERSION and (old.get('by') == 'ai' or (old.get('by') in ('rule', 'none') and not want)):
                        mv = old
                    else:
                        mv = site.read_words(b.get('url'), x['name'], aicfg if want else None, reader)
                        wai += 1 if want and mv.get('by') != 'none' else 0
                    rec = {**rec, 'edinet': k, 'name': x['name'] or b.get('name', ''), 'kana': b.get('kana', ''),
                           'industry': x.get('industry') or '', 'sec': '', 'jcn': jcn, 'listed': False,
                           'profile': {'location': b.get('location') or (x.get('pref', '') + x.get('city', '')), 'employees': b.get('employees', ''),
                                       'summary': b.get('summary', ''), 'url': b.get('url', '')},
                           'metrics': gbiz.workplace(gtoken, jcn, gkeys), 'certs': certs, 'kenko': hk, 'mvv': mv,
                           'updated': today.isoformat()}
                    recs[k] = rec
                    jsave(path, rec)
                done[jcn] = today.isoformat()
                wdone += 1
            except Exception as err:  # 1社の失敗で全体を止めない
                log('健康経営優良法人を読めません', jcn, err)
        jsave(wpath, wst, compact=True)
        log('健康経営優良法人を読んだ', wdone, '／公式サイトをAIで読んだ', wai, '／残り',
            sum(1 for x in items if done.get(x['jcn'], '') <= (today - dt.timedelta(days=30)).isoformat()))
    else:
        log('GBIZ_TOKEN が無いので、健康経営優良法人（上場していない会社）は載せません')

    # 4.6 会社のロゴ（公式サイトのトップページにあるロゴ画像のURLだけを記録する。画像そのものは保存しない）
    lpath = os.path.join(a.state, 'logos.json')
    lst = jload(lpath, {})
    lmax = int(os.environ.get('LOGO_MAX') or 1500)
    lreader, ldone, old_day = site.Reader(), 0, (today - dt.timedelta(days=90)).isoformat()
    for x in lst.values():  # 見分け方を直したので、今の基準で外れるロゴ（季節の画像・白抜きなど）は次に読み直す
        if site.bad_logo(x.get('logo')):
            x['logo'], x['at'] = '', ''
    # 言行チェッカー（Vision-checker）側で集めた、上場していない会社の公式サイト（法人番号 → URL・社名）も見る
    extra = jload(os.path.join(a.state, 'logo_extra.json'), {})
    targets = {r['jcn']: {'name': r.get('name', ''), 'url': (r.get('profile') or {}).get('url', '')} for r in recs.values() if r.get('jcn')}
    for k, x in extra.items():
        targets.setdefault(k, {'name': x.get('name', ''), 'url': x.get('url', '')})
    # gBizINFO に公式サイトの登録がない会社は、ウィキデータ（法人番号 → 公式サイト）で補う。30日に1回だけ問い合わせる
    wpath2 = os.path.join(a.state, 'wikidata_sites.json')
    wd = jload(wpath2, {'at': '', 'sites': {}, 'asked': []})
    need = [j for j in targets if j.isdigit() and not targets[j]['url'] and (lst.get(j) or {}).get('err') in (None, 'ホームページの登録なし')]
    ask = [j for j in need if wd['at'] < (today - dt.timedelta(days=30)).isoformat() or j not in set(wd.get('asked') or [])]
    if ask and time.time() < deadline - 30 * 60:
        try:
            wd['sites'].update(wikidata.sites(ask))
            wd['asked'] = sorted(set(wd.get('asked') or []) | set(ask))
            wd['at'] = today.isoformat()
            jsave(wpath2, wd, compact=True)
        except Exception as err:
            log('ウィキデータを読めません', err)
    for j, u in (wd.get('sites') or {}).items():
        if j in targets and not targets[j]['url']:
            targets[j]['url'] = u
            if (lst.get(j) or {}).get('err') == 'ホームページの登録なし':
                lst[j]['at'] = ''  # URLが見つかったので、次に読み直す
    log('ウィキデータで公式サイトを補った', sum(1 for j in need if (wd.get('sites') or {}).get(j)), '／登録のない会社', len(need))
    for j in sorted(targets, key=lambda j: (lst.get(j) or {}).get('at', '')):
        if ldone >= lmax or time.time() > deadline - 5 * 60:
            break
        r, st = targets[j], lst.get(j) or {}
        if st.get('at', '') > old_day:
            continue  # 90日以内に見た会社は見直さない
        try:
            url = r.get('url') or st.get('url') or ''
            if not url and gtoken and j.isdigit():
                url = gbiz.basic(gtoken, j).get('url', '')
            got = site.read_logo(url, r.get('name', ''), lreader)
            lst[j] = {'url': url, 'logo': got['logo'], 'err': got['err'], 'at': today.isoformat()}
            ldone += 1
        except Exception as err:  # 1社の失敗で全体を止めない
            log('ロゴを読めません', j, err)
    jsave(lpath, lst, compact=True)
    log('ロゴを見た', ldone, '／見つかった', sum(1 for x in lst.values() if x.get('logo')), '／記録', len(lst))

    # 4.7 言行チェッカー（Vision-checker）の上場していない会社の照合票用に、国の公開データ（gBizINFO）をまとめる
    #     法人番号ごとに docs/data/nl/<法人番号>.json を作り、画面が開いたときに読みに来る
    ndir = os.path.join(a.out, 'nl')
    os.makedirs(ndir, exist_ok=True)
    npath = os.path.join(a.state, 'nl.json')
    nst = jload(npath, {})
    ntargets = jload(os.path.join(a.state, 'nl_targets.json'), {})
    nmax, ndone, nold = int(os.environ.get('NL_MAX') or 1200), 0, (today - dt.timedelta(days=60)).isoformat()
    by_jcn_all = {r.get('jcn'): r for r in recs.values() if r.get('jcn')}
    for j in sorted(ntargets, key=lambda j: nst.get(j, '')):
        if ndone >= nmax or time.time() > deadline - 5 * 60:
            break
        if nst.get(j, '') > nold and os.path.exists(os.path.join(ndir, j + '.json')):
            continue
        try:
            r = by_jcn_all.get(j)
            if r:  # 健康経営の認定法人などで、もう読んである会社
                pf = r.get('profile') or {}
                out = {'n': r.get('name', ''), 'sum': pf.get('summary', ''), 'emp': pf.get('employees', ''), 'loc': pf.get('location', ''),
                       'url': pf.get('url', ''), 'certs': gbiz.clean(r.get('certs') or []),
                       'w': [[w['kind'], w['text']] for w in (r.get('mvv') or {}).get('words') or []], 'wsrc': (r.get('mvv') or {}).get('src', '')}
            elif gtoken:
                b = gbiz.basic(gtoken, j)
                out = {'n': b.get('name') or ntargets[j], 'sum': b.get('summary', ''), 'emp': b.get('employees', ''), 'loc': b.get('location', ''),
                       'url': b.get('url', ''), 'certs': gbiz.certifications(gtoken, j), 'w': [], 'wsrc': ''}
            else:
                break
            out['certs'] = [{k: c.get(k) for k in ('title', 'date', 'until', 'by', 'perm', 'category') if c.get(k)} for c in out['certs']][:20]
            out['upd'] = today.isoformat()
            jsave(os.path.join(ndir, j + '.json'), out, compact=True)
            nst[j] = today.isoformat()
            ndone += 1
        except Exception as err:  # 1社の失敗で全体を止めない
            log('非上場の公開データを読めません', j, err)
    jsave(npath, nst, compact=True)
    log('非上場の公開データ', ndone, '／記録', len(nst), '／対象', len(ntargets))

    # 5. 業界の中での位置と、サイト用の一覧
    pos = bench.compute([{'edinet': e, 'industry': r.get('industry', ''), 'metrics': r.get('metrics', {})} for e, r in recs.items()])
    rows, inds, words = [], {}, []
    for e, r in sorted(recs.items()):
        b = pos.get(e, {})
        old = json.dumps([r.get('bench'), r.get('check'), r.get('mvv'), r.get('history'), r.get('certs')], sort_keys=True, ensure_ascii=False)
        r['bench'] = b
        if r.get('certs'):  # 入札資格などを落とし、名前をそろえる（読み直さずに、今あるものにも当てる）
            r['certs'] = gbiz.clean(r['certs'])
        mv = r.get('mvv') or {}
        if mv.get('words'):  # 理念ではない言葉を落とす（読み直さずに、今あるものにも当てる）
            if any(len(w['text']) == 60 and not re.search(r'[。」）！!.?？』]$', w['text']) for w in mv['words']) and mv.get('by') == 'ai':
                mv['by'] = 'fail'  # 60字で切れた言葉がある会社は、次の回にAIで全文を読み直す
            mv['words'] = mvv.dedupe([w for w in mv['words'] if mvv.is_word(w['text'])
                                      and (r.get('listed') is not False or site.word_ok(w['text'], r.get('name', '')))])
            if not mv['words'] and mv.get('by') in ('ai', 'rule'):
                mv['by'] = 'fail'  # 次の回にAIで読み直す
        h0 = r.get('history') or {}
        if h0.get('promises'):  # 約束の判定を、今の判定のしかたでやり直す（「記載が消えた」は使わない）
            latest = max([p['end'] for p in h0.get('periods') or []] + [(r.get('latest') or {}).get('end', '')])
            h0['promises'] = [promises.rejudge(p, latest) for p in h0['promises']]
        r['check'] = check.company(r)
        if old != json.dumps([r.get('bench'), r.get('check'), r.get('mvv'), r.get('history'), r.get('certs')], sort_keys=True, ensure_ascii=False):
            jsave(os.path.join(cdir, e + '.json'), r)
        ws = (r.get('mvv') or {}).get('words') or []
        for i, w in enumerate(ws):
            words.append({'i': f'{e}-{i}', 'e': e, 't': w['text'], 'k': w['kind'], 'th': w['themes']})
        h = r.get('history') or {}
        ps = h.get('promises') or []
        judged = [p for p in ps if p['verdict'] in ('kept', 'late')]
        rows.append({
            'e': e, 'n': r['name'], 'k': r.get('kana', ''), 'i': r.get('industry', ''), 's': r.get('sec', ''),
            'm': {k: r['metrics'][k] for k in bench.ITEMS if k in r.get('metrics', {})},
            'p': {k: v['pos'] for k, v in b.items() if 'pos' in v},
            'kept': [sum(1 for p in judged if p['verdict'] == 'kept'), len(judged)] if h else None,
            'rl': 'reloc' in (r.get('flags') or {}),
            'w': [w['text'] for w in ws[:3]], 'ck': {t: x['v'] for t, x in r['check'].items()},
            'hk': 1 if r.get('kenko') else 0, 'w5': 1 if (r.get('kenko') or {}).get('w500') else 0, 'l': 0 if r.get('listed') is False else 1,
        })
        inds[r.get('industry', '')] = inds.get(r.get('industry', ''), 0) + 1
    jsave(os.path.join(a.out, 'companies.json'), rows, compact=True)
    jsave(os.path.join(a.out, 'words.json'), words, compact=True)
    logos = {}
    for j, x in lst.items():  # 画面用：法人番号と会社コード（E…／J…）の両方から引けるようにする
        if x.get('logo'):
            logos[j] = x['logo']
    for e, r in recs.items():
        if logos.get(r.get('jcn') or ''):
            logos[e] = logos[r['jcn']]
    jsave(os.path.join(a.out, 'logos.json'), logos, compact=True)
    jsave(os.path.join(a.out, 'meta.json'), {
        'built': today.isoformat(), 'companies': len(rows), 'tracked': sum(1 for r in rows if r['kept'] is not None),
        'industries': sorted(inds.items(), key=lambda x: -x[1]), 'years': years, 'model': aicfg['model'] if aicfg else None, 'words': len(words),
        'gbiz': bool(gtoken), 'ai': ai.summary(), 'logos': sum(1 for x in lst.values() if x.get('logo')),
        'kenko': {'year': (re.search(r'(20\d\d)', wurl) or [None, ''])[1], 'listed': sum(1 for r in rows if r['hk'] and r['l']),
                  'unlisted': sum(1 for r in rows if r['hk'] and not r['l']), 'w500': sum(1 for r in rows if r['w5']),
                  'in_list': len(wst.get('list') or [])},
        'mvv': dict(collections.Counter(((r.get('mvv') or {}).get('by') or 'none') for r in recs.values())),
    })
    jsave(gkeys_path, sorted(gkeys))
    # 消えた会社（上場廃止など）のファイルは残す（過去の記録として）
    log('完了', f'{(time.time() - start_t) / 60:.1f}分')


if __name__ == '__main__':
    main()
