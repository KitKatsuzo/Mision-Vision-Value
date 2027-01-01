"""会社の言葉：公式サイトの理念ページから、ミッション・ビジョン・バリューなどの言葉を原文のまま取る。

上場していない会社には有価証券報告書が無いので、公式サイト（gBizINFO に登録されたホームページ）を読む。

- robots.txt で禁止されているページは読まない
- 1社あたり最大4ページ、同じサイトへは2秒あける
- 理念らしいページを、リンクの文字とアドレスから探す（トップ → 会社案内 → 理念 の2段まで）
- 取った言葉は、ページの本文に一字一句あるものだけを残す（mvv.verify）
"""
import html
import unicodedata
import re
import time
import urllib.parse
import urllib.robotparser

from . import mvv, net

UA = 'GenkouChecker/1.0 (+https://kitkatsuzo.github.io/Mision-Vision-Value/)'
WAIT = 2.0
MAX_PAGES = 4
STRONG = re.compile(r'理念|ミッション|ビジョン|パーパス|バリュー|フィロソフィー|社是|社訓|行動指針|クレド|大切にしている|私たちの想い|存在意義|'
                    r'philosophy|mission|vision|purpose|value|credo|principle|policy/?$', re.I)
WEAK = re.compile(r'会社案内|会社概要|企業情報|私たちについて|当社について|トップメッセージ|ごあいさつ|代表挨拶|about|company|corporate|profile|message', re.I)
SKIP = re.compile(r'\.(pdf|jpe?g|png|gif|zip|xlsx?|docx?|mp4)(\?|$)|mailto:|tel:|javascript:|#', re.I)


def _decode(body, ctype=''):
    m = re.search(r'charset=([\w-]+)', ctype or '', re.I) or re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', body[:3000], re.I)
    enc = (m.group(1).decode() if isinstance(m.group(1), bytes) else m.group(1)) if m else ''
    for e in filter(None, [enc, 'utf-8', 'cp932', 'euc-jp']):
        try:
            return body.decode(e.replace('shift_jis', 'cp932').replace('Shift_JIS', 'cp932'))
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode('utf-8', errors='replace')


def to_text(h):
    h = re.sub(r'(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>', ' ', h)
    h = re.sub(r'(?is)<!--.*?-->', ' ', h)
    h = re.sub(r'(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr|dt|dd|section|article|header|footer|td|th)>', '\n', h)
    h = re.sub(r'<[^>]+>', ' ', h)
    t = html.unescape(h)
    t = re.sub(r'[ \t\u3000]+', ' ', t)
    return '\n'.join(x.strip() for x in t.splitlines() if x.strip())


def links(h, base):
    out = []
    for m in re.finditer(r'(?is)<a\s[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', h):
        href, label = m.group(1).strip(), to_text(m.group(2))[:60]
        if SKIP.search(href):
            continue
        url = urllib.parse.urljoin(base, href)
        if urllib.parse.urlparse(url).netloc != urllib.parse.urlparse(base).netloc:
            continue
        out.append((url.split('#')[0], label))
    return out


def _score(url, label):
    path = urllib.parse.urlparse(url).path
    s = 0
    s += 10 if STRONG.search(label) else 0
    s += 6 if STRONG.search(path) else 0
    s += 3 if WEAK.search(label) else 0
    s += 2 if WEAK.search(path) else 0
    return s


class Reader:
    def __init__(self):
        self.robots, self.last = {}, {}

    def allowed(self, url):
        p = urllib.parse.urlparse(url)
        root = f'{p.scheme}://{p.netloc}'
        if root not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                st, _, body = net.fetch(root + '/robots.txt', headers={'User-Agent': UA}, timeout=20)
                rp.parse(_decode(body).splitlines() if st == 200 else [])
            except Exception:
                rp.parse([])
            self.robots[root] = rp
        return self.robots[root].can_fetch(UA, url)

    def get(self, url):
        if not self.allowed(url):
            return None, 'robots.txt で禁止'
        host = urllib.parse.urlparse(url).netloc
        wait = WAIT - (time.time() - self.last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        self.last[host] = time.time()
        try:
            st, h, body = net.fetch(url, headers={'User-Agent': UA, 'Accept': 'text/html'}, timeout=30)
        except Exception as e:
            return None, str(e)[:80]
        if st != 200:
            return None, f'HTTP {st}'
        ct = (h or {}).get('Content-Type') or (h or {}).get('content-type') or ''
        if ct and 'html' not in ct.lower():
            return None, '文書ではない'
        return _decode(body[:2_000_000], ct), ''


# 公式サイトには理念以外の言葉（商品名・メニュー・見出し・案内文）が多いので、有報より厳しく選ぶ
NOT_WORD = re.compile(r'会社概要|企業情報|紹介|更新しました|トップページ|TOP|株式会社|有限会社|アイデンティティ|憲章|行動指針|行動規範|行動原則|指導原則|'
                      r'Code|CODE|体系|情報公表|育児休業|健康経営|健康宣言|えるぼし|くるみん|人間ドック|理念$|ビジョン$|ミッション$|バリュー$|パーパス$|'
                      r'フィロソフィー?$|グループ$|会社です|[<>|/＞*™®©]')
HEAD_START = re.compile(r'^(の|を|から|には|になり|とは|では)|^(が|は|へ|も|や)(?=[、,一-龥ァ-ヶA-Za-z])|^(私たち|わたしたち)の.{1,4}$')
CUT_END = re.compile(r'(べき|的な|ような|における|として|による|のもと|は地域)$')
KANJI_LIST = re.compile(r'[一-龥々]{2,8}([・、][一-龥々]{2,8})+')  # 「進取・誠実」「信念・誠実・努力」
FOUR = re.compile(r'^[一-龥々]{4,5}$')  # 「進取創造」「加入者本位」などの短い漢字の言葉


def _core(company):
    c = re.sub(r'株式会社|有限会社|合同会社|一般社団法人|一般財団法人|公益社団法人|公益財団法人|社会福祉法人|医療法人社団|医療法人財団|医療法人|'
               r'生活協同組合連合会|生活協同組合|協同組合|相互会社|信用金庫|\s', '', unicodedata.normalize('NFKC', company or ''))
    return c if len(c) >= 3 else ''


def word_ok(text, company=''):
    """公式サイトから取った言葉を載せてよいか（理念らしい文か、短い価値観の言葉だけ）。"""
    s = unicodedata.normalize('NFKC', str(text)).strip(' 　「」『』"“”')
    s = re.sub(r'\s+', ' ', s)
    if not s or NOT_WORD.search(s) or HEAD_START.match(s) or CUT_END.search(s.rstrip('。')):
        return False
    core = _core(company)
    if core and core in s.replace(' ', ''):  # 「〇〇は、……」のような会社の説明
        return False
    if re.fullmatch(r'[A-Za-z0-9 .,!?&\'’:\-]+', s):  # 英語だけ：3語以上の文なら残す（「Mission」「Core」などの見出しは落とす）
        return len(s.split()) >= 3
    if re.search(r'[ぁ-ん]', s):
        return len(s) >= 5 or not re.fullmatch(r'[ぁ-んー]+', s)  # 「きらきら」のような短いひらがなだけの言葉は落とす
    return bool(FOUR.match(s) or (KANJI_LIST.search(s) and not re.search(r'[ァ-ヶA-Za-z]', s)))  # ひらがなの無い言葉は、商品名などを落として、漢字の価値観だけ残す


IMG = re.compile(r'(?is)<img\b([^>]*)>')
ATTR = re.compile(r'(?is)([\w:-]+)\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)')
NOT_LOGO = re.compile(r'banner|bnr|slide|mv_|kv_|hero|photo|thumb|sns|twitter|facebook|instagram|youtube|pmark|privacy|'
                      r'arrow|menu|btn|button|recruit|badge|cert|ninsho|kenko|eruboshi|kurumin|bg_|background|spacer|blank|'
                      # 季節・キャンペーンの画像（例：202101_oshogatsu_Line.png）と、白い背景では見えない白抜きのロゴ
                      r'shogatsu|newyear|new_year|xmas|christmas|campaign|season|anniv|summer|winter|'
                      r'white|wht|nega|reverse|_w\.|-w\.|club|^\d{6,8}[_-]', re.I)
HOME_LINK = re.compile(r'(?is)<a\b[^>]*href=["\'](/|\./|index\.html?|https?://[^/"\']+/?)["\'][^>]*>(?:(?!</a>).){0,400}$')
LOGO_BOX = re.compile(r'(?i)(class|id)=["\'][^"\']*logo')
TOUCH = re.compile(r'(?is)<link\b[^>]*rel=["\'][^"\']*apple-touch-icon[^"\']*["\'][^>]*>')


def _attrs(tag):
    return {k.lower(): html.unescape(v.strip('\'"')) for k, v in ATTR.findall(tag)}


def bad_logo(url):
    """以前の回で選んだロゴが、今の見分け方では外すもの（季節の画像・白抜きなど）か。"""
    return bool(url) and bool(NOT_LOGO.search(url.split('?')[0].rsplit('/', 1)[-1]))


def find_logo(h, base, company=''):
    """トップページから会社のロゴ画像のURLを探す（画像は保存せず、公式サイトの画像を指すだけ）。
    1) class・id・ファイル名・代替テキストに logo／ロゴ／社名がある画像（ページの上のほうを優先）
    2) 無ければ apple-touch-icon（正方形のロゴが多い）"""
    if not h:
        return ''
    core = _core(company)
    cands = []
    head_end = max(len(h) // 3, 20000)
    for m in IMG.finditer(h[:400000]):
        a = _attrs(m.group(1))
        src = a.get('src') or a.get('data-src') or a.get('data-lazy-src') or ''
        if not src or src.startswith('data:'):
            continue
        blob = ' '.join([a.get('class', ''), a.get('id', ''), src.rsplit('/', 1)[-1], a.get('alt', '')])
        around = h[max(0, m.start() - 200):m.start()]
        s = 0
        if re.search(r'logo|ロゴ', blob, re.I):
            s += 6
        if LOGO_BOX.search(around):
            s += 4  # ロゴの枠（<a class="logo"> など）の中
        if HOME_LINK.search(around) and m.start() < head_end:
            s += 3  # ページの上のほうで、トップページへ戻るリンクの中の画像（たいていロゴ）
        if core and core in unicodedata.normalize('NFKC', a.get('alt', '')).replace(' ', ''):
            s += 4  # 代替テキストが社名
        if re.search(r'(?i)<h1\b', around[-120:]):
            s += 2
        if m.start() < head_end:
            s += 2
        if re.search(r'\.svg(\?|$)', src, re.I):
            s += 1
        if re.search(r'footer|foot|ft_', blob + around, re.I):
            s -= 3
        if NOT_LOGO.search(blob) or NOT_LOGO.search(src.rsplit('/', 1)[-1]):
            s -= 8
        if s >= 6:
            cands.append((s, -m.start(), src))
    url = ''
    if cands:
        url = max(cands)[2]
    else:
        m = TOUCH.search(h)
        if m:
            url = _attrs(m.group(0)).get('href', '')
    if not url:
        return ''
    if url.startswith('//'):
        url = 'https:' + url
    url = urllib.parse.urljoin(base, url)
    if url.startswith('http://'):
        url = 'https://' + url[7:]  # http の画像は https のサイトに出せないので https で指す（無ければ画面側で印に戻す）
    return url if url.startswith('https://') else ''


def read_logo(url, company='', reader=None):
    """→ {'logo': 画像URL or '', 'err': ''}"""
    if not url:
        return {'logo': '', 'err': 'ホームページの登録なし'}
    if not re.match(r'https?://', url):
        url = 'https://' + url
    rd = reader or Reader()
    h, err = rd.get(url)
    if h is None:
        return {'logo': '', 'err': err}
    lg = find_logo(h, url, company)
    return {'logo': lg, 'err': '' if lg else 'ロゴを見つけられない'}


def read_words(url, company='', cfg=None, reader=None):
    """→ {'words': [...], 'by': 'ai'|'rule'|'fail'|'none', 'src': 読んだページ, 'pages': [...], 'err': ''}"""
    if not url:
        return {'words': [], 'by': 'none', 'src': '', 'pages': [], 'err': 'ホームページの登録なし', 'v': mvv.VERSION}
    if not re.match(r'https?://', url):
        url = 'https://' + url
    rd = reader or Reader()
    top, err = rd.get(url)
    if top is None:
        return {'words': [], 'by': 'none', 'src': '', 'pages': [], 'err': err, 'v': mvv.VERSION}
    pages = [(url, top)]
    cand = sorted({u: _score(u, l) for u, l in links(top, url)}.items(), key=lambda x: -x[1])
    queue = [u for u, s in cand if s >= 6][:2] or [u for u, s in cand if s >= 2][:1]
    seen = {url}
    while queue and len(pages) < MAX_PAGES:
        u = queue.pop(0)
        if u in seen:
            continue
        seen.add(u)
        h, _ = rd.get(u)
        if h is None:
            continue
        pages.append((u, h))
        # 会社案内のページなら、その中の理念ページをもう1段だけ探す
        more = [x for x, s in sorted({a: _score(a, b) for a, b in links(h, u)}.items(), key=lambda x: -x[1]) if s >= 10 and x not in seen]
        queue = more[:1] + queue
    texts = [{'label': '経営方針（公式サイト）' if STRONG.search(u + p[:200]) else '公式サイト', 'text': to_text(p), 'url': u} for u, p in pages]
    texts.sort(key=lambda t: 0 if t['label'].startswith('経営方針') else 1)
    got = mvv.extract([{'label': t['label'], 'text': t['text']} for t in texts], company, cfg)
    got['words'] = [w for w in got['words'] if word_ok(w['text'], company)]
    if not got['words'] and got.get('by') in ('ai', 'rule'):
        got['by'] = 'fail'
    src = next((t['url'] for t in texts if any(mvv.squash(w['text']) in mvv.squash(t['text']) for w in got['words'])), '')
    return {**got, 'src': src, 'pages': [u for u, _ in pages], 'err': '' if got['words'] else '理念の言葉を見つけられない'}
