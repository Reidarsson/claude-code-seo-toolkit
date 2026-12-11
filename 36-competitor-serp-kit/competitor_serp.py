#!/usr/bin/env python3
"""competitor_serp.py - find who really ranks across your keywords: share of top 10 and visibility per domain.

From "AI SEO In Detail", Episode 36: Competitor SERP Analysis: Who Really Ranks, and Which Competitors to Pick
(youtube.com/@AISEOInDetail).

COST (read this first): $0. This script makes no API calls and uses no key. It reads results pages you already stored
in the serp_items table from episode 27. If you need new snapshots, that step costs about $0.004 per keyword at depth 10
on DataForSEO in December 2026 (200 keywords = about $0.80, check the current price list). Reuse them if you can.

What it does:
  1 Takes the newest stored results page per keyword, for one location and one device
  2 Counts the organic top 10: one row per result (keyword, position, domain)
  3 Share of top 10 = keywords where the domain appears / keywords in your set
  4 Visibility = sum over all appearances of search volume x expected CTR at that position
  5 Adds the facts for the profile: coverage (URLs, keywords per URL), structure (top folder), freshness (new URLs)
  6 Writes long_list.csv (the top 15 or so, giants and aggregators flagged, not deleted) and scorecard_draft.csv

Share tells you who is everywhere. Visibility tells you who is actually taking the clicks. Visibility is for ranking
domains against each other, not a traffic forecast, so a rough CTR curve is fine: use your own curve from episode 11
with --ctr. Without one the script uses a placeholder curve (a rule of thumb of this kit, not a measurement).

Input:
  --db         SQLite file with serp_items: snapshot_id, keyword, location, device, date, type, rank_group,
               rank_absolute, domain, url, title
  --volumes    CSV with keyword,search_volume (or keyword,volume). serp_items holds no volume, so without it you get share only
  --ctr        optional CSV with position,ctr (0.31 or 31%)
  --keywords   optional text file, one keyword per line: limits the set
  --own        your domain: shown separately, not in the long list
  If the database also has domain_labels from episode 29, the model column is filled in as a draft.

Examples:
  python3 competitor_serp.py selftest                                  # offline, demo data
  python3 competitor_serp.py longlist --db seo.db --volumes volumes.csv --own example-shop.test --location 2840 --device desktop

Requires: Python 3.9+, standard library only (SQLite 3.25+).
"""
import argparse, collections, csv, pathlib, sqlite3, sys, tempfile, urllib.parse

sys.dont_write_bytecode = True
TOP = 10
PLACEHOLDER_CTR = {1: .28, 2: .15, 3: .10, 4: .07, 5: .05, 6: .04, 7: .03, 8: .025, 9: .02, 10: .015}   # rule of thumb of this kit
LABEL_TO_MODEL = {"brand": "shop", "marketplace": "marketplace", "forum": "forum", "niche": "publisher", "publisher": "publisher"}


def bare(domain):
    d = (domain or "").strip().lower()
    return d[4:] if d.startswith("www.") else d


def read_ctr(path):
    if not path:
        return dict(PLACEHOLDER_CTR)
    curve = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            raw = r["ctr"].strip()
            v = float(raw.rstrip("%")) / (100 if raw.endswith("%") else 1)
            curve[int(float(r["position"]))] = v
    missing = [p for p in range(1, TOP + 1) if p not in curve]
    if missing:
        sys.exit(f"{path}: no CTR for position(s) {missing}.")
    return curve


def read_volumes(path):
    if not path:
        return None
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = csv.DictReader(f)
        col = next((c for c in ("search_volume", "volume") if c in (rows.fieldnames or [])), None)
        if "keyword" not in (rows.fieldnames or []) or not col:
            sys.exit(f"{path}: needs the columns keyword and search_volume (or volume).")
        return {r["keyword"].strip().lower(): int(float(r[col] or 0)) for r in rows}


def pick_settings(db, a):
    """One location and one device. Comparing snapshots taken with different settings is a trap from episode 27."""
    combos = db.execute("SELECT DISTINCT location, device FROM serp_items").fetchall()
    if not combos:
        sys.exit("serp_items is empty: store some results pages first (episode 27).")
    combos = [c for c in combos if (not a.location or c[0] == a.location) and (not a.device or c[1] == a.device)]
    if len(combos) != 1:
        sys.exit(f"Pick one setting with --location and --device. Found: {combos}.")
    return combos[0]


def newest_rows(db, location, device):
    """Rows of the newest stored page per keyword, plus every URL seen on older pages per keyword."""
    q = """WITH pages AS (SELECT DISTINCT snapshot_id, keyword, date FROM serp_items WHERE location=? AND device=?),
                ranked AS (SELECT snapshot_id, keyword, date,
                                  ROW_NUMBER() OVER (PARTITION BY keyword ORDER BY date DESC, snapshot_id DESC) AS n FROM pages)
           SELECT i.keyword, i.domain, i.rank_group, i.url, i.date
           FROM serp_items i JOIN ranked r ON r.snapshot_id = i.snapshot_id AND r.n = 1
           WHERE i.type = 'organic'"""
    rows = db.execute(q, (location, device)).fetchall()
    newest = {k: d for k, d in db.execute("""SELECT keyword, MAX(date) FROM serp_items WHERE location=? AND device=? GROUP BY keyword""", (location, device))}
    older = set(db.execute("""SELECT domain, url FROM serp_items i WHERE location=? AND device=? AND type='organic'
                              AND date < (SELECT MAX(date) FROM serp_items j WHERE j.keyword=i.keyword AND j.location=i.location AND j.device=i.device)""",
                           (location, device)).fetchall())
    keywords = sorted(newest)
    return rows, keywords, older


def folder(url):
    path = urllib.parse.urlsplit(url or "").path
    seg = [s for s in path.split("/") if s]
    return f"/{seg[0]}/" if len(seg) > 1 else "/"


def domain_labels(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='domain_labels'").fetchone():
        return {}
    return {bare(d): l for d, l in db.execute("SELECT domain, label FROM domain_labels")}


def measure(rows, keywords, volumes, curve, older):
    """rows: keyword, domain, rank_group, url, date. Returns one dict per domain."""
    allowed = {k.lower() for k in keywords}
    stat = collections.defaultdict(lambda: {"kws": set(), "vis": 0.0, "pos": [], "urls": collections.Counter(), "new": set()})
    for kw, dom, pos, url, _ in rows:
        if kw.lower() not in allowed or pos is None or pos > TOP:
            continue
        s = stat[bare(dom)]
        s["kws"].add(kw.lower()); s["pos"].append(pos); s["urls"][url] += 1
        if volumes is not None:
            s["vis"] += volumes.get(kw.lower(), 0) * curve[pos]      # each appearance counts
    seen_before = {u for _, u in older}
    out = []
    for dom, s in stat.items():
        folders = collections.Counter()
        for u, n in s["urls"].items():
            folders[folder(u)] += n
        top_folder, top_n = folders.most_common(1)[0]
        out.append({"domain": dom, "keywords_in_top10": len(s["kws"]), "share_top10": round(len(s["kws"]) / len(allowed), 4),
                    "visibility": round(s["vis"]) if volumes is not None else "", "avg_position": round(sum(s["pos"]) / len(s["pos"]), 1),
                    "in_top3": sum(p <= 3 for p in s["pos"]), "at_8_to_10": sum(p >= 8 for p in s["pos"]),
                    "urls": len(s["urls"]), "keywords_per_url": round(len(s["kws"]) / len(s["urls"]), 1),
                    "top_folder": top_folder, "top_folder_share": round(top_n / len(s["pos"]), 2),
                    "new_urls": sum(u not in seen_before for u in s["urls"]) if older else ""})
    return sorted(out, key=lambda r: (-(r["visibility"] or 0), -r["share_top10"], r["domain"]))


def add_ranks(rows):
    for key in ("share_top10", "visibility"):
        if rows and rows[0][key] != "":
            for i, r in enumerate(sorted(rows, key=lambda x: -x[key]), 1):
                r[key + "_rank"] = i


LONG_COLS = ["domain", "keywords_in_top10", "share_top10", "visibility", "share_top10_rank", "visibility_rank", "avg_position",
             "in_top3", "at_8_to_10", "urls", "keywords_per_url", "top_folder", "top_folder_share", "new_urls", "label", "flag"]
CARD_COLS = ["domain", "role", "share", "model", "size_band", "reason"]


def write_csv(path, rows, cols):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(rows)


def cmd_longlist(a):
    db = sqlite3.connect(a.db)
    location, device = pick_settings(db, a)
    rows, keywords, older = newest_rows(db, location, device)
    if a.keywords:
        wanted = [l.strip() for l in pathlib.Path(a.keywords).read_text(encoding="utf-8-sig").splitlines() if l.strip()]
        have = {k.lower() for k in keywords}
        gone = [k for k in wanted if k.lower() not in have]
        if gone:
            print(f"Note: {len(gone)} keywords in your file have no stored page, for example {gone[0]!r}. They are left out of the denominator.")
        keywords = [k for k in wanted if k.lower() in have]
    if not keywords:
        sys.exit("No keywords to measure.")
    volumes = read_volumes(a.volumes)
    curve = read_ctr(a.ctr)
    if volumes is None:
        print("No --volumes file: share only. serp_items holds no search volume, so visibility cannot be computed.")
    else:
        no_vol = [k for k in keywords if k.lower() not in volumes]
        if no_vol:
            print(f"Note: {len(no_vol)} of {len(keywords)} keywords have no volume in your file and count as 0 in visibility.")
    labels = domain_labels(db)
    res = measure(rows, keywords, volumes, curve, older)
    own = bare(a.own) if a.own else None
    mine = next((r for r in res if r["domain"] == own), None)
    longlist = [r for r in res if r["domain"] != own]
    add_ranks(longlist)
    longlist = longlist[:a.top]
    for r in longlist:
        r["label"] = next((labels[k] for k in sorted(labels, key=len, reverse=True) if r["domain"] == k or r["domain"].endswith("." + k)), "")
        r["flag"] = "aggregator: flag, do not delete" if r["label"] == "marketplace" else ""
    out = pathlib.Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "long_list.csv", longlist, LONG_COLS)
    write_csv(out / "scorecard_draft.csv", [{"domain": r["domain"], "role": "", "share": r["share_top10"],
                                             "model": LABEL_TO_MODEL.get(r["label"], ""), "size_band": "", "reason": ""} for r in longlist], CARD_COLS)
    print(f"{len(keywords)} keywords, location {location}, device {device}, newest stored page per keyword. Organic top {TOP}, rank group.")
    if not a.ctr and volumes is not None:
        print("CTR curve: placeholder, a rule of thumb of this kit. It only ranks domains. Use your own with --ctr (episode 11).")
    print(f"\n{'domain':<30}{'share':>7}{'rank':>6}{'visibility':>12}{'rank':>6}{'top 3':>7}{'8-10':>6}{'urls':>6}  top folder")
    for r in longlist:
        print(f"{r['domain']:<30}{r['share_top10']:>7.0%}{r['share_top10_rank']:>6}{str(r['visibility']):>12}{str(r.get('visibility_rank', '')):>6}"
              f"{r['in_top3']:>7}{r['at_8_to_10']:>6}{r['urls']:>6}  {r['top_folder']} ({r['top_folder_share']:.0%}) {r['flag']}")
    if mine:
        print(f"\nYou: {mine['domain']}, share {mine['share_top10']:.0%}, visibility {mine['visibility']}.")
    print(f"\nWritten: {out / 'long_list.csv'} and {out / 'scorecard_draft.csv'}. Next: the five-line profile and the four filters in competitor-scorecard.xlsx.")
    print("Your keyword list decides your competitors: check that it covers what you want to rank for. If only one folder competes, say so in the reason.")
    db.close()
    return longlist


def demo_db(path):
    """The episode's made-up example: 200 keywords, example-shop.test, shares 40 / 30 / 20 / 15 / 10 / 5."""
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE serp_items(snapshot_id TEXT, keyword TEXT, location TEXT, device TEXT, date TEXT, type TEXT,
                  rank_group INT, rank_absolute INT, domain TEXT, url TEXT, title TEXT)""")
    db.execute("CREATE TABLE domain_labels(domain TEXT PRIMARY KEY, label TEXT, source TEXT, labeled_on TEXT, note TEXT)")
    db.execute("INSERT INTO domain_labels VALUES('big-marketplace.test','marketplace','hand','2026-10-01','')")
    db.execute("INSERT INTO domain_labels VALUES('coffee-forum.test','forum','hand','2026-10-01','')")
    rows, vols = [], {}
    def add(sid, k, day, typ, pos, dom, path_):
        rows.append((sid, k, "2840", "desktop", day, typ, pos, pos + 1, dom, f"https://{dom}{path_}", "demo"))
    for i in range(200):
        k = f"coffee keyword {i}"
        big = i < 20
        vols[k] = 5000 if big else 100
        sid = f"s{i}"
        add(sid, k, "2026-10-01", "people_also_ask", 1, "questions.test", "/q/")
        if i < 80:   add(sid, k, "2026-10-01", "organic", 8 + i % 3, "www.big-marketplace.test", f"/category/c{i // 8}/")   # www merged
        if i < 60:   add(sid, k, "2026-10-01", "organic", 1 + i % 3 if big else 6, "competitor-a.test", f"/compare/c{i // 2}/")
        if i >= 160: add(sid, k, "2026-10-01", "organic", 5, "coffee-forum.test", f"/threads/t{i}/")
        if 100 <= i < 130: add(sid, k, "2026-10-01", "organic", 4, "competitor-b.test", f"/product/p{i}/")
        if 130 <= i < 150: add(sid, k, "2026-10-01", "organic", 7, "competitor-d.test", f"/product/p{i}/")
        if 150 <= i < 160: add(sid, k, "2026-10-01", "organic", 9, "competitor-c.test", "/")
        if i == 0:   add(sid, k, "2026-10-01", "organic", 11, "competitor-c.test", "/deep/")                  # position 11: not in the top 10
        if i == 1:   add(sid, k, "2026-10-01", "organic", 4, "competitor-a.test", "/compare/second/")         # two pages, one keyword: share once
        if i == 5:   add("old", k, "2026-07-01", "organic", 1, "stale-site.test", "/old/")                    # older snapshot of the same keyword
        if i % 4 == 0: add(sid, k, "2026-10-01", "organic", 10, "example-shop.test", "/shop/")
    db.executemany("INSERT INTO serp_items VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
    db.commit(); db.close()
    return vols


def cmd_selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="cs-"))
    vols = demo_db(t / "seo.db")
    with open(t / "volumes.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["keyword", "search_volume"]); w.writerows(vols.items())
    p = argparse.ArgumentParser(); add_args(p)
    base = ["--db", str(t / "seo.db"), "--volumes", str(t / "volumes.csv"), "--own", "example-shop.test", "--out-dir", str(t)]
    res = {r["domain"]: r for r in cmd_longlist(p.parse_args(base))}
    share = {d: r["share_top10"] for d, r in res.items()}
    assert share == {"big-marketplace.test": .40, "competitor-a.test": .30, "coffee-forum.test": .20, "competitor-b.test": .15,
                     "competitor-d.test": .10, "competitor-c.test": .05}, share
    assert "www.big-marketplace.test" not in res and "questions.test" not in res and "stale-site.test" not in res and "example-shop.test" not in res
    assert res["competitor-a.test"]["visibility_rank"] == 1 and res["competitor-a.test"]["share_top10_rank"] == 2      # the order changes
    assert res["big-marketplace.test"]["share_top10_rank"] == 1 and res["big-marketplace.test"]["visibility_rank"] == 2
    a = res["competitor-a.test"]
    hand = sum(5000 * PLACEHOLDER_CTR[1 + i % 3] for i in range(20)) + 40 * 100 * PLACEHOLDER_CTR[6] + 5000 * PLACEHOLDER_CTR[4]
    assert a["visibility"] == round(hand), (a["visibility"], hand)                                                     # hand calculation, second page counted
    assert a["keywords_in_top10"] == 60 and res["competitor-a.test"]["top_folder"] == "/compare/"
    assert res["competitor-c.test"]["keywords_in_top10"] == 10
    assert res["big-marketplace.test"]["flag"].startswith("aggregator") and res["big-marketplace.test"]["at_8_to_10"] == 80
    assert res["coffee-forum.test"]["keywords_per_url"] == 1.0 and res["big-marketplace.test"]["keywords_per_url"] == 8.0   # coverage
    with open(t / "scorecard_draft.csv", newline="") as f:
        card = {r["domain"]: r for r in csv.DictReader(f)}
    assert list(next(iter(card.values()))) == CARD_COLS and card["coffee-forum.test"]["model"] == "forum" and card["competitor-b.test"]["role"] == ""
    (t / "ctr.csv").write_text("position,ctr\n" + "\n".join(f"{i},{(11 - i) * 3}%" for i in range(1, 11)) + "\n")
    assert read_ctr(t / "ctr.csv")[1] == 0.30
    r2 = {r["domain"]: r for r in cmd_longlist(p.parse_args(base + ["--ctr", str(t / "ctr.csv")]))}
    assert r2["competitor-c.test"]["visibility"] == round(10 * 100 * .06)
    (t / "kw.txt").write_text("coffee keyword 0\ncoffee keyword 1\nnot stored\n")
    r3 = {r["domain"]: r for r in cmd_longlist(p.parse_args(base + ["--keywords", str(t / "kw.txt")]))}
    assert r3["big-marketplace.test"]["share_top10"] == 1.0                                                            # denominator = your set
    r4 = cmd_longlist(p.parse_args(["--db", str(t / "seo.db"), "--out-dir", str(t)]))
    assert r4[0]["domain"] == "big-marketplace.test" and r4[0]["visibility"] == ""                                     # share only, no volumes
    db = sqlite3.connect(t / "seo.db")
    db.execute("INSERT INTO serp_items VALUES('m','coffee keyword 0','2840','mobile','2026-10-01','organic',1,1,'competitor-a.test','https://competitor-a.test/','x')")
    db.commit(); db.close()
    try:
        cmd_longlist(p.parse_args(base)); raise AssertionError("mixed devices should stop the run")
    except SystemExit:
        pass
    assert len(cmd_longlist(p.parse_args(base + ["--device", "desktop"]))) == 6
    print("\nselftest OK: the episode's 200-keyword example, share, visibility by hand, order changes, www merged, organic top 10 only, newest snapshot, "
          "two pages one keyword, own CTR curve, keyword file, share-only mode, labels and flags, scorecard draft, mixed-device guard.")


def add_args(p):
    p.add_argument("--db", default="seo.db"); p.add_argument("--volumes"); p.add_argument("--ctr"); p.add_argument("--keywords")
    p.add_argument("--own"); p.add_argument("--location"); p.add_argument("--device")
    p.add_argument("--top", type=int, default=15, help="long list length (episode: top fifteen or so)"); p.add_argument("--out-dir", default=".")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    add_args(sub.add_parser("longlist"))
    a = ap.parse_args()
    cmd_selftest() if a.cmd == "selftest" else cmd_longlist(a)


if __name__ == "__main__":
    main()
