#!/usr/bin/env python3
"""serp_overlap.py - how much do two settings change a results page? Overlap of the top 10 from stored snapshots.

From "AI SEO In Detail", Episode 34: Mobile vs Desktop vs Location SERPs (youtube.com/@AISEOInDetail).

COST (read this first): this script costs $0. It reads your local SQLite file and calls no API. The snapshots are
what cost money: about $0.006 per request at depth 20 on DataForSEO, so 20 keywords on 2 devices = 40 requests =
about 24 cents. That price assumes mobile costs the same as desktop; check the cost in your own response.

Fetch the snapshots at depth 20, not 10. Depth counts every element on the page (features included), so depth 10
often holds only 6-9 organic results, and two near-identical pages then can't reach the threshold of 8. The script
warns for every keyword and sample where either page has fewer than 10 organic results.

Input: a SQLite file with the table serp_items (snapshot_id, keyword, location, device, date, type, rank_group,
rank_absolute, domain, url, title), the table from episodes 27 and 33.

What it does: for each keyword it takes the latest snapshot per setting and compares each setting with your baseline.
  overlap_top10      how many of the top 10 organic URLs the two pages share (0-10)
  local_pack         Y if the snapshot has an item of type local_pack
  first_organic_pos  rank_absolute of the first organic result
  decision           from the episode's rules of thumb: 8 or more = same page, 5 to 7 = similar: check top 3,
                     fewer than 5 = different: analyse separately. Change them with --same and --similar.
The output has the same columns as the sampling plan sheet, so you can paste it straight in.

Examples:
  python3 serp_overlap.py selftest                                      offline, stub data, no key needed
  python3 serp_overlap.py compare --db serp.db --by device --baseline desktop
  python3 serp_overlap.py compare --db serp.db --by location --baseline "Exampleville" --out cities.csv
  python3 serp_overlap.py compare --db serp.db --by device --baseline desktop --date 2026-10-01

Requires: Python 3.9+, standard library only.
"""
import argparse, csv, pathlib, sqlite3, sys, tempfile

sys.dont_write_bytecode = True
COLS = ["snapshot_id", "keyword", "location", "device", "date", "type", "rank_group", "rank_absolute", "domain", "url", "title"]
OUT = ["keyword", "device", "location", "overlap_top10", "local_pack", "first_organic_pos", "decision"]


def connect(path):
    if not pathlib.Path(path).exists():
        sys.exit(f"{path} not found.")
    db = sqlite3.connect(path)
    have = [r[1] for r in db.execute("PRAGMA table_info(serp_items)")]
    missing = [c for c in COLS if c not in have]
    if missing:
        sys.exit(f"{path}: table serp_items lacks {missing}.")
    return db


def latest_snapshots(db, on_or_before=None):
    """{(keyword, device, location): snapshot} with the latest snapshot per setting."""
    q = "SELECT keyword, device, location, date, snapshot_id FROM serp_items"
    args = ()
    if on_or_before:
        q += " WHERE date <= ?"; args = (on_or_before,)
    best = {}
    for kw, dev, loc, date, sid in db.execute(q + " GROUP BY keyword, device, location, date, snapshot_id", args):
        k = (kw, dev, loc)
        if k not in best or (date, sid) > best[k]:
            best[k] = (date, sid)
    out = {}
    for k, (date, sid) in best.items():
        items = db.execute("SELECT type, rank_group, rank_absolute, url FROM serp_items WHERE snapshot_id = ?", (sid,)).fetchall()
        org = [i for i in items if i[0] == "organic"]
        out[k] = {"date": date, "top10": {i[3] for i in org if i[1] is not None and i[1] <= 10 and i[3]},
                  "local_pack": "Y" if any(i[0] == "local_pack" for i in items) else "N",
                  "first_organic_pos": min((i[2] for i in org if i[2] is not None), default="")}
    return out


def decide(n, same, similar):
    if n >= same: return "same page"
    if n >= similar: return "similar: check top 3"
    return "different: analyse separately"


def compare(snaps, by, baseline, same, similar):
    """Rows in the sheet's column order. by = device or location; the other setting is held fixed."""
    groups = {}
    for (kw, dev, loc), s in snaps.items():
        val, fixed = (dev, loc) if by == "device" else (loc, dev)
        groups.setdefault((kw, fixed), {})[val] = (dev, loc, s)
    rows, notes = [], []
    for (kw, fixed), g in sorted(groups.items()):
        if len(g) < 2:
            continue
        if baseline not in g:
            notes.append(f"'{kw}' ({fixed}): no snapshot for baseline {baseline}, skipped.")
            continue
        base = g[baseline][2]
        if len({s["date"] for _, _, s in g.values()}) > 1:
            notes.append(f"'{kw}' ({fixed}): snapshots from different dates, so the overlap also contains change over time.")
        if len({s["local_pack"] for _, _, s in g.values()}) > 1:
            notes.append(f"'{kw}' ({fixed}): the local pack appears in one setting and not the other.")
        for val in sorted(g, key=lambda v: (v != baseline, v)):
            dev, loc, s = g[val]
            n = "" if val == baseline else len(base["top10"] & s["top10"])
            if val != baseline and min(len(base["top10"]), len(s["top10"])) < 10:
                nb, ns = len(base["top10"]), len(s["top10"])
                notes.append(f"'{kw}' ({fixed}): {val} has {ns} organic results in the top 10 and {baseline} has {nb}, so the "
                             f"overlap can be at most {min(nb, ns)} of 10" + (f" and can't reach {same} (same page)" if min(nb, ns) < same else "")
                             + ". Fetch these snapshots at depth 20.")
            rows.append({"keyword": kw, "device": dev, "location": loc, "overlap_top10": n, "local_pack": s["local_pack"],
                         "first_organic_pos": s["first_organic_pos"], "decision": "baseline" if val == baseline else decide(n, same, similar)})
    return rows, notes


def run(a):
    snaps = latest_snapshots(connect(a.db), a.date)
    rows, notes = compare(snaps, a.by, a.baseline, a.same, a.similar)
    if not rows:
        sys.exit(f"Nothing to compare: no keyword has the baseline '{a.baseline}' and another {a.by}.")
    w = {c: max(len(c), *(len(str(r[c])) for r in rows)) for c in OUT}
    print("  ".join(c.ljust(w[c]) for c in OUT))
    for r in rows:
        print("  ".join(str(r[c]).ljust(w[c]) for c in OUT))
    vals = [r["overlap_top10"] for r in rows if r["overlap_top10"] != ""]
    print(f"\nComparisons: {len(vals)}   average overlap: {sum(vals) / len(vals):.1f} of 10   "
          f"keywords with a local pack: {len({r['keyword'] for r in rows if r['local_pack'] == 'Y'})}")
    for n in notes:
        print("Note:", n)
    print("Matching URLs do not mean equal visibility: compare first_organic_pos too.")
    if any("Fetch these snapshots at depth 20" in n for n in notes):
        print("Warning: some pages have fewer than 10 organic results (depth counts every element on the page). "
              "Their overlap is capped below 10; fetch at depth 20.")
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, fieldnames=OUT); wr.writeheader(); wr.writerows(rows)
        print("Written:", a.out)
    return rows


def cmd_selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="overlap-"))
    db = sqlite3.connect(t / "serp.db")
    db.execute(f"CREATE TABLE serp_items({', '.join(COLS)})")
    def add(kw, dev, loc, date, urls, pack=False, first=1):
        sid = f"{kw}|{dev}|{loc}|{date}"
        if pack:
            db.execute("INSERT INTO serp_items VALUES(?,?,?,?,?,?,?,?,?,?,?)", (sid, kw, loc, dev, date, "local_pack", 1, 1, None, None, None))
        for i, u in enumerate(urls):
            db.execute("INSERT INTO serp_items VALUES(?,?,?,?,?,?,?,?,?,?,?)", (sid, kw, loc, dev, date, "organic", i + 1, first + i, "x.test", f"https://{u}", "t"))
    base = [f"a{i}.test/" for i in range(10)]
    add("cold brew ratio", "desktop", "national", "2026-10-01", base, first=2)
    add("cold brew ratio", "mobile", "national", "2026-10-01", base[:9] + ["b.test/"], first=4)          # 9 shared
    add("barista class", "desktop", "national", "2026-10-01", base)
    add("barista class", "mobile", "national", "2026-10-01", base[:6] + [f"c{i}.test/" for i in range(4)], pack=True, first=5)   # 6 shared, pack differs
    add("espresso repair", "desktop", "national", "2026-09-01", base)                                    # old snapshot, ignored below
    add("espresso repair", "desktop", "national", "2026-10-01", base[:3] + [f"d{i}.test/" for i in range(7)])
    add("espresso repair", "mobile", "national", "2026-10-02", base[:3] + [f"e{i}.test/" for i in range(7)])   # 3 shared, dates differ
    add("only one setting", "desktop", "national", "2026-10-01", base)
    add("repair shop", "mobile", "Exampleville", "2026-10-01", base, pack=True)
    add("repair shop", "mobile", "Sampletown", "2026-10-01", base[:2] + [f"f{i}.test/" for i in range(8)], pack=True)
    add("repair shop", "mobile", "Demoford", "2026-10-01", base[:4] + [f"g{i}.test/" for i in range(6)], pack=True)
    # a repeated URL or a non-organic row must not inflate the overlap
    db.execute("INSERT INTO serp_items VALUES(?,?,?,?,?,?,?,?,?,?,?)", ("cold brew ratio|mobile|national|2026-10-01", "cold brew ratio", "national", "mobile", "2026-10-01", "video", 1, 2, "x.test", "https://b.test/", "t"))
    db.commit(); db.close()
    a = argparse.Namespace(db=str(t / "serp.db"), by="device", baseline="desktop", date=None, same=8, similar=5, out=str(t / "o.csv"))
    rows = run(a)
    get = {(r["keyword"], r["device"]): r for r in rows}
    assert get[("cold brew ratio", "mobile")]["overlap_top10"] == 9 and get[("cold brew ratio", "mobile")]["decision"] == "same page"
    assert get[("cold brew ratio", "mobile")]["first_organic_pos"] == 4 and get[("cold brew ratio", "desktop")]["decision"] == "baseline"
    assert get[("barista class", "mobile")]["overlap_top10"] == 6 and get[("barista class", "mobile")]["decision"] == "similar: check top 3"
    assert get[("barista class", "mobile")]["local_pack"] == "Y" and get[("barista class", "desktop")]["local_pack"] == "N"
    assert get[("espresso repair", "mobile")]["overlap_top10"] == 3 and get[("espresso repair", "mobile")]["decision"].startswith("different")
    assert not any(r["keyword"] == "only one setting" for r in rows)
    assert csv.DictReader(open(t / "o.csv")).fieldnames == OUT
    a2 = argparse.Namespace(db=str(t / "serp.db"), by="location", baseline="Exampleville", date=None, same=8, similar=5, out=None)
    print()
    r2 = {r["location"]: r for r in run(a2)}
    assert r2["Sampletown"]["overlap_top10"] == 2 and r2["Demoford"]["overlap_top10"] == 4 and r2["Exampleville"]["decision"] == "baseline"
    a3 = argparse.Namespace(db=str(t / "serp.db"), by="device", baseline="desktop", date="2026-09-30", same=8, similar=5, out=None)
    try:
        run(a3); raise AssertionError("should exit: only one setting before that date")
    except SystemExit:
        pass
    assert decide(8, 8, 5) == "same page" and decide(7, 8, 5).startswith("similar") and decide(5, 8, 5).startswith("similar") and decide(4, 8, 5).startswith("different")
    bad = t / "bad.db"; c = sqlite3.connect(bad); c.execute("CREATE TABLE serp_items(keyword, position)"); c.commit(); c.close()
    try:
        connect(bad); raise AssertionError("should exit")
    except SystemExit:
        pass
    # depth 10 with features on the page: only 7 organic results each, identical pages, overlap capped at 7
    db = sqlite3.connect(t / "serp.db")
    seven = [f"h{i}.test/" for i in range(7)]
    add("short page", "desktop", "national", "2026-10-01", seven, first=4)
    add("short page", "mobile", "national", "2026-10-01", seven, first=4)
    db.commit()
    snaps = latest_snapshots(db, None); db.close()
    rows4, notes4 = compare(snaps, "device", "desktop", 8, 5)
    sp = [r for r in rows4 if r["keyword"] == "short page" and r["device"] == "mobile"][0]
    assert sp["overlap_top10"] == 7, sp
    warn = [n for n in notes4 if n.startswith("'short page'")]
    assert len(warn) == 1 and "mobile has 7 organic results" in warn[0] and "desktop has 7" in warn[0] and "at most 7" in warn[0] and "depth 20" in warn[0], warn
    assert not any(n.startswith("'cold brew ratio'") and "depth 20" in n for n in notes4), "full pages must not warn"
    print("\nselftest OK: overlap of top 10 organic URLs, thresholds 8 and 5, local pack, first organic position, latest snapshot per setting, device and location modes, date warning, short-page warning, schema check.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    c = sub.add_parser("compare")
    c.add_argument("--db", required=True); c.add_argument("--by", choices=["device", "location"], required=True)
    c.add_argument("--baseline", required=True, help="the device or location the others are compared with")
    c.add_argument("--date", help="use the latest snapshot on or before this date (YYYY-MM-DD)")
    c.add_argument("--same", type=int, default=8); c.add_argument("--similar", type=int, default=5)
    c.add_argument("--out", help="write the rows to this CSV")
    a = ap.parse_args()
    cmd_selftest() if a.cmd == "selftest" else run(a)


if __name__ == "__main__":
    main()
