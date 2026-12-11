#!/usr/bin/env python3
"""serp_cluster.py - cluster keywords by SERP overlap: if two keywords share enough top ten URLs, they belong on one page.

From "AI SEO In Detail", Episode 24: Clustering Keywords by SERP Overlap (youtube.com/@AISEOInDetail).

COST (read this first): $0. This script reads results pages you already pulled and calls no API. It needs no key.
It reads a SQLite table serp_items (see below). How to pull those pages, with location, device, depth and cost, is
episode 27.

The method:
  1. Top ten organic URLs per keyword. Only rows with type 'organic'; ads, maps and other features are ignored.
  2. URLs are normalised first: lowercase host, tracking parameters, trailing slash and anything after # removed.
     Otherwise the same page counts as two URLs and every overlap comes out too low.
  3. For every pair of keywords: overlap = the number of shared URLs. 0 = nothing in common, 10 = identical.
  4. --threshold (default 3, a starting point, not a verdict): that many shared URLs or more = linked.
  5. No chaining: start with the highest-volume keyword, attach every unassigned keyword that links to IT, then the next
     unassigned keyword, and so on down the list. Every member links to the cluster's main keyword, not just to some
     member, so A-B-C chains cannot grow into one giant cluster.
  6. Cluster volume counts equal volumes once: identical volumes inside a cluster are treated as one synonym group
     (episode 20). This is on the cautious side, since two unrelated phrases can show the same rounded volume. The
     counted volume per keyword is in cluster_keywords.csv, and the sheet lets you overrule it per row.

Input, SQLite (--db), table serp_items with exactly these columns (episode 27):
  snapshot_id, keyword, location, device, date, type, rank_group, rank_absolute, domain, url, title
If a keyword has several snapshots, the latest is used. Results are only compared under one location and one device:
if the table holds more than one, pass --location and --device or the script refuses. Snapshots more than --max-days
apart (default 7, "ideally the same week") give a warning.

Input, --volumes: CSV with columns keyword,volume (or keyword,search_volume). Use one volume source (episode 18).

Output:
  SQLite, in the same database: cluster_runs (threshold, chaining rule, settings, dates: the decisions written next to
    the result, so you can rerun in three months and compare), cluster_table, cluster_keywords.
  cluster_table.csv     Cluster | Main keyword | Supporting keywords | Cluster volume | Shared URLs | Planned page
  cluster_keywords.csv  one row per keyword, for the Keywords tab of cluster-table-template.xlsx
  overlap_matrix.csv    the pair counts (skipped above --matrix-max keywords)
  borderline_pairs.csv  main keyword vs any keyword, overlap at the threshold or --band below it (default 1, a rule of
    thumb of this kit), with the shared URLs and a flag when they all come from one domain. If three shared URLs are
    three pages from one big retailer, the overlap says more about that retailer than about the searcher.

Examples:
  python3 serp_cluster.py selftest                                    # offline, proves the logic on the demo data
  python3 serp_cluster.py demo                                        # writes demo_serps.db + demo_volumes.csv to try
  python3 serp_cluster.py run --db demo_serps.db --volumes demo_volumes.csv
  python3 serp_cluster.py run --db demo_serps.db --volumes demo_volumes.csv --threshold 4
  python3 serp_cluster.py run --db serps.db --volumes volumes.csv --location 2840 --device desktop

Requires: Python 3.9+, standard library only.
"""
import argparse, csv, datetime as dt, json, pathlib, re, sqlite3, sys, tempfile
from urllib.parse import parse_qsl, urlencode, urlsplit

sys.dont_write_bytecode = True
SERP_COLS = ["snapshot_id", "keyword", "location", "device", "date", "type", "rank_group", "rank_absolute", "domain", "url", "title"]
TRACKING = re.compile(r"^(utm_.*|gclid|gbraid|wbraid|dclid|fbclid|msclkid|mc_cid|mc_eid)$", re.I)   # list chosen by this kit
RULE = "highest-volume keyword first; every member must link to the main keyword"


def norm_kw(k):
    return re.sub(r"\s+", " ", (k or "").strip().lower())


def normalize_url(u):
    """https://WWW.Shop.test/Grinders/?utm_source=x#top -> www.shop.test/Grinders. The scheme is dropped too (a choice of this kit)."""
    p = urlsplit((u or "").strip())
    host = (p.hostname or "").lower()
    if p.port:
        host += f":{p.port}"
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)])
    return host + p.path.rstrip("/") + ("?" + query if query else "")


def host_of(n):
    h = n.split("/")[0].split("?")[0]
    return h[4:] if h.startswith("www.") else h


def load_serps(db, top, location=None, device=None, max_days=7):
    cols = {r[1] for r in db.execute("PRAGMA table_info(serp_items)")}
    if not cols:
        sys.exit("No table serp_items in this database. Episode 27 shows how to fill it.")
    missing = [c for c in SERP_COLS if c not in cols]
    if missing:
        sys.exit(f"serp_items is missing columns: {missing}")
    where, args = ["type='organic'"], []
    if location is not None:
        where.append("CAST(location AS TEXT)=?"); args.append(str(location))
    if device is not None:
        where.append("device=?"); args.append(device)
    rows = list(db.execute(f"SELECT snapshot_id, keyword, location, device, date, rank_group, url FROM serp_items WHERE {' AND '.join(where)}", args))
    if not rows:
        sys.exit("No organic rows match these settings.")
    settings = sorted({(str(r[2]), str(r[3])) for r in rows})
    if len(settings) > 1:
        sys.exit(f"Refusing to compare results pulled with different settings: {settings}. Pass --location and --device.")
    latest = {}
    for r in rows:
        k = norm_kw(r[1]); stamp = (str(r[4]), str(r[0]))
        if k not in latest or stamp > latest[k]:
            latest[k] = stamp
    serps = {k: set() for k in latest}
    original = {}
    for r in rows:
        k = norm_kw(r[1])
        if (str(r[4]), str(r[0])) == latest[k] and r[5] is not None and int(r[5]) <= top and r[6]:
            n = normalize_url(r[6])
            serps[k].add(n); original.setdefault(n, r[6])
    dates = sorted(s[0] for s in latest.values())
    try:
        span = (dt.date.fromisoformat(dates[-1][:10]) - dt.date.fromisoformat(dates[0][:10])).days
    except ValueError:
        span = 0
        print("Note: could not read the snapshot dates, so the same-week check was skipped.")
    if span > max_days:
        print(f"WARNING: snapshots span {span} days ({dates[0]} to {dates[-1]}). Compare results from the same week if you can.")
    return serps, {"location": settings[0][0], "device": settings[0][1], "date_from": dates[0], "date_to": dates[-1]}


def read_volumes(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        fields = {x.strip().lower(): x for x in rd.fieldnames or []}
        vol = fields.get("volume") or fields.get("search_volume")
        if "keyword" not in fields or not vol:
            sys.exit("The volumes CSV needs the columns keyword and volume (or search_volume).")
        return {norm_kw(r[fields["keyword"]]): int(float(r[vol] or 0)) for r in rd if r[fields["keyword"]].strip()}


def overlap(serps, a, b):
    return len(serps[a] & serps[b])


def cluster(serps, vols, threshold):
    """highest volume first, every member linked to the main keyword. ties: alphabetical, so a rerun gives the same result."""
    order = sorted(serps, key=lambda k: (-vols.get(k, 0), k))
    assigned, clusters = set(), []
    for main in order:
        if main in assigned:
            continue
        assigned.add(main)
        members = [(main, len(serps[main]))]
        for k in order:
            if k not in assigned and overlap(serps, main, k) >= threshold:
                assigned.add(k); members.append((k, overlap(serps, main, k)))
        clusters.append(members)
    clusters.sort(key=lambda c: (-count_once([vols.get(k, 0) for k, _ in c])[0], c[0][0]))
    return clusters


def count_once(volumes):
    """equal volumes = one synonym group: the value counts once. returns (total, counted per row)"""
    seen, counted = set(), []
    for v in volumes:
        counted.append(0 if v in seen else v)
        seen.add(v)
    return sum(counted), counted


def shared_urls(serps, members):
    """the URLs that tie the cluster together: on at least two members, most shared first"""
    tally = {}
    for k in members:
        for u in serps[k]:
            tally[u] = tally.get(u, 0) + 1
    return [u for u, n in sorted(tally.items(), key=lambda x: (-x[1], x[0])) if n >= 2]


def borderline(serps, clusters, threshold, band):
    home = {k: i for i, c in enumerate(clusters) for k, _ in c}
    out = []
    for i, c in enumerate(clusters):
        main = c[0][0]
        for k in sorted(serps):
            if k == main:
                continue
            n = overlap(serps, main, k)
            if threshold - band <= n <= threshold and n > 0:
                urls = sorted(serps[main] & serps[k])
                hosts = sorted({host_of(u) for u in urls})
                out.append({"main_keyword": main, "keyword": k, "overlap": n, "now": "same cluster" if home[k] == i else "separate",
                            "shared_urls": " ".join(urls), "shared_domains": " ".join(hosts), "one_domain_only": "yes" if len(hosts) == 1 and n > 1 else ""})
    return sorted(out, key=lambda r: (-r["overlap"], r["main_keyword"], r["keyword"]))


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)


def run(db_path, vols, a):
    db = sqlite3.connect(db_path)
    serps, meta = load_serps(db, a.top, a.location, a.device, a.max_days)
    no_serp = sorted(set(vols) - set(serps))
    if no_serp:
        print(f"Skipped {len(no_serp)} keywords with no results page, for example {no_serp[0]!r}.")
    no_vol = sum(k not in vols for k in serps)
    if no_vol:
        print(f"Skipped {no_vol} keywords with a results page but no row in the volumes file.")
    serps = {k: v for k, v in serps.items() if k in vols}
    if not serps:
        sys.exit("No keyword has both a results page and a volume.")
    clusters = cluster(serps, vols, a.threshold)
    run_id = dt.datetime.now().strftime("%Y%m%d-%H%M%S") + f"-t{a.threshold}"
    table, kw_rows = [], []
    for i, c in enumerate(clusters, 1):
        names = [k for k, _ in c]
        total, counted = count_once([vols.get(k, 0) for k in names])
        table.append((f"C{i}", names[0], "; ".join(names[1:]), total, " ".join(shared_urls(serps, names)), ""))
        for j, (k, n) in enumerate(c):
            kw_rows.append((f"C{i}", k, "main" if j == 0 else "supporting", vols.get(k, 0), n, counted[j]))
    db.executescript("""
      CREATE TABLE IF NOT EXISTS cluster_runs(run_id TEXT, run_at TEXT, threshold INT, top INT, chaining_rule TEXT, location TEXT, device TEXT,
          date_from TEXT, date_to TEXT, n_keywords INT, n_clusters INT);
      CREATE TABLE IF NOT EXISTS cluster_table(run_id TEXT, cluster TEXT, main_keyword TEXT, supporting_keywords TEXT, cluster_volume INT, shared_urls TEXT, planned_page TEXT);
      CREATE TABLE IF NOT EXISTS cluster_keywords(run_id TEXT, cluster TEXT, keyword TEXT, role TEXT, volume INT, overlap_with_main INT, counted_volume INT);""")
    db.execute("INSERT INTO cluster_runs VALUES(?,?,?,?,?,?,?,?,?,?,?)", (run_id, dt.date.today().isoformat(), a.threshold, a.top, RULE, meta["location"], meta["device"],
                                                                       meta["date_from"], meta["date_to"], len(serps), len(clusters)))
    db.executemany("INSERT INTO cluster_table VALUES(?,?,?,?,?,?,?)", [(run_id, *r) for r in table])
    db.executemany("INSERT INTO cluster_keywords VALUES(?,?,?,?,?,?,?)", [(run_id, *r) for r in kw_rows])
    db.commit()
    out = pathlib.Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "cluster_table.csv", ["Cluster", "Main keyword", "Supporting keywords", "Cluster volume", "Shared URLs", "Planned page"], table)
    write_csv(out / "cluster_keywords.csv", ["Cluster", "Keyword", "Role", "Volume", "Overlap with main", "Counted volume"], kw_rows)
    names = sorted(serps, key=lambda k: (-vols.get(k, 0), k))
    if len(names) <= a.matrix_max:
        write_csv(out / "overlap_matrix.csv", [""] + names, [[k] + ["" if k == o else overlap(serps, k, o) for o in names] for k in names])
    pairs = borderline(serps, clusters, a.threshold, a.band)
    write_csv(out / "borderline_pairs.csv", ["main_keyword", "keyword", "overlap", "now", "shared_urls", "shared_domains", "one_domain_only"], [list(p.values()) for p in pairs])
    print(f"{len(serps)} keywords -> {len(clusters)} clusters at threshold {a.threshold} (top {a.top}, {meta['device']}, location {meta['location']}, {meta['date_from']} to {meta['date_to']}).")
    for r in table:
        print(f"  {r[0]:<4}{r[3]:>9}  {r[1]}" + (f"  + {r[2]}" if r[2] else ""))
    print(f"{len(pairs)} borderline pairs need a human look. Written to {out}/ and to {db_path} (run {run_id}).")
    return clusters, table, pairs


def cmd_run(a):
    run(a.db, read_volumes(a.volumes), a)


# ---------------------------------------------------------------- demo data, made up
DEMO_VOLUMES = {"espresso grinder": 8100, "best espresso grinder": 6600, "burr grinder": 2900, "coffee grinder": 4400, "coffee mill": 4400,
                "manual coffee grinder": 1600, "espresso grinder parts": 720, "grinder replacement burrs": 480}


def demo_serps():
    u = lambda site, slug: f"https://competitor-{site}.test/{slug}/"
    guide = [u("a", "grinder-guide"), u("b", "best-grinders"), u("c", "grinder-tests"), u("d", "top-grinders"), u("a", "grinder-reviews"), u("b", "home-grinders"), u("c", "barista-grinders")]
    mill = [u("a", "hand-mills"), u("b", "manual-grinders"), u("c", "mill-guide"), u("d", "travel-mills"), u("a", "mill-reviews"), u("b", "mill-tests")]
    parts = [u("a", "burr-sets"), u("b", "spare-burrs"), u("c", "grinder-spares"), u("d", "replacement-parts"), u("a", "burr-shop")]
    extra = lambda tag, n: [u("abcd"[i % 4], f"{tag}-{i}") for i in range(n)]
    one = u("d", "grinder-repair")
    return {"espresso grinder": guide + [one] + extra("eg", 2),
            "best espresso grinder": guide + extra("beg", 3),
            "burr grinder": guide[:3] + extra("bg", 7),
            "coffee grinder": mill + extra("cg", 4),
            "coffee mill": [x.replace("https://competitor-a.test", "https://COMPETITOR-A.test").rstrip("/") + "?utm_source=mail#top" if i == 0 else x for i, x in enumerate(mill)] + extra("cm", 4),
            "manual coffee grinder": mill[:4] + extra("mcg", 6),
            "espresso grinder parts": [one] + parts + extra("egp", 4),
            "grinder replacement burrs": parts + extra("grb", 5)}


def write_demo(db_path, csv_path):
    db = sqlite3.connect(db_path)
    db.execute(f"CREATE TABLE IF NOT EXISTS serp_items({', '.join(SERP_COLS)})")
    db.execute("DELETE FROM serp_items")
    for sid, (k, urls) in enumerate(demo_serps().items(), 1):
        common = (sid, k, 2840, "desktop", "2026-11-02")
        db.execute("INSERT INTO serp_items VALUES(?,?,?,?,?,?,?,?,?,?,?)", common + ("paid", 1, 1, "competitor-d.test", "https://competitor-d.test/ad/", "Ad"))
        db.execute("INSERT INTO serp_items VALUES(?,?,?,?,?,?,?,?,?,?,?)", common + ("people_also_ask", 1, 2, "", "", "People also ask"))
        for i, url in enumerate(urls + [f"https://competitor-a.test/rank-eleven-{sid}/"], 1):
            db.execute("INSERT INTO serp_items VALUES(?,?,?,?,?,?,?,?,?,?,?)", common + ("organic", i, i + 2, urlsplit(url).hostname.lower(), url, "Made-up title"))
    db.commit(); db.close()
    write_csv(csv_path, ["keyword", "volume"], DEMO_VOLUMES.items())


def cmd_demo(a):
    write_demo(a.db, a.volumes)
    print(f"Written: {a.db} and {a.volumes} (eight made-up keywords). Try: python3 serp_cluster.py run --db {a.db} --volumes {a.volumes}")


# ---------------------------------------------------------------- selftest
def cmd_selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="sc-"))
    assert normalize_url("https://Shop.TEST/Grinders/?utm_source=x&id=7&gclid=1#section") == "shop.test/Grinders?id=7"
    assert normalize_url("http://shop.test/a") == normalize_url("https://SHOP.test/a/#b") == "shop.test/a"
    assert normalize_url("https://shop.test/") == normalize_url("https://shop.test") == "shop.test"
    write_demo(t / "d.db", t / "v.csv")
    vols = read_volumes(t / "v.csv")
    class A: top = 10; location = None; device = None; max_days = 7; band = 1; matrix_max = 200; threshold = 3; out_dir = t / "o3"
    a = A()
    db = sqlite3.connect(t / "d.db")
    serps, _ = load_serps(db, 10)
    assert all(len(s) == 10 for s in serps.values())                                    # organic only, rank 11 ignored
    o = lambda x, y: overlap(serps, x, y)
    assert o("espresso grinder", "best espresso grinder") == 7 and o("coffee mill", "coffee grinder") == 6
    assert o("espresso grinder", "espresso grinder parts") == 1 and o("burr grinder", "espresso grinder") == 3
    raw = {k: set(v) for k, v in demo_serps().items()}
    assert len(raw["coffee mill"] & raw["coffee grinder"]) == 5                         # unnormalised the overlap comes out too low
    clusters, table, pairs = run(t / "d.db", vols, a)
    assert len(clusters) == 3, table                                                    # the episode: three clusters at threshold 3
    a.threshold = 4; a.out_dir = t / "o4"
    c4 = run(t / "d.db", vols, a)[0]
    assert len(c4) == 4 and ["burr grinder"] in [[k for k, _ in c] for c in c4]         # four, burr grinder on its own
    by_main = {r[1]: r for r in table}
    assert by_main["coffee grinder"][3] == 6000                                         # 4400 + 4400 + 1600 counted as 4400 + 1600
    assert by_main["espresso grinder"][3] == 17600 and by_main["espresso grinder"][2] == "best espresso grinder; burr grinder"
    assert by_main["espresso grinder parts"][3] == 1200
    assert by_main["espresso grinder"][4].split()[0].startswith("competitor-")          # the evidence column is filled
    bp = [p for p in pairs if p["keyword"] == "burr grinder" and p["main_keyword"] == "espresso grinder"][0]
    assert bp["overlap"] == 3 and bp["now"] == "same cluster"                           # exactly on the threshold: a human look
    # chaining: A-B and B-C link, A-C share nothing; the volume order decides, C must not join A
    u = lambda *n: {f"s.test/{i}" for i in n}
    chain = {"a": u(1, 2, 3, 4, 5), "b": u(1, 2, 3, 6, 7, 8), "c": u(6, 7, 8, 9, 10)}
    got = cluster(chain, {"a": 300, "b": 200, "c": 100}, 3)
    assert [[k for k, _ in c] for c in got] == [["a", "b"], ["c"]], got                 # a simple grouping would give one cluster
    assert count_once([2400, 2400, 1300]) == (3700, [2400, 0, 1300])
    assert count_once([0, 0, 90]) == (90, [0, 0, 90])
    # settings: mixed device is refused, and the latest snapshot wins
    db = sqlite3.connect(t / "d.db")
    rows = [("x1", "espresso grinder", 2840, "mobile", "2026-11-02", "organic", 1, 1, "competitor-a.test", "https://competitor-a.test/m/", "T")]
    db.executemany("INSERT INTO serp_items VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows); db.commit()
    try: load_serps(db, 10); raise AssertionError("should refuse mixed settings")
    except SystemExit as e: assert "different settings" in str(e)
    assert len(load_serps(db, 10, device="desktop")[0]["espresso grinder"]) == 10
    db.execute("INSERT INTO serp_items VALUES(?,?,?,?,?,?,?,?,?,?,?)", ("x2", "espresso grinder", 2840, "desktop", "2026-11-03", "organic", 1, 1, "competitor-a.test", "https://competitor-a.test/new/", "T"))
    assert load_serps(db, 10, device="desktop")[0]["espresso grinder"] == {"competitor-a.test/new"}
    runs = db.execute("SELECT threshold, chaining_rule, n_clusters FROM cluster_runs ORDER BY rowid").fetchall()
    assert runs == [(3, RULE, 3), (4, RULE, 4)]                                         # the decisions are stored next to the result
    assert (t / "o3" / "overlap_matrix.csv").exists() and "Cluster volume" in (t / "o3" / "cluster_table.csv").read_text()
    print("\nselftest OK: URL normalisation, organic top ten only, overlap counts, three clusters at 3 and four at 4, no chaining, equal volumes once, "
          "borderline pairs, mixed settings refused, latest snapshot, decisions stored.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    d = sub.add_parser("demo"); d.add_argument("--db", default="demo_serps.db"); d.add_argument("--volumes", default="demo_volumes.csv")
    r = sub.add_parser("run")
    r.add_argument("--db", required=True); r.add_argument("--volumes", required=True)
    r.add_argument("--threshold", type=int, default=3, help="shared URLs needed to link two keywords (default 3)")
    r.add_argument("--top", type=int, default=10); r.add_argument("--location"); r.add_argument("--device")
    r.add_argument("--max-days", type=int, default=7); r.add_argument("--band", type=int, default=1, help="borderline = threshold minus band up to the threshold")
    r.add_argument("--matrix-max", type=int, default=200); r.add_argument("--out-dir", default=".")
    a = ap.parse_args()
    {"selftest": lambda _: cmd_selftest(), "demo": cmd_demo, "run": cmd_run}[a.cmd](a)


if __name__ == "__main__":
    main()
