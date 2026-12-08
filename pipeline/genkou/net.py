"""通信まわり。テストでは fetch を差し替える。"""
import json
import time
import urllib.error
import urllib.request

UA = 'GenkouChecker/1.0 (job-hunting research tool; contact via GitHub repository)'


def _real_fetch(url, headers=None, data=None, timeout=60):
    req = urllib.request.Request(url, data=data, headers={'User-Agent': UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read() or b''


fetch = _real_fetch  # テストで差し替える


def get(url, headers=None, tries=4, wait=1.0):
    """GET。429や5xxは間をあけてやり直す。"""
    last = None
    for i in range(tries):
        status, h, body = fetch(url, headers=headers)
        if status == 200:
            return h, body
        last = (status, body[:200])
        if status in (429, 500, 502, 503, 504):
            time.sleep(wait * (4 ** i))
            continue
        break
    raise RuntimeError(f'GET {url.split("?")[0]} -> {last}')


def post_json(url, payload, headers=None, tries=3, wait=2.0, timeout=60):
    """POST。429や5xx、時間切れは間をあけてやり直す。"""
    last = None
    for i in range(tries):
        try:
            status, h, body = fetch(url, headers={'content-type': 'application/json', **(headers or {})},
                                    data=json.dumps(payload).encode(), timeout=timeout)
        except (TimeoutError, OSError) as e:  # 答えを待つ間の時間切れ・接続切れ
            last = ('timeout', str(e)[:100])
            time.sleep(wait * (4 ** i))
            continue
        if status == 200:
            return json.loads(body)
        last = (status, body[:300])
        if status in (429, 500, 502, 503, 529):
            time.sleep(wait * (4 ** i))
            continue
        break
    raise RuntimeError(f'POST {url} -> {last}')
