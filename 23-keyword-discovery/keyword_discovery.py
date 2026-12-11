#!/usr/bin/env python3
"""keyword_discovery.py - build a clean master keyword list from three DataForSEO Labs endpoints.

From "AI SEO In Detail", Episode 23: Keyword Ideas and Related Terms With the DataForSEO API
(youtube.com/@AISEOInDetail).

COST (read this first): DataForSEO Labs costs about $0.012 per task + $0.00012 per row returned. 1 000 rows is about
$0.13; 10 tasks of 1 000 rows is about $1.32. Google Ads volumes (the optional last step) cost about $0.09 per task of
up to 1 000 keywords. Check these against the current price list. The default is a DRY RUN: it prints every planned
call and the estimate and sends nothing. Add --live to spend money. --max-usd (default 1.00) stops a run whose estimate
is higher. A response already in cache/ is reused for $0, so you never pay twice. merge is always free: it only reads
the cache. selftest is offline.

Credentials (environment variables only - nothing secret in this file):
  export DATAFORSEO_LOGIN="your-api-login"
  export DATAFORSEO_PASSWORD="your-api-password"

The three endpoints:
  suggestions  phrases that contain your seed: depth on one phrase. One task per seed.
  related      follows the related searches on the results page: other wordings. One task per seed. --depth sets levels.
  ideas        works from categories, several seeds in ONE task: adjacent topics, and the most drift.

The steps:
  probe     one small call per seed (default limit 20), prints the first rows. Raise the limit only for seeds that
            return what you expected.
  pull      the real calls. A limit on every call (--limit is required). Raw JSON goes to cache/ BEFORE parsing.
  merge     normalises (lowercase, trim, collapse spaces), deduplicates, and records every endpoint and seed that found a
            keyword. Singular and plural are NOT merged (they can be different keywords; validate them, episode 20).
            Flags drift with a status column: off-topic (--negative file), brand (--brands file), otherwise keep. Rows are
            flagged, never deleted. Writes SQLite (discovery.db) and master_list.csv, sorted by volume for the manual scan.
  volumes   optional: Google Ads volumes for the rows with status keep, after the merge, 1 000 keywords per task. Then the
            whole list uses that one source; a row with no Google Ads answer gets an empty volume, never a Labs number.

There is deliberately no "volume greater than zero" option. Zero means below the measurement floor, not no demand
(episode 19). Filter on relevance, not on volume.

Examples:
  python3 keyword_discovery.py selftest                                    # offline, stub API, no key needed
  python3 keyword_discovery.py probe --seeds seeds.txt                     # dry run, $0
  python3 keyword_discovery.py probe --seeds seeds.txt --live              # about $0.014 per seed
  python3 keyword_discovery.py pull --seeds seeds.txt --endpoints suggestions,related --limit 500         # dry run, $0
  python3 keyword_discovery.py pull --seeds seeds.txt --endpoints suggestions,related --limit 500 --live
  python3 keyword_discovery.py merge --negative negative.txt --brands brands.txt
  python3 keyword_discovery.py volumes                                     # dry run, $0
  python3 keyword_discovery.py volumes --live

Requires: Python 3.9+, standard library only.
"""
import argparse, base64, csv, hashlib, json, os, pathlib, re, sqlite3, sys, tempfile, time, urllib.request

sys.dont_write_bytecode = True
API = "https://api.dataforseo.com"
ENDPOINTS = {"suggestions": "/v3/dataforseo_labs/google/keyword_suggestions/live",
             "related": "/v3/dataforseo_labs/google/related_keywords/live",
             "ideas": "/v3/dataforseo_labs/google/keyword_ideas/live"}
ADS_PATH = "/v3/keywords_data/google_ads/search_volume/live"
COST_TASK, COST_ROW, COST_ADS_TASK = 0.012, 0.00012, 0.09
MAX_LIMIT, ADS_BATCH = 1000, 1000
MAX_FILTERS = 8      # rule of thumb of this kit, see the README: longer word lists belong in --negative at the merge step
PAUSE = 6            # seconds between paid calls: about 10 a minute
COLS = ["keyword", "normalized", "source_endpoint", "seed", "n_endpoints", "n_seeds", "volume", "volume_source", "labs_volume",
        "ads_volume", "keyword_difficulty", "status", "status_reason"]


def norm(k):
    return re.sub(r"\s+", " ", (k or "").strip().lower())


def read_list(path):
    if not path:
        return []
    out = []
    for line in pathlib.Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = line.split("#")[0].strip()
        if line and line.lower() not in [x.lower() for x in out]:
            out.append(line)
    return out


def estimate(n_tasks, limit):
    return n_tasks * COST_TASK + n_tasks * limit * COST_ROW


def build_filters(endpoint, exclude, min_words):
    prefix = "keyword_data." if endpoint == "related" else ""
    parts = [[prefix + "keyword", "not_like", f"%{w}%"] for w in exclude]
    if min_words:
        parts.append([prefix + "keyword_properties.words_count", ">=", min_words])
    if not parts:
        return None
    if len(parts) > MAX_FILTERS:
        sys.exit(f"{len(parts)} filter conditions is too many (this kit stops at {MAX_FILTERS}). Put the rest in --negative at the merge step.")
    joined = []
    for i, p in enumerate(parts):
        joined += [p] if i == 0 else ["and", p]
    return joined


def endpoint_list(text):
    """'suggestions, related' -> ['suggestions', 'related']. A typo stops here, before anything is paid."""
    names = [n.strip().lower() for n in text.split(",") if n.strip()]
    bad = [n for n in names if n not in ("suggestions", "related", "ideas")]
    if bad or not names:
        sys.exit(f"Unknown endpoint: {', '.join(bad) or '(none)'}. Use suggestions, related and/or ideas.")
    return names


def build_tasks(endpoints, seeds, limit, depth, location_code, language, exclude=(), min_words=0):
    tasks = []
    base = {"location_code": location_code, "language_code": language, "limit": limit}
    for ep in endpoints:
        f = build_filters(ep, exclude, min_words)
        extra = {"filters": f} if f else {}
        if ep == "ideas":
            tasks.append({"endpoint": ep, "seeds": list(seeds), "body": {**base, "keywords": list(seeds), **extra}})
            continue
        for s in seeds:
            body = {**base, "keyword": s, **extra}
            if ep == "suggestions":
                body["include_seed_keyword"] = True
            if ep == "related":
                body["depth"] = depth
            tasks.append({"endpoint": ep, "seeds": [s], "body": body})
    return tasks


def cache_file(cache, name, body):
    h = hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
    return pathlib.Path(cache) / f"{name}_{h}.json"


def call_api(path, task_body):
    login, pw = os.environ.get("DATAFORSEO_LOGIN"), os.environ.get("DATAFORSEO_PASSWORD")
    if not login or not pw:
        sys.exit("Missing credentials: set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD as environment variables.")
    req = urllib.request.Request(API + path, data=json.dumps([task_body]).encode(), headers={   # one task per call
        "Authorization": "Basic " + base64.b64encode(f"{login}:{pw}".encode()).decode(),
        "Content-Type": "application/json", "User-Agent": "keyword-discovery-script/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def task_error(resp):
    t = (resp.get("tasks") or [{}])[0]
    if t.get("status_code") not in (None, 20000):
        return f"{t.get('status_code')} {t.get('status_message')}"
    return None


def run_tasks(tasks, limit, a):
    """prints the plan and the cost, then (only with --live) calls the API. returns the number of paid calls."""
    new = [t for t in tasks if not cache_file(a.cache, t["endpoint"], t["body"]).exists()]
    for t in tasks:
        state = "new" if t in new else "cached, $0"
        print(f"  {t['endpoint']:<12} {', '.join(t['seeds'])[:60]:<60} limit {limit}  [{state}]")
    est = estimate(len(new), limit)
    print(f"{len(tasks)} calls, {len(new)} new. Highest possible cost about ${est:.2f} "
          f"({len(new)} x $0.012 + {len(new) * limit} rows x $0.00012).")
    if est > a.max_usd:
        sys.exit(f"Stopped: the estimate is over --max-usd {a.max_usd:.2f}. Lower the limit or raise --max-usd on purpose.")
    if not a.live:
        print("DRY RUN: nothing sent. Add --live to run it.")
        return 0
    spent = 0.0
    for i, t in enumerate(new):
        if i:
            time.sleep(PAUSE)
        resp = call_api(ENDPOINTS[t["endpoint"]], t["body"])
        f = cache_file(a.cache, t["endpoint"], t["body"]); f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"endpoint": t["endpoint"], "seeds": t["seeds"], "request": t["body"], "response": resp}, ensure_ascii=False), encoding="utf-8")  # raw, BEFORE parsing
        err = task_error(resp)
        if err:
            f.unlink()
            sys.exit(f"API task failed: {err}. Stopped. Earlier responses stay in the cache.")
        spent += resp.get("cost") or 0
    print(f"Done. Reported cost for these calls: ${spent:.4f}. Raw responses: {a.cache}/")
    return len(new)


def parse_items(resp):
    """Yields (keyword, labs_volume, difficulty). related nests each row under keyword_data; the other two do not."""
    for task in resp.get("tasks") or []:
        for res in task.get("result") or []:
            for item in (res or {}).get("items") or []:
                kd = item.get("keyword_data") or item
                if kd.get("keyword"):
                    yield kd["keyword"], (kd.get("keyword_info") or {}).get("search_volume"), (kd.get("keyword_properties") or {}).get("keyword_difficulty")


def seed_warnings(seeds):
    for s in seeds:
        if len(s.split()) > 3:                                                      # rule of thumb of this kit
            print(f"Note: seed {s!r} is long. Suggestions can only return phrases that contain all of its words.")
    if len(seeds) > 10:
        print("Note: more than ten seeds. Five to ten good seeds usually beat fifty mediocre ones.")


def cmd_probe(a):
    seeds = read_list(a.seeds)
    seed_warnings(seeds)
    tasks = build_tasks(endpoint_list(a.endpoints), seeds, a.limit, a.depth, a.location_code, a.language)
    run_tasks(tasks, a.limit, a)
    for t in tasks:
        f = cache_file(a.cache, t["endpoint"], t["body"])
        if f.exists():
            rows = list(parse_items(json.loads(f.read_text(encoding="utf-8"))["response"]))
            print(f"\n{t['endpoint']} / {', '.join(t['seeds'])[:60]}: {len(rows)} rows")
            for k, v, _ in rows[:a.show]:
                print(f"  {'' if v is None else v:>8}  {k}")


def cmd_pull(a):
    if a.limit > MAX_LIMIT:
        sys.exit(f"--limit is capped at {MAX_LIMIT} rows per call in this script.")
    seeds = read_list(a.seeds)
    if not seeds:
        sys.exit("No seeds in the file.")
    seed_warnings(seeds)
    tasks = build_tasks(endpoint_list(a.endpoints), seeds, a.limit, a.depth, a.location_code, a.language, read_list(a.exclude), a.min_words)
    return run_tasks(tasks, a.limit, a)


def word_rx(words):
    return [(w, re.compile(r"(?<!\w)" + re.escape(w.lower()) + r"(?!\w)")) for w in words]


def first_hit(text, rxs):
    return next((w for w, rx in rxs if rx.search(text)), None)


def write_csv(db, path):
    rows = list(db.execute(f"SELECT {','.join(COLS)} FROM keywords ORDER BY volume IS NULL, volume DESC, normalized"))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(COLS); w.writerows(rows)
    return rows


def connect(path):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS keywords(normalized TEXT PRIMARY KEY, keyword TEXT, source_endpoint TEXT, seed TEXT,
                  n_endpoints INT, n_seeds INT, volume INT, volume_source TEXT, labs_volume INT, ads_volume INT, keyword_difficulty REAL,
                  status TEXT, status_reason TEXT)""")
    db.execute("CREATE TABLE IF NOT EXISTS sightings(normalized TEXT, endpoint TEXT, seed TEXT, cache_file TEXT)")
    return db


def cmd_merge(a):
    merged, sightings, raw = {}, [], 0
    files = sorted(f for f in pathlib.Path(a.cache).glob("*.json") if not f.name.startswith("ads_"))
    if not files:
        sys.exit(f"No cached responses in {a.cache}/. Run pull first.")
    for f in files:
        c = json.loads(f.read_text(encoding="utf-8"))
        seed = c["seeds"][0] if len(c["seeds"]) == 1 else "*"                       # * = a multi-seed ideas call
        for kw, vol, diff in parse_items(c["response"]):
            raw += 1
            n = norm(kw)
            m = merged.setdefault(n, {"keyword": kw, "endpoints": set(), "seeds": set(), "vol": None, "diff": None})
            m["endpoints"].add(c["endpoint"]); m["seeds"].add(seed)
            m["vol"] = vol if m["vol"] is None else m["vol"]
            m["diff"] = diff if m["diff"] is None else m["diff"]
            sightings.append((n, c["endpoint"], seed, f.name))
    neg, brands = word_rx(read_list(a.negative)), word_rx(read_list(a.brands))
    overrides = {}
    if a.overrides:
        with open(a.overrides, newline="", encoding="utf-8-sig") as f:
            overrides = {norm(r["keyword"]): r["status"].strip() for r in csv.DictReader(f)}
    db = connect(a.db)
    ads = {r[0]: r[1] for r in db.execute("SELECT normalized, ads_volume FROM keywords WHERE ads_volume IS NOT NULL")}
    had_ads = bool(db.execute("SELECT 1 FROM keywords WHERE volume_source='google_ads' LIMIT 1").fetchone())
    db.execute("DELETE FROM keywords"); db.execute("DELETE FROM sightings")
    db.executemany("INSERT INTO sightings VALUES(?,?,?,?)", sorted(set(sightings)))
    counts = {}
    for n, m in merged.items():
        hit_n, hit_b = first_hit(n, neg), first_hit(n, brands)
        status, reason = ("off-topic", hit_n) if hit_n else ("brand", hit_b) if hit_b else ("keep", "")
        if n in overrides:
            status, reason = overrides[n], "manual"
        counts[status] = counts.get(status, 0) + 1
        seeds = sorted(m["seeds"])
        real = [s for s in seeds if s != "*"]
        vol, src = (ads.get(n), "google_ads") if had_ads else (m["vol"], "labs")
        db.execute(f"INSERT INTO keywords({','.join(COLS)}) VALUES({','.join('?' * len(COLS))})",
                   (m["keyword"], n, "|".join(sorted(m["endpoints"])), "|".join(seeds), len(m["endpoints"]), len(real), vol, src, m["vol"], ads.get(n), m["diff"], status, reason))
    db.commit()
    rows = write_csv(db, a.out)
    print(f"{raw} raw rows from {len(files)} responses -> {len(merged)} unique keywords. Status: {counts}")
    print(f"Written: {a.db}, {a.out}. Scan the top by hand: it is where an off-topic keyword distorts the most.")
    for r in rows[:a.show]:
        print(f"  {'' if r[6] is None else r[6]:>8}  {r[11]:<10} {r[0]}")
    return merged, counts


def ads_clean(k):
    return not re.search(r"[,&/]", k) and len(k) <= 80 and len(k.split()) <= 10


def cmd_volumes(a):
    db = connect(a.db)
    keep = [r[0] for r in db.execute("SELECT normalized FROM keywords WHERE status='keep' ORDER BY normalized")]
    good = [k for k in keep if ads_clean(k)]
    skipped = len(keep) - len(good)
    chunks = [good[i:i + ADS_BATCH] for i in range(0, len(good), ADS_BATCH)]
    bodies = [{"keywords": c, "location_code": a.location_code, "language_code": a.language} for c in chunks]
    new = [b for b in bodies if not cache_file(a.cache, "ads", b).exists()]
    est = len(new) * COST_ADS_TASK
    print(f"{len(keep)} keep rows, {skipped} skipped (comma, &, slash, over 80 characters or 10 words: one bad keyword fails the whole task).")
    print(f"{len(chunks)} tasks, {len(new)} new. Estimated cost about ${est:.2f}.")
    if est > a.max_usd:
        sys.exit(f"Stopped: the estimate is over --max-usd {a.max_usd:.2f}.")
    if not a.live and new:
        print("DRY RUN: nothing sent. Add --live to run it.")
        return 0
    for i, b in enumerate(new):
        if i:
            time.sleep(PAUSE)
        resp = call_api(ADS_PATH, b)
        f = cache_file(a.cache, "ads", b); f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(resp, ensure_ascii=False), encoding="utf-8")        # raw, BEFORE parsing
        err = task_error(resp)
        if err:
            f.unlink()
            sys.exit(f"API task failed: {err}. Stopped. Earlier responses stay in the cache.")
    got = {}
    for b in bodies:
        for task in json.loads(cache_file(a.cache, "ads", b).read_text(encoding="utf-8")).get("tasks") or []:
            for r in task.get("result") or []:
                got[norm(r.get("keyword"))] = r.get("search_volume") or 0
    db.execute("UPDATE keywords SET ads_volume=NULL, volume=NULL, volume_source='google_ads'")   # one source for the whole list
    for k, v in got.items():
        db.execute("UPDATE keywords SET ads_volume=?, volume=? WHERE normalized=?", (v, v, k))
    db.commit()
    write_csv(db, a.out)
    print(f"{len(got)} Google Ads volumes stored. The list now uses that source only; other rows have an empty volume. Written: {a.out}")
    return len(new)


# ---------------------------------------------------------------- selftest
def cmd_selftest():
    global call_api, PAUSE
    PAUSE = 0
    t = pathlib.Path(tempfile.mkdtemp(prefix="kd-"))
    assert round(estimate(1, 1000), 2) == 0.13 and round(estimate(10, 1000), 2) == 1.32        # the episode's numbers
    (t / "seeds.txt").write_text("espresso grinder\ngooseneck kettle  # a comment\n")
    (t / "neg.txt").write_text("jobs\nspice\n")
    (t / "brands.txt").write_text("competitor-a\n")
    calls = []

    def stub(path, body):
        calls.append(path)
        if path == ADS_PATH:
            return {"cost": 0.09, "tasks": [{"status_code": 20000, "result": [
                {"keyword": k, "search_volume": None if "parts" in k else 500 + i} for i, k in enumerate(body["keywords"])]}]}
        s = body.get("keyword") or " ".join(body["keywords"])
        if path == ENDPOINTS["related"]:
            items = [{"keyword_data": {"keyword": "single dose grinder", "keyword_info": {"search_volume": 320}, "keyword_properties": {"keyword_difficulty": 20}}},
                     {"keyword_data": {"keyword": "espresso  grinders", "keyword_info": {"search_volume": 700}}}]
        elif path == ENDPOINTS["ideas"]:
            items = [{"keyword": "Espresso Tamper", "keyword_info": {"search_volume": 900}}, {"keyword": "barista jobs", "keyword_info": {"search_volume": 5000}},
                     {"keyword": "spice grinder", "keyword_info": {"search_volume": 2000}}, {"keyword": "espresso grinder parts", "keyword_info": {"search_volume": 0}}]
        else:
            items = [{"keyword": "espresso grinder", "keyword_info": {"search_volume": 1000}}, {"keyword": "espresso grinder parts", "keyword_info": {"search_volume": 0}},
                     {"keyword": "competitor-a espresso grinder", "keyword_info": {"search_volume": 40}}, {"keyword": "espresso grinder, 58mm", "keyword_info": {"search_volume": None}}]
        return {"cost": 0.02, "tasks": [{"status_code": 20000, "result": [{"seed": s, "items": items}]}]}
    call_api = stub

    class A: pass
    a = A(); a.seeds = t / "seeds.txt"; a.endpoints = "suggestions,related,ideas"; a.limit = 200; a.depth = 2; a.location_code = 2840; a.language = "en"
    a.exclude = None; a.min_words = 0; a.live = False; a.max_usd = 1.0; a.cache = t / "cache"; a.db = t / "d.db"; a.out = t / "master.csv"
    a.negative = t / "neg.txt"; a.brands = t / "brands.txt"; a.overrides = None; a.show = 5
    cmd_pull(a)
    assert not calls and not (t / "cache").exists()                                     # dry run spends nothing
    a.live = True
    assert cmd_pull(a) == 5 and len(calls) == 5                                         # 2 + 2 + 1 tasks: ideas takes both seeds in one
    assert cmd_pull(a) == 0 and len(calls) == 5                                         # cached: no second payment
    a.max_usd = 0.01; a.limit = 300
    try: cmd_pull(a); raise AssertionError("should stop on --max-usd")
    except SystemExit as e: assert "max-usd" in str(e)
    a.max_usd = 1.0; a.limit = 2000
    try: cmd_pull(a); raise AssertionError("should stop on the limit cap")
    except SystemExit: pass
    a.limit = 200
    f1 = build_filters("related", ["jobs", "free"], 3)
    assert f1[0] == ["keyword_data.keyword", "not_like", "%jobs%"] and f1[1] == "and" and f1[-1][0].startswith("keyword_data.keyword_properties")
    assert build_filters("suggestions", ["jobs"], 0) == [["keyword", "not_like", "%jobs%"]] and build_filters("ideas", [], 0) is None
    tasks = build_tasks(["suggestions", "related", "ideas"], ["a", "b"], 10, 2, 2840, "en")
    assert all("limit" in x["body"] for x in tasks) and tasks[2]["body"]["depth"] == 2 and tasks[4]["body"]["keywords"] == ["a", "b"]
    merged, counts = cmd_merge(a)
    assert "espresso grinder" in merged and "espresso grinders" in merged               # singular and plural stay apart
    assert merged["espresso grinder parts"]["endpoints"] == {"suggestions", "ideas"}    # every source recorded
    assert merged["espresso tamper"]["keyword"] == "Espresso Tamper"
    assert counts == {"keep": 6, "off-topic": 2, "brand": 1}, counts                    # flagged, not deleted
    db = connect(a.db)
    r = dict(db.execute("SELECT normalized, status FROM keywords"))
    assert r["barista jobs"] == "off-topic" and r["competitor-a espresso grinder"] == "brand"
    assert db.execute("SELECT labs_volume FROM keywords WHERE normalized='espresso grinder parts'").fetchone()[0] == 0   # zero is kept
    assert db.execute("SELECT n_endpoints, n_seeds, seed FROM keywords WHERE normalized='espresso grinder'").fetchone() == (1, 2, "espresso grinder|gooseneck kettle")
    (t / "ov.csv").write_text("keyword,status\nespresso tamper,off-topic\n")
    a.overrides = t / "ov.csv"
    assert cmd_merge(a)[1]["off-topic"] == 3
    a.overrides = None; cmd_merge(a)
    n_before = len(calls)
    a.live = False; cmd_volumes(a); assert len(calls) == n_before                       # dry run again
    a.live = True; assert cmd_volumes(a) == 1
    assert cmd_volumes(a) == 0                                                          # cached
    assert len(calls) == n_before + 1
    rows = {x[0]: x for x in db.execute("SELECT normalized, volume, volume_source, labs_volume, ads_volume FROM keywords")}
    assert rows["espresso grinder, 58mm"][1] is None                                    # skipped for the comma: empty, never a Labs number
    assert rows["barista jobs"][1] is None and rows["barista jobs"][3] == 5000          # not kept: not priced, Labs value still stored separately
    assert rows["espresso grinder parts"][1] == 0                                       # null from the API = below the floor
    assert {x[2] for x in rows.values()} == {"google_ads"}                              # one source for the whole list
    cmd_merge(a)
    assert db.execute("SELECT count(*) FROM keywords WHERE volume_source='labs'").fetchone()[0] == 0    # survives a re-merge
    assert not ads_clean("a, b") and not ads_clean("a & b") and not ads_clean("a/b") and not ads_clean("x " * 41) and ads_clean("espresso grinder")
    bad_calls = []
    def failing(path, body):
        bad_calls.append(path); return {"tasks": [{"status_code": 40501, "status_message": "Invalid Field."}]}
    call_api = failing
    a.cache = t / "c2"; a.limit = 50
    try: cmd_pull(a); raise AssertionError("should exit")
    except SystemExit as e: assert "40501" in str(e)
    assert len(bad_calls) == 1 and not list((t / "c2").glob("*.json"))                  # a failed task is not left in the cache
    print("\nselftest OK: cost maths, dry run, cache before parsing, no second payment, spending cap, limit cap, filters, merge with source tracking, "
          "singular and plural kept apart, flags without deletion, manual override, one volume source, task failure.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    def common(p):
        p.add_argument("--cache", default="cache"); p.add_argument("--live", action="store_true", help="actually call the API and spend money")
        p.add_argument("--max-usd", type=float, default=1.0, help="stop if the estimate is higher (default 1.00)")
        p.add_argument("--location-code", type=int, default=2840, help="DataForSEO location code (default 2840 = United States)")
        p.add_argument("--language", default="en")
    def seeds(p):
        p.add_argument("--seeds", required=True, help="text file, one seed per line"); p.add_argument("--endpoints", default="suggestions")
        p.add_argument("--depth", type=int, default=2, help="levels for the related endpoint")
    p = sub.add_parser("probe"); p.set_defaults(fn=cmd_probe); common(p); seeds(p)
    p.add_argument("--limit", type=int, default=20); p.add_argument("--show", type=int, default=8)
    p = sub.add_parser("pull"); p.set_defaults(fn=cmd_pull); common(p); seeds(p)
    p.add_argument("--limit", type=int, required=True, help="rows per call, required on purpose")
    p.add_argument("--exclude", help="text file of words to filter out in the request"); p.add_argument("--min-words", type=int, default=0)
    p = sub.add_parser("merge"); p.set_defaults(fn=cmd_merge)
    p.add_argument("--cache", default="cache"); p.add_argument("--db", default="discovery.db"); p.add_argument("--out", default="master_list.csv")
    p.add_argument("--negative"); p.add_argument("--brands"); p.add_argument("--overrides", help="CSV with keyword,status for your manual scan")
    p.add_argument("--show", type=int, default=30)
    p = sub.add_parser("volumes"); p.set_defaults(fn=cmd_volumes); common(p)
    p.add_argument("--db", default="discovery.db"); p.add_argument("--out", default="master_list.csv")
    a = ap.parse_args()
    cmd_selftest() if a.cmd == "selftest" else a.fn(a)


if __name__ == "__main__":
    main()
