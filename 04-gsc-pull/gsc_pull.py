#!/usr/bin/env python3
"""gsc_pull.py — pull your own Google Search Console data into SQLite, every day.

From "AI SEO In Detail", Episode 4: Google Search Console API — Pull Your Own Data
(youtube.com/@AISEOInDetail).

What it does, for every date in the window (one date per call keeps each call small):
  1. date only            -> gsc_site_day   (complete site total, for the sanity check)
  2. date + page          -> gsc_page_day   (complete page totals)
  3. date + page + query  -> gsc_query_day  (the detail; hidden/rare queries are left out by Google)
  Each pull pages through ALL rows (rowLimit 25 000 + startRow) until a call comes back short/empty,
  saves every raw response as JSON in cache/ BEFORE parsing, and replaces that day's rows in the
  database, so pulling the same day twice never doubles anything.

Access: a Google Cloud service account with the Search Console API enabled, added as a user
(Restricted is enough) on your property. The script uses the read-only scope.

Credentials (environment variables only - nothing secret in this file):
  export GSC_KEY_FILE="$HOME/.gsc-service-account.json"   # path to the JSON key, outside the project
                                                           # (GOOGLE_APPLICATION_CREDENTIALS also works)
  export GSC_SITE="example-shop.test"                      # optional default for --site

--site is either a bare domain (example-shop.test -> the DOMAIN property: every subdomain and protocol)
or a URL prefix with protocol and trailing slash (https://www.example-shop.test/ -> only that prefix).
Query the same property you look at in the interface.

Examples:
  python3 gsc_pull.py sites                                  # which properties can the service account read?
  python3 gsc_pull.py pull --site example-shop.test          # the last 5 days (default), upsert
  python3 gsc_pull.py pull --start 2026-09-01 --end 2026-09-30   # backfill a range
  python3 gsc_pull.py check --days 14                        # site vs page vs query totals, row counts
  python3 gsc_pull.py export --days 28 --by query,page --out queries.csv    # CSV for the other kits, no API calls
  python3 gsc_pull.py reparse                                # rebuild the tables from cache/, no API calls
  python3 gsc_pull.py selftest                               # offline test with a fake API, no key needed

`pull` without dates fetches only the last 5 days. For a 28-against-28-day comparison you need 56+ days:
  python3 gsc_pull.py pull --start <59 days ago> --end <3 days ago>        # dates as YYYY-MM-DD

Daily cron (05:00): pull the last five days and overwrite them, because recent days are not final.
Cron does not see your exported variables, so give the key file AND the property in the line:
  0 5 * * *  cd /path/to/gsc-pull && GSC_KEY_FILE=$HOME/.gsc-service-account.json /path/to/venv/bin/python gsc_pull.py pull --site example-shop.test >> pull.log 2>&1

Requires: pip install google-api-python-client google-auth
"""
import argparse
import csv
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import sqlite3
import statistics
import sys
import tempfile

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]   # read-only: a bug can't change anything
ROW_LIMIT = 25000          # max rows per call; page with startRow
MAX_PAGES = 400            # safety stop (10 million rows per date and pull)

HERE = pathlib.Path(__file__).resolve().parent
DB_PATH = HERE / "gsc.db"
CACHE_DIR = HERE / "cache" / "gsc"
SCHEMA_FILE = HERE / "schema.sql"

# pull name -> (dimensions, table, key columns besides site/date)
PULLS = {
    "site":  (["date"], "gsc_site_day", []),
    "page":  (["date", "page"], "gsc_page_day", ["page"]),
    "query": (["date", "page", "query"], "gsc_query_day", ["page", "query"]),
}


# ----------------------------------------------------------------------------- access
def site_url(site):
    """Bare domain -> domain property id; URL prefix stays as it is."""
    site = (site or "").strip()
    if not site:
        sys.exit("No property. Use --site or set GSC_SITE (see the docstring).")
    if site.startswith(("http://", "https://")):
        return site if site.endswith("/") else site + "/"
    if ":" in site:                                   # already a full domain-property id
        return site
    return ":".join(("sc-domain", site))              # the API's id for a domain property


def get_service():
    key = os.environ.get("GSC_KEY_FILE") or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if not key or not pathlib.Path(key).expanduser().exists():
        sys.exit("Set GSC_KEY_FILE to the path of your service account JSON key (kept outside the project).")
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
    except ImportError:
        sys.exit("Missing packages: pip install google-api-python-client google-auth")
    creds = service_account.Credentials.from_service_account_file(str(pathlib.Path(key).expanduser()), scopes=SCOPES)
    return build("searchconsole", "v1", credentials=creds, cache_discovery=False)


# ----------------------------------------------------------------------------- database
def connect(db_path):
    con = sqlite3.connect(db_path)
    con.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    return con


def store_day(con, site, day, pull, rows, data_state):
    """Replace one site/date/pull in a single transaction (an upsert of the whole day):
    re-pulling a day overwrites it, and rows that vanished from Google's data vanish here too."""
    dims, table, keycols = PULLS[pull]
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    records = []
    for r in rows:
        keys = dict(zip(dims, r["keys"]))
        records.append([site, keys["date"]] + [keys[k] for k in keycols] +
                       [int(r.get("clicks", 0)), int(r.get("impressions", 0)), r.get("ctr"), r.get("position"),
                        data_state, now])
    cols = ["site", "date"] + keycols + ["clicks", "impressions", "ctr", "position", "data_state", "pulled_at"]
    with con:
        con.execute(f"DELETE FROM {table} WHERE site = ? AND date = ?", (site, day))
        con.executemany(f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                        records)
    return len(records)


# ----------------------------------------------------------------------------- pulling
def cache_dir_for(site, day):
    return CACHE_DIR / re.sub(r"[^A-Za-z0-9.-]+", "_", site).strip("_") / day


def pull_day(service, site, day, pull, data_state, search_type="web"):
    """All rows for one date and one pull, page by page. Raw JSON is saved before parsing.
    Returns None when Google has nothing for a day you already have: old data is never replaced with an empty answer
    (Search Console forgets days after about 16 months, your archive must not)."""
    dims = PULLS[pull][0]
    folder = cache_dir_for(site, day)
    rows, docs, start = [], [], 0
    for page_no in range(MAX_PAGES):
        body = {"startDate": day, "endDate": day, "dimensions": dims, "type": search_type,
                "rowLimit": ROW_LIMIT, "startRow": start, "dataState": data_state}
        resp = service.searchanalytics().query(siteUrl=site, body=body).execute()
        docs.append({"siteUrl": site, "request": body, "response": resp})
        batch = resp.get("rows", [])
        rows.extend(batch)
        if len(batch) < ROW_LIMIT:                      # short or empty page = the last one
            break
        start += len(batch)
    else:
        print(f"  warning: stopped after {MAX_PAGES} pages for {day} {pull}", file=sys.stderr)
    old = sorted(folder.glob(f"{pull}_[0-9][0-9][0-9].json"))
    if not rows and any(json.loads(f.read_text(encoding="utf-8"))["response"].get("rows") for f in old):
        return None
    folder.mkdir(parents=True, exist_ok=True)
    for f in old:                                       # all pages are in: now the re-pull replaces the day's cache
        f.unlink()
    for page_no, doc in enumerate(docs):
        (folder / f"{pull}_{page_no:03d}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return rows


def date_window(args):
    if args.start:
        start = dt.date.fromisoformat(args.start)
        end = dt.date.fromisoformat(args.end) if args.end else start
    else:
        # The last 2-3 days are usually missing or not final. End `lag` days back,
        # and re-pull `days` days so recent numbers get overwritten when they settle.
        end = dt.date.today() - dt.timedelta(days=args.lag)
        start = end - dt.timedelta(days=args.days - 1)
    if start > end:
        sys.exit("start date is after end date")
    return [(start + dt.timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]


def cmd_pull(args, service=None):
    site = site_url(args.site)
    service = service or get_service()
    data_state = "all" if args.fresh else "final"
    con = connect(DB_PATH)
    for day in date_window(args):
        counts = []
        for pull in ("site", "page", "query"):
            rows = pull_day(service, site, day, pull, data_state)
            if rows == [] and con.execute(f"SELECT 1 FROM {PULLS[pull][1]} WHERE site = ? AND date = ? LIMIT 1", (site, day)).fetchone():
                rows = None                              # cache/ is gone, but the database has this day: keep it
            if rows is None:
                print(f"  {day} {pull}: Google returned nothing, your saved data is kept")
                counts.append(0)
                continue
            counts.append(store_day(con, site, day, pull, rows, data_state))
        print(f"{day}  site {counts[0]} row · page {counts[1]:>6} rows · query {counts[2]:>6} rows")
    con.close()


def cmd_reparse(args):
    """Rebuild the tables from the cached raw JSON - e.g. after a parser change. No API calls."""
    con = connect(DB_PATH)
    n = 0
    for folder in sorted(p for p in CACHE_DIR.glob("*/*") if p.is_dir()):
        for pull in PULLS:
            files = sorted(folder.glob(f"{pull}_[0-9][0-9][0-9].json"))
            if not files:
                continue
            docs = [json.loads(f.read_text(encoding="utf-8")) for f in files]
            # the property is stored in every cached file; --site overrides it
            prop = site_url(args.site) if args.site else docs[0]["siteUrl"]
            rows = [r for d in docs for r in d["response"].get("rows", [])]
            n += store_day(con, prop, folder.name, pull, rows, docs[0]["request"].get("dataState"))
    con.close()
    print(f"reparsed {n} rows from {CACHE_DIR}")


EXPORTS = {   # --by -> (table, group columns, CSV headers)
    "query": ("gsc_query_day", ["query"], ["query"]),
    "query,page": ("gsc_query_day", ["query", "page"], ["query", "page"]),
    "page": ("gsc_page_day", ["page"], ["page"]),
    "date": ("gsc_site_day", ["date"], ["Date"]),
}


def cmd_export(args):
    """Totals for a period as CSV, from the database only. Position is impression-weighted.
    --by date gives Date, Clicks, Impressions, Position: the column order of the Daily sheet in episode 13."""
    con = connect(DB_PATH)
    table, keys, heads = EXPORTS[args.by]
    last = con.execute(f"SELECT MAX(date) FROM {table} WHERE site = ?", (site_url(args.site),)).fetchone()[0]
    if not last:
        sys.exit("no data for that property yet - run pull first")
    end = args.end or last
    start = args.start or (dt.date.fromisoformat(end) - dt.timedelta(days=args.days - 1)).isoformat()
    rows = con.execute(
        f"SELECT {', '.join(keys)}, SUM(clicks), SUM(impressions), SUM(clicks) * 1.0 / NULLIF(SUM(impressions), 0), "
        f"SUM(position * impressions) / NULLIF(SUM(impressions), 0) FROM {table} "
        f"WHERE site = ? AND date BETWEEN ? AND ? GROUP BY {', '.join(keys)} ORDER BY "
        + ("date" if args.by == "date" else "SUM(impressions) DESC"), (site_url(args.site), start, end)).fetchall()
    con.close()
    k = len(keys)
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if args.by == "date":
            w.writerow(["Date", "Clicks", "Impressions", "Position"])
            w.writerows([r[0], r[1], r[2], round(r[4] or 0, 2)] for r in rows)
        else:
            w.writerow(heads + ["clicks", "impressions", "ctr", "position"])
            w.writerows([*r[:k], r[k], r[k + 1], round(r[k + 2] or 0, 5), round(r[k + 3] or 0, 2)] for r in rows)
    print(f"wrote {args.out}: {len(rows)} rows, {start} to {end}")
    return rows


def cmd_check(args):
    """Compare site total vs page sum vs query sum per day, and flag suspicious row counts."""
    con = connect(DB_PATH)
    params, where = [], ""
    if args.site:
        where, params = "WHERE site = ?", [site_url(args.site)]
    rows = con.execute(f"SELECT site, date, site_clicks, page_clicks, query_clicks, page_rows, query_rows, data_state "
                       f"FROM v_daily_check {where} ORDER BY site, date DESC LIMIT ?", params + [args.days]).fetchall()
    if not rows:
        sys.exit("no data yet - run pull first")
    med_rows = statistics.median(r[6] for r in rows) or 1
    med_clicks = statistics.median(r[2] for r in rows) or 1
    print(f"{'date':<11} {'site':>8} {'pages':>8} {'queries':>8} {'q-share':>8} {'q-rows':>8}  note")
    for site, day, sc, pc, qc, pr, qr, state in sorted(rows, key=lambda r: r[1]):
        notes = []
        if sc and pc is not None and abs((pc or 0) - sc) > 0.02 * sc:
            notes.append("page sum differs from site total >2%")
        if qr < 0.5 * med_rows and sc >= 0.5 * med_clicks:
            notes.append("few query rows, normal clicks: pagination bug?")
        if state == "all":
            notes.append("preliminary data")
        share = f"{(qc or 0) / sc:.0%}" if sc else "-"
        print(f"{day:<11} {sc:>8} {pc or 0:>8} {qc or 0:>8} {share:>8} {qr:>8}  {'; '.join(notes)}")
    print("\nThe query sum is always lower than the site total: hidden and rare queries are left out.\n"
          "Pick one complete day and compare the site total with the interface once.")
    con.close()


def cmd_sites(args):
    service = get_service()
    for s in service.sites().list().execute().get("siteEntry", []):
        print(f"{s.get('permissionLevel', ''):<22} {s.get('siteUrl')}")


# ----------------------------------------------------------------------------- selftest
class _FakeQuery:
    def __init__(self, resp): self.resp = resp
    def execute(self): return self.resp


class _FakeSearchAnalytics:
    """Pretends to be the API for one day: 1 site row, 5 page rows, 7 query rows (lower clicks)."""
    def __init__(self): self.calls = 0
    def query(self, siteUrl, body):
        self.calls += 1
        dims, day = body["dimensions"], body["startDate"]
        if dims == ["date"]:
            data = [{"keys": [day], "clicks": 50, "impressions": 4000, "ctr": 0.0125, "position": 9.1}]
        elif dims == ["date", "page"]:
            data = [{"keys": [day, f"https://www.example-shop.test/p{i}/"], "clicks": 10, "impressions": 800,
                     "ctr": 0.0125, "position": 8.0 + i} for i in range(5)]
        else:
            data = [{"keys": [day, f"https://www.example-shop.test/p{i % 5}/", f"demo query {i}"], "clicks": 2,
                     "impressions": 100, "ctr": 0.02, "position": 7.5} for i in range(7)]
        s = body["startRow"]
        return _FakeQuery({"rows": data[s:s + body["rowLimit"]]} if data[s:s + body["rowLimit"]] else {})


class _FakeService:
    def __init__(self): self.sa = _FakeSearchAnalytics()
    def searchanalytics(self): return self.sa


def cmd_selftest(_args):
    global DB_PATH, CACHE_DIR, ROW_LIMIT
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="gsc-selftest-"))
    DB_PATH, CACHE_DIR, ROW_LIMIT = tmp / "gsc.db", tmp / "cache" / "gsc", 3      # tiny limit forces pagination
    a = argparse.Namespace(site="example-shop.test", start="2026-10-01", end="2026-10-02", days=5, lag=2, fresh=False)
    svc = _FakeService()
    cmd_pull(a, svc)
    cmd_pull(a, svc)                                                             # re-pull must not double rows
    con = sqlite3.connect(DB_PATH)
    got = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("gsc_site_day", "gsc_page_day", "gsc_query_day")}
    assert got == {"gsc_site_day": 2, "gsc_page_day": 10, "gsc_query_day": 14}, got
    sc, pc, qc = con.execute("SELECT site_clicks, page_clicks, query_clicks FROM v_daily_check WHERE date='2026-10-01'").fetchone()
    assert (sc, pc, qc) == (50, 50, 14), (sc, pc, qc)
    con.execute("DELETE FROM gsc_query_day"); con.commit(); con.close()
    cmd_reparse(argparse.Namespace(site=None))                                   # rebuild from cache, no calls
    calls_before = svc.sa.calls
    n = sqlite3.connect(DB_PATH).execute("SELECT COUNT(*) FROM gsc_query_day").fetchone()[0]
    assert n == 14 and svc.sa.calls == calls_before, n
    assert site_url("https://www.example-shop.test") == "https://www.example-shop.test/"
    cmd_check(argparse.Namespace(site="example-shop.test", days=14))
    x = argparse.Namespace(site="example-shop.test", by="query,page", days=28, start=None, end=None, out=str(tmp / "q.csv"))
    assert sum(r[2] for r in cmd_export(x)) == 28                                # 14 rows x 2 clicks
    x.by, x.out = "date", str(tmp / "d.csv")
    cmd_export(x)
    assert (tmp / "d.csv").read_text(encoding="utf-8").startswith("Date,Clicks,Impressions,Position")
    class _Empty(_FakeService):                                                  # Google has forgotten the day
        def searchanalytics(self): return type("E", (), {"query": lambda s, siteUrl, body: _FakeQuery({})})()
    cmd_pull(a, _Empty())
    assert sqlite3.connect(DB_PATH).execute("SELECT COUNT(*) FROM gsc_query_day").fetchone()[0] == 14, "archive was wiped"
    shutil.rmtree(CACHE_DIR)                                                     # same thing with cache/ deleted
    cmd_pull(a, _Empty())
    assert sqlite3.connect(DB_PATH).execute("SELECT COUNT(*) FROM gsc_query_day").fetchone()[0] == 14, "archive was wiped"
    print(f"\nselftest OK · pagination, upsert, cache and reparse work (temp files in {tmp})")


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pull", help="pull site/page/query data per day and upsert")
    p.add_argument("--site", default=os.environ.get("GSC_SITE"))
    p.add_argument("--days", type=int, default=5, help="days to (re)pull, ending --lag days ago (default 5)")
    p.add_argument("--lag", type=int, default=2, help="skip the most recent N days (default 2)")
    p.add_argument("--start", help="YYYY-MM-DD (backfill; overrides --days)")
    p.add_argument("--end", help="YYYY-MM-DD (default: same as --start)")
    p.add_argument("--fresh", action="store_true", help="dataState=all: include preliminary data that can still change")
    r = sub.add_parser("reparse", help="rebuild tables from cache/ (no API calls)")
    r.add_argument("--site", default=None, help="force the property id (default: the one stored in each cached file)")
    x = sub.add_parser("export", help="CSV for a period from your database (no API calls)")
    x.add_argument("--site", default=os.environ.get("GSC_SITE"))
    x.add_argument("--by", default="query", choices=list(EXPORTS))
    x.add_argument("--days", type=int, default=28, help="period length, ending on the newest stored day (default 28)")
    x.add_argument("--start", help="YYYY-MM-DD (overrides --days)")
    x.add_argument("--end", help="YYYY-MM-DD (default: the newest stored day)")
    x.add_argument("--out", default="queries.csv")
    c = sub.add_parser("check", help="sanity check: totals and row counts per day")
    c.add_argument("--site", default=os.environ.get("GSC_SITE"))
    c.add_argument("--days", type=int, default=14)
    sub.add_parser("sites", help="list the properties the service account can read")
    sub.add_parser("selftest", help="offline test with a fake API")
    args = ap.parse_args()
    {"pull": cmd_pull, "reparse": cmd_reparse, "check": cmd_check, "export": cmd_export, "sites": cmd_sites,
     "selftest": cmd_selftest}[args.cmd](args)


if __name__ == "__main__":
    main()
