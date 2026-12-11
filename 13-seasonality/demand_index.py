#!/usr/bin/env python3
"""demand_index.py - turn a DataForSEO "Google Ads search volume" response into a demand index.

From "AI SEO In Detail", Episode 13: Seasonality and Trend Analysis for Organic Traffic
(youtube.com/@AISEOInDetail).

What it does
  1. Reads a saved response file (JSON) from the DataForSEO Google Ads search volume endpoint
     (keywords_data/google_ads/search_volume/live). No network, no key: it only reads the file.
  2. Takes the last 12 months of monthly_searches for every keyword.
  3. Counts close variants once: keywords with exactly the same monthly volumes are one synonym
     group in Google's data - summing them double-counts. Only the first of each group is counted
     (switch off with --no-dedupe). Identical series are a hint, not proof: read the groups it prints.
  4. Sums the counted keywords per month and sets the 12-month average to 100 = the demand index.
  5. Reports keywords that are 0 in a month: zero means below the measurement floor
     (about 10 searches a month), not "no one searches".
  6. --csv writes keyword, count-flag and the 12 months, ready to paste into the Demand sheet of
     trend-template.xlsx (columns A-N, from row 7), plus the index.

Usage
  python3 demand_index.py selftest                        # offline test on a built-in fixture
  python3 demand_index.py build response.json             # print the index
  python3 demand_index.py build response.json --csv demand.csv
  python3 demand_index.py build response.json --months 12 --no-dedupe

Keep the same keyword basket over time, or the index starts measuring a different market.
Requires Python 3.9+, standard library only. No keys, nothing is sent anywhere.
"""
import argparse, csv, json, sys, tempfile, pathlib

sys.dont_write_bytecode = True


def load_items(path):
    """Return a list of {keyword, months: {(y, m): volume or None}} from a saved response."""
    data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    results = []
    if isinstance(data, dict) and "tasks" in data:
        for t in data["tasks"]:
            results.extend(t.get("result") or [])
    elif isinstance(data, dict) and "result" in data:
        results = data["result"] or []
    elif isinstance(data, list):
        results = data
    else:
        raise SystemExit("Unrecognised file: expected the API response ({'tasks': [...]}) or a list of results")
    items = []
    for r in results:
        ms = r.get("monthly_searches") or []
        months = {(int(m["year"]), int(m["month"])): m.get("search_volume") for m in ms}
        items.append({"keyword": r.get("keyword", "?"), "months": months})
    return items


def build(items, n_months=12, dedupe=True):
    all_months = sorted({k for it in items for k in it["months"]})
    months = all_months[-n_months:]
    if len(months) < n_months:
        print(f"Warning: only {len(months)} months in the data (asked for {n_months}).", file=sys.stderr)
    rows, seen, groups = [], {}, []
    for it in items:
        series = tuple(it["months"].get(m) or 0 for m in months)
        count = 1
        if dedupe and any(series):
            if series in seen:
                count = 0
                groups.append((seen[series], it["keyword"]))
            else:
                seen[series] = it["keyword"]
        rows.append({"keyword": it["keyword"], "count": count, "series": series})
    totals = [sum(r["series"][i] for r in rows if r["count"]) for i in range(len(months))]
    avg = sum(totals) / len(totals) if totals else 0
    index = [round(t / avg * 100, 1) if avg else None for t in totals]
    zeros = [sum(1 for r in rows if r["series"][i] == 0) for i in range(len(months))]
    return {"months": months, "rows": rows, "totals": totals, "index": index, "zeros": zeros, "groups": groups}


def report(res):
    names = [f"{y}-{m:02d}" for y, m in res["months"]]
    print("month     basket total   demand index   keywords at 0")
    for n, t, ix, z in zip(names, res["totals"], res["index"], res["zeros"]):
        print(f"{n}   {t:>12}   {ix if ix is not None else '-':>12}   {z:>13}")
    counted = sum(r["count"] for r in res["rows"])
    print(f"\n{len(res['rows'])} keywords, {counted} counted.")
    for first, dup in res["groups"]:
        print(f"  same volumes, counted once: '{dup}' = '{first}'  -> check they really are one group")
    if any(res["zeros"]):
        print("  0 = below the ~10/month measurement floor, not zero demand.")


def write_csv(res, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Keyword", "Count? (1/0)"] + [f"{y}-{m:02d}" for y, m in res["months"]])
        for r in res["rows"]:
            w.writerow([r["keyword"], r["count"]] + list(r["series"]))
        w.writerow([])
        w.writerow(["Basket total", ""] + res["totals"])
        w.writerow(["Demand index (avg=100)", ""] + res["index"])
    print(f"Wrote {path}")


def selftest():
    def mk(kw, vols):
        return {"keyword": kw, "monthly_searches": [
            {"year": 2025 + (9 + i) // 12, "month": (9 + i) % 12 + 1, "search_volume": v} for i, v in enumerate(vols)]}
    a = [1000, 900, 800, 700, 800, 900, 1000, 1100, 1200, 1100, 1000, 900]
    b = [100, 100, 90, 80, 90, 100, 110, 120, 130, 120, 110, 100]
    result = [mk("keyword-001", a), mk("keyword-002", a), mk("keyword-003", b),
              mk("keyword-004", [None] * 12), mk("keyword-005", [10, 0, 0, 10, 0, 0, 10, 0, 0, 10, 0, 0])]
    fixture = {"tasks": [{"result": result}]}
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "resp.json"
        p.write_text(json.dumps(fixture))
        res = build(load_items(p))
        assert res["months"][0] == (2025, 10) and res["months"][-1] == (2026, 9), res["months"]
        assert [r["count"] for r in res["rows"]] == [1, 0, 1, 1, 1], "duplicate series counted once"
        assert res["groups"] == [("keyword-001", "keyword-002")]
        exp0 = 1000 + 100 + 10
        assert res["totals"][0] == exp0, res["totals"]
        assert abs(sum(res["index"]) / 12 - 100) < 0.2, "index averages 100"
        assert res["zeros"][0] == 1 and res["zeros"][1] == 2  # None + 0
        nd = build(load_items(p), dedupe=False)
        assert nd["totals"][0] == exp0 + 1000
        out = pathlib.Path(d) / "out.csv"
        write_csv(res, out)
        rows = list(csv.reader(open(out)))
        assert rows[0][:3] == ["Keyword", "Count? (1/0)", "2025-10"] and rows[-1][0].startswith("Demand index")
        report(res)
    print("\nselftest OK")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    b = sub.add_parser("build")
    b.add_argument("file")
    b.add_argument("--months", type=int, default=12)
    b.add_argument("--no-dedupe", action="store_true")
    b.add_argument("--csv")
    a = ap.parse_args()
    if a.cmd == "selftest":
        return selftest()
    res = build(load_items(a.file), a.months, not a.no_dedupe)
    report(res)
    if a.csv:
        write_csv(res, a.csv)


if __name__ == "__main__":
    main()
