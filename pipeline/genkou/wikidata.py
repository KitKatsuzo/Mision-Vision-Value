"""ウィキデータ（Wikidata、CC0）から、法人番号 → 公式サイトのURLを引く。
gBizINFO に公式サイトの登録がない会社のロゴ探しに使う（法人番号 P3225、公式サイト P856）。"""
import json
import re
import time
import urllib.parse

from . import net

ENDPOINT = 'https://query.wikidata.org/sparql'
BATCH = 200
WAIT = 1.5


def sites(jcns):
    """→ {法人番号: 公式サイトURL}（見つかったものだけ）。問い合わせに失敗した分は飛ばす。"""
    out = {}
    ids = [j for j in dict.fromkeys(jcns) if re.fullmatch(r'\d{13}', j or '')]
    for i in range(0, len(ids), BATCH):
        vals = ' '.join(f'"{j}"' for j in ids[i:i + BATCH])
        q = f'SELECT ?jcn ?site WHERE {{ VALUES ?jcn {{ {vals} }} ?c wdt:P3225 ?jcn ; wdt:P856 ?site . }}'
        url = ENDPOINT + '?format=json&query=' + urllib.parse.quote(q)
        try:
            _, body = net.get(url, headers={'Accept': 'application/sparql-results+json'})
            for b in json.loads(body)['results']['bindings']:
                j, s = b['jcn']['value'], b['site']['value']
                if s.startswith('http') and j not in out:
                    out[j] = s
        except Exception:
            pass
        time.sleep(WAIT)
    return out
