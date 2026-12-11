#!/usr/bin/env python3
"""serp_snapshot.py - fetch live Google results, parse them by item type, store dated snapshots.

From "AI SEO In Detail", Episode 27: Live SERP API, Get Real Results Programmatically
(youtube.com/@AISEOInDetail).

COST (read this first): one DataForSEO live SERP request per keyword, about $0.004 at depth 10, $0.006 at depth 20 and
$0.008 at depth 30 (as of December 2026, check current pricing). 400 keywords = about $1.60 at depth 10, $2.40 at depth 20
and $3.20 at depth 30.
TIME: every request waits at least about 40 seconds (up to 260) while DataForSEO resolves Google's redirect links
(resolve_goto_urls), and requests run one at a time. 100 keywords take over an hour, 400 keywords take five hours or more.
Split a big list into batches you can leave running; cached pages are skipped, so a stopped run can simply be restarted.
The default is a DRY RUN: it prints keywords x price and calls nothing. --live prints the same sum and waits for you to
type yes. A results page already cached for the same settings today is never paid for twice. The parse and report
commands and the selftest cost nothing. The real cost of every task is logged next to the snapshot.

What it does:
  1. Sends one task per keyword to SERP > Google > organic > live > advanced.
  2. Saves the raw response in cache/serp/YYYY-MM/ BEFORE parsing. That file is your receipt: a field you did not parse
     today can be parsed later without paying again.
  3. Sorts the items into buckets by type: organic in one list, everything else in a features list, positions kept.
     It never assumes the first item is the first organic result.
  4. Writes one row per item to the SQLite table serp_items, and one row per results page to serp_snapshots
     (settings, task status, real cost, item_types).
  5. Checks the status of every task, not only the request. Failed tasks go to failed_tasks.txt: run that file as
     --keywords to retry only those.

Location, language, device and depth have no defaults on purpose: a forgotten location gives no error, only slightly
wrong conclusions. Depth is 10, 20 or 30, the depths with a known price. Use 20 when an exact position matters: depth counts every element
on the page, so depth 10 often returns only 6 to 9 normal results.

Credentials (environment variables only - nothing secret in this file):
  export DATAFORSEO_LOGIN="your-api-login"
  export DATAFORSEO_PASSWORD="your-api-password"

Examples:
  python3 serp_snapshot.py selftest                                     # offline, stub API, no key needed
  python3 serp_snapshot.py fetch --keywords keywords.txt --location-code 2840 --language en --device mobile --depth 10
  python3 serp_snapshot.py fetch ... --live                             # asks for a yes, then spends the money
  python3 serp_snapshot.py parse                                        # rebuild the tables from cache/, $0
  python3 serp_snapshot.py report                                       # who ranks, features, first organic, $0

Requires: Python 3.9+, standard library only.
"""
import argparse, base64, datetime as dt, glob, hashlib, json, os, pathlib, re, sqlite3, sys, tempfile, time
import urllib.error, urllib.parse, urllib.request

sys.dont_write_bytecode = True
ENDPOINT = "https://api.dataforseo.com/v3/serp/google/organic/live/advanced"
PRICE = {10: 0.004, 20: 0.006, 30: 0.008}          # USD per request, December 2026: $0.002 per 10 results + $0.002 for
                                        # resolve_poisoned_results. Override with --price.
OK = 20000                              # DataForSEO status code for a successful task
MAX_ERRORS_IN_A_ROW = 5                 # rule of thumb of this kit: stop instead of hammering a broken connection or key

SCHEMA = """
CREATE TABLE IF NOT EXISTS serp_items(
  snapshot_id   TEXT NOT NULL,   -- one results page: keyword + location + language + device + depth + date
  keyword       TEXT NOT NULL,
  location      TEXT NOT NULL,   -- the location code or name you passed
  device        TEXT NOT NULL,   -- desktop or mobile
  date          TEXT NOT NULL,   -- YYYY-MM-DD, the day it was fetched
  type          TEXT NOT NULL,   -- organic, people_also_ask, video ...
  rank_group    INTEGER,         -- position within its own type
  rank_absolute INTEGER,         -- position among all elements on the page
  domain        TEXT,
  url           TEXT,
  title         TEXT
);
CREATE INDEX IF NOT EXISTS serp_items_snapshot ON serp_items(snapshot_id);
CREATE INDEX IF NOT EXISTS serp_items_kw_date ON serp_items(keyword, date);
CREATE TABLE IF NOT EXISTS serp_snapshots(
  snapshot_id    TEXT PRIMARY KEY,
  keyword        TEXT NOT NULL,
  location       TEXT NOT NULL,
  language       TEXT NOT NULL,
  device         TEXT NOT NULL,
  depth          INTEGER NOT NULL,
  date           TEXT NOT NULL,
  status_code    INTEGER,
  status_message TEXT,
  cost           REAL,             -- what this task really cost, from the response
  item_types     TEXT,             -- comma list from the response: the page's elements, before opening any item
  cache_file     TEXT
);
"""


# ---------------------------------------------------------------- settings and paths
def snapshot_id(meta):
    key = "|".join(str(meta[k]) for k in ("keyword", "location", "language", "device", "depth", "date"))
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "keyword"


def cache_path(root, meta):
    """Named by keyword, location, device and date. The hash keeps language and depth apart."""
    name = f"{slug(meta['keyword'])}_{slug(str(meta['location']))}_{meta['device']}_{meta['date']}_{snapshot_id(meta)[:8]}.json"
    return pathlib.Path(root) / "cache" / "serp" / meta["date"][:7] / name


def read_keywords(path):
    seen, out = set(), []
    for line in pathlib.Path(path).read_text(encoding="utf-8-sig").splitlines():
        kw = re.sub(r"\s+", " ", line).strip()
        if kw and kw.lower() not in seen:
            seen.add(kw.lower()); out.append(kw)
    return out


def price_for(depth, override=None):
    return override if override is not None else PRICE[depth]


def build_task(meta, location_code=None, location_name=None):
    # Since Aug 2026 Google wraps result links in google.com/goto redirects. resolve_goto_urls makes DataForSEO
    # return the real destination URLs (adds at least 40 s per Live request, max 260 s), hence the 300 s timeout.
    task = {"keyword": meta["keyword"], "language_code": meta["language"], "device": meta["device"], "depth": meta["depth"],
            "resolve_goto_urls": True,
            "resolve_poisoned_results": True}   # fixes results pages Google altered for bots (+1 base price)
    if location_name:
        task["location_name"] = location_name
    else:
        task["location_code"] = location_code
    return task


# ---------------------------------------------------------------- API
def call_api(task):
    login, pw = os.environ.get("DATAFORSEO_LOGIN"), os.environ.get("DATAFORSEO_PASSWORD")
    req = urllib.request.Request(ENDPOINT, data=json.dumps([task]).encode(), headers={
        "Authorization": "Basic " + base64.b64encode(f"{login}:{pw}".encode()).decode(),
        "Content-Type": "application/json", "User-Agent": "serp-snapshot-script/1.0"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


# ---------------------------------------------------------------- parse
def task_status(resp):
    """Per-task status. A request can succeed while a single task fails."""
    task = (resp.get("tasks") or [{}])[0]
    code = task.get("status_code", resp.get("status_code"))
    cost = task.get("cost", resp.get("cost"))
    result = (task.get("result") or [None])[0]
    ok = code == OK and result is not None
    msg = task.get("status_message", resp.get("status_message"))
    if code == OK and result is None:
        msg = "no result in the response"
    return {"ok": ok, "code": code, "message": msg, "cost": cost, "result": result or {}}


def bucket_items(result):
    """Organic in one list, everything else in a features list. Positions stay on each item."""
    organic, features = [], []
    for item in result.get("items") or []:
        (organic if item.get("type") == "organic" else features).append(item)
    return organic, features


def domain_of(item):
    if item.get("domain"):
        return item["domain"]
    return urllib.parse.urlparse(item.get("url") or "").hostname


def rows_for(meta, result):
    sid = snapshot_id(meta)
    organic, features = bucket_items(result)
    rows = [(sid, meta["keyword"], str(meta["location"]), meta["device"], meta["date"], i.get("type") or "unknown",
             i.get("rank_group"), i.get("rank_absolute"), domain_of(i), i.get("url"), i.get("title"))
            for i in organic + features]
    return sorted(rows, key=lambda r: (r[7] is None, r[7]))


def store(con, meta, resp, cache_file):
    """Safe to repeat: a snapshot is replaced, never doubled."""
    st = task_status(resp)
    sid = snapshot_id(meta)
    con.execute("DELETE FROM serp_items WHERE snapshot_id=?", (sid,))
    con.execute("DELETE FROM serp_snapshots WHERE snapshot_id=?", (sid,))
    rows = rows_for(meta, st["result"]) if st["ok"] else []
    con.executemany("INSERT INTO serp_items VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.execute("INSERT INTO serp_snapshots VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (sid, meta["keyword"], str(meta["location"]), meta["language"], meta["device"], meta["depth"], meta["date"],
                 st["code"], st["message"], st["cost"], ",".join(st["result"].get("item_types") or []), str(cache_file)))
    con.commit()
    return st, len(rows)


def open_db(path):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def write_cache(path, meta, resp):
    """Raw response as received, inside an envelope that remembers your settings. Written before any parsing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"meta": meta, "response": resp}, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------- commands
def cmd_fetch(a, caller=call_api, ask=input, sleep=time.sleep):
    keywords = read_keywords(a.keywords)
    if not keywords:
        sys.exit("No keywords in the file.")
    location = a.location_name or a.location_code
    today = a.date or dt.date.today().isoformat()
    metas = [{"keyword": k, "location": location, "language": a.language, "device": a.device, "depth": a.depth, "date": today}
             for k in keywords]
    todo = [m for m in metas if not cache_path(a.out_dir, m).exists()]
    unit = price_for(a.depth, a.price)
    est = len(todo) * unit
    print(f"Settings: location {location} · language {a.language} · device {a.device} · depth {a.depth} · date {today}")
    print(f"{len(keywords)} keywords, {len(keywords) - len(todo)} already cached today, {len(todo)} to fetch.")
    print(f"Cost gate: {len(todo)} x ${unit:.3f} = about ${est:.3f}")
    if todo:
        print(f"Time: at least about {len(todo) * 40 / 60:.0f} minutes (each request waits 40 s or more while redirect "
              "links are resolved; one request at a time)")
    if not a.live:
        print("DRY RUN: nothing sent. Add --live to run it (needs DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD).")
        return 0
    con = open_db(pathlib.Path(a.out_dir) / a.db)
    if todo:
        if not os.environ.get("DATAFORSEO_LOGIN") or not os.environ.get("DATAFORSEO_PASSWORD"):
            sys.exit("Missing credentials: set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD as environment variables.")
        if ask(f"Spend about ${est:.3f}? Type yes to continue: ").strip().lower() != "yes":
            print("Stopped. Nothing sent, nothing spent.")
            return 0
    failed, spent, errors_in_a_row = [], 0.0, 0
    for n, m in enumerate(todo, 1):
        path = cache_path(a.out_dir, m)
        try:
            resp = caller(build_task(m, a.location_code, a.location_name))
        except (OSError, ValueError) as e:   # URLError, HTTPError and timeouts are OSErrors
            print(f"  request failed for {m['keyword']!r}: {e}")
            failed.append(m["keyword"]); errors_in_a_row += 1
            if errors_in_a_row >= MAX_ERRORS_IN_A_ROW:
                print(f"Stopping: {MAX_ERRORS_IN_A_ROW} failed requests in a row. Check your key, balance and connection.")
                failed += [x["keyword"] for x in todo[n:]]
                break
            sleep(a.pause)
            continue
        errors_in_a_row = 0
        write_cache(path, m, resp)                    # the receipt, BEFORE parsing
        st, _ = store(con, m, resp, path)
        spent += st["cost"] or 0
        if not st["ok"]:
            print(f"  task failed for {m['keyword']!r}: {st['code']} {st['message']}")
            failed.append(m["keyword"])
            path.replace(path.with_name(path.stem + ".failed.json"))   # kept for the record, retried next time
        if n < len(todo):
            sleep(a.pause)
    fail_file = pathlib.Path(a.out_dir) / "failed_tasks.txt"
    if failed:
        fail_file.write_text("\n".join(failed) + "\n", encoding="utf-8")
    elif fail_file.exists():
        fail_file.unlink()
    print(f"\n{len(todo)} tasks · {len(failed)} errors · cost logged: ${spent:.4f} (estimate was ${est:.3f})")
    done = len(todo) - len(failed)
    if done:
        print(f"Real price per task: ${spent / done:.4f}. Used for the estimate: ${unit:.3f}. If they differ, the price list "
              "changed: pass --price.")
    if failed:
        print(f"Retry only the failed ones: use {fail_file} as --keywords with the same settings.")
    print("Stored in:", pathlib.Path(a.out_dir) / a.db)
    return 0


def cmd_parse(a):
    """Rebuild both tables from the cache. No calls, no cost."""
    con = open_db(pathlib.Path(a.out_dir) / a.db)
    files = [f for f in glob.glob(str(pathlib.Path(a.out_dir) / "cache" / "serp" / "*" / "*.json")) if not f.endswith(".failed.json")]
    pages = items = 0
    for f in sorted(files):
        env = json.loads(pathlib.Path(f).read_text(encoding="utf-8"))
        _, n = store(con, env["meta"], env["response"], f)
        pages += 1; items += n
    print(f"Parsed {pages} cached results pages into {items} rows. No API call, $0.")
    return pages, items


def report_data(con, date=None, device=None, location=None, top=15):
    if date is None:
        date = con.execute("SELECT MAX(date) FROM serp_items").fetchone()[0]
    where, args = "date = ?", [date]
    if device:
        where += " AND device = ?"; args.append(device)
    if location:
        where += " AND location = ?"; args.append(location)
    settings = con.execute(f"SELECT DISTINCT location, device FROM serp_items WHERE {where}", args).fetchall()
    domains = con.execute(f"""SELECT domain, COUNT(*) AS slots, COUNT(DISTINCT keyword) AS keywords FROM serp_items
        WHERE {where} AND type = 'organic' AND rank_group <= 10 GROUP BY domain ORDER BY slots DESC, domain LIMIT ?""", args + [top]).fetchall()
    features = con.execute(f"""SELECT type, COUNT(DISTINCT keyword) AS keywords FROM serp_items
        WHERE {where} AND type <> 'organic' GROUP BY type ORDER BY keywords DESC, type""", args).fetchall()
    first = con.execute(f"""SELECT keyword, MIN(rank_absolute) AS first_organic FROM serp_items
        WHERE {where} AND type = 'organic' GROUP BY snapshot_id, keyword ORDER BY first_organic DESC, keyword LIMIT ?""", args + [top]).fetchall()
    return {"date": date, "settings": settings, "domains": domains, "features": features, "first": first}


def cmd_report(a):
    con = open_db(pathlib.Path(a.out_dir) / a.db)
    r = report_data(con, a.date, a.device, a.location, a.top)
    if not r["date"]:
        sys.exit("No snapshots yet.")
    print(f"Date {r['date']}")
    if len(r["settings"]) > 1:
        print("WARNING: this date holds several settings, so the numbers below mix them. Filter with --device and --location:",
              ", ".join(f"{l}/{d}" for l, d in r["settings"]))
    print("\nWho ranks most often (top-10 organic slots):")
    for dom, slots, kws in r["domains"]:
        print(f"  {slots:>5} slots  {kws:>5} keywords  {dom}")
    print("\nFeatures (keywords with this item type):")
    for typ, kws in r["features"]:
        print(f"  {kws:>5} keywords  {typ}")
    print("\nWhere the first organic result starts (rank_absolute, latest first):")
    for kw, pos in r["first"]:
        print(f"  {pos:>5}  {kw}")


# ---------------------------------------------------------------- selftest
def stub_response(keyword, fail=False):
    if fail:
        return {"status_code": OK, "cost": 0, "tasks": [{"status_code": 40501, "status_message": "Invalid Field: location.", "cost": 0, "result": None}]}
    items = [
        {"type": "featured_snippet", "rank_group": 1, "rank_absolute": 1, "domain": "competitor-c.test", "url": "https://competitor-c.test/guide/", "title": "Snippet"},
        {"type": "video", "rank_group": 1, "rank_absolute": 2},
        {"type": "people_also_ask", "rank_group": 1, "rank_absolute": 3},
    ]
    for i, d in enumerate(("competitor-a.test", "competitor-b.test", "example-shop.test", "competitor-a.test"), 1):
        items.append({"type": "organic", "rank_group": i, "rank_absolute": i + 3, "domain": d,
                      "url": f"https://{d}/p{i}/", "title": f"{keyword} {i}", "description": "Demo text"})
    return {"status_code": OK, "cost": 0.003, "tasks": [{"status_code": OK, "status_message": "Ok.", "cost": 0.003, "result": [
        {"keyword": keyword, "item_types": ["featured_snippet", "video", "people_also_ask", "organic"], "items": items}]}]}


def cmd_selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="serp-"))
    (t / "kw.txt").write_text("manual coffee grinder\nbuy coffee grinder\nMANUAL  coffee grinder\n\nbad keyword\n", encoding="utf-8")
    assert read_keywords(t / "kw.txt") == ["manual coffee grinder", "buy coffee grinder", "bad keyword"]
    assert round(400 * PRICE[20], 2) == 2.40
    assert round(400 * PRICE[10], 2) == 1.60 and round(400 * PRICE[30], 2) == 3.20
    ap = make_parser()
    base = ["fetch", "--keywords", str(t / "kw.txt"), "--location-code", "2840", "--language", "en", "--device", "mobile",
            "--depth", "10", "--out-dir", str(t), "--date", "2026-10-01"]
    calls, slept = [], []
    def stub(task):
        calls.append(task)
        return stub_response(task["keyword"], fail=task["keyword"] == "bad keyword")
    os.environ.setdefault("DATAFORSEO_LOGIN", "stub"); os.environ.setdefault("DATAFORSEO_PASSWORD", "stub")
    # dry run: no call, no file
    cmd_fetch(ap.parse_args(base), caller=stub, ask=lambda _: "yes", sleep=slept.append)
    assert not calls and not (t / "cache").exists() and not (t / "seo.db").exists()
    # cost gate: anything but yes stops
    cmd_fetch(ap.parse_args(base + ["--live"]), caller=stub, ask=lambda _: "ok", sleep=slept.append)
    assert not calls and not (t / "cache").exists()
    # live with the stub: three tasks, one fails, pause between requests
    cmd_fetch(ap.parse_args(base + ["--live"]), caller=stub, ask=lambda _: "yes", sleep=slept.append)
    assert len(calls) == 3 and calls[0] == {"keyword": "manual coffee grinder", "language_code": "en", "device": "mobile", "depth": 10, "resolve_goto_urls": True,
                                                  "resolve_poisoned_results": True, "location_code": 2840}
    assert len(slept) == 2
    con = sqlite3.connect(t / "seo.db")
    assert [c[1] for c in con.execute("PRAGMA table_info(serp_items)")] == ["snapshot_id", "keyword", "location", "device", "date", "type",
                                                                            "rank_group", "rank_absolute", "domain", "url", "title"]
    assert con.execute("SELECT COUNT(*) FROM serp_items").fetchone()[0] == 14                # 7 items x 2 pages, failed page has none
    row = con.execute("""SELECT rank_group, rank_absolute, domain FROM serp_items WHERE keyword='manual coffee grinder'
                         AND type='organic' AND rank_group=3""").fetchone()
    assert row == (3, 6, "example-shop.test")                                                # third organic, absolute six
    first = con.execute("SELECT type FROM serp_items WHERE keyword='buy coffee grinder' ORDER BY rank_absolute LIMIT 1").fetchone()[0]
    assert first == "featured_snippet"                                                       # first item is not the first organic
    assert con.execute("SELECT location, device, date FROM serp_items LIMIT 1").fetchone() == ("2840", "mobile", "2026-10-01")
    assert con.execute("SELECT status_code FROM serp_snapshots WHERE keyword='bad keyword'").fetchone()[0] == 40501
    assert round(con.execute("SELECT SUM(cost) FROM serp_snapshots").fetchone()[0], 3) == 0.006
    assert con.execute("SELECT item_types FROM serp_snapshots WHERE keyword='buy coffee grinder'").fetchone()[0].startswith("featured_snippet,video")
    # failed tasks: listed, not treated as cached, and only those are retried
    assert (t / "failed_tasks.txt").read_text().strip() == "bad keyword"
    assert len(glob.glob(str(t / "cache" / "serp" / "2026-10" / "*.failed.json"))) == 1
    calls.clear()
    cmd_fetch(ap.parse_args(base + ["--live"]), caller=stub, ask=lambda _: "yes", sleep=slept.append)
    assert [c["keyword"] for c in calls] == ["bad keyword"]
    # request-level failure: keeps the keyword for the retry, spends nothing, writes no cache file
    def down(task): raise urllib.error.URLError("no network")
    (t / "kw2.txt").write_text("\n".join(f"demo {i}" for i in range(9)), encoding="utf-8")
    base2 = list(base); base2[2] = str(t / "kw2.txt")
    cmd_fetch(ap.parse_args(base2 + ["--live"]), caller=down, ask=lambda _: "yes", sleep=slept.append)
    assert len((t / "failed_tasks.txt").read_text().split("\n")) == 10                       # stopped early, all nine listed
    # parse rebuilds from the cache and does not double anything
    before = con.execute("SELECT COUNT(*) FROM serp_items").fetchone()[0]
    con.close()
    pages, items = cmd_parse(ap.parse_args(["parse", "--out-dir", str(t)]))
    con = sqlite3.connect(t / "seo.db")
    assert (pages, items) == (2, 14) and con.execute("SELECT COUNT(*) FROM serp_items").fetchone()[0] == before
    # the raw response is in the receipt
    any_file = glob.glob(str(t / "cache" / "serp" / "2026-10" / "manual*.json"))[0]
    assert json.loads(pathlib.Path(any_file).read_text())["response"]["tasks"][0]["result"][0]["items"][3]["description"] == "Demo text"
    # a second date is a second snapshot, so keywords can be compared over time
    m = {"keyword": "buy coffee grinder", "location": 2840, "language": "en", "device": "mobile", "depth": 10, "date": "2026-11-01"}
    store(con, m, stub_response(m["keyword"]), "x")
    assert con.execute("SELECT COUNT(DISTINCT snapshot_id) FROM serp_items WHERE keyword='buy coffee grinder'").fetchone()[0] == 2
    # report answers the worksheet's questions
    r = report_data(con, date="2026-10-01")
    assert r["domains"][0][:2] == ("competitor-a.test", 4) and dict(r["features"])["video"] == 2 and r["first"][0][1] == 4
    print("\nselftest OK: keyword list, dry run, cost gate, stub API, raw cache before parsing, buckets by type, rank_group vs "
          "rank_absolute, serp_items schema, per-task failure and retry, stop on repeated errors, parse from cache, dated snapshots, report.")


def make_parser():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    f = sub.add_parser("fetch")
    f.add_argument("--keywords", required=True, help="text file, one keyword per line, exactly as a person would type it")
    loc = f.add_mutually_exclusive_group(required=True)
    loc.add_argument("--location-code", type=int, help="numeric DataForSEO location code, for example 2840 = United States")
    loc.add_argument("--location-name", help="location name instead of a code")
    f.add_argument("--language", required=True, help="language code, for example en")
    f.add_argument("--device", required=True, choices=["desktop", "mobile"])
    f.add_argument("--depth", required=True, type=int, choices=sorted(PRICE), help="10 = page one, 20 = when an exact position matters, 30 = the first three pages")
    f.add_argument("--live", action="store_true", help="actually call the API, after a typed yes")
    f.add_argument("--price", type=float, help="USD per request, if the price list has changed")
    f.add_argument("--pause", type=float, default=0.5, help="seconds between requests")
    f.add_argument("--date", help=argparse.SUPPRESS)
    p = sub.add_parser("parse")
    r = sub.add_parser("report")
    r.add_argument("--date", help="default: the latest date"); r.add_argument("--device"); r.add_argument("--location")
    r.add_argument("--top", type=int, default=15)
    for s in (f, p, r):
        s.add_argument("--out-dir", default=".", help="folder for cache/, the database and failed_tasks.txt")
        s.add_argument("--db", default="seo.db")
    return ap


def main():
    a = make_parser().parse_args()
    {"selftest": lambda _: cmd_selftest(), "fetch": cmd_fetch, "parse": cmd_parse, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main()
