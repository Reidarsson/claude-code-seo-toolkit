#!/usr/bin/env python3
"""keyword_gap.py - turn two keyword exports into a short, verified keyword gap list.

From "AI SEO In Detail", Episode 39: Keyword Gap: What They Have and You Don't (youtube.com/@AISEOInDetail).

COST (read this first): the `gap` step is local and free. The `verify` step uses one live SERP call per keyword at depth 30:
about $0.008 each on DataForSEO in December 2026 (check the current price list), so 40 keywords = about $0.32.
It is a DRY RUN by default: it shows the keywords and the estimate and calls nothing. Add --live to spend money.

What it does, in the order of the episode:
  gap     reads the ranked_keywords table from episode 38 and keyword_gap.sql, which sits next to this file
          1 Checks that every export has the same settings
          2 Normalizes, and merges close variants only when their volumes are identical (never adds the volumes)
          3 Splits every keyword into missing / weak / shared
          4 Checks your Search Console queries: real impressions move a keyword from missing to weak
          5 Drops brand rows, off-topic rows, rows with no competitor in the top ten, rows under your volume floor
          6 Keeps keywords where two or more competitors rank, and prints the funnel
  verify  checks the top of the list (default 40) against the live results page: is the competitor still there, is it
          the same URL, are you in the top 30? Writes the verified gap list, one row per keyword.

The weak rule (episode 39, keep it the same on every rerun): the best competitor is in the top ten and you are more than ten
positions behind. Both numbers are flags. Keyword ordering is only for picking what to verify: a score comes in episode 43.

Credentials for --live (environment variables only, nothing secret in this file):
  export DATAFORSEO_LOGIN="your-api-login"
  export DATAFORSEO_PASSWORD="your-api-password"

Examples:
  python3 keyword_gap.py selftest                                        # offline, stub API, no key needed
  python3 keyword_gap.py gap --db ranked.db --own example-shop.test \\
      --competitors competitor-b.test competitor-d.test competitor-a.test \\
      --gsc queries.csv --brands brand_patterns.csv --topic-exclude off_topic.txt --min-volume 50    # local, $0
  python3 keyword_gap.py verify --own example-shop.test                  # dry run, $0
  python3 keyword_gap.py verify --own example-shop.test --live           # about $0.32 for 40 keywords

Requires: Python 3.9+, standard library only (SQLite 3.25+ with JSON functions, which current Python builds include).
"""
import argparse, base64, collections, csv, datetime as dt, hashlib, json, os, pathlib, re, sqlite3, sys, tempfile, time, unicodedata
import urllib.error, urllib.parse, urllib.request

sys.dont_write_bytecode = True
SERP_ENDPOINT = "https://api.dataforseo.com/v3/serp/google/organic/live/advanced"
COST_PER_SERP = 0.008      # depth 30 + resolve_poisoned_results, December 2026, check the current price list
DEPTH = 30
SQL_FILE = pathlib.Path(__file__).with_name("keyword_gap.sql")
CSV_COLUMNS = ["keyword", "group", "own_position", "own_source", "competitors_ranking", "best_competitor_position",
               "best_competitor", "competitor_url", "volume", "competitor_domains", "location"]


def normalize_keyword(text):
    """Lowercase, trimmed, single spaces, punctuation stripped. Same function as in the episode 38 export."""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = re.sub(r"['’`]", "", t)                 # men's -> mens
    t = re.sub(r"[^\w\s]|_", " ", t)                 # pour-over -> pour over, keeps letters of any alphabet
    return re.sub(r"\s+", " ", t).strip()


def variant_key(norm):
    """A coarse key for close variants: word order and a final s are ignored. It only proposes candidates:
    merge_variants() merges them only when the volumes are identical. This is deliberately not a stemmer."""
    return " ".join(sorted(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in norm.split()))


def merge_variants(volumes):
    """volumes: {normalized keyword: volume}. Returns {keyword: the form that stands for its group}.
    Same variant key AND same non-zero volume = very likely one synonym group: treat as one keyword, take the volume once.
    Different volumes = different searches: never merged."""
    buckets = collections.defaultdict(list)
    for kw, vol in volumes.items():
        if vol:
            buckets[(variant_key(kw), vol)].append(kw)
    mapping = {}
    for kws in buckets.values():
        if len(kws) > 1:
            lead = sorted(kws, key=lambda k: (len(k), k))[0]
            mapping.update({k: lead for k in kws if k != lead})
    return mapping


def read_sql(path=SQL_FILE):
    """Named statements from keyword_gap.sql."""
    out, name = {}, None
    for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
        m = re.match(r"--\s*name:\s*(\w+)", line)
        if m:
            name = m.group(1); out[name] = ""
        elif name and not line.lstrip().startswith("--"):
            out[name] += line + "\n"
    return out


def read_gsc(path):
    """A Search Console queries export: a query column ('Top queries' or 'query'), impressions, position."""
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            low = {k.strip().lower(): v for k, v in r.items() if k}
            q = low.get("query") or low.get("top queries") or low.get("queries")
            if q is None:
                sys.exit(f"{path}: needs a query column ('query' or 'Top queries'), plus impressions and position.")
            rows.append((normalize_keyword(q), int(float(low.get("impressions") or 0)), float(low.get("position") or 0)))
    return rows


def read_brands(path):
    """domain,pattern lines. * = any word ending. Returns one compiled regex or None."""
    parts = []
    for line in pathlib.Path(path).read_text(encoding="utf-8-sig").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        pat = normalize_keyword(line.split(",", 1)[-1].replace("*", " zzwildcardzz ")).replace(" zzwildcardzz", r"\w*").replace(" ", r"\s")
        parts.append(rf"(?<!\w){pat}(?!\w)")
    return re.compile("|".join(parts)) if parts else None


def read_terms(path):
    return [normalize_keyword(l) for l in pathlib.Path(path).read_text(encoding="utf-8-sig").splitlines() if l.strip() and not l.startswith("#")]


def has_term(keyword, terms):
    return any(re.search(rf"(?<!\w){re.escape(t)}(?!\w)", keyword) for t in terms)


def settings_key(request_json):
    """The export settings that must match. A section-only target (a URL, or a folder filter) is allowed to differ."""
    req = {k: v for k, v in json.loads(request_json).items() if k != "target"}
    fs = [f for f in req.get("filters", []) if isinstance(f, list)]
    # --no-subdomains filters on each domain's own host: the names differ, but every export must have it, or none
    req["host_only"] = any(f[0].endswith("serp_item.domain") for f in fs)
    req["filters"] = [f for f in fs if "relative_url" not in f[0] and not f[0].endswith("serp_item.domain")]
    return json.dumps(req, sort_keys=True)


def check_exports(db, a, domains):
    """Same snapshot, same location, same language and filters. One export from another country ruins the whole comparison."""
    snaps = [r[0] for r in db.execute("SELECT DISTINCT snapshot_date FROM ranked_keywords ORDER BY 1 DESC")]
    if not snaps:
        sys.exit("ranked_keywords is empty: run the episode 38 export first.")
    snap = a.snapshot or snaps[0]
    found = dict(db.execute("SELECT domain, COUNT(DISTINCT location) FROM ranked_keywords WHERE snapshot_date=? GROUP BY domain", (snap,)).fetchall())
    has_log = db.execute("SELECT 1 FROM sqlite_master WHERE name='export_log'").fetchone()
    # an export that worked but has no rows is an answer (a new site ranks for nothing yet), not a missing export
    empty = {}                                                     # domain -> locations it was exported for
    if has_log:
        for d, loc in db.execute("SELECT domain, location FROM export_log WHERE snapshot_date=?", (snap,)):
            if d not in found:
                empty.setdefault(d, set()).add(str(loc))
    missing = [d for d in domains if d not in found and d not in empty]
    for d in domains:
        if d in empty:
            print(f"Note: the export for {d} has 0 rows. " + ("Every keyword your competitors rank for counts as missing."
                  if d == domains[0] else "This competitor adds nothing to the comparison: check the domain name."))
    if missing:
        sys.exit(f"No export for {', '.join(missing)} in snapshot {snap}. Every side has to come from the same snapshot.")
    locs = [r[0] for r in db.execute(
        f"SELECT DISTINCT location FROM ranked_keywords WHERE snapshot_date=? AND domain IN ({','.join('?' * len(domains))})", [snap, *domains])]
    if a.location:
        locs = [a.location] if a.location in locs else []
    if len(locs) != 1:
        sys.exit(f"Exports in snapshot {snap} are for locations {locs}. Pick one with --location, or re-pull: "
                 "a comparison across countries is wrong from the first row.")
    wrong = [d for d in domains if d in empty and str(locs[0]) not in empty[d]]
    if wrong:
        sys.exit(f"The export for {', '.join(wrong)} is for another location than {locs[0]}. Re-pull it for the same location.")
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='export_log'").fetchone():
        got = db.execute(f"SELECT domain, language, request_json FROM export_log WHERE snapshot_date=? AND location=? AND domain IN ({','.join('?' * len(domains))})",
                         [snap, locs[0], *domains]).fetchall()
        settings = {(lang, settings_key(req)) for _, lang, req in got}
        if len(settings) > 1:
            sys.exit("The exports were pulled with different language or filter settings. Re-pull them the same way before you join.")
    return snap, locs[0]


def write_csv(path, rows, cols):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(rows)


def run_gap(a):
    db = sqlite3.connect(a.db); db.row_factory = sqlite3.Row
    sql = read_sql()
    own = a.own
    snap, location = check_exports(db, a, [own, *a.competitors])
    p = dict(snapshot_date=snap, location=location, own=own, competitors=json.dumps(a.competitors), weak_top=a.weak_top,
             weak_behind=a.weak_behind, competitor_top=a.competitor_top, min_volume=a.min_volume, min_competitors=a.min_competitors,
             min_impressions=a.gsc_min_impressions)
    db.execute(sql["gap_input"], p)
    funnel = [("rows", db.execute("SELECT COUNT(*) FROM gap_input").fetchone()[0])]
    vols = dict(db.execute("SELECT keyword_norm, MAX(search_volume) FROM gap_input GROUP BY keyword_norm").fetchall())
    merged = merge_variants(vols)
    db.executemany("UPDATE gap_input SET keyword_norm=? WHERE keyword_norm=?", [(lead, k) for k, lead in merged.items()])
    db.execute(sql["keyword_split"], p)
    groups = dict(db.execute("SELECT gap_group, COUNT(*) FROM gap_keywords GROUP BY 1").fetchall())
    funnel.append(("unique keywords", sum(groups.values())))
    moved = 0
    if a.gsc:
        db.execute("CREATE TEMP TABLE gsc_queries(query_norm TEXT, impressions INT, position REAL)")
        best = {}
        for q, imp, pos in read_gsc(a.gsc):
            q = merged.get(q, q)
            if q not in best or imp > best[q][0]:
                best[q] = (imp, pos)
        db.executemany("INSERT INTO gsc_queries VALUES(?,?,?)", [(q, i, po) for q, (i, po) in best.items()])
        moved = db.execute(sql["gsc_join"], p).rowcount
    all_rows = [dict(r) for r in db.execute("SELECT * FROM gap_keywords ORDER BY gap_group, volume DESC, keyword")]
    for r in all_rows:
        r["group"] = r["gap_group"]; r["location"] = location
    funnel.append(("missing or weak", sum(r["group"] != "shared" for r in all_rows)))
    brand = read_brands(a.brands) if a.brands else None
    include = read_terms(a.topic_include) if a.topic_include else []
    exclude = read_terms(a.topic_exclude) if a.topic_exclude else []
    drop = []
    for r in all_rows:
        k = r["keyword"]
        if (brand and brand.search(k)) or (include and not has_term(k, include)) or (exclude and has_term(k, exclude)):
            drop.append((k,))
    db.executemany("DELETE FROM gap_keywords WHERE keyword=?", drop)
    with_two = dict(p, min_competitors=1)
    funnel.append(("after filters", len(db.execute(sql["shortlist"], with_two).fetchall())))
    short = [dict(r) for r in db.execute(sql["shortlist"], p)]
    for r in short:
        r["group"] = r["gap_group"]; r["location"] = location
    funnel.append((f"with {a.min_competitors}+ competitors", len(short)))
    funnel.append(("to verify", min(len(short), a.top)))
    out = pathlib.Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "keyword_groups.csv", all_rows, CSV_COLUMNS)
    write_csv(out / "gap_shortlist.csv", short, CSV_COLUMNS)
    if merged:
        write_csv(out / "synonym_groups.csv", [{"keyword": k, "merged_into": v, "volume_counted_once": vols[k]} for k, v in merged.items()],
                  ["keyword", "merged_into", "volume_counted_once"])
    print(f"Snapshot {snap}, location {location}, you: {own}, competitors: {', '.join(a.competitors)}.")
    print(f"missing {groups.get('missing', 0)}, weak {groups.get('weak', 0)}, shared {groups.get('shared', 0)} (before Search Console).")
    print(f"Close variants merged because volumes were identical: {len(merged)}. Search Console moved {moved} from missing to weak.")
    print("\nFunnel:")
    for name, n in funnel:
        print(f"  {n:>7}  {name}")
    if not a.gsc:
        print("\nNo --gsc file: some 'missing' rows may really be weak. Search Console is free and the best source for your own site.")
    if not brand:
        print("No --brands file: competitors' own names are still in the list.")
    if not include and not exclude:
        print("No topic filter: add --topic-exclude or --topic-include so off-topic terms go.")
    print(f"\nWritten: {out / 'keyword_groups.csv'} (all groups, keep the shared rows) and {out / 'gap_shortlist.csv'}. Next: keyword_gap.py verify")
    db.close()
    return funnel, short


def post_serp(payload):
    """The only function that spends money."""
    login, pw = os.environ.get("DATAFORSEO_LOGIN"), os.environ.get("DATAFORSEO_PASSWORD")
    if not login or not pw:
        sys.exit("Missing credentials: set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD as environment variables.")
    req = urllib.request.Request(SERP_ENDPOINT, data=json.dumps([payload]).encode(), headers={
        "Authorization": "Basic " + base64.b64encode(f"{login}:{pw}".encode()).decode(),
        "Content-Type": "application/json", "User-Agent": "keyword-gap/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"API request failed: HTTP {e.code}.")


def same_site(host, domain):
    host = (host or "").lower()
    return host == domain or host.endswith("." + domain)


def url_key(u):
    parts = urllib.parse.urlsplit(u or "")
    return (parts.hostname or "").removeprefix("www."), parts.path.rstrip("/")


def check_live(row, items, own):
    """Compares one gap row with one live results page. Returns the row with the live facts."""
    organic = [i for i in items if i.get("type") == "organic"]
    comps = (row.get("competitor_domains") or "").split(",")
    hits = [i for i in organic if any(same_site(i.get("domain"), c) for c in comps if c)]
    own_hit = next((i for i in organic if same_site(i.get("domain"), own)), None)
    out = dict(row)
    if own_hit:
        out["own_position"], out["own_source"], out["group"] = own_hit.get("rank_group"), "live", "weak"
    best = min(hits, key=lambda i: i.get("rank_group") or 999) if hits else None
    out["competitors_ranking"] = len({next(c for c in comps if c and same_site(i.get("domain"), c)) for i in hits})
    if not best or (best.get("rank_group") or 999) > 10:
        out["check"] = "competitor dropped"
        out["best_competitor_position"] = best.get("rank_group") if best else ""
        return out
    same_url = any(url_key(i.get("url")) == url_key(row["competitor_url"]) for i in hits)
    out["check"] = "ok" if same_url else "url changed"
    out["best_competitor_position"] = best.get("rank_group")
    if not same_url:
        out["competitor_url"] = best.get("url")
    return out


def run_verify(a, post=None):
    post = post or post_serp
    src = pathlib.Path(a.shortlist)
    if not src.exists():
        sys.exit(f"{src} not found: run the gap step first.")
    with open(src, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("The shortlist is empty.")
    picks = rows[:a.top]
    cost = len(picks) * COST_PER_SERP
    print(f"{len(picks)} keywords, one live SERP call each at depth {DEPTH}, about ${cost:.2f} (December 2026 price, check the current list).")
    if not a.live:
        print("DRY RUN: nothing sent, $0. First keywords:")
        for r in picks[:6]:
            print(f"   {r['keyword']}  [{r['group']}, {r['competitors_ranking']} competitors, best {r['best_competitor_position']}]")
        print("Add --live to run it (needs DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD).")
        return []
    today = dt.date.today().isoformat()
    cache = pathlib.Path(a.out_dir) / "cache" / "serp_live"; cache.mkdir(parents=True, exist_ok=True)
    checked = []
    for i, r in enumerate(picks):
        tag = hashlib.sha1(r["keyword"].encode("utf-8")).hexdigest()[:8]      # two keywords never share a file
        f = cache / f"{re.sub(r'[^a-z0-9]+', '-', r['keyword'])[:80]}_{tag}_{r['location']}_{today}.json"
        if f.exists():
            resp = json.loads(f.read_text(encoding="utf-8"))
        else:
            resp = post({"keyword": r["keyword"], "location_code": int(r["location"]), "language_code": a.language, "device": "desktop", "depth": DEPTH,
                         "resolve_goto_urls": True,           # real URLs, not google.com/goto (adds >= 40 s)
                         "resolve_poisoned_results": True})   # fixes results pages Google altered for bots (+1 base price)
            f.write_text(json.dumps(resp), encoding="utf-8")            # raw, BEFORE parsing
            time.sleep(a.pause)
        task = (resp.get("tasks") or [{}])[0]
        if task.get("status_code") != 20000:
            print(f"  failed, retry later: {r['keyword']} ({task.get('status_code')} {task.get('status_message')})")
            f.unlink()
            continue
        items = ((task.get("result") or [{}])[0] or {}).get("items") or []
        c = check_live(r, items, a.own)
        c["verified_date"] = today
        checked.append(c)
    survivors = [c for c in checked if c["check"] != "competitor dropped"]
    cols = ["keyword", "group", "competitors_ranking", "best_competitor_position", "competitor_url", "volume", "verified_date"]
    out = pathlib.Path(a.out_dir)
    write_csv(out / "gap_verified.csv", survivors, cols + ["check", "own_position", "own_source"])
    write_csv(out / "gap_checks.csv", checked, cols + ["check", "own_position", "own_source"])
    tally = collections.Counter(c["check"] for c in checked)
    found = sum(c["own_source"] == "live" for c in checked)
    print(f"ok {tally['ok']}, url changed {tally['url changed']}, competitor dropped {tally['competitor dropped']}. You were found live on {found}: those rows are weak, not missing.")
    print(f"Written: {out / 'gap_verified.csv'} (survivors, facts as of {today}) and {out / 'gap_checks.csv'} (every row checked).")
    return checked


def demo_db(path):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE ranked_keywords(snapshot_date TEXT, domain TEXT, location TEXT, keyword TEXT, keyword_norm TEXT,
                  search_volume INT, rank_group INT, rank_absolute INT, url TEXT, item_type TEXT, last_seen TEXT)""")
    own, a, b, d = "example-shop.test", "competitor-a.test", "competitor-b.test", "competitor-d.test"
    rows = [  # keyword, domain, volume, position
        ("Burr Grinder", b, 900, 3), ("burr  grinder", d, 900, 6),                           # case and spaces: one keyword, missing, 2 competitors
        ("hand grinder for espresso", b, 300, 4), ("hand grinders for espresso", d, 300, 8),  # equal volumes: one group, volume once
        ("gooseneck kettle", b, 500, 2), ("gooseneck kettles", d, 800, 5),                    # different volumes: stays two keywords, each one competitor
        ("espresso tamper", b, 400, 4), ("espresso tamper", a, 400, 7), ("espresso tamper", own, 400, 35),   # weak
        ("milk jug", b, 350, 9), ("milk jug", d, 350, 2), ("milk jug", own, 350, 12),        # 10 behind exactly: shared
        ("coffee scale", b, 700, 2), ("coffee scale", d, 700, 3), ("coffee scale", own, 700, 5),   # shared
        ("drip tray", b, 200, 12), ("drip tray", d, 200, 15), ("drip tray", own, 200, 28),   # competitor outside top ten: shared, not weak
        ("competitor b grinder", b, 2000, 1), ("competitor b grinder", d, 2000, 9),           # brand
        ("oolong tea", a, 600, 2), ("oolong tea", b, 600, 3),                                 # off-topic
        ("pour over stand", a, 150, 2),                                                       # one competitor only
        ("cold brew maker", b, 450, 15), ("cold brew maker", d, 450, 18),                     # nobody in the top ten
        ("descaling powder", b, 120, 3), ("descaling powder", d, 120, 4),                     # Search Console will move this to weak
        ("tiny accessory", b, 20, 3), ("tiny accessory", d, 20, 4),                           # below the floor
        ("grinder burr", a, 5, 25),
    ]
    for k, dom, vol, pos in rows:
        db.execute("INSERT INTO ranked_keywords VALUES('2026-11-01',?,'2840',?,?,?,?,?,?,'organic','2026-10-20')",
                   (dom, k, normalize_keyword(k), vol, pos, pos + 2, f"https://{dom}/{normalize_keyword(k).replace(' ', '-')}/"))
    db.commit(); db.close()


def add_gap_args(g):
    g.add_argument("--db", default="ranked.db"); g.add_argument("--own", required=True)
    g.add_argument("--competitors", nargs="+", required=True, help="core competitors and content benchmarks from episode 36")
    g.add_argument("--snapshot", help="default: the newest snapshot"); g.add_argument("--location", help="default: the one in the exports")
    g.add_argument("--gsc", help="Search Console queries CSV"); g.add_argument("--gsc-min-impressions", type=int, default=10, help="what counts as real impressions (rule of thumb of this kit)")
    g.add_argument("--brands", help="domain,pattern file"); g.add_argument("--topic-include", help="keep only keywords with one of these terms")
    g.add_argument("--topic-exclude", help="drop keywords with one of these terms")
    g.add_argument("--min-volume", type=int, default=10, help="the floor you choose (default 10 is only the measurement floor from episode 19)")
    g.add_argument("--competitor-top", type=int, default=10); g.add_argument("--min-competitors", type=int, default=2)
    g.add_argument("--weak-top", type=int, default=10); g.add_argument("--weak-behind", type=int, default=10)
    g.add_argument("--top", type=int, default=40, help="how many the verify step takes"); g.add_argument("--out-dir", default=".")


def add_verify_args(v):
    v.add_argument("--own", required=True); v.add_argument("--shortlist", default="gap_shortlist.csv"); v.add_argument("--top", type=int, default=40)
    v.add_argument("--language", default="en"); v.add_argument("--live", action="store_true", help="actually call the API, about $0.008 per keyword")
    v.add_argument("--pause", type=float, default=0.2); v.add_argument("--out-dir", default=".")


def cmd_selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="kg-"))
    assert normalize_keyword(" Burr  Grinder, ") == "burr grinder" and normalize_keyword("Men's pour-over") == "mens pour over"
    assert merge_variants({"hand grinder": 300, "hand grinders": 300}) == {"hand grinders": "hand grinder"}
    assert merge_variants({"grinder burr": 90, "burr grinder": 90}) == {"grinder burr": "burr grinder"}   # word order, equal volume
    assert merge_variants({"hand grinder": 300, "hand grinders": 310}) == {} and merge_variants({"a kettle": 0, "a kettles": 0}) == {}
    req = lambda d, host=None, vol=10: json.dumps({"target": d, "filters": [["keyword_data.keyword_info.search_volume", ">=", vol]]
                                                   + (["and", ["ranked_serp_element.serp_item.domain", "in", [host, "www." + host]]] if host else [])})
    assert settings_key(req("a.test", "a.test")) == settings_key(req("b.test", "b.test"))            # --no-subdomains on every export: fine
    assert settings_key(req("a.test", "a.test")) != settings_key(req("b.test"))                      # on one of them: refuse
    assert settings_key(req("a.test")) != settings_key(req("b.test", vol=50))
    demo_db(t / "ranked.db")
    (t / "queries.csv").write_text("Top queries,Clicks,Impressions,CTR,Position\ndescaling powder,0,140,0%,24.4\nhand grinders for espresso,0,3,0%,40\n")
    (t / "brands.csv").write_text("# demo\ncompetitor-b.test,competitor b\ncompetitor-b.test,cb 900*\n")
    (t / "off.txt").write_text("tea\n")
    assert read_brands(t / "brands.csv").search("cb 900x parts") and not read_brands(t / "brands.csv").search("acb 900")
    gp = argparse.ArgumentParser(); add_gap_args(gp)
    base = ["--db", str(t / "ranked.db"), "--own", "example-shop.test", "--competitors", "competitor-b.test", "competitor-d.test", "competitor-a.test",
            "--out-dir", str(t), "--gsc", str(t / "queries.csv"), "--brands", str(t / "brands.csv"), "--topic-exclude", str(t / "off.txt"), "--min-volume", "50"]
    funnel, short = run_gap(gp.parse_args(base))
    with open(t / "keyword_groups.csv", newline="") as f:
        g = {r["keyword"]: r for r in csv.DictReader(f)}
    grp = {k: r["group"] for k, r in g.items()}
    assert grp["burr grinder"] == "missing" and g["burr grinder"]["competitors_ranking"] == "2"
    assert grp["espresso tamper"] == "weak" and g["espresso tamper"]["own_source"] == "export"
    assert grp["milk jug"] == "shared" and grp["coffee scale"] == "shared" and grp["drip tray"] == "shared"
    assert "hand grinders for espresso" not in grp and g["hand grinder for espresso"]["volume"] == "300"   # one group, never 600
    assert g["hand grinder for espresso"]["competitors_ranking"] == "2"
    assert "gooseneck kettle" in grp and "gooseneck kettles" in grp                                         # different volumes stay apart
    assert grp["descaling powder"] == "weak" and g["descaling powder"]["own_source"] == "search console" and g["descaling powder"]["own_position"] in ("24", "24.0")
    assert grp["tiny accessory"] == "missing"
    kws = [r["keyword"] for r in short]
    assert kws == ["burr grinder", "espresso tamper", "hand grinder for espresso", "descaling powder"], kws
    counts = dict(funnel)
    assert counts["rows"] == 30 and counts["unique keywords"] == 15 and counts["with 2+ competitors"] == 4, funnel
    assert counts["unique keywords"] > counts["missing or weak"] > counts["after filters"] > counts["with 2+ competitors"], funnel
    db = sqlite3.connect(t / "ranked.db")
    db.execute("UPDATE ranked_keywords SET location='2826' WHERE domain='competitor-a.test'"); db.commit(); db.close()
    try:
        run_gap(gp.parse_args(base)); raise AssertionError("mixed locations should stop the run")
    except SystemExit:
        pass
    db = sqlite3.connect(t / "ranked.db")
    db.execute("UPDATE ranked_keywords SET location='2840'")
    db.execute("CREATE TABLE export_log(snapshot_date TEXT, domain TEXT, location TEXT, language TEXT, request_json TEXT, total_count INT, rows_stored INT)")
    for dom, lang in (("example-shop.test", "en"), ("competitor-a.test", "de"), ("competitor-b.test", "en"), ("competitor-d.test", "en")):
        db.execute("INSERT INTO export_log VALUES('2026-11-01',?,'2840',?,?,1,1)", (dom, lang, json.dumps({"target": dom, "filters": []})))
    db.commit(); db.close()
    try:
        run_gap(gp.parse_args(base)); raise AssertionError("mixed languages should stop the run")
    except SystemExit:
        pass
    db = sqlite3.connect(t / "ranked.db"); db.execute("UPDATE export_log SET language='en'"); db.commit(); db.close()
    run_gap(gp.parse_args(base))
    calls = []
    def stub(p):
        calls.append(p)
        kw = p["keyword"]
        org = lambda dom, slug, pos: {"type": "organic", "domain": dom, "url": f"https://{dom}/{slug}/", "rank_group": pos}
        items = {"burr grinder": [{"type": "people_also_ask"}, org("competitor-b.test", "burr-grinder", 3), org("example-shop.test", "grinders", 26)],   # finds you
                 "espresso tamper": [org("competitor-b.test", "tampers-new", 5)],                                                                          # url changed
                 "hand grinder for espresso": [org("big-marketplace.test", "x", 1)],                                                                       # gone
                 "descaling powder": [org("www.competitor-b.test", "descaling-powder", 2), org("competitor-d.test", "descaling-powder", 4)]}[kw]            # same page, www
        return {"tasks": [{"status_code": 20000, "result": [{"items": items}]}]}
    vp = argparse.ArgumentParser(); add_verify_args(vp)
    vbase = ["--own", "example-shop.test", "--shortlist", str(t / "gap_shortlist.csv"), "--out-dir", str(t), "--pause", "0"]
    assert run_verify(vp.parse_args(vbase), stub) == [] and not calls                   # dry run by default
    res = {r["keyword"]: r for r in run_verify(vp.parse_args(vbase + ["--live"]), stub)}
    assert len(calls) == 4 and calls[0]["depth"] == 30 and calls[0]["location_code"] == 2840 and calls[0]["resolve_goto_urls"] is True and calls[0]["resolve_poisoned_results"] is True
    assert res["burr grinder"]["check"] == "ok" and res["burr grinder"]["group"] == "weak" and res["burr grinder"]["own_position"] == 26
    assert res["espresso tamper"]["check"] == "url changed" and res["espresso tamper"]["competitor_url"].endswith("tampers-new/")
    assert res["hand grinder for espresso"]["check"] == "competitor dropped"
    assert res["descaling powder"]["check"] == "ok" and res["descaling powder"]["competitors_ranking"] == 2
    assert len(list((t / "cache" / "serp_live").glob("*.json"))) == 4                   # raw responses kept
    calls.clear(); run_verify(vp.parse_args(vbase + ["--live"]), stub); assert not calls  # same day: nothing paid twice
    with open(t / "gap_verified.csv", newline="") as f:
        v = list(csv.DictReader(f))
    assert {"keyword", "group", "competitors_ranking", "best_competitor_position", "competitor_url", "volume", "verified_date"} <= set(v[0]) and len(v) == 3
    assert round(40 * COST_PER_SERP, 2) == 0.32
    print("\nselftest OK: normalize, variants merged only on equal volume and never summed, missing / weak / shared at the exact rule, Search Console join, "
          "brand + topic + floor + top-ten filters, 2+ competitors, funnel, mixed location and language guards, dry run, live check (ok, url changed, dropped, found you), cache.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    add_gap_args(sub.add_parser("gap"))
    add_verify_args(sub.add_parser("verify"))
    a = ap.parse_args()
    if a.cmd == "selftest":
        cmd_selftest()
    elif a.cmd == "gap":
        run_gap(a)
    else:
        run_verify(a)


if __name__ == "__main__":
    main()
