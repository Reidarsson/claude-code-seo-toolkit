#!/usr/bin/env python3
"""dfs_first_call.py — your first DataForSEO call, done safely.

From "AI SEO In Detail", Episode 3: DataForSEO From Zero (youtube.com/@AISEOInDetail).

What it does, in order:
  1. Reads your API login + API password from ENVIRONMENT VARIABLES (never from this file).
  2. Makes the FREE account call (/v3/appendix/user_data) and prints your balance.
  3. Looks in the cache for today's results page for your keyword/location/language/depth.
     - Found  -> reads the file (no call, no cost).
     - Missing -> shows the estimated cost, asks for a yes, makes ONE live SERP call,
                  checks the status code of the request AND of every task,
                  and saves the raw JSON to disk BEFORE parsing it.
  4. Parses the cached JSON into one row per item (date, keyword, location, device, ranks,
     type, domain, url, title) and stores the rows in a SQLite table, serp_snapshot.
     Sandbox runs (--sandbox) are dummy data: they get their own cache folder (cache/serp-sandbox/) and their
     own database (seo-sandbox.db), so they can never mix with real rows in seo.db.

Standard library only (Python 3.9+). No pip install needed.

Credentials (set them in your shell, not in code):
  export DATAFORSEO_LOGIN="your-api-login"
  export DATAFORSEO_PASSWORD="your-api-password"   # the API password from the dashboard,
                                                    # NOT your website login password

Examples:
  python3 dfs_first_call.py balance                       # free: check credentials + balance
  python3 dfs_first_call.py serp "burr grinder"           # live call (asks before paying), cache, parse
  python3 dfs_first_call.py serp "burr grinder" --sandbox # sandbox host: dummy data, not billed, stored in seo-sandbox.db
  python3 dfs_first_call.py parse                         # re-parse every cached file, no calls
  python3 dfs_first_call.py selftest                      # offline test with a fake response

Price used for the cost estimate: $0.002 per 10 results plus $0.002 for resolve_poisoned_results,
so $0.004 at depth 10 and $0.008 at depth 30 (as of Dec 2026 - check current pricing). The real cost is read from the response.
"""
import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import sys
import tempfile
import urllib.error
import urllib.request

LIVE_HOST = "https://api.dataforseo.com"
SANDBOX_HOST = "https://sandbox.dataforseo.com"   # same endpoints, dummy data, not billed
SERP_ENDPOINT = "/v3/serp/google/organic/live/advanced"
USER_DATA_ENDPOINT = "/v3/appendix/user_data"     # free

# Live SERP price per 10 results (USD), as of Dec 2026 - check current pricing.
BASE_PRICE = 0.002


def price_per_request(depth):
    """One base price per started 10 results, plus one for resolve_poisoned_results."""
    return BASE_PRICE * (-(-depth // 10) + 1)


# A few common locations. DataForSEO uses numeric location codes; the short label is used
# in cache file names. Find other codes with the /v3/serp/google/locations endpoint.
LOCATIONS = {"us": 2840, "uk": 2826, "ca": 2124, "au": 2036, "de": 2276, "se": 2752}

HERE = pathlib.Path(__file__).resolve().parent
CACHE_DIR = HERE / "cache" / "serp"
DB_PATH = HERE / "seo.db"
SANDBOX_DB_PATH = HERE / "seo-sandbox.db"          # sandbox rows are dummy data: never in seo.db


def db_for(sandbox):
    return SANDBOX_DB_PATH if sandbox else DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS serp_snapshot (
    date          TEXT NOT NULL,      -- day the results page was fetched (YYYY-MM-DD)
    keyword       TEXT NOT NULL,
    location      TEXT NOT NULL,      -- label from LOCATIONS, e.g. 'us'
    language      TEXT NOT NULL,      -- e.g. 'en'
    device        TEXT NOT NULL,      -- 'desktop' or 'mobile'
    depth         INTEGER NOT NULL,
    rank_absolute INTEGER NOT NULL,   -- counts every element on the page, features included
    rank_group    INTEGER,            -- counts only within the same type (1st organic = 1)
    type          TEXT NOT NULL,      -- 'organic', 'people_also_ask', 'featured_snippet', ...
    domain        TEXT,
    url           TEXT,
    title         TEXT,
    PRIMARY KEY (date, keyword, location, language, device, depth, rank_absolute)
);
"""


# ----------------------------------------------------------------------------- helpers
class DfsError(Exception):
    pass


def credentials():
    """Read credentials from the environment. Never hard-code them."""
    login = os.environ.get("DATAFORSEO_LOGIN")
    password = os.environ.get("DATAFORSEO_PASSWORD")
    if not login or not password:
        sys.exit("Missing credentials. Set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD as environment "
                 "variables (see README.md). They never go into this file.")
    return login, password


def call(host, endpoint, payload=None, timeout=300):
    """GET (payload None) or POST a JSON payload with basic auth. Returns the parsed JSON."""
    login, password = credentials()
    token = base64.b64encode(f"{login}:{password}".encode()).decode()
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(host + endpoint, data=data, method="GET" if payload is None else "POST",
                                 headers={"Authorization": f"Basic {token}", "Content-Type": "application/json",
                                          "User-Agent": "dfs-first-call/1.0 (python urllib)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise DfsError(f"HTTP {e.code} from {endpoint}: {e.read()[:300]!r}") from None


def check_status(resp):
    """Status codes: 20000 = OK, 40xxx = problem with your request (bad parameter, no balance...),
    50xxx = problem on their side. Check the whole response AND every task - a request can
    succeed while one task inside it fails."""
    if resp.get("status_code") != 20000:
        raise DfsError(f"request failed: {resp.get('status_code')} {resp.get('status_message')}")
    failed = [t for t in resp.get("tasks") or [] if t.get("status_code") != 20000]
    for t in failed:
        side = "your request" if str(t.get("status_code", "")).startswith("4") else "their side"
        print(f"  task failed ({side}): {t.get('status_code')} {t.get('status_message')}", file=sys.stderr)
    if failed:
        raise DfsError(f"{len(failed)} of {len(resp.get('tasks') or [])} task(s) failed")


def slug(text):
    """File-name version of a keyword. When something is lost (c++, non-Latin letters, very long phrases) a short hash
    is added, so two different keywords never share a cache file."""
    clean = " ".join(text.lower().split())
    s = re.sub(r"[^a-z0-9]+", "-", clean).strip("-")[:80]
    return s if s.replace("-", " ") == clean else f"{s or 'keyword'}-{hashlib.sha1(clean.encode('utf-8')).hexdigest()[:8]}"


def cache_path(day, keyword, location, language, depth, device, sandbox=False):
    """One file per keyword, location, language, depth and date - the name says what's inside."""
    dev = "" if device == "desktop" else f"_{device}"
    root = CACHE_DIR.parent / "serp-sandbox" if sandbox else CACHE_DIR
    return root / day / f"{slug(keyword)}_{location}_{language}_d{depth}{dev}.json"


# ----------------------------------------------------------------------------- commands
def cmd_balance(args):
    host = SANDBOX_HOST if args.sandbox else LIVE_HOST
    resp = call(host, USER_DATA_ENDPOINT)
    check_status(resp)
    result = resp["tasks"][0]["result"][0]
    money = result.get("money") or {}
    print(f"credentials OK · login: {result.get('login')} · balance: ${money.get('balance')}")
    return money.get("balance")


def cmd_serp(args):
    if args.location not in LOCATIONS:
        sys.exit(f"unknown location '{args.location}'. Known: {', '.join(LOCATIONS)} (add more in LOCATIONS).")
    day = dt.date.today().isoformat()
    path = cache_path(day, args.keyword, args.location, args.language, args.depth, args.device, args.sandbox)

    if path.exists() and not args.refresh:
        print(f"cache hit, no call made: {path.relative_to(HERE)}")
    else:
        est = price_per_request(args.depth)
        host = SANDBOX_HOST if args.sandbox else LIVE_HOST
        if args.sandbox:
            print("sandbox: dummy data, not billed")
        else:
            # Free balance check first: confirms credentials and that there is money on the account.
            balance = cmd_balance(args)
            print(f"estimated cost: ${est:.3f} (1 live SERP request, depth {args.depth})")
            if balance is not None and float(balance) < est:
                sys.exit("balance too low for this call")
            if not args.yes and input("make the paid call? [y/N] ").strip().lower() not in ("y", "yes"):
                sys.exit("stopped - nothing was charged")
        # Since Aug 2026 Google wraps result links in google.com/goto redirects. resolve_goto_urls makes DataForSEO
        # return the real destination URLs (adds at least 40 s per Live request, max 260 s), hence the 300 s timeout.
        task = {"keyword": args.keyword, "location_code": LOCATIONS[args.location],
                "language_code": args.language, "device": args.device, "depth": args.depth,
                "resolve_goto_urls": True,
                "resolve_poisoned_results": True}  # fixes results pages Google altered for bots (+1 base price)
        resp = call(host, SERP_ENDPOINT, [task])
        # Save the raw response BEFORE parsing anything. A parser bug now costs nothing.
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(resp, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"saved raw response: {path.relative_to(HERE)} · billed: ${resp.get('cost')}")
        try:
            check_status(resp)
        except DfsError:                                # keep the evidence, but never as a cache hit
            path.replace(path.with_name(path.name + ".failed"))
            raise

    rows = parse_file(path)
    db = db_for(args.sandbox)
    store(rows, db)
    show(rows, args.top, db)


def cmd_parse(args):
    """Re-parse every cached file - e.g. after adding a column. No calls, no cost."""
    files = sorted(CACHE_DIR.rglob("*.json"))
    total = 0
    for f in files:
        rows = parse_file(f)
        store(rows, DB_PATH)
        total += len(rows)
    print(f"parsed {len(files)} cached file(s) -> {total} row(s) in {DB_PATH.name}")


# ----------------------------------------------------------------------------- parse + store
def parse_file(path):
    """Cached JSON -> rows. Four levels: response -> tasks[] -> result[] -> items[].
    One row per item. No filtering, no scoring at this stage."""
    path = pathlib.Path(path)
    resp = json.loads(path.read_text(encoding="utf-8"))
    check_status(resp)
    day = path.parent.name                                    # cache folder = fetch date
    m = re.match(r"(.+)_([a-z]+)_([a-z-]+)_d(\d+)(?:_(\w+))?\.json$", path.name)
    location = m.group(2) if m else "?"
    rows = []
    for task in resp.get("tasks") or []:
        data = task.get("data") or {}
        for result in task.get("result") or []:
            for item in result.get("items") or []:
                # Always look at the type before reading anything else.
                rows.append({
                    "date": day,
                    "keyword": result.get("keyword") or data.get("keyword"),
                    "location": location,
                    "language": result.get("language_code") or data.get("language_code"),
                    "device": data.get("device", "desktop"),
                    "depth": int(data.get("depth") or (m.group(4) if m else 10)),
                    "rank_absolute": item.get("rank_absolute"),
                    "rank_group": item.get("rank_group"),
                    "type": item.get("type"),
                    "domain": item.get("domain"),
                    "url": item.get("url"),
                    "title": item.get("title"),
                })
    return rows


def store(rows, db_path):
    con = sqlite3.connect(db_path)
    con.executescript(SCHEMA)
    # Same day fetched twice -> the new row replaces the old one instead of doubling it.
    con.executemany("""INSERT OR REPLACE INTO serp_snapshot
        (date, keyword, location, language, device, depth, rank_absolute, rank_group, type, domain, url, title)
        VALUES (:date, :keyword, :location, :language, :device, :depth, :rank_absolute, :rank_group, :type,
                :domain, :url, :title)""", rows)
    con.commit()
    con.close()


def show(rows, top, db=None):
    print(f"\n{'abs':>3} {'grp':>3}  {'type':<18} {'domain':<28} title")
    for r in rows[:top]:
        print(f"{r['rank_absolute'] or '':>3} {r['rank_group'] or '':>3}  {(r['type'] or '')[:18]:<18} "
              f"{(r['domain'] or '')[:28]:<28} {(r['title'] or '')[:60]}")
    print(f"\n{len(rows)} item(s) stored in {(db or DB_PATH).name} · table serp_snapshot")


# ----------------------------------------------------------------------------- selftest
FAKE = {
    "status_code": 20000, "status_message": "Ok.", "cost": 0.004, "tasks_count": 1, "tasks_error": 0,
    "tasks": [{
        "status_code": 20000, "status_message": "Ok.", "cost": 0.004,
        "data": {"keyword": "burr grinder", "location_code": 2840, "language_code": "en", "device": "desktop", "depth": 10},
        "result": [{
            "keyword": "burr grinder", "language_code": "en", "location_code": 2840,
            "items": [
                {"type": "featured_snippet", "rank_group": 1, "rank_absolute": 1, "domain": "competitor-a.test",
                 "url": "https://competitor-a.test/guide/", "title": "What is a burr grinder?"},
                {"type": "organic", "rank_group": 1, "rank_absolute": 2, "domain": "competitor-b.test",
                 "url": "https://competitor-b.test/burr-grinders/", "title": "Burr grinders"},
                {"type": "people_also_ask", "rank_group": 1, "rank_absolute": 3, "domain": None, "url": None, "title": None},
                {"type": "organic", "rank_group": 2, "rank_absolute": 4, "domain": "example-shop.test",
                 "url": "https://example-shop.test/grinders/", "title": "Grinders - Example Shop"},
            ]}]}]}


def cmd_selftest(_args):
    global CACHE_DIR, DB_PATH, SANDBOX_DB_PATH
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dfs-selftest-"))
    CACHE_DIR, DB_PATH, SANDBOX_DB_PATH = tmp / "cache" / "serp", tmp / "seo.db", tmp / "seo-sandbox.db"
    assert db_for(True) != db_for(False) and db_for(False) == DB_PATH, "sandbox rows must not share seo.db"
    assert cache_path("2026-10-10", "x", "us", "en", 10, "desktop", sandbox=True).parent.parent.name == "serp-sandbox"
    assert price_per_request(10) == 0.004 and price_per_request(30) == 0.008
    p = cache_path("2026-10-10", "burr grinder", "us", "en", 10, "desktop")
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(FAKE), encoding="utf-8")
    assert p.name == "burr-grinder_us_en_d10.json", p.name
    rows = parse_file(p)
    assert len(rows) == 4 and rows[1]["type"] == "organic" and rows[1]["rank_group"] == 1 and rows[1]["rank_absolute"] == 2
    store(rows, DB_PATH)
    store(rows, DB_PATH)                                   # second store must not double the rows
    n = sqlite3.connect(DB_PATH).execute("SELECT COUNT(*) FROM serp_snapshot").fetchone()[0]
    assert n == 4, n
    bad = json.loads(json.dumps(FAKE))
    bad["tasks"][0]["status_code"] = 40501
    bad["tasks"][0]["status_message"] = "Invalid Field"
    try:
        check_status(bad)
        raise AssertionError("a failed task must raise")
    except DfsError:
        pass
    show(rows, 10)
    print(f"selftest OK (temp files in {tmp})")


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("balance", help="free call: check credentials and balance")
    b.add_argument("--sandbox", action="store_true")
    s = sub.add_parser("serp", help="one live SERP request (cache first), parse, store")
    s.add_argument("keyword")
    s.add_argument("--location", default="us", help="label from LOCATIONS (default: us)")
    s.add_argument("--language", default="en")
    s.add_argument("--device", default="desktop", choices=["desktop", "mobile"])
    s.add_argument("--depth", type=int, default=10, help="results to fetch; 10 = first page (default)")
    s.add_argument("--sandbox", action="store_true", help="use the sandbox host (dummy data, not billed)")
    s.add_argument("--refresh", action="store_true", help="ignore today's cache file and pay for a new call")
    s.add_argument("--yes", action="store_true", help="skip the confirmation prompt (use with care)")
    s.add_argument("--top", type=int, default=15, help="rows to print")
    sub.add_parser("parse", help="re-parse all cached files into the database (no calls)")
    sub.add_parser("selftest", help="offline test with a fake response")
    args = ap.parse_args()
    try:
        {"balance": cmd_balance, "serp": cmd_serp, "parse": cmd_parse, "selftest": cmd_selftest}[args.cmd](args)
    except DfsError as e:
        sys.exit(f"DataForSEO error: {e}")


if __name__ == "__main__":
    main()
