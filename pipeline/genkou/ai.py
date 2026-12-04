"""AIの呼び出し口。Gemini（初期値）と Claude のどちらでも動く。

AIは「原文から文を見つけて分類する」ことだけに使う。AIが返した文は、必ず呼び出し側で原文と一字一句照らし合わせる。
"""
import json
import os

from . import net

GEMINI = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'


def config():
    """環境変数から設定を作る。キーが無ければ None（AIを使わずに進む）。"""
    g, a = os.environ.get('GEMINI_API_KEY') or '', os.environ.get('ANTHROPIC_API_KEY') or ''
    if g:
        return {'provider': 'gemini', 'key': g, 'model': os.environ.get('MODEL') or 'gemini-flash-latest'}
    if a:
        return {'provider': 'anthropic', 'key': a, 'model': os.environ.get('MODEL') or 'claude-haiku-5-5'}
    return None


def _json(text):
    a, b = text.find('{'), text.rfind('}')
    if a < 0 or b < a:
        raise RuntimeError('AIの答えを読めませんでした')
    return json.loads(text[a:b + 1])


def ask(cfg, prompt, max_tokens=4000):
    if cfg['provider'] == 'gemini':
        r = net.post_json(GEMINI.format(model=cfg['model']),
                          {'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
                           'generationConfig': {'responseMimeType': 'application/json', 'maxOutputTokens': max_tokens}},
                          headers={'x-goog-api-key': cfg['key']})
        parts = ((r.get('candidates') or [{}])[0].get('content') or {}).get('parts') or []
        return _json(''.join(p.get('text', '') for p in parts if not p.get('thought')))
    r = net.post_json('https://api.anthropic.com/v1/messages',
                      {'model': cfg['model'], 'max_tokens': max_tokens, 'messages': [{'role': 'user', 'content': prompt}]},
                      headers={'x-api-key': cfg['key'], 'anthropic-version': '2023-06-01'})
    return _json(''.join(c.get('text', '') for c in r.get('content', [])))
