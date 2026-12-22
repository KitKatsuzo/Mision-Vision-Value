"""会社の言葉：公式サイトの理念ページから、ミッション・ビジョン・バリューなどの言葉を原文のまま取る。

上場していない会社には有価証券報告書が無いので、公式サイト（gBizINFO に登録されたホームページ）を読む。

- robots.txt で禁止されているページは読まない
- 1社あたり最大4ページ、同じサイトへは2秒あける
- 理念らしいページを、リンクの文字とアドレスから探す（トップ → 会社案内 → 理念 の2段まで）
- 取った言葉は、ページの本文に一字一句あるものだけを残す（mvv.verify）
"""
import html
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
    src = next((t['url'] for t in texts if any(mvv.squash(w['text']) in mvv.squash(t['text']) for w in got['words'])), '')
    return {**got, 'src': src, 'pages': [u for u, _ in pages], 'err': '' if got['words'] else '理念の言葉を見つけられない'}
