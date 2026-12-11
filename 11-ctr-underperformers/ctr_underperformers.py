#!/usr/bin/env python3
"""ctr_underperformers.py — find the queries that rank well but get skipped, using your site's OWN CTR curve.

From "AI SEO In Detail", Episode 11: CTR Underperformers — Which Titles to Rewrite
(youtube.com/@AISEOInDetail).

What it does:
  1. Pulls every query (and every query + page pair) from the Search Console API for one period,
     with full pagination (rowLimit 25 000 + startRow), saving each raw response as JSON in cache/
     BEFORE parsing. Re-running the same period reads the cache: no extra calls.
  2. Builds the site's own CTR curve: all queries in the top ten, average position rounded to a whole
     number, then per position SUM(clicks) / SUM(impressions) — an impression-weighted CTR, for this
     site only. No outside benchmark.
  3. Flags every query with at least --min-impressions impressions (default 80) whose CTR is below
     --threshold (default 0.5 = half) of the curve at its position, and lists the page(s) it lands on.
     A query also needs --min-expected-clicks (default 3) at the curve's CTR: on a low-CTR site, 0 clicks
     on 100 impressions is noise, not a skipped result.
  4. `compare` re-measures later: CTR as a share of the curve, before vs after, for the same queries —
     so a change in position doesn't fool you.

Credentials (environment variables only - nothing secret in this file):
  export GSC_KEY_FILE="$HOME/.gsc-service-account.json"   # service account JSON key, outside the project
  export GSC_SITE="example-city-stats.com"                 # bare domain = domain property, or a URL prefix

Examples:
  python3 ctr_underperformers.py selftest                         # offline test with a fake API, no key needed
  python3 ctr_underperformers.py find                             # last 28 complete days
  python3 ctr_underperformers.py find --start 2026-09-10 --end 2026-10-07 --csv flagged.csv
  python3 ctr_underperformers.py find --min-impressions 150 --threshold 0.4
  python3 ctr_underperformers.py compare --before 2026-09-01:2026-09-28 --after 2026-10-13:2026-11-09 \\
         --queries "keyword-610,keyword-681"                    # or --queries-file flagged.csv

Read the results page for every flagged query before you rewrite anything: SERP features above you,
a wrong page type, a brand query or a title Google rewrote are causes a new title can't fix.

Requires: pip install google-api-python-client google-auth   (selftest needs nothing)
"""
import argparse
import csv
import datetime as dt
import hashlib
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
CACHE_DIR = HERE / "cache" / "ctr"


# ----------------------------------------------------------------------------- access (as in Episode 4)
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


class Puller:
    """All rows for one request, page by page. Raw JSON is cached before parsing; a cached request is
    read back instead of calling the API again (use --refresh to force a new pull)."""
    def __init__(self, site, service=None, refresh=False):
        self.site, self._service, self.refresh, self.calls = site, service, refresh, 0

    def service(self):
        if self._service is None:
            self._service = get_service()
        return self._service

    def rows(self, start, end, dims, search_type="web"):
        base = {"startDate": start, "endDate": end, "dimensions": dims, "type": search_type, "dataState": "final"}
        if getattr(self, "filters", None):
            base["dimensionFilterGroups"] = [{"filters": self.filters}]
        tag = hashlib.sha1(json.dumps([self.site, base], sort_keys=True).encode()).hexdigest()[:12]
        folder = CACHE_DIR / re.sub(r"[^A-Za-z0-9.-]+", "_", self.site).strip("_") / f"{start}_{end}_{'-'.join(dims)}_{tag}"
        done = folder / "complete"
        if done.exists() and not self.refresh:
            return [r for f in sorted(folder.glob("page_*.json"))
                    for r in json.loads(f.read_text(encoding="utf-8"))["response"].get("rows", [])]
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("page_*.json"):
            old.unlink()
        done.unlink(missing_ok=True)
        out, offset = [], 0
        for page_no in range(MAX_PAGES):
            body = dict(base, rowLimit=ROW_LIMIT, startRow=offset)
            resp = self.service().searchanalytics().query(siteUrl=self.site, body=body).execute()
            self.calls += 1
            (folder / f"page_{page_no:03d}.json").write_text(
                json.dumps({"siteUrl": self.site, "request": body, "response": resp}, ensure_ascii=False), encoding="utf-8")
            batch = resp.get("rows", [])
            out.extend(batch)
            if len(batch) < ROW_LIMIT:                  # short or empty page = the last one
                break
            offset += len(batch)
        else:
            print(f"  warning: stopped after {MAX_PAGES} pages", file=sys.stderr)
        done.write_text("ok")
        return out


# ----------------------------------------------------------------------------- the method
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


def period(args):
    if args.start:
        start = dt.date.fromisoformat(args.start)
        end = dt.date.fromisoformat(args.end) if args.end else start + dt.timedelta(days=args.days - 1)
    else:
        end = dt.date.today() - dt.timedelta(days=args.lag)       # recent days are not final yet
        start = end - dt.timedelta(days=args.days - 1)
    if start > end:
        sys.exit("start date is after end date")
    return start.isoformat(), end.isoformat()


def query_table(rows):
    """API rows with dimensions [query] -> {query: (clicks, impressions, position)}."""
    return {r["keys"][0]: (int(r.get("clicks", 0)), int(r.get("impressions", 0)), float(r.get("position", 0)))
            for r in rows}


def build_curve(queries, top=10):
    """Impression-weighted CTR per rounded position 1..top, from the site's own queries."""
    sums = {}
    for clicks, imps, pos in queries.values():
        p = int(round(pos))
        if 1 <= p <= top and imps > 0:
            c, i = sums.get(p, (0, 0))
            sums[p] = (c + clicks, i + imps)
    return {p: (c / i, c, i) for p, (c, i) in sorted(sums.items()) if i > 0}


def flag(queries, curve, min_impressions=80, threshold=0.5, top=10, min_expected_clicks=3):
    """Queries in the top ten with enough impressions and CTR < threshold x the curve at their position.
    Queries whose expected clicks (curve CTR x impressions) are below min_expected_clicks are too small to judge."""
    eligible, flagged, too_small = 0, [], 0
    for q, (clicks, imps, pos) in queries.items():
        p = int(round(pos))
        if not (1 <= p <= top) or imps < min_impressions or p not in curve:
            continue
        expected = curve[p][0]
        if expected * imps < min_expected_clicks:
            too_small += 1
            continue
        eligible += 1
        ctr = clicks / imps
        if expected > 0 and ctr < threshold * expected:
            flagged.append({"query": q, "position": round(pos, 1), "impressions": imps, "clicks": clicks,
                            "ctr": ctr, "expected_ctr": expected, "share_of_curve": ctr / expected,
                            "missed_clicks": expected * imps - clicks})
    flagged.sort(key=lambda f: -f["missed_clicks"])
    return eligible, flagged, too_small


def landing_pages(rows):
    """API rows with dimensions [query, page] -> {query: [(page, impressions, clicks), ...] biggest first}."""
    pages = {}
    for r in rows:
        q, page = r["keys"]
        pages.setdefault(q, []).append((page, int(r.get("impressions", 0)), int(r.get("clicks", 0))))
    return {q: sorted(v, key=lambda t: -t[1]) for q, v in pages.items()}


def short(page, site):
    """Drop the scheme + host so the table stays readable."""
    return re.sub(r"^https?://[^/]+", "", page) or "/"


# ----------------------------------------------------------------------------- commands
def cmd_find(args, service=None):
    site = site_url(args.site)
    start, end = period(args)
    puller = Puller(site, service, args.refresh)
    puller.filters, puller.args = filters(args), args
    queries = query_table(drop_brand(puller.rows(start, end, ["query"]), puller.args))
    curve = build_curve(queries)
    eligible, flagged, too_small = flag(queries, curve, args.min_impressions, args.threshold,
                                        min_expected_clicks=args.min_expected_clicks)
    pages = landing_pages(puller.rows(start, end, ["query", "page"])) if flagged else {}

    print(f"{args.site} · {start} → {end} · {len(queries)} queries · {scope(args)}\n")
    print("The site's own CTR curve (top ten, position rounded, clicks ÷ impressions):")
    for p, (ctr, c, i) in curve.items():
        print(f"  pos {p:>2}  {ctr:6.1%}   ({c:,} clicks / {i:,} impressions)")
    print(f"\n{len(flagged)} of {eligible} queries (top ten, ≥ {args.min_impressions} impressions) "
          f"get less than {args.threshold:.0%} of the curve at their position:")
    if too_small:
        print(f"({too_small} more had < {args.min_expected_clicks} expected clicks — too small to judge; "
              "use a longer period or lower --min-expected-clicks)")
    print()
    print(f"{'#':>3}  {'query':<40} {'pos':>5} {'impr':>7} {'clicks':>6} {'CTR':>6} {'curve':>6} {'share':>6} {'missed':>6}  landing page(s)")
    for n, f in enumerate(flagged, 1):
        lp = ", ".join(f"{short(pg, site)} ({im})" for pg, im, _ in pages.get(f["query"], [])[:2])
        print(f"{n:>3}  {f['query'][:40]:<40} {f['position']:>5} {f['impressions']:>7,} {f['clicks']:>6,} "
              f"{f['ctr']:>6.1%} {f['expected_ctr']:>6.1%} {f['share_of_curve']:>6.0%} {f['missed_clicks']:>6.0f}  {lp}")
    if flagged:
        print(f"\nRough missed clicks in total: {sum(f['missed_clicks'] for f in flagged):.0f} "
              "(a crude estimate — small samples swing).")
    print("\nNext: open the live results page for each one. Features above you, wrong page type, a brand query\n"
          "or a rewritten title are causes a new title can't fix. Then rewrite a handful and log every change.")
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["query", "landing_page", "position", "impressions", "clicks", "ctr", "expected_ctr",
                        "share_of_curve", "missed_clicks", "period"])
            for f in flagged:
                top_page = pages.get(f["query"], [("", 0, 0)])[0][0]
                w.writerow([f["query"], top_page, f["position"], f["impressions"], f["clicks"], f"{f['ctr']:.4f}",
                            f"{f['expected_ctr']:.4f}", f"{f['share_of_curve']:.3f}", f"{f['missed_clicks']:.1f}",
                            f"{start}:{end}"])
        log = pathlib.Path(args.csv).with_name(pathlib.Path(args.csv).stem + "_for_log.csv")
        with open(log, "w", newline="", encoding="utf-8") as fh:      # columns B-J of the 'Title change log' sheet
            w = csv.writer(fh)
            w.writerow(["Query", "Landing page", "Old title", "New title", "Date shipped", "Period (start:end)",
                        "Avg position", "CTR", "Curve CTR at that position"])
            for f in flagged:
                w.writerow([f["query"], pages.get(f["query"], [("", 0, 0)])[0][0], "", "", "", f"{start}:{end}",
                            f["position"], f"{f['ctr']:.4f}", f"{f['expected_ctr']:.4f}"])
        print(f"\nwrote {args.csv} (use it with compare --queries-file)\n"
              f"wrote {log} — paste its rows into the 'Title change log' sheet, starting in column B.")
    return eligible, flagged, curve


def measure(puller, start, end, wanted):
    queries = query_table(drop_brand(puller.rows(start, end, ["query"]), puller.args))
    curve = build_curve(queries)
    out = {}
    for q in wanted:
        if q not in queries:
            out[q] = None
            continue
        clicks, imps, pos = queries[q]
        p = int(round(pos))
        exp = curve.get(p, (None,))[0]
        out[q] = {"position": pos, "impressions": imps, "clicks": clicks, "ctr": clicks / imps if imps else 0,
                  "expected": exp, "share": (clicks / imps) / exp if imps and exp else None}
    return out


def cmd_compare(args, service=None):
    site = site_url(args.site)
    wanted = [q.strip() for q in (args.queries or "").split(",") if q.strip()]
    if args.queries_file:
        with open(args.queries_file, encoding="utf-8") as fh:
            wanted += [row["query"] for row in csv.DictReader(fh) if row.get("query")]
    if not wanted:
        sys.exit("Give --queries 'a,b' or --queries-file flagged.csv")
    (b0, b1), (a0, a1) = (p.split(":") for p in (args.before, args.after))
    if (dt.date.fromisoformat(b1) - dt.date.fromisoformat(b0)) != (dt.date.fromisoformat(a1) - dt.date.fromisoformat(a0)):
        print("warning: the two periods have different lengths — use equal periods.", file=sys.stderr)
    puller = Puller(site, service, args.refresh)
    puller.filters, puller.args = filters(args), args
    before, after = measure(puller, b0, b1, wanted), measure(puller, a0, a1, wanted)
    print(f"{args.site} · before {b0}→{b1} · after {a0}→{a1} · {scope(args)}")
    print("Use the same --country, --device and --exclude-regex as in find, or the curve is a different one.\n")
    print(f"{'query':<40} {'pos':>11} {'CTR':>13} {'curve CTR':>13} {'share of curve':>17}")
    fmt = lambda v, f: (f.format(v) if v is not None else "–")
    for q in wanted:
        b, a = before[q], after[q]
        if not b or not a:
            print(f"{q[:40]:<40} {'no data in one of the periods':>43}")
            continue
        print(f"{q[:40]:<40} {b['position']:>5.1f}→{a['position']:<5.1f} {b['ctr']:>6.1%}→{a['ctr']:<6.1%} "
              f"{fmt(b['expected'], '{:>6.1%}')}→{fmt(a['expected'], '{:<6.1%}')} "
              f"{fmt(b['share'], '{:>7.0%}')}→{fmt(a['share'], '{:<7.0%}')}")
    print("\nJudge the share of the curve, not raw CTR: it corrects for a change in position.\n"
          "Run the same comparison on a few flagged queries you did NOT change (the control group).")
    return before, after


# ----------------------------------------------------------------------------- selftest
class _FakeQuery:
    def __init__(self, resp): self.resp = resp
    def execute(self): return self.resp


class _FakeSearchAnalytics:
    """A tiny fake site: 'keyword-1xx' queries follow a normal curve, two queries are clearly skipped."""
    def __init__(self): self.calls = 0
    DATA = [  # query, page, clicks, impressions, position
        ("keyword-101", "/", 60, 400, 1.2), ("keyword-102", "/p-a1b2c/", 45, 300, 1.4),
        ("keyword-103", "/p-a1b2c/", 30, 300, 2.8), ("keyword-104", "/p-d3e4f/", 24, 240, 3.1),
        ("keyword-105", "/", 2, 287, 3.0),                  # skipped: 0.7 % vs ~9 % expected
        ("keyword-106", "/p-d3e4f/", 12, 200, 5.6), ("keyword-107", "/p-0a9b8/", 10, 180, 6.2),
        ("keyword-108", "/p-0a9b8/", 1, 150, 6.0),          # skipped: 0.7 % vs ~5 % expected
        ("keyword-109", "/p-a1b2c/", 0, 12, 4.0),           # under the impressions floor: ignored
        ("keyword-110", "/p-77c3d/", 1, 90, 14.0),          # outside the top ten: ignored
    ]

    def query(self, siteUrl, body):
        self.calls += 1
        late = body["startDate"] >= "2026-11-01"           # the "after" period: keyword-105 recovered
        rows = []
        for q, page, c, i, pos in self.DATA:
            if late and q == "keyword-105":
                c = 25
            keys = {"query": q, "page": "https://example-city-stats.com" + page}
            rows.append({"keys": [keys[d] for d in body["dimensions"]], "clicks": c, "impressions": i,
                         "ctr": c / i, "position": pos})
        s = body["startRow"]
        part = rows[s:s + body["rowLimit"]]
        return _FakeQuery({"rows": part} if part else {})


class _FakeService:
    def __init__(self): self.sa = _FakeSearchAnalytics()
    def searchanalytics(self): return self.sa


def cmd_selftest(_args):
    global CACHE_DIR, ROW_LIMIT
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ctr-selftest-"))
    CACHE_DIR, ROW_LIMIT = tmp / "cache" / "ctr", 3                  # tiny limit forces pagination
    svc = _FakeService()
    a = argparse.Namespace(site="example-city-stats.com", start="2026-09-10", end="2026-10-07", days=28, lag=3,
                           min_impressions=80, threshold=0.5, min_expected_clicks=3, csv=str(tmp / "flagged.csv"),
                           refresh=False)
    eligible, flagged, curve = cmd_find(a, svc)
    assert [f["query"] for f in flagged] == ["keyword-105", "keyword-108"], flagged
    assert eligible == 8, eligible                                    # floor + top-ten filters work
    c3 = curve[3]
    assert c3[1:] == (56, 827) and abs(c3[0] - 56 / 827) < 1e-9, c3  # weighted, not an average of CTRs
    calls = svc.sa.calls
    assert calls == 2 * 4, calls                                       # 10 rows / 3 per page = 4 calls per pull
    cmd_find(a, svc)                                                   # same period again: cache, no calls
    assert svc.sa.calls == calls, svc.sa.calls
    with open(a.csv, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["landing_page"].endswith("example-city-stats.com/"), rows[0]
    c = argparse.Namespace(site="example-city-stats.com", before="2026-10-01:2026-10-28", after="2026-11-01:2026-11-28",
                           queries=None, queries_file=a.csv, refresh=False)
    before, after = cmd_compare(c, svc)
    assert after["keyword-105"]["share"] > before["keyword-105"]["share"] * 5, (before, after)
    q = query_table(_FakeSearchAnalytics().query("", {"dimensions": ["query"], "startDate": "2026-09-10",
                                                     "startRow": 0, "rowLimit": 99}).execute()["rows"])
    e, fl, small = flag(q, build_curve(q), min_expected_clicks=10)          # keyword-108 expects ~6.5 clicks
    assert [f["query"] for f in fl] == ["keyword-105"] and small >= 1, (fl, small)
    assert site_url("https://example-city-stats.com") == "https://example-city-stats.com/"
    print(f"\nselftest OK · curve, floors, flags, pagination, cache, CSV and compare work (temp files in {tmp})")


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find", help="build the CTR curve and flag the underperformers")
    f.add_argument("--site", default=os.environ.get("GSC_SITE"))
    f.add_argument("--country", help="three-letter country code, e.g. usa, gbr, swe (default: all countries)")
    f.add_argument("--device", choices=["desktop", "mobile", "tablet"], help="default: all devices")
    f.add_argument("--exclude-regex", help="leave out queries that match, e.g. your brand: 'example ?shop'")
    f.add_argument("--days", type=int, default=28, help="period length (default 28)")
    f.add_argument("--lag", type=int, default=3, help="end the period N days ago — recent days aren't final (default 3)")
    f.add_argument("--start", help="YYYY-MM-DD (overrides --lag)")
    f.add_argument("--end", help="YYYY-MM-DD (default: start + days - 1)")
    f.add_argument("--min-impressions", type=int, default=80, help="impressions floor (default 80)")
    f.add_argument("--threshold", type=float, default=0.5, help="flag below this share of the curve (default 0.5)")
    f.add_argument("--min-expected-clicks", type=float, default=3,
                   help="skip queries expected to get fewer clicks than this at the curve's CTR (default 3)")
    f.add_argument("--csv", help="write the flagged queries to this CSV")
    f.add_argument("--refresh", action="store_true", help="ignore the cache and pull again")
    c = sub.add_parser("compare", help="before/after: CTR as a share of the site's curve, same queries")
    c.add_argument("--site", default=os.environ.get("GSC_SITE"))
    c.add_argument("--country", help="three-letter country code, e.g. usa, gbr, swe (default: all countries)")
    c.add_argument("--device", choices=["desktop", "mobile", "tablet"], help="default: all devices")
    c.add_argument("--exclude-regex", help="leave out queries that match, e.g. your brand: 'example ?shop'")
    c.add_argument("--before", required=True, help="START:END (YYYY-MM-DD:YYYY-MM-DD)")
    c.add_argument("--after", required=True, help="START:END, same length as --before")
    c.add_argument("--queries", help="comma-separated queries")
    c.add_argument("--queries-file", help="CSV with a 'query' column (e.g. the output of find --csv)")
    c.add_argument("--refresh", action="store_true")
    sub.add_parser("selftest", help="offline test with a fake API")
    args = ap.parse_args()
    {"find": cmd_find, "compare": cmd_compare, "selftest": cmd_selftest}[args.cmd](args)


if __name__ == "__main__":
    main()
