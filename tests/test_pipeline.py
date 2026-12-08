"""データ作成の動作テスト。EDINET・gBizINFO・Claude をすべて偽物に差し替えて、最初から最後まで通す。

  cd pipeline && python -m pytest ../tests -q   （または python ../tests/test_pipeline.py）
"""
import csv
import io
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'pipeline'))
from genkou import ai, build, edinet, extract, mvv, net, promises  # noqa: E402

YEARS = [2021, 2022, 2023, 2024, 2025]
BANKS = [('E00001', 'Ａ銀行株式会社', 'エーギンコウ', '8001'), ('E00002', 'Ｂ銀行株式会社', 'ビーギンコウ', '8002'),
         ('E00003', 'Ｃ銀行株式会社', 'シーギンコウ', '8003'), ('E00004', 'Ｄ銀行株式会社', 'ディーギンコウ', '8004'),
         ('E00005', 'Ｅ銀行株式会社', 'イーギンコウ', '8005'), ('E00006', 'Ｆ銀行株式会社', 'エフギンコウ', '8006')]


def codelist_zip():
    s = io.StringIO()
    w = csv.writer(s)
    w.writerow(['ダウンロード実行日', '2025年12月03日現在', '件数', '9'])
    w.writerow(['ＥＤＩＮＥＴコード', '提出者種別', '上場区分', '連結の有無', '資本金', '決算日', '提出者名', '提出者名（英字）', '提出者名（ヨミ）', '所在地', '提出者業種', '証券コード', '提出者法人番号'])
    for i, (e, n, k, sec) in enumerate(BANKS):
        w.writerow([e, '内国法人・組合', '上場', '有', '1000', '3月31日', n, 'Bank', k, '東京都', '銀行業', sec + '0', f'{i + 1:013d}'])
    w.writerow(['E00007', '内国法人・組合', '上場', '有', '1000', '3月31日', 'Ｇ通信株式会社', 'G', 'ジーツウシン', '東京都', '情報・通信業', '90010', '0000000000007'])
    w.writerow(['E00008', '内国法人・組合', '非上場', '無', '1000', '3月31日', '非上場株式会社', 'H', 'ヒジョウジョウ', '東京都', '銀行業', '', '0000000000008'])
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('EdinetcodeDlInfo.csv', s.getvalue().encode('cp932'))
    return b.getvalue()


def doc_id(e, y):
    return f'S{e[1:]}{y}'


def csv_zip(e, y):
    i = int(e[-1])
    t = YEARS.index(y)
    rows = [['要素ID', '項目名', 'コンテキストID', '相対年度', '連結・個別', '期間・時点', 'ユニットID', '単位', '値']]
    emp = 'CurrentYearInstant_NonConsolidatedMember'
    rows.append(['jpcrp_cor:AverageAnnualSalaryInformationAboutReportingCompanyInformationAboutEmployees', '平均年間給与（円）', emp, '当期末', '個別', '時点', 'JPY', '円', str(6_000_000 + i * 200_000 + t * 50_000)])
    rows.append(['jpcrp_cor:AverageLengthOfServiceYearsInformationAboutReportingCompanyInformationAboutEmployees', '平均勤続年数（年）', emp, '当期末', '個別', '時点', 'pure', '', str(13 + i * 0.5)])
    rows.append(['jpcrp_cor:NumberOfEmployees', '従業員数', emp, '当期末', '個別', '時点', 'pure', '人', '2000'])
    if y >= 2023:  # 人的資本の指標は2023年3月期から
        fm = [None, None, 10.8, 11.9, 12.4][t] if e == 'E00001' else 8 + i
        rows.append(['jpcrp_cor:RatioOfFemaleEmployeesInManagerialPositionsMetricsOfReportingCompany', '管理職に占める女性労働者の割合', 'CurrentYearInstant', '当期末', 'その他', '時点', 'pure', '', str(fm / 100)])
        rows.append([MALE_ID[0], '男性労働者の育児休業取得率', 'CurrentYearDuration', '当期', 'その他', '期間', 'pure', '', str(0.9)])
    for back, name in enumerate(['CurrentYear', 'Prior1Year', 'Prior2Year', 'Prior3Year', 'Prior4Year']):
        yy = t - back
        rev = 100_000_000_000 * (1 + 0.02 * (yy + 5) * i / 3)
        rows.append(['jpcrp_cor:OrdinaryIncomeSummaryOfBusinessResults', '経常収益、経営指標等', f'{name}Duration', '', '連結', '期間', 'JPY', '円', str(int(rev))])
        roe = [3.0, 3.5, 4.2, 4.9, 5.5, 5.8, 6.1][yy + 2] if yy >= -2 else 3.0
        rows.append(['jpcrp_cor:RateOfReturnOnEquitySummaryOfBusinessResults', '自己資本利益率、経営指標等', f'{name}Duration', '', '連結', '期間', 'pure', '', str(roe / 100)])
    text = '<p>当社は「お客さまと地域とともに歩み、社員が働きがいを感じる職場をつくる」ことを経営理念としています。</p>'
    w = WORDS[e]
    text += f'<p>(1) 経営理念</p><p>{w[0]}</p><p>(2) 行動指針</p><p>{w[1]}</p><p>{w[2]}</p>'
    text += '<p>当社を取り巻く経営環境は、金利の変動や人口減少など大きく変化しており、中長期的な視点で事業の構造を見直していく必要があると認識しています。</p>'
    if e == 'E00001':
        if y == 2021:
            text += '<p>女性管理職比率を2025年3月期までに15%以上とすることを目標とします。</p><p>デジタル人材を2024年度末までに500人育成する計画です。</p><p>ROE8%を2026年3月期に達成することを目指します。</p>'
        else:
            text += '<p>女性管理職比率を2025年3月期までに15%以上とする目標に取り組んでいます。</p><p>ROE8%の達成に向けて取り組みます。</p>'
        if y <= 2023:
            text += '<p>地域の中小企業の成長を支える取組を強化します。</p>'
        if y >= 2023:
            text += f'<p>デジタル人材は累計{[0, 0, 310, 430, 520][t]}人となりました。</p>'
        text += '<p>全国転勤を伴わない勤務地限定の総合職を2023年に新設しました。</p>' if y >= 2023 else ''
    rows.append(['jpcrp_cor:BusinessPolicyBusinessEnvironmentIssuesToAddressEtcTextBlock', '経営方針、経営環境及び対処すべき課題等 [テキストブロック]', 'FilingDateInstant', '提出日時点', 'その他', '時点', '', '', text])
    body = '\r\n'.join('\t'.join(f'"{c}"' for c in r) for r in rows)
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr(f'XBRL_TO_CSV/jpcrp030000-asr-001_{e}-000_{y}-03-31_01_{y}-06-20.csv', '﻿'.encode('utf-16-le') + body.encode('utf-16-le'))
        z.writestr('XBRL_TO_CSV/jpaud-aar-cn-001.csv', '"要素ID"'.encode('utf-16'))
    return b.getvalue()


AI_CALLS = []
GEMINI_MODE = ['ok']
MALE_ID = ['jpcrp_cor:RateOfMaleEmployeesTakingChildcareLeaveMetricsOfReportingCompany']
WORDS = {'E00001': ['地域とともに、未来をつくる。', 'お客さまに誠実であり続ける。', '一人ひとりの挑戦を応援する。'],
         'E00002': ['社員の成長が、会社の成長である。', 'チームで勝つ。', 'お客さまの期待を超える。'],
         'E00003': ['多様な個性が力になる職場をつくる。', '変革を恐れず挑戦する。', '地域の未来を支える。'],
         'E00004': ['人を育て、地域を育てる。', '誠実に、迅速に。', '社員が誇れる会社であり続ける。'],
         'E00005': ['金融の力で社会を変える。', '自ら考え、自ら動く。', '学び続ける人を応援する。'],
         'E00006': ['働く一人ひとりの幸せを大切にする。', 'お客さま本位を貫く。', '新しいことに挑む。'],
         'E00007': ['つながる力で、社会を豊かにする。', 'スピードを武器にする。', '違いを認め合う。']}
NAMES = {n: e for e, n, *_ in BANKS} | {'Ｇ通信株式会社': 'E00007'}


def ai_reply(prompt):
    AI_CALLS.append(prompt)
    if '理念に関係する部分' in prompt:
        e = next(e for n, e in NAMES.items() if f'会社：{n}' in prompt)
        if e == 'E00001':
            return {'words': [{'text': '地域とともに、未来をつくる。', 'kind': '経営理念', 'themes': ['society']},
                              {'text': 'お客さまに誠実であり続ける。', 'kind': '行動指針', 'themes': ['sincere']},
                              {'text': '一人ひとりの挑戦を応援する。', 'kind': '行動指針', 'themes': ['challenge', 'diverse']},
                              {'text': '世界一の銀行になる。', 'kind': 'ビジョン', 'themes': ['challenge']}]}
        from genkou import mvv
        return {'words': [{'text': t, 'kind': '経営理念' if i == 0 else '行動指針', 'themes': mvv.themes_of(t)[:2]} for i, t in enumerate(WORDS[e])]}
    if 'Ａ銀行' not in prompt:
        return {'promises': [], 'values': [{'text': '社員が働きがいを感じる職場をつくる', 'period': '2021-03-31', 'tags': ['働き方・休み']}]}
    return {'promises': [
        {'text': '女性管理職比率を2025年3月期までに15%以上とすることを目標とします。', 'period': '2021-03-31', 'key_phrase': '女性管理職比率を2025年3月期までに15%', 'metric': 'female_mgr', 'target': 15, 'unit': '%', 'direction': 'up', 'deadline': '2025-03', 'tags': ['女性活躍・育休']},
        {'text': 'デジタル人材を2024年度末までに500人育成する計画です。', 'period': '2021-03-31', 'key_phrase': 'デジタル人材', 'metric': 'other', 'target': 500, 'unit': '人', 'direction': 'up', 'deadline': '2025-03', 'tags': ['デジタル', '育成・スキル'],
         'actuals': [{'period': '2023-03-31', 'value': 310, 'quote': 'デジタル人材は累計310人となりました'}, {'period': '2025-03-31', 'value': 520, 'quote': 'デジタル人材は累計520人となりました'}, {'period': '2024-03-31', 'value': 999, 'quote': 'デジタル人材は累計999人となりました'}]},
        {'text': 'ROE8%を2026年3月期に達成することを目指します。', 'period': '2021-03-31', 'key_phrase': 'ROE8%', 'metric': 'roe', 'target': 8, 'unit': '%', 'direction': 'up', 'deadline': '2026-03', 'tags': ['収益・業績']},
        {'text': '地域の中小企業の成長を支える取組を強化します。', 'period': '2021-03-31', 'key_phrase': '地域の中小企業', 'metric': 'other', 'target': None, 'unit': '', 'direction': 'up', 'deadline': None, 'tags': ['地域・社会']},
        {'text': '海外売上比率を50%にします。', 'period': '2021-03-31', 'key_phrase': '海外売上比率', 'metric': 'other', 'target': 50, 'unit': '%', 'direction': 'up', 'deadline': '2025-03', 'tags': ['海外']},
    ], 'values': [{'text': '社員が働きがいを感じる職場をつくる', 'period': '2021-03-31', 'tags': ['働き方・休み']}]}


def fake_fetch(url, headers=None, data=None, timeout=60):
    J = lambda o: (200, {'Content-Type': 'application/json'}, json.dumps(o).encode())
    if url == edinet.CODELIST:
        return 200, {'Content-Type': 'application/octet-stream'}, codelist_zip()
    m = re.search(r'documents\.json\?date=(\d{4}-\d{2}-\d{2})', url)
    if m:
        assert 'Subscription-Key=KEY' in url
        d = m.group(1)
        res = []
        if d[5:] == '06-20' and int(d[:4]) in YEARS:
            y = int(d[:4])
            for e, *_ in BANKS + [('E00007',)]:
                res.append({'docID': doc_id(e, y), 'edinetCode': e, 'docTypeCode': '120', 'ordinanceCode': '010', 'formCode': '030000', 'periodEnd': f'{y}-03-31', 'submitDateTime': f'{d} 15:00', 'csvFlag': '1', 'withdrawalStatus': '0'})
            res.append({'docID': 'X1', 'edinetCode': 'E00001', 'docTypeCode': '140', 'ordinanceCode': '010', 'formCode': '043000', 'periodEnd': f'{y}-06-30', 'csvFlag': '1', 'withdrawalStatus': '0'})
        return J({'results': res})
    m = re.search(r'/documents/S(\d{5})(\d{4})\?type=5', url)
    if m:
        return 200, {'Content-Type': 'application/octet-stream'}, csv_zip('E' + m.group(1), int(m.group(2)))
    if '/workplace' in url:
        assert headers['X-hojinInfo-api-token'] == 'GT'
        n = int(url.split('/')[-2])
        return J({'hojin-infos': [{'workplace_info': {'base_infos': {'average_age': 40, 'month_average_predetermined_overtime_hours': 10 + n * 2.5, 'female_workers_proportion': 40}, 'compatibility_of_childcare_and_work': {'paid_leave_acquisition_rate': 60 + n}}}]})
    if url == 'https://api.anthropic.com/v1/messages':
        assert headers['x-api-key'] == 'AK'
        p = json.loads(data)['messages'][0]['content']
        return J({'content': [{'type': 'text', 'text': '```json\n' + json.dumps(ai_reply(p), ensure_ascii=False) + '\n```'}]})
    if url.startswith('https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent'):
        assert headers['x-goog-api-key'] == 'GK'
        assert json.loads(data)['generationConfig']['maxOutputTokens'] >= 16000, '考える分も含めて上限を大きく'
        if GEMINI_MODE[0] == '429':
            return 429, {}, b'{"error":{"code":429,"message":"Resource has been exhausted (e.g. check quota)."}}'
        assert timeout >= 300, 'AIの答えは長めに待つ'
        if GEMINI_MODE[0] == 'timeout':
            GEMINI_MODE[0] = 'ok'  # 1回目だけ時間切れ、やり直しで成功
            raise TimeoutError('The read operation timed out')
        if GEMINI_MODE[0] == 'empty':
            return J({'candidates': [{'finishReason': 'MAX_TOKENS', 'content': {'parts': [{'text': '考え中', 'thought': True}]}}]})
        p = json.loads(data)['contents'][0]['parts'][0]['text']
        return J({'candidates': [{'content': {'parts': [{'text': '考え中', 'thought': True}, {'text': json.dumps(ai_reply(p), ensure_ascii=False)}]}}]})
    raise AssertionError('想定外の通信: ' + url)


def run_build(out, state, **envs):
    env = {'EDINET_API_KEY': 'KEY', 'GEMINI_API_KEY': 'GK', 'ANTHROPIC_API_KEY': '', 'GBIZ_TOKEN': 'GT', 'TIME_BUDGET_MIN': '600', 'AI_INTERVAL': '0', **envs}
    old = {k: os.environ.get(k) for k in env}
    os.environ.update({k: v for k, v in env.items() if v is not None})
    try:
        build.main(['--out', out, '--state', state, '--today', '2025-12-03'])
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_all():
    net.fetch = fake_fetch
    edinet.SLEEP = 0
    import genkou.gbiz as gb
    gb.time.sleep = lambda s: None
    tmp = tempfile.mkdtemp()
    out, state = os.path.join(tmp, 'data'), os.path.join(tmp, 'state')
    try:
        # 部品
        x = extract.extract(csv_zip('E00001', 2025))
        assert x['metrics']['salary'] == 6_400_000 and x['metrics']['female_mgr'] == 12.4 and x['metrics']['roe'] == 6.1, x['metrics']
        assert len(x['history']['revenue']) == 5 and x['texts'][0]['label'].startswith('経営方針')
        assert 'reloc' in extract.flags(x['texts'])

        run_build(out, state)
        meta = json.load(open(os.path.join(out, 'meta.json'), encoding='utf-8'))
        assert meta['companies'] == 7 and meta['tracked'] == 7, meta
        rows = {r['e']: r for r in json.load(open(os.path.join(out, 'companies.json'), encoding='utf-8'))}
        assert 'E00008' not in rows, '非上場は入れない'
        a = json.load(open(os.path.join(out, 'c', 'E00001.json'), encoding='utf-8'))
        # 業界の中での位置：銀行6社のうち、Ａ銀行の年収は最下位
        assert a['bench']['salary']['pos'] == 0 and a['bench']['salary']['n'] == 6, a['bench']
        assert rows['E00006']['p']['salary'] == 100
        assert 'pos' not in json.load(open(os.path.join(out, 'c', 'E00007.json'), encoding='utf-8'))['bench'].get('salary', {}), '1社の業種は位置を出さない'
        assert a['metrics']['overtime'] == 12.5 and a['metrics']['paid_leave'] == 61, a['metrics']
        assert rows['E00001']['rl'] is True and rows['E00002']['rl'] is False
        # 約束の追跡
        ps = {p['text'][:5]: p for p in a['history']['promises']}
        assert '海外売上比' not in ps, '原文に無い約束は捨てる'
        assert ps['女性管理職']['verdict'] == 'late', ps['女性管理職']
        assert ps['デジタル人']['verdict'] == 'kept' and [v for _, v in ps['デジタル人']['points']] == [310, 520], '原文に無い実績（999）は捨てる'
        assert ps['ROE8%']['verdict'] == 'late', ps['ROE8%']
        assert ps['地域の中小']['verdict'] != 'gone' and ps['地域の中小']['last'] == '2023-03-31', '「記載が消えた」は使わない'
        # 前の版で「記載が消えた」と判定された約束も、判定し直す
        old = dict(ps['デジタル人'], verdict='gone')
        assert promises.rejudge(old, '2025-03-31')['verdict'] == 'kept'
        assert ps['女性管理職']['first'] == '2021-03-31' and ps['女性管理職']['doc'] == 'S000012021'
        assert a['history']['values'][0]['verdict'] == 'word'
        assert rows['E00001']['kept'] == [1, 3], rows['E00001']['kept']
        # 理念の言葉：原文に無い言葉（世界一の銀行）は捨てる
        assert a['mvv']['by'] == 'ai' and [w['text'] for w in a['mvv']['words']] == ['地域とともに、未来をつくる。', 'お客さまに誠実であり続ける。', '一人ひとりの挑戦を応援する。'], a['mvv']
        words = json.load(open(os.path.join(out, 'words.json'), encoding='utf-8'))
        assert len(words) == 21 and words[0]['i'] == 'E00001-0' and words[0]['th'] == ['society'], words[:2]
        # 言行の照合：地域の約束は期限前（記載が消えたかでは判定しない）、誠実は面接で確認
        ck = a['check']
        assert ck['society']['v'] == 'avg' and ck['sincere']['v'] == 'hard', ck  # 地域の約束は期限の無い数値なし→期限前
        assert {f['item'] for f in ck['diverse']['facts'] if f['kind'] == 'metric'} == {'female_mgr', 'male_leave'}
        assert a['bench']['salary']['avg'] is not None and rows['E00001']['ck']['society'] == 'avg'
        # 2回目：新しい報告書が無ければ、ダウンロードもAIも使わない
        n_ai = len(AI_CALLS)
        calls = []
        net.fetch = lambda u, **k: (calls.append(u), fake_fetch(u, **k))[1]
        run_build(out, state)
        assert len(AI_CALLS) == n_ai, 'AIを呼び直さない'
        assert not any('type=5' in u for u in calls), 'CSVを取り直さない'
        assert sum('documents.json' in u for u in calls) <= 3, '読んだ日付は読み直さない'
        # AIのキーが無くても、業界の中での位置は作れる
        shutil.rmtree(out)
        net.fetch = fake_fetch
        run_build(out, state, GEMINI_API_KEY='')
        meta = json.load(open(os.path.join(out, 'meta.json'), encoding='utf-8'))
        assert meta['companies'] == 7 and meta['tracked'] == 0 and meta['model'] is None
        # AIが無くても、理念の言葉はルールで抜き出せる
        a = json.load(open(os.path.join(out, 'c', 'E00001.json'), encoding='utf-8'))
        got = [w['text'] for w in a['mvv']['words']]
        assert a['mvv']['by'] == 'rule' and {'地域とともに、未来をつくる。', 'お客さまに誠実であり続ける。', '一人ひとりの挑戦を応援する。'} <= set(got), got
        # Claude でも動く
        os.environ.pop('GEMINI_API_KEY', None)
        os.environ['ANTHROPIC_API_KEY'] = 'AK'
        assert ai.config()['provider'] == 'anthropic'
        os.environ.pop('ANTHROPIC_API_KEY')
        # 本物の報告書の形（改行の無い一続きの文章）でも、ルールで理念を拾える
        r = lambda t: [w['text'] for w in mvv.by_rule(t)]
        assert r('(1) 会社の経営の基本方針 ①　グループパーパス 「サステナグロースカンパニーをもっと。」 Sustainable Growth for More Companies どんな時代にも') == ['サステナグロースカンパニーをもっと。']
        assert r('当社グループの存在意義は、すなわち経営理念「世界中の人々へ やさしい未来をつむぐ」そのものです。') == ['世界中の人々へ やさしい未来をつむぐ']
        assert r('(1) 経営理念 どこにいても支える。すべての人生を、守り続けたい。(2) 経営方針 当社は、お客さまから選ばれる保険会社を目指します。') == ['どこにいても支える。', 'すべての人生を、守り続けたい。']
        assert r('人的資本に関する戦略 当社のグループビジョン「中堅・中堅企業化・ライジングスター企業を中心とした総合X（トランスフォーメーション）コンサルティンググループ」の実現に向け')[0].startswith('中堅・中堅企業化')
        assert r('当社は中期経営計画においてビジョンの実現に向けて、各種施策に取り組んでおります。また「2030年に売上1兆円」を目標としています。') == [], '理念でない文は拾わない'
        assert r('(1) 経営理念 当社は、地域社会の発展に貢献することを経営理念としております。') == [], '文の切れ端は拾わない'
        # 理念ではないもの（見出しそのもの・計画や方針の名前・切れ端・ただの用語）は載せない
        for t in ['経営理念', 'サステナビリティ基本方針', '東京計器ビジョン2030', 'PIOLAX ESG Vision2030', '財務報告に係る内部統制に関する規程',
                  'トーセイグループのマテリアリティ', '(2）戦略', 'a-1）', '及びこれに準じた', 'インパクトＩＰＯ（※14）', 'ロボティクス', '積極的人財投資',
                  '競合環境の激化', 'に掲げる', '（グループ', 'DX活用による業務効率化']:
            assert not mvv.is_word(t), t
        for t in ['どこにもないモノをつくる', 'もっと、面白く', '和衷協力', '論語と算盤', 'サステナグロースカンパニー（持続的成長企業）',
                  'Introduction LOOP 人と企業の成長が循環する社会へ', 'ユアテックはお客さまの心ゆたかな価値の創造に協力し、社会の発展に貢献します。']:
            assert mvv.is_word(t), t
        # 似た言葉は1つにまとめる（括弧の補足を除いて、含まれるほうを落とす）
        got = [w['text'] for w in mvv.dedupe([{'text': 'サステナグロースカンパニーをもっと。'}, {'text': 'サステナグロースカンパニー（持続的成長企業）'}, {'text': '挑戦'}, {'text': '挑戦'}])]
        assert got == ['サステナグロースカンパニーをもっと。', '挑戦'], got
        # 年収の取り違えを直す・除く。比べる基準は中央値
        from genkou import bench
        assert [bench.clean('salary', v) for v in [4950, 5247000000, 7390000, 1500000]] == [4950000, None, 7390000, None]
        cs = [{'edinet': f'X{i}', 'industry': '業', 'metrics': {'salary': v}} for i, v in enumerate([5e6, 6e6, 7e6, 8e6, 9e6, 6.5e9])]
        b = bench.compute(cs)
        assert 'salary' not in b['X5'] and b['X0']['salary']['avg'] == 7000000 and b['X0']['salary']['n'] == 5, b
        # ビジョンはサステナビリティの部分からも探す
        assert 'グループビジョン' in mvv.block([{'label': '経営方針、経営環境及び対処すべき課題等', 'text': '業績は堅調でした。'},
                                               {'label': 'サステナビリティに関する考え方及び取組', 'text': '当社のグループビジョン「総合Xコンサルティンググループ」の実現'}])
        # 男性の育休は、項目名でも見つける
        MALE_ID[0] = 'jpcrp_cor:UnknownElementForTest'
        assert extract.extract(csv_zip('E00002', 2025))['metrics']['male_leave'] == 90.0
        MALE_ID[0] = 'jpcrp_cor:RateOfMaleEmployeesTakingChildcareLeaveMetricsOfReportingCompany'
        # Gemini が回数制限（429）を返し続けたら、その回はAIをやめてルールで進み、理由を記録する
        net.time.sleep = lambda s: None
        tmp2 = tempfile.mkdtemp()
        out2, state2 = os.path.join(tmp2, 'data'), os.path.join(tmp2, 'state')
        GEMINI_MODE[0] = '429'
        n_ai = len(AI_CALLS)
        run_build(out2, state2)
        meta = json.load(open(os.path.join(out2, 'meta.json'), encoding='utf-8'))
        assert meta['ai']['stopped'] and '429' in meta['ai']['stopped'] and meta['ai']['fail'] == 1, meta['ai']
        assert meta['tracked'] == 0 and meta['mvv'].get('rule') == 7, meta['mvv']
        # 次の回にAIが使えれば、ルールで読んだ会社をAIで読み直す
        GEMINI_MODE[0] = 'ok'
        run_build(out2, state2)
        a = json.load(open(os.path.join(out2, 'c', 'E00001.json'), encoding='utf-8'))
        meta = json.load(open(os.path.join(out2, 'meta.json'), encoding='utf-8'))
        assert a['mvv']['by'] == 'ai' and meta['mvv'].get('ai') == 7 and meta['tracked'] == 7, meta
        # 時間切れは、やり直して成功すれば失敗に数えない
        GEMINI_MODE[0] = 'timeout'
        ai.reset()
        assert ai.ask({'provider': 'gemini', 'key': 'GK', 'model': 'gemini-flash-latest', 'interval': 0}, '理念に関係する部分 会社：Ａ銀行株式会社')['words']
        assert ai.STATS['ok'] == 1 and ai.STATS['fail'] == 0
        # 答えが空（考える途中で上限に達した）なら、理由を記録する
        GEMINI_MODE[0] = 'empty'
        ai.reset()
        try:
            ai.ask(ai.config() or {'provider': 'gemini', 'key': 'GK', 'model': 'gemini-flash-latest'}, 'x')
        except RuntimeError as e:
            assert 'MAX_TOKENS' in str(e)
        GEMINI_MODE[0] = 'ok'
        shutil.rmtree(tmp2)
        # 判定の境目
        v = promises._verdict
        assert v({'2025-03-31': 15}, 15, True, '2025-03', '2021-03-31', '2025-03-31', '2025-03-31')[0] == 'kept'
        assert v({}, 10, True, '2027-03', '2021-03-31', '2025-03-31', '2025-03-31')[0] == 'nodata'
        assert v({'2022-03-31': 30, '2025-03-31': 20}, 10, False, '2027-03', '2022-03-31', '2025-03-31', '2025-03-31')[0] == 'late'
        assert v({'2022-03-31': 30, '2025-03-31': 17}, 10, False, '2027-03', '2022-03-31', '2025-03-31', '2025-03-31')[0] == 'pending'
        print('すべてのテストに合格しました')
    finally:
        shutil.rmtree(tmp)


if __name__ == '__main__':
    test_all()
