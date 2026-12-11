#!/usr/bin/env python3
"""striking_distance.py — find the pages stuck on page two, and decide which one to work on first.

From "AI SEO In Detail", Episode 10: Find Pages Stuck on Page 2 (Striking Distance)
(youtube.com/@AISEOInDetail).

For one window (default: the last 28 complete days) it makes two pulls through the Search Console API:
  1. query         -> every visible query with its average position (the candidate filter)
  2. query + page  -> which page Google shows for each query (you edit pages, not queries)
Every pull pages through ALL rows (rowLimit 25 000 + startRow) and saves each raw response as JSON in
cache/ BEFORE parsing.

Then:
  - candidates: queries with average position 8-20 and at least --min-impressions impressions
  - each candidate is mapped to the page that gets most of its impressions (the target page)
  - pages are ranked by the striking-distance impressions they collect; one change can lift them all
  - shared:  a second page gets a real share of the same query -> possible cannibalization (Episode 12),
             don't fix that here
  - protect: the target page also ranks above 8 for a query that brings clicks -> don't trade a winner

Output: a ranked page list in the terminal, striking_distance_pages.csv + striking_distance_queries.csv,
and with --xlsx a copy of the worksheet with the pages filled in (page · queries · impressions; you add
current title, planned change and date shipped).

Average position is impression-weighted (Episode 8): a query "at 12" can be 5 on some days and 30 on
others. The filter finds candidates; it isn't the truth about each one.

Credentials (environment variables only - nothing secret in this file):
  export GSC_KEY_FILE="$HOME/.gsc-service-account.json"   # path to the JSON key, outside the project
  export GSC_SITE="example-city-stats.com"                 # optional default for --site

Examples:
  python3 striking_distance.py selftest                     # offline test with a fake API, no key needed
  python3 striking_distance.py sites
  python3 striking_distance.py run                          # last 28 complete days, floor 50 impressions
  python3 striking_distance.py run --min-impressions 200 --xlsx
  python3 striking_distance.py report --low 8 --high 20     # re-filter the cache, no API calls

Requires: pip install google-api-python-client google-auth   (+ openpyxl for --xlsx)   Python 3.9+
"""
import argparse
import csv
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]   # read-only: a bug can't change anything
ROW_LIMIT = 25000
MAX_PAGES = 400

HERE = pathlib.Path(__file__).resolve().parent
CACHE_DIR = HERE / "cache" / "gsc"
OUT_DIR = HERE
WORKSHEET = HERE / "striking-distance-worksheet.xlsx"

PULLS = {"query": ["query"], "query_page": ["query", "page"]}

SHARED_SHARE = 0.20      # a 2nd page with >= 20 % of a query's impressions = "shared"
PROTECT_CLICKS = 10      # a query above position 8 with >= 10 clicks on the target page = "protect"


# ----------------------------------------------------------------------------- access
def site_url(site):
    """Bare domain -> domain property id; URL prefix stays as it is."""
    site = (site or "").strip()
    if not site:
        sys.exit("No property. Use --site or set GSC_SITE (see the docstring).")
    if site.startswith(("http://", "https://")):
        return site if site.endswith("/") else site + "/"
    if ":" in site:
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
        end = dt.date.today() - dt.timedelta(days=args.lag)   # recent days are missing or not final
        start = end - dt.timedelta(days=args.days - 1)
    if start > end:
        sys.exit("start date is after end date")
    return start.isoformat(), end.isoformat()


def filters(args):
    """--country usa --device mobile -> Search Console filters (none given = all countries and devices)."""
    out = []
    if getattr(args, "country", None):
        out.append({"dimension": "country", "operator": "equals", "expression": args.country.lower()})
    if getattr(args, "device", None):
        out.append({"dimension": "device", "operator": "equals", "expression": args.device.upper()})
    return out


def scope(args):
    """One line for the report header: which market, and what was left out."""
    parts = [args.country.upper() if getattr(args, "country", None) else "all countries",
             getattr(args, "device", None) or "all devices"]
    if getattr(args, "exclude_regex", None):
        parts.append(f"without queries matching {args.exclude_regex!r}")
    return " · ".join(parts)


def drop_brand(rows, args):
    """--exclude-regex: leave out brand queries (the first dimension is always the query). Episode 14 builds the pattern."""
    rx = getattr(args, "exclude_regex", None)
    try:
        re.compile(rx or "")
    except re.error as e:
        sys.exit(f"--exclude-regex {rx!r} is not a valid pattern: {e}")
    return [r for r in rows if not re.search(rx, r["keys"][0], re.I)] if rx else rows


def cache_dir_for(site, start, end, flt=()):
    tag = "".join("~" + f["expression"].lower() for f in flt)
    return CACHE_DIR / re.sub(r"[^A-Za-z0-9.-]+", "_", site).strip("_") / f"{start}_{end}{tag}"


def pull(service, site, start, end, name, search_type="web", flt=()):
    """All rows for one pull over the whole window, page by page. Raw JSON is saved before parsing."""
    folder = cache_dir_for(site, start, end, flt)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(f"{name}.*.json"):
        old.unlink()
    rows, offset = [], 0
    for page_no in range(MAX_PAGES):
        body = {"startDate": start, "endDate": end, "dimensions": PULLS[name], "type": search_type,
                "rowLimit": ROW_LIMIT, "startRow": offset, "dataState": "final"}
        if flt:
            body["dimensionFilterGroups"] = [{"filters": list(flt)}]
        resp = service.searchanalytics().query(siteUrl=site, body=body).execute()
        (folder / f"{name}.{page_no:03d}.json").write_text(
            json.dumps({"siteUrl": site, "request": body, "response": resp}, ensure_ascii=False), encoding="utf-8")
        batch = resp.get("rows", [])
        rows.extend(batch)
        if len(batch) < ROW_LIMIT:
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
def analyse(data, low, high, min_impr):
    queries = {r["keys"][0]: {"query": r["keys"][0], "clicks": int(r.get("clicks", 0)),
                              "impressions": int(r.get("impressions", 0)), "position": float(r.get("position", 0))}
               for r in data["query"]}
    cand = {q: v for q, v in queries.items() if low <= v["position"] <= high and v["impressions"] >= min_impr}

    by_query, by_page = {}, {}
    for r in data["query_page"]:
        q, p = r["keys"]
        row = {"query": q, "page": p, "clicks": int(r.get("clicks", 0)),
               "impressions": int(r.get("impressions", 0)), "position": float(r.get("position", 0))}
        by_query.setdefault(q, []).append(row)
        by_page.setdefault(p, []).append(row)

    qrows, pages = [], {}
    for q, v in sorted(cand.items(), key=lambda kv: -kv[1]["impressions"]):
        rows = sorted(by_query.get(q, []), key=lambda r: -r["impressions"])
        target = rows[0]["page"] if rows else ""
        tot = sum(r["impressions"] for r in rows) or 1
        others = [r for r in rows[1:] if r["impressions"] / tot >= SHARED_SHARE]
        qrows.append({**v, "page": target, "pages_for_query": len(rows),
                      "shared_with": " | ".join(r["page"] for r in others)})
        if not target:
            continue
        p = pages.setdefault(target, {"page": target, "queries": [], "impressions": 0, "clicks": 0, "shared": 0})
        p["queries"].append(q)
        p["impressions"] += v["impressions"]
        p["clicks"] += v["clicks"]
        p["shared"] += bool(others)
    for p in pages.values():
        winners = [r for r in by_page.get(p["page"], [])
                   if r["position"] < low and r["clicks"] >= PROTECT_CLICKS and r["query"] not in cand]
        best = max(winners, key=lambda r: r["clicks"], default=None)
        p["protect"] = (f"{best['query']} · pos {best['position']:.1f} · {best['clicks']} clicks" if best else "")
        p["n_queries"] = len(p["queries"])
    ranked = sorted(pages.values(), key=lambda p: (-p["impressions"], p["page"]))
    summary = {"queries": len(cand), "impressions": sum(v["impressions"] for v in cand.values()),
               "clicks": sum(v["clicks"] for v in cand.values()), "pages": len(ranked),
               "all_queries": len(queries)}
    return summary, ranked, qrows


def report(summary, pages, qrows, start, end, low, high, min_impr, top, out_dir):
    print(f"\nWindow {start} - {end} · position {low}-{high} · at least {min_impr} impressions\n")
    print(f"{summary['queries']:,} of {summary['all_queries']:,} visible queries in striking distance: "
          f"{summary['impressions']:,} impressions, {summary['clicks']:,} clicks, on {summary['pages']:,} pages\n")
    w = min(max([len(p["page"]) for p in pages[:top]] + [4]), 64)
    print(f"{'page':<{w}} {'queries':>7} {'impr':>8} {'clicks':>7}  notes")
    for p in pages[:top]:
        page = p["page"] if len(p["page"]) <= w else "…" + p["page"][-(w - 1):]
        notes = []
        if p["shared"]:
            notes.append(f"{p['shared']} shared with another page (cannibalization? ep 12)")
        if p["protect"]:
            notes.append(f"protect: {p['protect']}")
        print(f"{page:<{w}} {p['n_queries']:>7} {p['impressions']:>8,} {p['clicks']:>7,}  {'; '.join(notes)}")
    if not pages:
        print("(nothing in the band - lower --min-impressions or check the window)")
    out_dir = pathlib.Path(out_dir)
    with open(out_dir / "striking_distance_pages.csv", "w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(["page", "striking_distance_queries", "impressions", "clicks", "shared_queries", "protect", "queries"])
        for p in pages:
            wr.writerow([p["page"], p["n_queries"], p["impressions"], p["clicks"], p["shared"], p["protect"],
                         " | ".join(p["queries"])])
    with open(out_dir / "striking_distance_queries.csv", "w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(["query", "position", "impressions", "clicks", "target_page", "pages_for_query", "shared_with"])
        for q in qrows:
            wr.writerow([q["query"], round(q["position"], 1), q["impressions"], q["clicks"], q["page"],
                         q["pages_for_query"], q["shared_with"]])
    print(f"\n-> {out_dir / 'striking_distance_pages.csv'}\n-> {out_dir / 'striking_distance_queries.csv'}")
    print("Start at the top. Check the results page before you change anything: if the pages above you are a\n"
          "different kind of page, no title change will fix it. Then: title + heading, the answer up top,\n"
          "missing coverage, internal links. Write down what you changed and when; re-measure after 4 weeks.")


def fill_worksheet(pages, top, out_dir):
    """Copy the worksheet template and fill page · queries · impressions for the top pages."""
    try:
        import openpyxl
    except ImportError:
        sys.exit("--xlsx needs openpyxl: pip install openpyxl")
    if not WORKSHEET.exists():
        sys.exit(f"worksheet template not found: {WORKSHEET}")
    out = pathlib.Path(out_dir) / f"striking-distance-worksheet-{dt.date.today().isoformat()}.xlsx"
    shutil.copyfile(WORKSHEET, out)
    wb = openpyxl.load_workbook(out)
    ws = wb["Worksheet"]
    for i, p in enumerate(pages[:top]):
        r = 2 + i
        ws.cell(r, 1, p["page"])
        ws.cell(r, 2, " | ".join(p["queries"]))
        ws.cell(r, 3, p["impressions"])
        if p["protect"]:
            ws.cell(r, 8, "protect: " + p["protect"])
    wb.save(out)
    print(f"-> {out}")
    return out


# ----------------------------------------------------------------------------- commands
def cmd_run(args, service=None):
    site = site_url(args.site)
    start, end = window(args)
    service = service or get_service()
    for name in PULLS:
        print(f"pulled {name:<10} {len(pull(service, site, start, end, name, flt=filters(args))):>8,} rows")
    return finish(args, cache_dir_for(site, start, end, filters(args)), start, end)


def cmd_report(args):
    site = site_url(args.site)
    base = CACHE_DIR / re.sub(r"[^A-Za-z0-9.-]+", "_", site).strip("_")
    if args.start:
        start, end = window(args)
        folder = cache_dir_for(site, start, end, filters(args))
    else:
        tag = "".join("~" + f["expression"].lower() for f in filters(args))
        folders = sorted(p for p in base.glob("*_*") if p.is_dir() and p.name[21:] == tag)      # same market as asked for
        if not folders:
            sys.exit(f"no cache for {site} - run `run` first")
        folder = folders[-1]
        start, end = folder.name.split("~")[0].split("_")
    return finish(args, folder, start, end)


def finish(args, folder, start, end):
    data = {name: drop_brand(rows, args) for name, rows in load_cache(folder).items()}
    print(scope(args))
    summary, pages, qrows = analyse(data, args.low, args.high, args.min_impressions)
    report(summary, pages, qrows, start, end, args.low, args.high, args.min_impressions, args.top, args.out)
    if args.xlsx:
        fill_worksheet(pages, args.top, args.out)
    return summary, pages, qrows


def cmd_sites(_args):
    service = get_service()
    for s in service.sites().list().execute().get("siteEntry", []):
        print(f"{s.get('permissionLevel', ''):<22} {s.get('siteUrl')}")


# ----------------------------------------------------------------------------- selftest
class _FakeQuery:
    def __init__(self, resp): self.resp = resp
    def execute(self): return self.resp


class _FakeSearchAnalytics:
    H = "https://example-city-stats.com"
    # query, page, clicks, impressions, position
    QP = [("keyword-484", H + "/p-22cf2/", 87, 900, 3.3),        # the page's winner - protect it
          ("keyword-853", H + "/p-22cf2/", 4, 513, 11.2),
          ("keyword-120", H + "/p-22cf2/", 2, 300, 14.0),
          ("keyword-120", H + "/p-bf641/", 1, 120, 16.5),          # 2nd page with 120/420 = 29 % -> shared
          ("keyword-777", H + "/p-bf641/", 3, 400, 9.4),
          ("keyword-555", H + "/p-91a57/", 0, 30, 12.0),           # below the impressions floor
          ("keyword-999", H + "/p-91a57/", 1, 200, 24.0)]          # outside the band

    def __init__(self): self.calls = 0

    def query(self, siteUrl, body):
        self.calls += 1
        if body["dimensions"] == ["query"]:
            agg = {}
            for q, _, c, i, pos in self.QP:
                a = agg.setdefault(q, [0, 0, 0.0]); a[0] += c; a[1] += i; a[2] += pos * i
            data = [{"keys": [q], "clicks": c, "impressions": i, "position": w / i} for q, (c, i, w) in agg.items()]
        else:
            data = [{"keys": [q, p], "clicks": c, "impressions": i, "position": pos} for q, p, c, i, pos in self.QP]
        s = body["startRow"]
        chunk = data[s:s + body["rowLimit"]]
        return _FakeQuery({"rows": chunk} if chunk else {})


class _FakeService:
    def __init__(self): self.sa = _FakeSearchAnalytics()
    def searchanalytics(self): return self.sa


def _has_openpyxl():
    import importlib.util
    return importlib.util.find_spec("openpyxl") is not None


def cmd_selftest(_args):
    global CACHE_DIR, ROW_LIMIT
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="sd-selftest-"))
    CACHE_DIR, ROW_LIMIT = tmp / "cache" / "gsc", 3                       # tiny limit forces pagination
    a = argparse.Namespace(site="example-city-stats.com", start="2026-09-10", end="2026-10-07", days=28, lag=2,
                           low=8.0, high=20.0, min_impressions=50, top=10, out=str(tmp), xlsx=WORKSHEET.exists() and _has_openpyxl())
    svc = _FakeService()
    summary, pages, qrows = cmd_run(a, svc)
    assert summary["queries"] == 3 and summary["impressions"] == 513 + 420 + 400, summary
    assert [p["page"].rsplit("/", 2)[-2] for p in pages] == ["p-22cf2", "p-bf641"], [p["page"] for p in pages]
    p22 = pages[0]
    assert p22["n_queries"] == 2 and p22["impressions"] == 933 and p22["shared"] == 1, p22
    assert p22["protect"].startswith("keyword-484"), p22["protect"]
    k120 = [q for q in qrows if q["query"] == "keyword-120"][0]
    assert k120["page"].endswith("/p-22cf2/") and k120["shared_with"].endswith("/p-bf641/"), k120
    calls = svc.sa.calls
    assert calls >= 4, calls                                              # pagination happened
    a.start = None
    cmd_report(a)
    assert svc.sa.calls == calls, "report must not call the API"
    rows = list(csv.DictReader(open(tmp / "striking_distance_pages.csv", encoding="utf-8")))
    assert len(rows) == 2 and rows[0]["striking_distance_queries"] == "2", rows
    if a.xlsx:
        import openpyxl
        f = sorted(tmp.glob("striking-distance-worksheet-*.xlsx"))[-1]
        ws = openpyxl.load_workbook(f)["Worksheet"]
        assert ws.cell(2, 1).value.endswith("/p-22cf2/") and ws.cell(2, 3).value == 933, (ws.cell(2, 1).value,)
    assert site_url("https://www.example-city-stats.com") == "https://www.example-city-stats.com/"
    print(f"\nselftest OK · pagination, cache, band + floor filter, page ranking, shared/protect flags"
          f"{', worksheet fill' if a.xlsx else ''} (temp files in {tmp})")


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, hlp in (("run", "pull the window and report"), ("report", "re-filter the cache (no API calls)")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("--site", default=os.environ.get("GSC_SITE"))
        p.add_argument("--days", type=int, default=28, help="window length in days (default 28)")
        p.add_argument("--lag", type=int, default=3, help="end the window N days ago (default 3)")
        p.add_argument("--country", help="three-letter country code, e.g. usa, gbr, swe (default: all countries)")
        p.add_argument("--device", choices=["desktop", "mobile", "tablet"], help="default: all devices")
        p.add_argument("--exclude-regex", help="leave out queries that match, e.g. your brand: 'example ?shop'")
        p.add_argument("--start", help="YYYY-MM-DD (overrides the default window)")
        p.add_argument("--end", help="YYYY-MM-DD (default: start + days - 1)")
        p.add_argument("--low", type=float, default=8.0, help="best average position in the band (default 8)")
        p.add_argument("--high", type=float, default=20.0, help="worst average position in the band (default 20)")
        p.add_argument("--min-impressions", type=int, default=50,
                       help="impressions floor per query over the window (default 50 - raise it on a big site)")
        p.add_argument("--top", type=int, default=20, help="pages to print / put in the worksheet (default 20)")
        p.add_argument("--out", default=str(OUT_DIR), help="folder for the CSV/xlsx output (default: next to the script)")
        p.add_argument("--xlsx", action="store_true", help="also write a filled copy of the worksheet (needs openpyxl)")
    sub.add_parser("sites", help="list the properties the service account can read")
    sub.add_parser("selftest", help="offline test with a fake API")
    args = ap.parse_args()
    {"run": cmd_run, "report": cmd_report, "sites": cmd_sites, "selftest": cmd_selftest}[args.cmd](args)


if __name__ == "__main__":
    main()
