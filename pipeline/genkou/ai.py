"""AIの呼び出し口。Gemini（初期値）と Claude のどちらでも動く。

AIは「原文から文を見つけて分類する」ことだけに使う。AIが返した文は、必ず呼び出し側で原文と一字一句照らし合わせる。

- 無料枠の回数制限に当たらないよう、呼ぶ間隔をあける（AI_INTERVAL 秒、初期値 7）
- 回数制限（429）が続いたら、その回の実行ではAIを使うのをやめる（翌日また試す）
- 成功・失敗の数と失敗の理由を STATS に記録し、meta.json に残す
"""
import collections
import json
import os
import time

from . import net

GEMINI = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
STATS = {'ok': 0, 'fail': 0, 'errors': collections.Counter(), 'stopped': None}
_last = [0.0]
AI_TIMEOUT = 300  # AIは考える時間があるので、答えを長めに待つ（秒）


class Stopped(RuntimeError):
    """回数制限などで、この回はもうAIを使わない。"""


def reset():
    STATS.update({'ok': 0, 'fail': 0, 'errors': collections.Counter(), 'stopped': None})
    _last[0] = 0.0


def config():
    """環境変数から設定を作る。キーが無ければ None（AIを使わずに進む）。"""
    g, a = os.environ.get('GEMINI_API_KEY') or '', os.environ.get('ANTHROPIC_API_KEY') or ''
    interval = float(os.environ.get('AI_INTERVAL') or 7)
    if g:
        return {'provider': 'gemini', 'key': g, 'model': os.environ.get('MODEL') or 'gemini-flash-latest', 'interval': interval}
    if a:
        return {'provider': 'anthropic', 'key': a, 'model': os.environ.get('MODEL') or 'claude-haiku-5-5', 'interval': interval}
    return None


def _json(text):
    """答えの中の最初のJSONを読む。後ろに2つ目のJSONや説明文が続いていても、最初の1つだけを使う。"""
    a = text.find('{')
    if a < 0:
        raise RuntimeError('AIの答えにJSONが無い')
    obj, _ = json.JSONDecoder(strict=False).raw_decode(text[a:])  # 文字列の中の改行などを許す
    return obj


def _pace(cfg):
    wait = cfg.get('interval', 0) - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()


def _call(cfg, prompt, max_tokens):
    if cfg['provider'] == 'gemini':
        # 「考える」分も出力の上限に数えられるので、上限は大きめにとる
        r = net.post_json(GEMINI.format(model=cfg['model']),
                          {'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
                           'generationConfig': {'responseMimeType': 'application/json', 'maxOutputTokens': max(max_tokens, 16000)}},
                          headers={'x-goog-api-key': cfg['key']}, tries=4, wait=8.0, timeout=AI_TIMEOUT)
        c = (r.get('candidates') or [{}])[0]
        parts = (c.get('content') or {}).get('parts') or []
        text = ''.join(p.get('text', '') for p in parts if not p.get('thought'))
        if not text.strip():
            raise RuntimeError(f"答えが空（{c.get('finishReason') or (r.get('promptFeedback') or {}).get('blockReason') or '理由不明'}）")
        return _json(text)
    r = net.post_json('https://api.anthropic.com/v1/messages',
                      {'model': cfg['model'], 'max_tokens': max_tokens, 'messages': [{'role': 'user', 'content': prompt}]},
                      headers={'x-api-key': cfg['key'], 'anthropic-version': '2023-06-01'}, timeout=AI_TIMEOUT)
    return _json(''.join(c.get('text', '') for c in r.get('content', [])))


def ask(cfg, prompt, max_tokens=4000):
    if STATS['stopped']:
        raise Stopped(STATS['stopped'])
    _pace(cfg)
    try:
        out = _call(cfg, prompt, max_tokens)
    except Exception as e:
        msg = str(e)
        STATS['fail'] += 1
        STATS['errors'][msg[:160]] += 1
        if '-> (429' in msg or "-> (403" in msg or "-> (401" in msg or "-> (400" in msg and 'API key' in msg:
            STATS['stopped'] = msg[:160]  # 回数制限・キーの問題は続けても無駄なので、この回はやめる
        raise
    STATS['ok'] += 1
    return out


def summary():
    return {'ok': STATS['ok'], 'fail': STATS['fail'], 'stopped': STATS['stopped'],
            'errors': [[m, n] for m, n in STATS['errors'].most_common(5)]}
