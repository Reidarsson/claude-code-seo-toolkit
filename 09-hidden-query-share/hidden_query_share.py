#!/usr/bin/env python3
"""hidden_query_share.py — how much of each page's Search Console traffic can you actually see at query level?

From "AI SEO In Detail", Episode 9: Why Query Reports Lie — Page-Level vs Query-Level Data
(youtube.com/@AISEOInDetail).

For one window (default: the last 28 complete days) it makes four pulls through the Search Console API:
  1. no dimensions   -> the site total (complete: hidden queries are included)
  2. query           -> every visible query row, summed (hidden queries are left out by Google)
  3. page            -> page totals (complete, counted per page)
  4. page + query    -> the visible queries of every page
Every pull pages through ALL rows (rowLimit 25 000 + startRow) and saves each raw response as JSON in
cache/ BEFORE parsing. Then it prints, for the site and for every page:

  visible share = clicks from the queries you can see / the page's total clicks

High share: query-level conclusions on that page are solid. Low share: treat query analysis as a hint.
The same ratio is shown for impressions. Pages and queries are both counted per page in pulls 3 and 4,
so the two numbers are comparable; never compare a page number with a query-view number (pull 2).

Credentials (environment variables only - nothing secret in this file):
  export GSC_KEY_FILE="$HOME/.gsc-service-account.json"   # path to the JSON key, outside the project
                                                           # (GOOGLE_APPLICATION_CREDENTIALS also works)
  export GSC_SITE="example-city-stats.com"                 # optional default for --site

--site is either a bare domain (example-city-stats.com -> the DOMAIN property) or a URL prefix with
protocol and trailing slash (https://www.example-city-stats.com/ -> only that prefix).

Examples:
  python3 hidden_query_share.py selftest                    # offline test with a fake API, no key needed
  python3 hidden_query_share.py sites                       # which properties can the service account read?
  python3 hidden_query_share.py run                         # last 28 complete days, pull + report + CSV
  python3 hidden_query_share.py run --start 2026-09-10 --end 2026-10-07
  python3 hidden_query_share.py report --top 25             # re-read the cache, no API calls

Requires: pip install google-api-python-client google-auth     (Python 3.9+)
"""
import argparse
import csv
import datetime as dt
import json
import os
import pathlib
import re
import sys
import tempfile

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]   # read-only: a bug can't change anything
ROW_LIMIT = 25000          # max rows per call; page with startRow
MAX_PAGES = 400            # safety stop

HERE = pathlib.Path(__file__).resolve().parent
CACHE_DIR = HERE / "cache" / "gsc"
CSV_PATH = HERE / "hidden_query_share.csv"

# pull name -> dimensions
PULLS = {"site": [], "query": ["query"], "page": ["page"], "page_query": ["page", "query"]}

SOLID, PARTIAL = 0.60, 0.30   # visible-share thresholds for the verdict column (your call - adjust)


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


# ----------------------------------------------------------------------------- pulling
def window(args):
    if args.start:
        start = dt.date.fromisoformat(args.start)
        end = dt.date.fromisoformat(args.end) if args.end else start + dt.timedelta(days=args.days - 1)
    else:
        # the last 2-3 days are usually missing or not final: end `lag` days back
        end = dt.date.today() - dt.timedelta(days=args.lag)
        start = end - dt.timedelta(days=args.days - 1)
    if start > end:
        sys.exit("start date is after end date")
    return start.isoformat(), end.isoformat()


def cache_dir_for(site, start, end):
    return CACHE_DIR / re.sub(r"[^A-Za-z0-9.-]+", "_", site).strip("_") / f"{start}_{end}"


def pull(service, site, start, end, name, search_type="web"):
    """All rows for one pull over the whole window, page by page. Raw JSON is saved before parsing."""
    folder = cache_dir_for(site, start, end)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(f"{name}.*.json"):          # a re-pull replaces the cache too
        old.unlink()
    rows, offset = [], 0
    for page_no in range(MAX_PAGES):
        body = {"startDate": start, "endDate": end, "dimensions": PULLS[name], "type": search_type,
                "rowLimit": ROW_LIMIT, "startRow": offset, "dataState": "final"}
        resp = service.searchanalytics().query(siteUrl=site, body=body).execute()
        (folder / f"{name}.{page_no:03d}.json").write_text(
            json.dumps({"siteUrl": site, "request": body, "response": resp}, ensure_ascii=False), encoding="utf-8")
        batch = resp.get("rows", [])
        rows.extend(batch)
        if len(batch) < ROW_LIMIT or not PULLS[name]:   # short page = the last one (no dimensions = 1 row)
            break
        offset += len(batch)
    else:
        print(f"  warning: stopped after {MAX_PAGES} pages for {name}", file=sys.stderr)
    return rows


def load_cache(folder):
    data = {}
    for name in PULLS:
        files = sorted(folder.glob(f"{name}.*.json"))
        if not files:
            sys.exit(f"cache incomplete: no {name}.*.json in {folder} - run `run` first")
        data[name] = [r for f in files for r in json.loads(f.read_text(encoding="utf-8"))["response"].get("rows", [])]
    return data


# ----------------------------------------------------------------------------- analysis
def share(part, whole):
    return part / whole if whole else None


def verdict(s):
    if s is None:
        return "-"
    return "solid" if s >= SOLID else ("partial" if s >= PARTIAL else "hint only")


def analyse(data):
    total = data["site"][0] if data["site"] else {"clicks": 0, "impressions": 0}
    site = {
        "clicks": int(total.get("clicks", 0)), "impressions": int(total.get("impressions", 0)),
        "query_clicks": sum(int(r.get("clicks", 0)) for r in data["query"]),
        "query_impressions": sum(int(r.get("impressions", 0)) for r in data["query"]),
        "query_rows": len(data["query"]),
        "page_clicks": sum(int(r.get("clicks", 0)) for r in data["page"]),
        "page_impressions": sum(int(r.get("impressions", 0)) for r in data["page"]),
    }
    pages = {r["keys"][0]: {"page": r["keys"][0], "clicks": int(r.get("clicks", 0)),
                            "impressions": int(r.get("impressions", 0)),
                            "visible_clicks": 0, "visible_impressions": 0, "visible_queries": 0}
             for r in data["page"]}
    for r in data["page_query"]:
        p = pages.setdefault(r["keys"][0], {"page": r["keys"][0], "clicks": 0, "impressions": 0,
                                            "visible_clicks": 0, "visible_impressions": 0, "visible_queries": 0})
        p["visible_clicks"] += int(r.get("clicks", 0))
        p["visible_impressions"] += int(r.get("impressions", 0))
        p["visible_queries"] += 1
    for p in pages.values():
        p["click_share"] = share(p["visible_clicks"], p["clicks"])
        p["impression_share"] = share(p["visible_impressions"], p["impressions"])
        p["verdict"] = verdict(p["click_share"])
    return site, sorted(pages.values(), key=lambda p: (-p["clicks"], p["page"]))


def pct(x):
    return f"{x:.1%}" if x is not None else "-"


def report(site, pages, start, end, top, min_clicks, csv_path):
    print(f"\nWindow {start} - {end}\n")
    print(f"Site total            {site['clicks']:>10,} clicks {site['impressions']:>12,} impressions")
    print(f"Sum of visible queries{site['query_clicks']:>10,} clicks {site['query_impressions']:>12,} impressions"
          f"   ({site['query_rows']:,} query rows)")
    print(f"Visible share         {pct(share(site['query_clicks'], site['clicks'])):>10} "
          f"       {pct(share(site['query_impressions'], site['impressions'])):>12}")
    print(f"Sum of page rows      {site['page_clicks']:>10,} clicks {site['page_impressions']:>12,} impressions"
          f"   (counted per page - don't mix it with the query view)\n")
    shown = [p for p in pages if p["clicks"] >= min_clicks][:top]
    w = max([len(p["page"]) for p in shown] + [4])
    w = min(w, 70)
    print(f"{'page':<{w}} {'clicks':>8} {'visible':>8} {'share':>7} {'impr':>10} {'visible':>10} {'share':>7}  verdict")
    for p in shown:
        page = p["page"] if len(p["page"]) <= w else "…" + p["page"][-(w - 1):]
        print(f"{page:<{w}} {p['clicks']:>8,} {p['visible_clicks']:>8,} {pct(p['click_share']):>7} "
              f"{p['impressions']:>10,} {p['visible_impressions']:>10,} {pct(p['impression_share']):>7}  {p['verdict']}")
    if not shown:
        print(f"(no page with at least {min_clicks} clicks)")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        cols = ["page", "clicks", "visible_clicks", "click_share", "impressions", "visible_impressions",
                "impression_share", "visible_queries", "verdict"]
        wr = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        wr.writeheader()
        for p in pages:
            wr.writerow({**p, "click_share": round(p["click_share"], 4) if p["click_share"] is not None else "",
                         "impression_share": round(p["impression_share"], 4) if p["impression_share"] is not None else ""})
    print(f"\nAll {len(pages):,} pages -> {csv_path}")
    print(f"Verdict on click share: solid >= {SOLID:.0%}, partial >= {PARTIAL:.0%}, else hint only.\n"
          "The missing part is the long tail: rare searches Google never shows as query rows.")


# ----------------------------------------------------------------------------- commands
def cmd_run(args, service=None):
    site = site_url(args.site)
    start, end = window(args)
    service = service or get_service()
    for name in PULLS:
        rows = pull(service, site, start, end, name)
        print(f"pulled {name:<10} {len(rows):>8,} rows")
    s, pages = analyse(load_cache(cache_dir_for(site, start, end)))
    report(s, pages, start, end, args.top, args.min_clicks, pathlib.Path(args.csv))
    return s, pages


def cmd_report(args):
    """Re-read the newest cached window (or --start/--end) - no API calls."""
    site = site_url(args.site)
    base = CACHE_DIR / re.sub(r"[^A-Za-z0-9.-]+", "_", site).strip("_")
    if args.start:
        start, end = window(args)
        folder = base / f"{start}_{end}"
    else:
        folders = sorted(p for p in base.glob("*_*") if p.is_dir())
        if not folders:
            sys.exit(f"no cache for {site} - run `run` first")
        folder = folders[-1]
        start, end = folder.name.split("_")
    s, pages = analyse(load_cache(folder))
    report(s, pages, start, end, args.top, args.min_clicks, pathlib.Path(args.csv))


def cmd_sites(_args):
    service = get_service()
    for s in service.sites().list().execute().get("siteEntry", []):
        print(f"{s.get('permissionLevel', ''):<22} {s.get('siteUrl')}")


# ----------------------------------------------------------------------------- selftest
class _FakeQuery:
    def __init__(self, resp): self.resp = resp
    def execute(self): return self.resp


class _FakeSearchAnalytics:
    """One fake property: 3 pages; the site total includes clicks from hidden queries the rows never show."""
    PQ = [("https://example-city-stats.com/", "keyword-101", 30, 900),
          ("https://example-city-stats.com/", "keyword-102", 10, 400),
          ("https://example-city-stats.com/p-22cf2/", "keyword-201", 20, 1000),
          ("https://example-city-stats.com/p-22cf2/", "keyword-202", 5, 300),
          ("https://example-city-stats.com/p-22cf2/", "keyword-203", 3, 200),
          ("https://example-city-stats.com/p-9e80a/", "keyword-301", 1, 50)]
    PAGES = {"https://example-city-stats.com/": (50, 2000), "https://example-city-stats.com/p-22cf2/": (100, 3000),
             "https://example-city-stats.com/p-9e80a/": (10, 500)}

    def __init__(self): self.calls = 0

    def query(self, siteUrl, body):
        self.calls += 1
        dims = body["dimensions"]
        if dims == []:
            data = [{"clicks": 158, "impressions": 5400}]          # a bit below the page sum, like real data
        elif dims == ["query"]:
            agg = {}
            for _, q, c, i in self.PQ:
                a = agg.setdefault(q, [0, 0]); a[0] += c; a[1] += i
            data = [{"keys": [q], "clicks": c, "impressions": i} for q, (c, i) in agg.items()]
        elif dims == ["page"]:
            data = [{"keys": [p], "clicks": c, "impressions": i} for p, (c, i) in self.PAGES.items()]
        else:
            data = [{"keys": [p, q], "clicks": c, "impressions": i} for p, q, c, i in self.PQ]
        s = body["startRow"]
        chunk = data[s:s + body["rowLimit"]]
        return _FakeQuery({"rows": chunk} if chunk else {})


class _FakeService:
    def __init__(self): self.sa = _FakeSearchAnalytics()
    def searchanalytics(self): return self.sa


def cmd_selftest(_args):
    global CACHE_DIR, ROW_LIMIT
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="hqs-selftest-"))
    CACHE_DIR, ROW_LIMIT = tmp / "cache" / "gsc", 2          # tiny limit forces pagination
    a = argparse.Namespace(site="example-city-stats.com", start="2026-09-10", end="2026-10-07", days=28, lag=2,
                           top=10, min_clicks=0, csv=str(tmp / "out.csv"))
    svc = _FakeService()
    site, pages = cmd_run(a, svc)
    assert site["clicks"] == 158 and site["query_clicks"] == 69 and site["query_rows"] == 6, site
    by = {p["page"].rsplit("/", 2)[-2] or "home": p for p in pages}
    home, p22, p9e = by["example-city-stats.com"], by["p-22cf2"], by["p-9e80a"]
    assert (home["visible_clicks"], home["click_share"]) == (40, 0.8) and home["verdict"] == "solid", home
    assert p22["visible_clicks"] == 28 and abs(p22["click_share"] - 0.28) < 1e-9 and p22["verdict"] == "hint only", p22
    assert p9e["visible_queries"] == 1 and p9e["verdict"] == "hint only", p9e
    assert [p["page"] for p in pages][0].endswith("/p-22cf2/"), "pages must be sorted by clicks"
    calls = svc.sa.calls
    assert calls >= 7, calls                                  # pagination happened (6 query rows / limit 2)
    cmd_report(argparse.Namespace(site="example-city-stats.com", start=None, end=None, days=28, lag=2,
                                  top=10, min_clicks=0, csv=str(tmp / "out2.csv")))
    assert svc.sa.calls == calls, "report must not call the API"
    rows = list(csv.DictReader(open(tmp / "out2.csv", encoding="utf-8")))
    assert len(rows) == 3 and rows[0]["verdict"] == "hint only", rows
    assert site_url("https://www.example-city-stats.com") == "https://www.example-city-stats.com/"
    print(f"\nselftest OK · pagination, cache, report-from-cache and share maths work (temp files in {tmp})")


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, hlp in (("run", "pull the window and report"), ("report", "report from cache/ (no API calls)")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("--site", default=os.environ.get("GSC_SITE"))
        p.add_argument("--days", type=int, default=28, help="window length in days (default 28)")
        p.add_argument("--lag", type=int, default=3, help="end the window N days ago (default 3)")
        p.add_argument("--start", help="YYYY-MM-DD (overrides the default window)")
        p.add_argument("--end", help="YYYY-MM-DD (default: start + days - 1)")
        p.add_argument("--top", type=int, default=20, help="pages to print, by clicks (default 20)")
        p.add_argument("--min-clicks", type=int, default=20, help="only print pages with at least N clicks (default 20)")
        p.add_argument("--csv", default=str(CSV_PATH), help="CSV with every page (default hidden_query_share.csv)")
    sub.add_parser("sites", help="list the properties the service account can read")
    sub.add_parser("selftest", help="offline test with a fake API")
    args = ap.parse_args()
    {"run": cmd_run, "report": cmd_report, "sites": cmd_sites, "selftest": cmd_selftest}[args.cmd](args)


if __name__ == "__main__":
    main()
