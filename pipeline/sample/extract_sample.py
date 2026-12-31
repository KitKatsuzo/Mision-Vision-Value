#!/usr/bin/env python3
"""EDINET API v2 で全社のCSV ZIP (type=5) を取得し、「払った犠牲」の指標を抽出する。

指標（要素IDを特定して拾う。2026-12-31の100社サンプル実測で確定）:
- rd: 研究開発費（jpcrp_cor:ResearchAndDevelopmentExpensesResearchAndDevelopmentActivities、当期）
  サンプル充足 54/100（製造業系39/41、サービス・小売・銀行はほぼ0）
- capex: 有形固定資産の取得（CF、連結優先・当期） サンプル充足 約94/100
- wage_gap: 男女賃金差異・全労働者・提出会社（単体、女性/男性比） サンプル充足 76/100
- sales: 売上高／営業収益／経常収益（経営指標等、連結優先・当期）比率の分母

- キーは環境変数 EDINET_API_KEY からのみ読む。URLやキーをログに出さない。
- companies-all.csv があれば全社、なければ sample-100.csv。
出力: pipeline/sample-results/metrics-all.json, summary-all.json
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
from collections import Counter

KEY = os.environ.get("EDINET_API_KEY")
if not KEY:
    sys.exit("EDINET_API_KEY が未設定です")

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(os.path.dirname(HERE), "sample-results")
os.makedirs(OUT_DIR, exist_ok=True)

RD_IDS = {
    "jpcrp_cor:ResearchAndDevelopmentExpensesResearchAndDevelopmentActivities",
    "jpigp_cor:ResearchAndDevelopmentExpenditureRecognizedAsExpenseDuringPeriodIFRS",
}
CAPEX_IDS = {
    "jppfs_cor:PurchaseOfPropertyPlantAndEquipmentInvCF",
    "jpigp_cor:PurchaseOfPropertyPlantAndEquipmentInvCFIFRS",
    "jppfs_cor:PurchaseOfPropertyPlantAndEquipmentAndIntangibleAssetsInvCF",
}
WAGE_ID = ("jpcrp_cor:AllEmployeesDifferencesInWagesBetweenMaleAnd"
           "FemaleEmployeesMetricsOfReportingCompany")
SALES_IDS = [
    "jpcrp_cor:NetSalesSummaryOfBusinessResults",
    "jpcrp_cor:OperatingRevenue1SummaryOfBusinessResults",
    "jpcrp_cor:OrdinaryIncomeSummaryOfBusinessResults",
    "jpcrp_cor:OperatingRevenuesSummaryOfBusinessResults",
]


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
    s = str(raw).strip().strip('"').replace(",", "").replace("，", "")
    if s in ("", "-", "－", "―", "—"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def extract(data):
    """戻り値: dict(rd, capex, wage_gap, sales, sales_kind) 値なしはNone"""
    found = {"rd": [], "capex": [], "wage_gap": [], "sales": []}
    zf = zipfile.ZipFile(io.BytesIO(data))
    for name in zf.namelist():
        if not name.lower().endswith(".csv"):
            continue
        text = zf.read(name).decode("utf-16", errors="ignore")
        lines = text.splitlines()
        if not lines:
            continue
        header = [h.strip().strip('"').lstrip("\ufeff")
                  for h in lines[0].split("\t")]
        idx = {h: i for i, h in enumerate(header)}

        def col(row, n):
            i = idx.get(n)
            return row[i].strip().strip('"') if i is not None and i < len(row) else ""

        for line in lines[1:]:
            if not line.strip():
                continue
            row = line.split("\t")
            eid = col(row, "要素ID")
            if eid in RD_IDS:
                bucket = "rd"
            elif eid in CAPEX_IDS:
                bucket = "capex"
            elif eid == WAGE_ID:
                bucket = "wage_gap"
            elif eid in SALES_IDS:
                bucket = "sales"
            else:
                continue
            value = parse_value(col(row, "値"))
            if value is None:
                continue
            found[bucket].append({
                "eid": eid,
                "rel": col(row, "相対年度"),
                "cons": col(row, "連結・個別"),
                "ctx": col(row, "コンテキストID"),
                "value": value,
            })

    def pick(bucket, prefer):
        rows = found[bucket]
        for pred in prefer:
            for r in rows:
                if pred(r):
                    return r
        return None

    cur = lambda r: r["rel"] == "当期"  # noqa: E731
    rd = pick("rd", [cur])
    capex = pick("capex", [
        lambda r: cur(r) and r["cons"] == "連結",
        lambda r: cur(r) and r["cons"] == "その他",
        cur,
    ])
    wage = pick("wage_gap", [lambda r: True])
    sales = None
    for sid in SALES_IDS:
        sales = pick("sales", [
            lambda r, s=sid: r["eid"] == s and cur(r)
            and "NonConsolidated" not in r["ctx"],
            lambda r, s=sid: r["eid"] == s and cur(r),
        ])
        if sales:
            break
    return {
        "rd": rd["value"] if rd else None,
        "capex": abs(capex["value"]) if capex else None,
        "wage_gap": wage["value"] if wage else None,
        "sales": sales["value"] if sales else None,
        "sales_kind": sales["eid"].split(":")[-1] if sales else None,
    }


def main():
    all_csv = os.path.join(HERE, "companies-all.csv")
    src = all_csv if os.path.exists(all_csv) else os.path.join(HERE, "sample-100.csv")
    with open(src, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    print("source", os.path.basename(src), "companies", len(rows), flush=True)
    results = []
    for i, r in enumerate(rows, 1):
        entry = {"e": r["edinet_code"], "n": r["name"], "i": r["industry"],
                 "doc": r["doc_id"]}
        try:
            data = fetch(r["doc_id"])
            if data[:2] != b"PK":
                entry["status"] = "fetch_failed:not_a_zip"
            else:
                entry.update(extract(data))
                entry["status"] = "ok"
        except Exception as e:  # noqa: BLE001
            entry["status"] = f"fetch_failed:{scrub(e)}"
        results.append(entry)
        if i % 100 == 0 or i == len(rows):
            ok = sum(1 for e in results if e["status"] == "ok")
            print(i, "/", len(rows), "ok", ok, flush=True)
            with open(os.path.join(OUT_DIR, "metrics-all.json"), "w",
                      encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False)
        time.sleep(1.1)

    ok = [e for e in results if e["status"] == "ok"]
    summary = {
        "companies": len(results),
        "ok": len(ok),
        "fetch_failed": len(results) - len(ok),
        "failure_reasons": dict(Counter(
            e["status"] for e in results if e["status"] != "ok")),
        "present": {m: sum(1 for e in ok if e.get(m) is not None)
                    for m in ("rd", "capex", "wage_gap", "sales")},
        "rd_and_sales": sum(1 for e in ok
                            if e.get("rd") is not None and e.get("sales")),
        "capex_and_sales": sum(1 for e in ok
                               if e.get("capex") is not None and e.get("sales")),
    }
    with open(os.path.join(OUT_DIR, "metrics-all.json"), "w",
              encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False)
    with open(os.path.join(OUT_DIR, "summary-all.json"), "w",
              encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
