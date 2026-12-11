#!/usr/bin/env python3
"""serp_churn.py - turnover and average movement per keyword and week, from stored SERP snapshots.

From "AI SEO In Detail", Episode 33: SERP Volatility and Freshness Signals (youtube.com/@AISEOInDetail).

COST (read this first): this script costs $0. It reads your local SQLite file and calls no API. Your snapshots are
what cost money: a live SERP at depth 10 is about $0.004 on DataForSEO, so 100 keywords once a week is about $0.40 a
week, about $1.75 a month. Depth 30 costs about twice as much.

What it computes, between two snapshots in a row of the same keyword with the same settings:
  turnover      new URLs in the top 10 / 10. Three new URLs = 0.30.
  avg_movement  average number of positions moved, up or down, by the URLs of the earlier top 10.
                A URL that dropped out of the top 10 counts as having moved to position 11.
  new_top3      new URLs in the top 3 (for the freshness checklist: do new URLs keep entering at the top?).
Position = rank_group of rows with type 'organic'. Pairs with a different language or depth are skipped.
Different location or device is never compared: each combination is its own series.

Rules of thumb of this kit, change them with the flags (the episode gives the idea, not these numbers):
  --turnover 0.3      a week is turbulent at this turnover or more
  --movement 2.0      ... or at this average movement or more
  --broad-share 0.5   a week counts as broad if this share of the control set was turbulent
  --run 4             turbulent weeks in a row before a keyword is called volatile (this one is from the episode:
                      one turbulent week is an event, four in a row is the nature of that search)
Labels: stable, event, volatile, too few snapshots (under 4 pairs), control. Broad weeks do not count against a keyword.

Examples:
  python3 serp_churn.py selftest                                offline demo, no database needed
  python3 serp_churn.py init --db serp.db                       creates the tables from serp_snapshots.sql
  python3 serp_churn.py import --db serp.db --csv rows.csv      optional: rows with the serp_items column names
  python3 serp_churn.py report --db serp.db --control control.txt --out churn.csv

Requires: Python 3.9+, standard library only. Keep serp_snapshots.sql next to this file.
"""
import argparse, csv, datetime as dt, pathlib, sqlite3, statistics, sys, tempfile

sys.dont_write_bytecode = True
HERE = pathlib.Path(__file__).resolve().parent
COLS = ["snapshot_id", "keyword", "location", "device", "date", "type", "rank_group", "rank_absolute", "domain", "url", "title"]
TOP = 10


def connect(path):
    if not pathlib.Path(path).exists():
        sys.exit(f"{path} not found. Run: python3 serp_churn.py init --db {path}")
    db = sqlite3.connect(path)
    have = [r[1] for r in db.execute("PRAGMA table_info(serp_items)")]
    missing = [c for c in COLS if c not in have]
    if missing:
        sys.exit(f"{path}: table serp_items lacks {missing}. Run: python3 serp_churn.py init --db {path}")
    return db


def init_db(path):
    db = sqlite3.connect(path)
    db.executescript((HERE / "serp_snapshots.sql").read_text(encoding="utf-8"))
    db.commit()
    return db


def import_csv(db, path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        r = csv.DictReader(f)
        missing = [c for c in COLS if c not in (r.fieldnames or [])]
        if missing:
            sys.exit(f"{path}: missing columns {missing}. Needed: {', '.join(COLS)}")
        rows = [tuple(x[c] for c in COLS) for x in r]
    db.executemany(f"INSERT INTO serp_items({','.join(COLS)}) VALUES({','.join('?' * len(COLS))})", rows)
    db.commit()
    return len(rows)


def load_series(db):
    """{(keyword, location, device): [snapshot, ...]} in date order. A snapshot is {id, date, urls: {url: best position}}."""
    snaps = {}
    q = ("SELECT snapshot_id, keyword, location, device, date, url, rank_group FROM serp_items "
         "WHERE type = 'organic' AND rank_group IS NOT NULL AND rank_group <= ? AND url IS NOT NULL")
    for sid, kw, loc, dev, date, url, pos in db.execute(q, (TOP,)):
        s = snaps.setdefault((kw, loc, dev, date, sid), {})
        s[url] = min(pos, s.get(url, pos))                 # the same URL twice on a page keeps its best position
    series = {}
    for (kw, loc, dev, date, sid), urls in sorted(snaps.items()):
        series.setdefault((kw, loc, dev), []).append({"id": sid, "date": date, "urls": urls})
    return series


def load_settings(db):
    """Language and depth per snapshot: from serp_snapshots (written by the episode 27 script) and/or snapshot_settings."""
    settings = {}
    for table in ("serp_snapshots", "snapshot_settings"):
        if db.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone():
            settings.update({r[0]: (r[1], r[2]) for r in db.execute(f"SELECT snapshot_id, language, depth FROM {table}")})
    return settings


def churn(prev, cur):
    """prev and cur are {url: position} of the top 10. Returns turnover, average movement and the counts behind them."""
    new = [u for u in cur if u not in prev]
    moved = [abs(cur.get(u, TOP + 1) - p) for u, p in prev.items()]     # dropped out = moved to position 11
    return {"new_urls": len(new), "turnover": len(new) / TOP,
            "avg_movement": sum(moved) / len(moved) if moved else 0.0,
            "new_top3": sum(cur[u] <= 3 for u in new), "short": len(prev) < TOP or len(cur) < TOP}


def week_of(date):
    y, w, _ = dt.date.fromisoformat(date).isocalendar()
    return f"{y}-W{w:02d}"


def build(series, settings, a):
    rows, skipped = [], []
    for key, snaps in series.items():
        for p, c in zip(snaps, snaps[1:]):
            sp, sc = settings.get(p["id"]), settings.get(c["id"])
            if sp and sc and sp != sc:
                skipped.append(f"{key[0]} {p['date']} to {c['date']}: language/depth {sp} vs {sc}")
                continue
            m = churn(p["urls"], c["urls"])
            gap = (dt.date.fromisoformat(c["date"]) - dt.date.fromisoformat(p["date"])).days
            rows.append({"keyword": key[0], "location": key[1], "device": key[2], "week": week_of(c["date"]), "date_from": p["date"],
                         "date_to": c["date"], "gap_days": gap, "turnover": round(m["turnover"], 2), "avg_movement": round(m["avg_movement"], 2),
                         "new_urls": m["new_urls"], "new_top3": m["new_top3"], "short": int(m["short"]),
                         "turbulent": int(m["turnover"] >= a.turnover or m["avg_movement"] >= a.movement), "broad_week": 0})
    return rows, skipped


def mark_broad(rows, control, share):
    """A week is broad if at least `share` of the control keywords measured that week were turbulent."""
    weeks = {}
    for r in rows:
        if r["keyword"].lower() in control:
            weeks.setdefault(r["week"], []).append(r["turbulent"])
    broad = {w for w, v in weeks.items() if sum(v) / len(v) >= share}
    for r in rows:
        r["broad_week"] = int(r["week"] in broad)
    return broad


def summarise(rows, control, run_len):
    out = {}
    for r in rows:
        out.setdefault((r["keyword"], r["location"], r["device"]), []).append(r)
    res = []
    for (kw, loc, dev), rs in out.items():
        best = cur = 0
        own = 0
        for r in rs:
            if r["broad_week"]:
                continue                                    # a broad week neither counts nor breaks a run
            if r["turbulent"]:
                cur += 1; own += 1; best = max(best, cur)
            else:
                cur = 0
        if kw.lower() in control: label = "control"
        elif len(rs) < 4: label = "too few snapshots"
        elif best >= run_len: label = "volatile"
        elif own: label = "event"
        else: label = "stable"
        res.append({"keyword": kw, "location": loc, "device": dev, "pairs": len(rs), "avg_turnover": round(statistics.mean(r["turnover"] for r in rs), 2),
                    "avg_movement": round(statistics.mean(r["avg_movement"] for r in rs), 2), "turbulent_weeks": own,
                    "broad_weeks": sum(r["broad_week"] for r in rs), "longest_run": best, "label": label})
    return res


def print_table(rows, cols):
    w = {c: max(len(c), *(len(str(r[c])) for r in rows)) for c in cols}
    print("  ".join(c.ljust(w[c]) for c in cols))
    for r in rows:
        print("  ".join(str(r[c]).ljust(w[c]) for c in cols))


def report(db, a):
    control = set()
    if a.control:
        control = {x.strip().lower() for x in pathlib.Path(a.control).read_text(encoding="utf-8").splitlines() if x.strip()}
    series = load_series(db)
    if not series:
        sys.exit("No organic rows in serp_items. Store at least two snapshots first.")
    rows, skipped = build(series, load_settings(db), a)
    if not rows:
        sys.exit("Fewer than two comparable snapshots per keyword: nothing to compare yet.")
    broad = mark_broad(rows, control, a.broad_share)
    summary = summarise(rows, control, a.run)
    print_table(summary, list(summary[0]))
    print("\nBroad weeks (control set moved too):", ", ".join(sorted(broad)) or "none")
    if not control:
        print("No control set given: every turbulent week is read as specific to the keyword. Add --control control.txt.")
    multi = {}
    for k, _, _ in series:
        multi[k] = multi.get(k, 0) + 1
    for k, n in multi.items():
        if n > 1:
            print(f"Note: '{k}' has {n} different location/device series. They are reported separately, never compared.")
    for s in skipped:
        print("Skipped (settings changed):", s)
    if any(r["short"] for r in rows):
        print("Note: some snapshots have fewer than 10 organic rows (column short in the CSV). Depth 10 can include other elements; turnover is still new URLs / 10.")
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, fieldnames=list(rows[0])); wr.writeheader(); wr.writerows(rows)
        print("Written:", a.out)
    return rows, summary


def snap(sid, kw, date, urls, device="mobile", location="United States"):
    """Stub rows: urls in position order, plus one non-organic row that must be ignored."""
    rows = [(sid, kw, location, device, date, "people_also_ask", 1, 1, None, None, None)]
    rows += [(sid, kw, location, device, date, "organic", i, i + 1, u.split("/")[0], "https://" + u, "demo title")
             for i, u in enumerate(urls, 1)]
    return rows


def cmd_selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="churn-"))
    a = argparse.Namespace(turnover=0.3, movement=2.0, broad_share=0.5, run=4, control=str(t / "control.txt"), out=str(t / "churn.csv"))
    # 1. The formulas by hand. Three new URLs: 30 %. u4 dropped from 4 to 11 (7), u1 and u2 swap (1 + 1), u3 same.
    prev = {f"u{i}": i for i in range(1, 11)}
    cur = {"u2": 1, "u1": 2, "u3": 3, "n1": 4, "u5": 5, "u6": 6, "u7": 7, "n2": 8, "n3": 9, "u10": 10}
    m = churn(prev, cur)
    assert m["new_urls"] == 3 and m["turnover"] == 0.3, m
    assert abs(m["avg_movement"] - (1 + 1 + 0 + 7 + 0 + 0 + 0 + 3 + 2 + 0) / 10) < 1e-9, m       # u8 11-8, u9 11-9
    assert m["new_top3"] == 0 and not m["short"]
    assert churn(prev, dict(prev))["turnover"] == 0 and churn(prev, dict(prev))["avg_movement"] == 0
    # 2. A database with made-up series: eight weeks, one flat, one spike with the control set, one always high.
    db = init_db(t / "serp.db")
    have = [r[1] for r in db.execute("PRAGMA table_info(serp_items)")]
    assert have == COLS, have
    base = [f"site{i}.test/a" for i in range(1, 11)]
    weeks = [(dt.date(2026, 8, 3) + dt.timedelta(days=7 * i)).isoformat() for i in range(8)]
    rows = []
    for i, d in enumerate(weeks):
        rows += snap(f"flat-{i}", "hand coffee grinder", d, base)
        spike = base[:6] + [f"spike{j}.test/a" for j in range(4)] if i >= 4 else base
        rows += snap(f"spike-{i}", "burr grinder for travel", d, spike)
        rows += snap(f"ctrl-{i}", "control keyword", d, base[:5] + [f"ctrl{j}.test/a" for j in range(5)] if i >= 4 else base)
        hot = base[:5] + [f"new{i}-{j}.test/a" for j in range(5)]
        rows += snap(f"hot-{i}", "new espresso machine releases", d, hot)
    rows += snap("flat-desktop", "hand coffee grinder", weeks[0], base[::-1], device="desktop")   # other device: its own series
    rows += snap("flat-desktop2", "hand coffee grinder", weeks[1], base[::-1], device="desktop")
    db.executemany(f"INSERT INTO serp_items VALUES({','.join('?' * 11)})", rows)
    # a settings change in the flat series must be skipped, not compared
    db.executemany("INSERT INTO snapshot_settings VALUES(?,?,?)", [(f"flat-{i}", "en", 10 if i < 7 else 30) for i in range(8)])
    db.commit()
    (t / "control.txt").write_text("control keyword\n")
    r, s = report(db, a)
    by = {(x["keyword"], x["device"]): x for x in s}
    assert by[("hand coffee grinder", "mobile")]["label"] == "stable" and by[("hand coffee grinder", "mobile")]["pairs"] == 6     # 7 pairs, 1 skipped
    assert by[("hand coffee grinder", "desktop")]["label"] == "too few snapshots"                # never mixed with mobile
    assert by[("burr grinder for travel", "mobile")]["label"] == "stable" and by[("burr grinder for travel", "mobile")]["turbulent_weeks"] == 0
    assert by[("new espresso machine releases", "mobile")]["label"] == "volatile" and by[("new espresso machine releases", "mobile")]["longest_run"] >= 4
    assert by[("control keyword", "mobile")]["label"] == "control"
    wk = week_of(weeks[4])
    assert all(x["broad_week"] == (x["week"] == wk) for x in r), "only the control spike week is broad"
    hot = [x for x in r if x["keyword"].startswith("new espresso")]
    assert all(x["turnover"] == 0.5 and x["new_top3"] == 0 for x in hot) and len(hot) == 7
    spk = [x for x in r if x["keyword"] == "burr grinder for travel" and x["week"] == wk][0]
    assert spk["turnover"] == 0.4 and spk["avg_movement"] == 1.0, spk                            # positions 7-10 to 11: (4+3+2+1) / 10
    # 3. A one-off spike without a matching control week is an event, not volatile.
    b = [dict(x, keyword="k", broad_week=0, turbulent=int(i == 2)) for i, x in enumerate(hot[:5])]
    assert summarise(b, set(), 4)[0]["label"] == "event"
    # 4. Import checks the column names.
    (t / "rows.csv").write_text(",".join(COLS) + "\n" + "x,kw,US,mobile,2026-09-01,organic,1,1,a.test,https://a.test/,t\n")
    assert import_csv(db, t / "rows.csv") == 1
    (t / "bad.csv").write_text("keyword,position\nkw,1\n")
    try:
        import_csv(db, t / "bad.csv"); raise AssertionError("should exit")
    except SystemExit:
        pass
    assert (t / "churn.csv").exists()
    print("\nselftest OK: turnover, average movement with dropped URLs at position 11, settings lock, series per device, control set and broad weeks, labels, CSV import, schema column order.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    i = sub.add_parser("init"); i.add_argument("--db", required=True)
    m = sub.add_parser("import"); m.add_argument("--db", required=True); m.add_argument("--csv", required=True)
    r = sub.add_parser("report"); r.add_argument("--db", required=True)
    r.add_argument("--control", help="text file with your control keywords, one per line")
    r.add_argument("--out", default="churn.csv", help="per keyword and week (default churn.csv)")
    r.add_argument("--turnover", type=float, default=0.3); r.add_argument("--movement", type=float, default=2.0)
    r.add_argument("--broad-share", type=float, default=0.5); r.add_argument("--run", type=int, default=4)
    a = ap.parse_args()
    if a.cmd == "selftest":
        cmd_selftest()
    elif a.cmd == "init":
        init_db(a.db); print("Tables ready in", a.db)
    elif a.cmd == "import":
        print(import_csv(connect(a.db), a.csv), "rows added.")
    else:
        report(connect(a.db), a)


if __name__ == "__main__":
    main()
