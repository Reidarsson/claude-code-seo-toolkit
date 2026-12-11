#!/usr/bin/env python3
"""zero_volume_check.py — how much of your demand does the volume column miss?

From "AI SEO In Detail", Episode 19: Why "0 Volume" Doesn't Mean No Demand (youtube.com/@AISEOInDetail).

It matches your Search Console queries against your own keyword-volume list (earlier pulls) and splits the
impressions into three groups:
  1. queries the list gives volume 0       ("below the floor", about 10 searches a month)
  2. queries the list gives a volume > 0
  3. queries that are not in the list at all
Then it prints each group's share of impressions, the biggest queries in groups 1 and 3 (proof of demand that
the volume column cannot show) and writes every query with its group to a CSV.

It is local only: it reads two CSV files and calls NO API. Cost: $0. Nothing is sent anywhere.

Inputs (CSV with a header row; column names are matched loosely):
  --gsc      your Search Console export or API pull:  query, impressions [, clicks, position]
             (aggregate over the same 4 whole weeks; anonymised queries never appear as rows)
  --volumes  your volume list:                       keyword, volume
             An EMPTY volume cell (or null / None / NaN) counts as 0: DataForSEO returns no value below its floor of
             about 10 searches a month. A keyword that is in the list with an empty volume is "volume 0"; only a
             keyword that is not in the file at all is "not in list".
Matching is on lower-cased, whitespace-collapsed text, exact. "Espresso  Grinder" = "espresso grinder", but
"espresso grinders" is a different row. Check the singular/plural pairing first (episode 20).

Read the result honestly: zeros can bring almost nothing and the third group can still be huge. A phrase that
already brings impressions while your tool says zero (or does not know it) is proof of demand, not an estimate.
Impressions depend on position: no impressions does not prove no demand (page-40 pages are almost never seen).

Examples:
  python3 zero_volume_check.py selftest
  python3 zero_volume_check.py run --gsc queries.csv --volumes volumes.csv --top 15
  python3 zero_volume_check.py run --gsc queries.csv --volumes volumes.csv --out groups.csv

Requires: Python 3.9+, standard library only.
"""
import argparse, csv, pathlib, re, sys, tempfile

sys.dont_write_bytecode = True


def norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def num(x):
    """'1,234' and '1 234' are 1234 (thousands), '12,5' and '12.5' are 12.5 (decimals)."""
    s = re.sub(r"[\s%]", "", str(x if x is not None else ""))
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    try:
        return float(s.replace(",", ".")) if s else None
    except ValueError:
        return None


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        cols = {norm(c): c for c in (rd.fieldnames or [])}
        return list(rd), cols


def pick(cols, *names):
    for n in names:
        for k, v in cols.items():
            if k == n or k.startswith(n):
                return v
    return None


def load_volumes(path):
    rows, cols = read_rows(path)
    kc, vc = pick(cols, "keyword", "query", "phrase"), pick(cols, "volume", "search_volume", "search volume")
    if not kc or not vc:
        sys.exit(f"{path}: need columns 'keyword' and 'volume' (found: {list(cols.values())})")
    vol, unreadable = {}, []
    for r in rows:
        k = norm(r[kc])
        if not k:
            continue
        raw = (r[vc] or "").strip()
        # DataForSEO gives no value below its floor (~10/month): present with an empty value = 0, not "unknown"
        v = 0.0 if raw.lower() in ("", "null", "none", "nan") else num(raw)
        if v is None:
            unreadable.append(f"{k!r}: {raw!r}")
            continue
        vol[k] = max(v, vol.get(k, 0))  # duplicates: keep the higher, never sum
    if unreadable:
        print(f"Warning: {len(unreadable)} volume cell(s) are not a number and were skipped (those keywords count as "
              f"'not in list'), for example {unreadable[0]}", file=sys.stderr)
    return vol


def classify(gsc_path, vol_path):
    vol = load_volumes(vol_path)
    rows, cols = read_rows(gsc_path)
    qc, ic = pick(cols, "query", "queries", "top queries", "keys"), pick(cols, "impressions")
    pc, cc = pick(cols, "position"), pick(cols, "clicks")
    if not qc or not ic:
        sys.exit(f"{gsc_path}: need columns 'query' and 'impressions' (found: {list(cols.values())})")
    agg = {}
    for r in rows:
        q, im = norm(r[qc]), num(r[ic]) or 0
        a = agg.setdefault(q, {"query": q, "impressions": 0.0, "clicks": 0.0, "pos_w": 0.0})
        a["impressions"] += im
        a["clicks"] += (num(r[cc]) or 0) if cc else 0
        a["pos_w"] += (num(r[pc]) or 0) * im if pc else 0
    out = []
    for q, a in agg.items():
        g = "not in list" if q not in vol else ("volume 0" if vol[q] == 0 else "volume > 0")
        out.append({"query": q, "group": g, "tool_volume": vol.get(q, ""), "impressions": int(a["impressions"]),
                    "clicks": int(a["clicks"]),
                    "position": round(a["pos_w"] / a["impressions"], 1) if pc and a["impressions"] else ""})
    return out


def summarize(rows, top):
    tot = sum(r["impressions"] for r in rows) or 1
    print(f"{len(rows)} queries, {tot} impressions")
    print(f"{'group':<14}{'queries':>9}{'impressions':>14}{'share':>8}")
    for g in ("volume 0", "volume > 0", "not in list"):
        s = [r for r in rows if r["group"] == g]
        im = sum(r["impressions"] for r in s)
        print(f"{g:<14}{len(s):>9}{im:>14}{im / tot:>8.1%}")
    for g in ("volume 0", "not in list"):
        s = sorted((r for r in rows if r["group"] == g and r["impressions"] > 0), key=lambda r: -r["impressions"])[:top]
        if s:
            print(f"\nTop {len(s)} queries in group '{g}' (proof of demand: impressions the volume column does not show):")
            for r in s:
                pos = f"  pos {r['position']}" if r["position"] != "" else ""
                print(f"  {r['impressions']:>7}  {r['query']}{pos}")


def cmd_run(a):
    rows = classify(a.gsc, a.volumes)
    summarize(rows, a.top)
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["query", "group", "tool_volume", "impressions", "clicks", "position"])
        w.writeheader(); w.writerows(sorted(rows, key=lambda r: -r["impressions"]))
    print(f"\nWrote {a.out}. Paste the three group totals into the 'Impression split' tab of the decision sheet.")


def cmd_selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="zv-"))
    (t / "g.csv").write_text("Query,Clicks,Impressions,Position\nespresso grinder,10,1000,4.0\nEspresso  Grinder,0,500,6.0\n"
                             "burr grinder static fix,0,20,38.5\nmoka pot roast,1,30,9\nunknown phrase,0,450,12\nzero phrase,0,0,0\n"
                             "empty cell phrase,0,40,15\nnull phrase,0,10,20\n")
    (t / "v.csv").write_text("keyword,volume\nespresso grinder,8100\nespresso grinder,5400\nburr grinder static fix,0\nmoka pot roast,90\nzero phrase,0\n"
                             "empty cell phrase,\nnull phrase,null\n")
    rows = {r["query"]: r for r in classify(t / "g.csv", t / "v.csv")}
    assert rows["espresso grinder"]["impressions"] == 1500 and rows["espresso grinder"]["tool_volume"] == 8100  # merged, max not sum
    assert rows["espresso grinder"]["position"] == round((4 * 1000 + 6 * 500) / 1500, 1)                         # impression-weighted
    assert rows["burr grinder static fix"]["group"] == "volume 0" and rows["unknown phrase"]["group"] == "not in list"
    # in the file with an empty volume = below the floor (0); absent from the file = not in list
    assert rows["empty cell phrase"]["group"] == "volume 0" and rows["empty cell phrase"]["tool_volume"] == 0
    assert rows["null phrase"]["group"] == "volume 0"
    tot = sum(r["impressions"] for r in rows.values())
    shares = {g: sum(r["impressions"] for r in rows.values() if r["group"] == g) / tot for g in ("volume 0", "volume > 0", "not in list")}
    assert abs(sum(shares.values()) - 1) < 1e-9 and abs(shares["not in list"] - 450 / 2050) < 1e-9
    summarize(list(rows.values()), 5)
    print("selftest OK: loose headers, case/space normalisation, duplicate volume rows (max, no sum), weighted position, empty volume = 0, three groups.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    r = sub.add_parser("run")
    r.add_argument("--gsc", required=True); r.add_argument("--volumes", required=True)
    r.add_argument("--top", type=int, default=15); r.add_argument("--out", default="zero_volume_groups.csv")
    a = ap.parse_args()
    cmd_selftest() if a.cmd == "selftest" else cmd_run(a)


if __name__ == "__main__":
    main()
