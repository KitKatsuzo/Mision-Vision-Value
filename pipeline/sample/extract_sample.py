#!/usr/bin/env python3
"""EDINET API v2 でサンプル100社のCSV ZIP (type=5) を取得し、
研究開発費・設備投資・男女賃金差異・売上・営業利益の候補要素を抽出する。

- キーは環境変数 EDINET_API_KEY からのみ読む。URLやキーをログに出さない。
- 取得失敗と「候補なし（開示なしの可能性）」を分けて記録する。
- 要素IDは断定せず、キーワード一致の候補を全部拾う（会社・指標ごとに上限あり）。
出力: pipeline/sample-results/results.json, summary.json
"""
import csv
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections import Counter, defaultdict

KEY = os.environ.get("EDINET_API_KEY")
if not KEY:
    sys.exit("EDINET_API_KEY が未設定です")

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(os.path.dirname(HERE), "sample-results")
os.makedirs(OUT_DIR, exist_ok=True)

# 指標 -> (要素IDキーワード, 項目名キーワード)
KEYWORDS = {
    "research_development": (
        ["ResearchAndDevelopment"],
        ["研究開発費"],
    ),
    "capital_expenditure": (
        ["CapitalExpenditure", "PurchaseOfPropertyPlantAndEquipment",
         "PaymentsForPurchaseOfPropertyPlantAndEquipment"],
        ["設備投資", "有形固定資産の取得"],
    ),
    "gender_wage_gap": (
        ["WageDifference", "GenderPayGap", "DifferenceInWages",
         "WagesDifference", "GenderWage"],
        ["賃金の差異", "男女の賃金"],
    ),
    "net_sales": (
        ["NetSales", "RevenueFromContractsWithCustomers", "OperatingRevenues",
         "OrdinaryIncomeBNK", "RevenueIFRS"],
        ["売上高", "営業収益", "経常収益"],
    ),
    "operating_income": (
        ["OperatingIncome", "OperatingProfit"],
        ["営業利益"],
    ),
}
MAX_CANDIDATES = 40


def scrub(text):
    return str(text).replace(KEY, "***") if KEY else str(text)


def fetch(doc_id):
    url = ("https://api.edinet-fsa.go.jp/api/v2/documents/"
           f"{doc_id}?type=5&Subscription-Key={KEY}")
    last_err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}"
            if e.code not in (429, 500, 502, 503, 504):
                raise RuntimeError(last_err)
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}"
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(last_err or "fetch failed")


def parse_value(raw):
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "").replace("，", "")
    if s in ("", "-", "－", "―", "—"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


DEBUG = {"headers": [], "sample_rows": []}


def extract(data):
    """CSV ZIP から候補行を拾う。戻り値: (candidates, csv_files, total_rows)"""
    candidates = {m: [] for m in KEYWORDS}
    zf = zipfile.ZipFile(io.BytesIO(data))
    csv_files = 0
    total_rows = 0
    for name in zf.namelist():
        if not name.lower().endswith(".csv"):
            continue
        csv_files += 1
        text = zf.read(name).decode("utf-16", errors="ignore")
        lines = text.splitlines()
        if not lines:
            continue
        header = lines[0].split("\t")
        if len(DEBUG["headers"]) < 3:
            DEBUG["headers"].append([h.strip() for h in header])
            for line in lines[1:6]:
                DEBUG["sample_rows"].append(line.split("\t")[:4])
        idx = {h.strip().strip('"').lstrip("\ufeff"): i
               for i, h in enumerate(header)}

        def col(row, *names):
            for n in names:
                i = idx.get(n)
                if i is not None and i < len(row):
                    return row[i].strip().strip('"')
            return ""

        for line in lines[1:]:
            if not line.strip():
                continue
            total_rows += 1
            row = line.split("\t")
            element_id = col(row, "要素ID")
            item_name = col(row, "項目名")
            for metric, (id_kws, name_kws) in KEYWORDS.items():
                if len(candidates[metric]) >= MAX_CANDIDATES:
                    continue
                if any(k in element_id for k in id_kws) or \
                        any(k in item_name for k in name_kws):
                    value_raw = col(row, "値")
                    candidates[metric].append({
                        "element_id": element_id,
                        "item_name": item_name,
                        "context_id": col(row, "コンテキストID"),
                        "relative_year": col(row, "相対年度"),
                        "consolidated": col(row, "連結・個別"),
                        "period_type": col(row, "期間・時点"),
                        "unit": col(row, "単位"),
                        "value_raw": value_raw,
                        "value": parse_value(value_raw),
                        "file": os.path.basename(name),
                    })
    return candidates, csv_files, total_rows


def main():
    with open(os.path.join(HERE, "sample-100.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    results = []
    for i, r in enumerate(rows, 1):
        entry = {**r, "status": None, "candidates": {}, "present": {}}
        try:
            data = fetch(r["doc_id"])
            # APIエラー時はZIPでなくJSON/HTMLが返ることがある
            if data[:2] != b"PK":
                entry["status"] = "fetch_failed:not_a_zip"
                entry["error_head"] = scrub(data[:200].decode("utf-8", "ignore"))
            else:
                candidates, csv_files, total_rows = extract(data)
                entry["status"] = "downloaded"
                entry["csv_files"] = csv_files
                entry["total_rows"] = total_rows
                entry["candidates"] = candidates
                entry["present"] = {
                    m: any(c["value"] is not None for c in cs)
                    for m, cs in candidates.items()
                }
        except Exception as e:  # noqa: BLE001
            entry["status"] = f"fetch_failed:{scrub(e)}"
        results.append(entry)
        print(i, r["name"], entry["status"],
              {k: v for k, v in entry.get("present", {}).items() if v},
              flush=True)
        time.sleep(1.1)

    with open(os.path.join(OUT_DIR, "results.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)

    downloaded = [e for e in results if e["status"] == "downloaded"]
    summary = {
        "sample_size": len(results),
        "downloaded": len(downloaded),
        "fetch_failed": len(results) - len(downloaded),
        "fetch_failure_reasons": dict(Counter(
            e["status"] for e in results if e["status"] != "downloaded")),
        "metrics": {},
    }
    for metric in KEYWORDS:
        present = [e for e in downloaded if e["present"].get(metric)]
        element_ids = Counter(
            c["element_id"] for e in downloaded
            for c in e["candidates"].get(metric, []) if c["value"] is not None)
        by_industry = {}
        industries = sorted({e["industry"] for e in results})
        for ind in industries:
            total = sum(1 for e in results if e["industry"] == ind)
            got = sum(1 for e in present if e["industry"] == ind)
            by_industry[ind] = {"present": got, "total": total}
        summary["metrics"][metric] = {
            "present_companies": len(present),
            "present_of_sample": f"{len(present)}/{len(results)}",
            "present_of_downloaded": f"{len(present)}/{len(downloaded)}",
            "candidate_rows_no_value_only": sum(
                1 for e in downloaded
                if e["candidates"].get(metric) and not e["present"].get(metric)),
            "no_candidate_companies": sum(
                1 for e in downloaded if not e["candidates"].get(metric)),
            "top_element_ids": element_ids.most_common(15),
            "by_industry": by_industry,
        }
    summary["debug"] = DEBUG
    with open(os.path.join(OUT_DIR, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
