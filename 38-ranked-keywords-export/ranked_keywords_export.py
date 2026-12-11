#!/usr/bin/env python3
"""ranked_keywords_export.py - export what your competitors rank for, filtered, cached and stored in SQLite.

From "AI SEO In Detail", Episode 38: Ranked Keywords Export: What Your Competitors Rank For
(youtube.com/@AISEOInDetail).

COST (read this first): DataForSEO Labs charges per request plus per row. At the time the episode was made that was
roughly $0.012 per request + $0.00012 per row (check the current price list). Four competitors at 5 000 rows each:
20 000 rows over 20 requests = about $2.64. A probe (the same call with limit 10) is about one cent per domain.
The default is an ESTIMATE ONLY: it prints the requests and the cost and calls nothing. Add --live to spend money.
`load` and `report` work on files you already have and cost nothing.

What it does: pulls the ranked keywords for your own domain and each competitor, with the filters applied on
DataForSEO's side before you pay for rows (rank group 30 or better, volume at least 10, organic only, by default).
Pages through with an offset, one request per 1 000 rows. Writes every raw response to cache/raw_json/ BEFORE parsing,
one file per request, named by domain, location, date and offset, and never pays twice for a file it already has.
Then fills one SQLite table, ranked_keywords, one row per domain and keyword, with the snapshot date on every row.

Credentials (environment variables only, nothing secret in this file):
  export DATAFORSEO_LOGIN="your-api-login"
  export DATAFORSEO_PASSWORD="your-api-password"

Examples:
  python3 ranked_keywords_export.py selftest                       # offline, stub API, no key needed
  python3 ranked_keywords_export.py export --own example-shop.test \\
      --competitors competitor-b.test competitor-d.test competitor-a.test big-marketplace.test   # estimate, $0
  python3 ranked_keywords_export.py export --own ... --competitors ... --probe --live             # about 1 cent per domain
  python3 ranked_keywords_export.py export --own ... --competitors ... --live                     # the full pull
  python3 ranked_keywords_export.py load                           # rebuild the table from the cache, $0
  python3 ranked_keywords_export.py report                         # rows and staleness per domain, $0

Requires: Python 3.9+, standard library only.
"""
import argparse, base64, datetime as dt, json, math, os, pathlib, re, sqlite3, sys, tempfile, unicodedata
import urllib.error, urllib.parse, urllib.request

sys.dont_write_bytecode = True
ENDPOINT = "https://api.dataforseo.com/v3/dataforseo_labs/google/ranked_keywords/live"
PRICE_PER_REQUEST = 0.012    # episode 38, check the current price list
PRICE_PER_ROW = 0.00012      # episode 38, check the current price list
ROWS_PER_REQUEST = 1000      # episode 38: up to a thousand per request
PROBE_ROWS = 10

SCHEMA = """
CREATE TABLE IF NOT EXISTS ranked_keywords (
    snapshot_date TEXT NOT NULL, domain TEXT NOT NULL, location TEXT NOT NULL, keyword TEXT NOT NULL,
    keyword_norm TEXT NOT NULL, search_volume INTEGER, rank_group INTEGER, rank_absolute INTEGER,
    url TEXT, item_type TEXT, last_seen TEXT,
    PRIMARY KEY (snapshot_date, domain, location, keyword));
CREATE INDEX IF NOT EXISTS idx_ranked_norm ON ranked_keywords (keyword_norm);
CREATE INDEX IF NOT EXISTS idx_ranked_domain ON ranked_keywords (domain, snapshot_date);
CREATE TABLE IF NOT EXISTS export_log (
    snapshot_date TEXT NOT NULL, domain TEXT NOT NULL, location TEXT NOT NULL, language TEXT NOT NULL,
    request_json TEXT NOT NULL, total_count INTEGER, rows_stored INTEGER,
    PRIMARY KEY (snapshot_date, domain, location));
"""
COLUMNS = ["snapshot_date", "domain", "location", "keyword", "keyword_norm", "search_volume",
           "rank_group", "rank_absolute", "url", "item_type", "last_seen"]


def normalize_keyword(text):
    """Lowercase, trimmed, single spaces, punctuation stripped. Same function as in the episode 39 kit."""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = re.sub(r"['’`]", "", t)                 # men's -> mens
    t = re.sub(r"[^\w\s]|_", " ", t)                 # pour-over -> pour over, keeps letters of any alphabet
    return re.sub(r"\s+", " ", t).strip()


def clean_target(raw):
    """Bare domain for a domain. A URL or folder (it has a path) is kept whole, with the scheme, as a page target.
    Returns (target to send, domain to store)."""
    raw = raw.strip()
    parts = urllib.parse.urlsplit(raw if "//" in raw else "//" + raw)
    host = (parts.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    if not host or "." not in host:
        sys.exit(f"Not a domain: {raw!r}")
    path = parts.path.rstrip("/")
    if path:
        return f"{parts.scheme or 'https'}://{parts.hostname}{parts.path}", host
    return host, host


def exact_host(target):
    """'https://www.shop.test/x/' -> 'shop.test'"""
    host = target.split("//")[-1].split("/")[0].lower()
    return host[4:] if host.startswith("www.") else host


def build_filters(max_rank, min_volume, item_type, path_like=None, host=None):
    f = [["ranked_serp_element.serp_item.rank_group", "<=", max_rank], "and",
         ["keyword_data.keyword_info.search_volume", ">=", min_volume], "and",
         ["ranked_serp_element.serp_item.type", "=", item_type]]
    if path_like:
        f += ["and", ["ranked_serp_element.serp_item.relative_url", "like", path_like]]
    if host:                                                           # the API has no subdomain switch here: filter on the host
        f += ["and", ["ranked_serp_element.serp_item.domain", "in", [host, "www." + host]]]
    return f


def build_payload(target, a, limit, offset):
    p = {"target": target, "location_code": a.location_code, "language_code": a.language, "limit": limit, "offset": offset,
         "filters": build_filters(a.max_rank, a.min_volume, a.item_type, a.path_like,
                                   exact_host(target) if a.no_subdomains else None),
         "order_by": ["keyword_data.keyword_info.search_volume,desc"]}
    return p


def estimate(n_domains, rows_per_domain, page=ROWS_PER_REQUEST):
    """Upper estimate: every domain reaches its row cap."""
    requests = n_domains * max(1, math.ceil(rows_per_domain / page))
    rows = n_domains * rows_per_domain
    return requests, rows, requests * PRICE_PER_REQUEST + rows * PRICE_PER_ROW


def post_api(payload):
    """The only function that spends money."""
    login, pw = os.environ.get("DATAFORSEO_LOGIN"), os.environ.get("DATAFORSEO_PASSWORD")
    if not login or not pw:
        sys.exit("Missing credentials: set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD as environment variables.")
    req = urllib.request.Request(ENDPOINT, data=json.dumps([payload]).encode(), headers={
        "Authorization": "Basic " + base64.b64encode(f"{login}:{pw}".encode()).decode(),
        "Content-Type": "application/json", "User-Agent": "ranked-keywords-export/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"API request failed: HTTP {e.code}. Nothing was cached for this page.")


def task_of(resp):
    """Returns (ok, message, result dict). A request can succeed while the task fails: check the task."""
    task = (resp.get("tasks") or [{}])[0]
    if task.get("status_code") != 20000:
        return False, f"{task.get('status_code')} {task.get('status_message')}", {}
    return True, "", (task.get("result") or [{}])[0] or {}


def safe_name(s):
    return re.sub(r"[^a-z0-9.]+", "-", s.lower()).strip("-")


def cache_path(cache, domain_or_target, location, date, offset, probe=False):
    return pathlib.Path(cache) / f"{safe_name(domain_or_target)}_{location}_{date}_{'probe' if probe else offset}.json"


def request_key(payload):
    return {k: v for k, v in payload.items() if k not in ("limit", "offset")}


def fetch_page(payload, path, meta, post=None):
    """Cached file if we have a good one for the same request, otherwise one paid call.
    The raw response is written before anything reads it. Returns (response, paid?)."""
    post = post or post_api
    side = path.with_suffix(".request.json")
    if path.exists() and side.exists():
        old = json.loads(side.read_text(encoding="utf-8"))
        if old["request"] != request_key(payload):
            sys.exit(f"{path.name} was pulled today with other settings. Delete it or use --snapshot-date, so two settings do not mix.")
        resp = json.loads(path.read_text(encoding="utf-8"))
        ok, _, result = task_of(resp)
        n, cached_limit = len(result.get("items") or []), old.get("limit")
        cut_short = cached_limit and n >= cached_limit and payload["limit"] > cached_limit   # you raised the row cap
        if ok and not cut_short:
            return resp, False
    path.parent.mkdir(parents=True, exist_ok=True)
    resp = post(payload)
    if path.exists() and not task_of(resp)[0]:
        path.with_suffix(".failed.txt").write_text(json.dumps(resp), encoding="utf-8")
        return resp, True                                              # keep the rows you already paid for
    path.write_text(json.dumps(resp), encoding="utf-8")                # raw, BEFORE parsing
    side.write_text(json.dumps(dict(meta, request=request_key(payload), limit=payload["limit"])), encoding="utf-8")
    return resp, True


def parse_items(resp, snapshot, domain, location):
    """One tuple per item, in COLUMNS order. Field paths: see the README for which ones are confirmed."""
    out = []
    for it in (task_of(resp)[2].get("items") or []):
        kd = it.get("keyword_data") or {}
        info = kd.get("keyword_info") or {}
        el = it.get("ranked_serp_element") or {}
        si = el.get("serp_item") or {}
        kw = kd.get("keyword")
        if not kw:
            continue
        seen = el.get("last_updated_time") or si.get("last_updated_time") or info.get("last_updated_time") or ""
        out.append((snapshot, domain, location, kw, normalize_keyword(kw), info.get("search_volume"), si.get("rank_group"),
                    si.get("rank_absolute"), si.get("url"), si.get("type"), str(seen)[:10] or None))
    return out


def open_db(path):
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    return db


def load_cache(cache, db_path):
    """Parse every cached response into the table. Free, and safe to run again: one row per domain and keyword,
    and when a keyword appears twice the best rank group wins."""
    db = open_db(db_path)
    done, log = 0, {}
    for side in sorted(pathlib.Path(cache).glob("*.request.json")):
        if side.name.endswith("_probe.request.json"):
            continue                                                   # a probe is a test, not a dataset
        meta = json.loads(side.read_text(encoding="utf-8"))
        raw = side.with_name(side.name.replace(".request.json", ".json"))
        if not raw.exists():
            continue
        resp = json.loads(raw.read_text(encoding="utf-8"))
        ok, msg, result = task_of(resp)
        if not ok:
            print(f"Skipped {raw.name}: task failed ({msg}).")
            continue
        rows = parse_items(resp, meta["snapshot_date"], meta["domain"], meta["location"])
        db.executemany(f"""INSERT INTO ranked_keywords({','.join(COLUMNS)}) VALUES({','.join('?' * len(COLUMNS))})
            ON CONFLICT(snapshot_date, domain, location, keyword) DO UPDATE SET
              search_volume=excluded.search_volume, rank_group=excluded.rank_group, rank_absolute=excluded.rank_absolute,
              url=excluded.url, item_type=excluded.item_type, last_seen=excluded.last_seen
            WHERE excluded.rank_group < ranked_keywords.rank_group""", rows)
        key = (meta["snapshot_date"], meta["domain"], meta["location"])
        log[key] = (meta["language"], json.dumps(meta["request"], sort_keys=True), result.get("total_count"))
        done += 1
    for (snap, domain, loc), (lang, req, total) in log.items():
        n = db.execute("SELECT COUNT(*) FROM ranked_keywords WHERE snapshot_date=? AND domain=? AND location=?", (snap, domain, loc)).fetchone()[0]
        db.execute("INSERT OR REPLACE INTO export_log VALUES(?,?,?,?,?,?,?)", (snap, domain, loc, lang, req, total, n))
    db.commit()
    return done, db


def show_sample(resp):
    for r in parse_items(resp, "", "", "")[:5]:
        print(f"     {r[3]:<42} vol {str(r[5]):>7}  group {str(r[6]):>3}  absolute {str(r[7]):>3}  seen {r[10]}  {r[8]}")


def cmd_export(a, post=None):
    targets = [clean_target(t) for t in ([a.own] if a.own else []) + a.competitors]
    if not a.own and not a.no_own:
        sys.exit("Add --own <your domain>: compare both sides from the same source, or differences in the data look like gaps. "
                 "(--no-own skips it.)")
    if len({d for _, d in targets}) != len(targets):
        sys.exit("The same domain is listed twice.")
    rows_each = PROBE_ROWS if a.probe else a.max_rows_per_domain
    n_req, n_rows, cost = estimate(len(targets), rows_each, PROBE_ROWS if a.probe else ROWS_PER_REQUEST)
    snapshot = a.snapshot_date or dt.date.today().isoformat()
    location = str(a.location_code)
    print(f"Plan: {len(targets)} domains, {'probe, limit ' + str(PROBE_ROWS) if a.probe else f'up to {rows_each} rows each'}, "
          f"location {location}, language {a.language}.")
    print(f"Filters: rank group <= {a.max_rank}, volume >= {a.min_volume}, type = {a.item_type}"
          + (f", url like {a.path_like}" if a.path_like else "") + ". Order: volume, highest first.")
    print(f"Estimate (upper bound, every domain reaches its cap): {n_req} requests + {n_rows} rows = about ${cost:.2f}. "
          f"Prices are from episode 38, check the current list.")
    if not a.live:
        print("ESTIMATE ONLY: nothing sent, $0. Next: --probe --live, then --live.")
        return
    if cost > a.max_cost:
        sys.exit(f"Estimate ${cost:.2f} is over --max-cost ${a.max_cost:.2f}. Lower --max-rows-per-domain or raise --max-cost.")
    cache = pathlib.Path(a.out_dir) / "cache" / "raw_json"
    paid = reused = spent_rows = 0
    for target, domain in targets:
        meta = {"snapshot_date": snapshot, "domain": domain, "location": location, "language": a.language}
        offset = 0
        while True:
            limit = PROBE_ROWS if a.probe else min(ROWS_PER_REQUEST, a.max_rows_per_domain - offset)
            payload = build_payload(target, a, limit, offset)
            resp, was_paid = fetch_page(payload, cache_path(cache, target, location, snapshot, offset, a.probe), meta, post)
            ok, msg, result = task_of(resp)
            if not ok:
                sys.exit(f"{domain}: task failed at offset {offset}: {msg}. Pages before it are cached.")
            n = len(result.get("items") or [])
            paid += was_paid; reused += not was_paid; spent_rows += n if was_paid else 0
            total = result.get("total_count")
            if a.probe:
                print(f"  {domain}: {total} rows match the filters. First rows:")
                show_sample(resp)
                if total is not None:
                    full = min(total, a.max_rows_per_domain)
                    _, _, c = estimate(1, full)
                    print(f"     full pull at your cap: {full} rows = about ${c:.2f}")
                break
            offset += n
            if n < limit or offset >= a.max_rows_per_domain or (total is not None and offset >= total):
                if total is not None and total > a.max_rows_per_domain:
                    print(f"  {domain}: {total} rows match, you stored the top {offset} by volume (raise --max-rows-per-domain for more).")
                break
    actual = paid * PRICE_PER_REQUEST + spent_rows * PRICE_PER_ROW
    print(f"Done: {paid} paid requests, {spent_rows} rows paid for, {reused} pages reused from the cache, about ${actual:.2f}.")
    if a.probe:
        print("Probe rows are not stored in the table. Check location, spelling and filters, then run without --probe.")
        return
    n, db = load_cache(cache, pathlib.Path(a.out_dir) / a.db)
    report(db, a.stale_days, snapshot)
    db.close()


def report(db, stale_days, snapshot=None):
    today = dt.date.today()
    snap = snapshot or db.execute("SELECT MAX(snapshot_date) FROM ranked_keywords").fetchone()[0]
    if not snap:
        print("No rows yet.")
        return []
    print(f"\nSnapshot {snap}. A row means 'was seen ranking here', not 'ranks here now'.")
    print(f"{'domain':<28}{'rows':>8}{'oldest seen':>13}{'newest seen':>13}  older than {stale_days} days")
    out = []
    for domain, n, old, new in db.execute("""SELECT domain, COUNT(*), MIN(last_seen), MAX(last_seen) FROM ranked_keywords
                                             WHERE snapshot_date=? GROUP BY domain ORDER BY domain""", (snap,)).fetchall():
        cut = (today - dt.timedelta(days=stale_days)).isoformat()
        stale = db.execute("SELECT COUNT(*) FROM ranked_keywords WHERE snapshot_date=? AND domain=? AND last_seen<?", (snap, domain, cut)).fetchone()[0]
        print(f"{domain:<28}{n:>8}{str(old):>13}{str(new):>13}  {stale} ({stale / n:.0%})")
        out.append((domain, n, stale))
    print("\nDomain change check: open the top URL per domain and confirm it serves from that domain, without a redirect elsewhere.")
    for domain, url in db.execute("""SELECT domain, url FROM ranked_keywords r WHERE snapshot_date=?1 AND rank_group =
                                     (SELECT MIN(rank_group) FROM ranked_keywords WHERE snapshot_date=?1 AND domain=r.domain)
                                     GROUP BY domain""", (snap,)).fetchall():
        print(f"  {domain}: {url}")
    return out


def stub_api(pages):
    """Stub: answers like the API with `pages` rows matching. Counts its calls."""
    calls = []
    def post(p):
        calls.append(p)
        rows = list(range(pages))[p["offset"]:p["offset"] + p["limit"]]
        items = [{"keyword_data": {"keyword": f"Burr  Grinder Model {i}", "keyword_info": {"search_volume": 5000 - i}},
                  "ranked_serp_element": {"last_updated_time": "2026-01-15 08:00:00 +00:00" if i % 2 else f"{dt.date.today()} 08:00:00 +00:00",
                                          "serp_item": {"type": "organic", "rank_group": 3 + i % 20, "rank_absolute": 7 + i % 20,
                                                        "url": f"https://{p['target']}/grinder/{i}/"}}} for i in rows]
        return {"status_code": 20000, "tasks": [{"status_code": 20000, "status_message": "Ok.", "cost": 0.01,
                                                 "result": [{"total_count": pages, "items_count": len(items), "items": items}]}]}
    post.calls = calls
    return post


def cmd_selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="rk-"))
    assert normalize_keyword("  Burr   Grinder ") == "burr grinder" and normalize_keyword("Men's pour-over, kit!") == "mens pour over kit"
    assert normalize_keyword(normalize_keyword("Burr-Grinder?")) == "burr grinder"
    assert clean_target("https://www.competitor-a.test/") == ("competitor-a.test", "competitor-a.test")
    assert clean_target("https://competitor-a.test/grinders/") == ("https://competitor-a.test/grinders/", "competitor-a.test")
    r, n, c = estimate(4, 5000)                                         # the episode's example
    assert (r, n) == (20, 20000) and round(c, 2) == 2.64, (r, n, c)
    assert round(estimate(1, 10, 10)[2], 3) == 0.013                    # a probe, about one cent
    p = argparse.ArgumentParser(); add_export_args(p)
    args = lambda *x: p.parse_args(["--out-dir", str(t), *x])
    pay = build_payload("competitor-b.test", args("--own", "x.test"), 1000, 2000)
    assert pay["offset"] == 2000 and pay["filters"][0][1:] == ["<=", 30] and pay["filters"][2][1:] == [">=", 10] and pay["filters"][4][2] == "organic"
    assert pay["order_by"] == ["keyword_data.keyword_info.search_volume,desc"] and "shop.test" not in json.dumps(pay["filters"])
    for tgt in ("a.test", "https://www.a.test/x/"):
        assert build_payload(tgt, args("--no-subdomains"), 10, 0)["filters"][-1] == \
            ["ranked_serp_element.serp_item.domain", "in", ["a.test", "www.a.test"]]
    assert len(build_payload("a.test", args("--path-like", "/grinders/%"), 10, 0)["filters"]) == 7
    base = ["--own", "example-shop.test", "--competitors", "competitor-b.test"]
    stub = stub_api(2500)
    cmd_export(args(*base), stub)                                       # default: no call at all
    assert not stub.calls
    cmd_export(args(*base, "--probe", "--live"), stub)
    assert len(stub.calls) == 2 and all(c["limit"] == 10 for c in stub.calls)
    assert not pathlib.Path(t, "ranked.db").exists()                    # probe rows are not a dataset
    stub.calls.clear()
    cmd_export(args(*base, "--live"), stub)
    assert [c["offset"] for c in stub.calls] == [0, 1000, 2000] * 2     # one request per 1 000 rows
    db = sqlite3.connect(t / "ranked.db")
    assert [r[1] for r in db.execute("PRAGMA table_info(ranked_keywords)")] == COLUMNS
    assert db.execute("SELECT COUNT(*) FROM ranked_keywords WHERE domain='competitor-b.test'").fetchone()[0] == 2500
    row = dict(zip(COLUMNS, db.execute("SELECT * FROM ranked_keywords WHERE keyword='Burr  Grinder Model 1' AND domain='competitor-b.test'").fetchone()))
    assert row["keyword_norm"] == "burr grinder model 1" and row["rank_group"] == 4 and row["rank_absolute"] == 8
    assert row["last_seen"] == "2026-01-15" and row["item_type"] == "organic" and row["location"] == "2840"
    assert db.execute("SELECT language FROM export_log WHERE domain='example-shop.test'").fetchone()[0] == "en"
    assert report(db, 90)[0][2] == 1250                                 # half the stub rows are old
    db.close()
    raw = sorted((t / "cache" / "raw_json").glob("competitor-b.test_2840_*_1000.json"))
    assert len(raw) == 1                                                # one file per request, named by domain, location, date, offset
    stub.calls.clear()
    cmd_export(args(*base, "--live"), stub)                             # same day, same call: nothing paid twice
    assert not stub.calls
    assert load_cache(t / "cache" / "raw_json", t / "ranked.db")[0] == 6
    assert sqlite3.connect(t / "ranked.db").execute("SELECT COUNT(*) FROM ranked_keywords").fetchone()[0] == 5000   # idempotent
    db = open_db(t / "best.db")                                         # same keyword twice: best position wins, no second row
    (t / "c2").mkdir()
    for off, grp in ((0, 9), (1000, 4)):
        path = t / "c2" / f"a.test_2840_2026-01-01_{off}.json"
        path.write_text(json.dumps({"tasks": [{"status_code": 20000, "result": [{"items": [
            {"keyword_data": {"keyword": "kettle", "keyword_info": {"search_volume": 90}},
             "ranked_serp_element": {"serp_item": {"rank_group": grp, "url": "u", "type": "organic"}}}]}]}]}))
        path.with_suffix(".request.json").write_text(json.dumps({"snapshot_date": "2026-01-01", "domain": "a.test", "location": "2840", "language": "en", "request": {}}))
    db.close()
    db = load_cache(t / "c2", t / "best.db")[1]
    assert db.execute("SELECT COUNT(*), MIN(rank_group) FROM ranked_keywords").fetchone() == (1, 4)
    def fails(*_):
        raise AssertionError("should not be reached")
    def bad(p):
        return {"tasks": [{"status_code": 40501, "status_message": "Invalid Field."}]}
    for argv, post in ((args("--competitors", "a.test", "--live", "--snapshot-date", "2026-01-02"), fails),     # own domain is required
                       (args(*base, "--live", "--snapshot-date", "2026-01-03"), bad),                           # failed task stops the run
                       (args(*base, "--live", "--max-rows-per-domain", "100000", "--snapshot-date", "2026-01-04"), fails),   # over --max-cost
                       (args(*base, "--live", "--min-volume", "50"), fails)):                                   # settings changed the same day
        try:
            cmd_export(argv, post); raise AssertionError("should exit")
        except SystemExit:
            pass
    assert not list((t / "cache" / "raw_json").glob("*2026-01-02*")) and not list((t / "cache" / "raw_json").glob("*2026-01-04*"))
    keep = os.environ.pop("DATAFORSEO_LOGIN", None)
    try:
        post_api({}); raise AssertionError("should exit")
    except SystemExit:
        pass
    if keep:
        os.environ["DATAFORSEO_LOGIN"] = keep
    sql = pathlib.Path(__file__).with_name("ranked_keywords_schema.sql")
    if sql.exists():
        d = sqlite3.connect(":memory:"); d.executescript(sql.read_text(encoding="utf-8"))
        assert [r[1] for r in d.execute("PRAGMA table_info(ranked_keywords)")] == COLUMNS
    print("\nselftest OK: normalize, target cleaning, the $2.64 estimate, filters + paging, no call without --live, probe, raw cache first, "
          "no double payment, schema, best-position dedupe, staleness, failed task, cost cap, settings guard, missing credentials.")


def add_export_args(p):
    p.add_argument("--own", help="your domain; pulled with the same settings as the competitors")
    p.add_argument("--no-own", action="store_true", help="skip your own domain (not recommended)")
    p.add_argument("--competitors", nargs="*", default=[], help="bare domains, or a full URL/folder when only one section competes")
    p.add_argument("--location-code", type=int, default=2840, help="DataForSEO location code (default 2840 = United States)")
    p.add_argument("--language", default="en")
    p.add_argument("--max-rank", type=int, default=30, help="rank group this good or better (episode: 30)")
    p.add_argument("--min-volume", type=int, default=10, help="monthly volume floor (episode: 10)")
    p.add_argument("--item-type", default="organic", help="result type (episode: organic only, for the first pass)")
    p.add_argument("--path-like", help="only URLs matching this, e.g. /grinders/%% (see README)")
    p.add_argument("--no-subdomains", action="store_true", help="only the host itself and its www version; decide this up front")
    p.add_argument("--max-rows-per-domain", type=int, default=5000, help="row cap per domain (default from the episode's example)")
    p.add_argument("--max-cost", type=float, default=5.0, help="refuse a run estimated above this, in USD (rule of thumb of this kit)")
    p.add_argument("--probe", action="store_true", help="same call with limit 10: checks location, spelling, filters")
    p.add_argument("--live", action="store_true", help="actually call the API; without it nothing is sent")
    p.add_argument("--snapshot-date", help="default today")
    p.add_argument("--stale-days", type=int, default=90, help="report rows last seen before this (rule of thumb of this kit)")
    p.add_argument("--db", default="ranked.db"); p.add_argument("--out-dir", default=".")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    add_export_args(sub.add_parser("export"))
    for name in ("load", "report"):
        s = sub.add_parser(name)
        s.add_argument("--db", default="ranked.db"); s.add_argument("--out-dir", default=".")
        s.add_argument("--stale-days", type=int, default=90)
    a = ap.parse_args()
    if a.cmd == "selftest":
        cmd_selftest()
    elif a.cmd == "export":
        cmd_export(a)
    else:
        db_path = pathlib.Path(a.out_dir) / a.db
        if a.cmd == "load":
            n, db = load_cache(pathlib.Path(a.out_dir) / "cache" / "raw_json", db_path)
            print(f"Loaded {n} cached responses into {db_path}. No API call, $0.")
        else:
            db = open_db(db_path)
        report(db, a.stale_days)
        db.close()


if __name__ == "__main__":
    main()
