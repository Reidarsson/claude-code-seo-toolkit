#!/usr/bin/env python3
"""cannibalization.py — find queries where your own pages compete, and tell real cases from healthy overlap.

From "AI SEO In Detail", Episode 12: Keyword Cannibalization — Detect and Fix
(youtube.com/@AISEOInDetail).

What it does:
  scan   Pulls ALL query + page rows for one period from the Search Console API (rowLimit 25 000 +
         startRow, every raw response cached as JSON before parsing). Groups by query; a page counts when
         it has at least --min-share (default 10 %) of the query's impressions (share = the page's
         impressions ÷ the sum of all pages' impressions for that query). Queries with 2+ such pages are
         candidates. Check 1 (position) is applied for you: if the best page already ranks in the top
         --top (default 4), the candidate is marked low priority.
  daily  Check 2 (time) for one query: impressions per page per day. Real cannibalization takes turns
         (one line up while the other goes down); two lines that run in parallel are just two results
         shown together. Prints the series, leader switches and the correlation, and writes a CSV to plot.
  Check 3 (intent) is yours: open both pages. Same answer, same person? Then merge, re-target,
  re-link or canonicalize — see the decision tree (cannibalization-decision-tree.pdf).

Credentials (environment variables only - nothing secret in this file):
  export GSC_KEY_FILE="$HOME/.gsc-service-account.json"   # service account JSON key, outside the project
  export GSC_SITE="example-city-stats.com"                 # bare domain = domain property, or a URL prefix

Examples:
  python3 cannibalization.py selftest                          # offline test with a fake API, no key needed
  python3 cannibalization.py scan                              # last 28 complete days
  python3 cannibalization.py scan --start 2026-09-10 --end 2026-10-07 --csv candidates.csv
  python3 cannibalization.py daily --query "keyword-465" --csv keyword-465-daily.csv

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
import statistics
import sys
import tempfile

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]   # read-only: a bug can't change anything
ROW_LIMIT = 25000          # max rows per call; page with startRow
MAX_PAGES = 400            # safety stop

HERE = pathlib.Path(__file__).resolve().parent
CACHE_DIR = HERE / "cache" / "cannibalization"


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

    def rows(self, start, end, dims, query_equals=None, search_type="web"):
        base = {"startDate": start, "endDate": end, "dimensions": dims, "type": search_type, "dataState": "final"}
        if query_equals is not None:
            base["dimensionFilterGroups"] = [{"filters": [
                {"dimension": "query", "operator": "equals", "expression": query_equals}]}]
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


def short(page):
    """Drop the scheme + host so the table stays readable."""
    return re.sub(r"^https?://[^/]+", "", page) or "/"


# ----------------------------------------------------------------------------- check 1: shared queries + position
def find_candidates(qp_rows, q_rows, min_share=0.10, min_impressions=20, top=4):
    """qp_rows: dimensions [query, page]; q_rows: dimensions [query] (the query's own total).
    Returns (number of queries, candidates sorted: real checks first, then by impressions)."""
    by_query = {}
    for r in qp_rows:
        q, page = r["keys"]
        by_query.setdefault(q, []).append({"page": page, "impressions": int(r.get("impressions", 0)),
                                           "clicks": int(r.get("clicks", 0)), "position": float(r.get("position", 0))})
    totals = {r["keys"][0]: int(r.get("impressions", 0)) for r in q_rows}
    candidates = []
    for q, pages in by_query.items():
        page_sum = sum(p["impressions"] for p in pages)
        if page_sum == 0 or totals.get(q, page_sum) < min_impressions:
            continue
        for p in pages:
            p["share"] = p["impressions"] / page_sum
        shared = sorted((p for p in pages if p["share"] >= min_share), key=lambda p: -p["impressions"])
        if len(shared) < 2:
            continue
        q_total = totals.get(q)
        best = min(p["position"] for p in shared)
        overlap = max(0, shared[0]["impressions"] + shared[1]["impressions"] - q_total) if q_total else None
        candidates.append({"query": q, "query_impressions": q_total, "pages_seen": len(pages), "pages": shared,
                           "best_position": best, "clicks": sum(p["clicks"] for p in shared),
                           "together_at_least": overlap,
                           "status": "low priority (best page in top %d)" % top if best <= top else "check time + intent"})
    candidates.sort(key=lambda c: (c["best_position"] <= top, -(c["query_impressions"] or 0)))
    return len(by_query), candidates


def cmd_scan(args, service=None):
    site = site_url(args.site)
    start, end = period(args)
    puller = Puller(site, service, args.refresh)
    n_queries, cands = find_candidates(puller.rows(start, end, ["query", "page"]), puller.rows(start, end, ["query"]),
                                       args.min_share, args.min_impressions, args.top)
    real = [c for c in cands if not c["status"].startswith("low")]
    print(f"{args.site} · {start} → {end}\n")
    print(f"{len(cands)} of {n_queries:,} queries: 2+ pages with ≥ {args.min_share:.0%} of impressions "
          f"(query floor {args.min_impressions} impressions)")
    print(f"{len(real)} still need checks 2 and 3 (best page below position {args.top}); "
          f"{len(cands) - len(real)} are low priority.\n")
    for c in cands[:args.limit]:
        tog = f" · both shown together in ≥ {c['together_at_least']} searches" if c["together_at_least"] else ""
        print(f"{c['query']}  — query total {c['query_impressions'] or '?'} impressions, {c['pages_seen']} pages seen, "
              f"{c['clicks']} clicks{tog}\n    → {c['status']}")
        for p in c["pages"]:
            print(f"      {short(p['page'])[:60]:<60} {p['impressions']:>7,} impr {p['share']:>5.0%}  pos {p['position']:>5.1f}  "
                  f"{p['clicks']:>4} clicks")
    if len(cands) > args.limit:
        print(f"\n… {len(cands) - args.limit} more (raise --limit or use --csv)")
    print("\nNext: python3 cannibalization.py daily --query \"<query>\" for the top candidates (check 2: time),\n"
          "then open both pages (check 3: intent). Overlap alone is not a problem.")
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["query", "query_impressions", "status", "page", "impressions", "share", "position", "clicks", "period"])
            for c in cands:
                for p in c["pages"]:
                    w.writerow([c["query"], c["query_impressions"], c["status"], p["page"], p["impressions"],
                                f"{p['share']:.3f}", f"{p['position']:.1f}", p["clicks"], f"{start}:{end}"])
        print(f"\nwrote {args.csv}")
    return n_queries, cands


# ----------------------------------------------------------------------------- check 2: time
def daily_series(rows, n_pages=3):
    """rows: dimensions [date, page] for one query -> (dates, {page: [impressions per date]}) for the biggest pages."""
    days, totals, cells = set(), {}, {}
    for r in rows:
        day, page = r["keys"]
        imps = int(r.get("impressions", 0))
        days.add(day)
        totals[page] = totals.get(page, 0) + imps
        cells[(day, page)] = imps
    dates = sorted(days)
    pages = sorted(totals, key=lambda p: -totals[p])[:n_pages]
    return dates, {p: [cells.get((d, p), 0) for d in dates] for p in pages}


def pearson(a, b):
    """Correlation of two equal-length series; None if either is flat."""
    ma, mb = statistics.fmean(a), statistics.fmean(b)
    sab = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    sa, sb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    return sab / (sa * sb) ** 0.5 if sa and sb else None


def shape(dates, series):
    """Heuristic for the two biggest pages: correlation of daily impressions and how often the leader changes.
    A hint for your eyes, not a verdict — always look at the plotted lines."""
    pages = list(series)
    if len(pages) < 2 or len(dates) < 5:
        return {"verdict": "not enough data", "correlation": None, "switches": 0, "days_both": 0}
    a, b = series[pages[0]], series[pages[1]]
    corr = pearson(a, b)
    leaders = [0 if x > y else 1 for x, y in zip(a, b) if x != y]
    switches = sum(1 for i in range(1, len(leaders)) if leaders[i] != leaders[i - 1])
    days_both = sum(1 for x, y in zip(a, b) if x > 0 and y > 0)
    if corr is not None and corr <= -0.2 and switches >= 2:
        verdict = "taking turns — looks like real cannibalization, check intent"
    elif corr is not None and corr >= 0.5:
        verdict = "parallel — two results shown together, probably healthy overlap"
    else:
        verdict = "unclear — look at the plotted lines"
    return {"verdict": verdict, "correlation": corr, "switches": switches, "days_both": days_both}


def spark(values):
    blocks, top = " ▁▂▃▄▅▆▇█", max(values) or 1
    return "".join(blocks[min(8, round(v / top * 8))] for v in values)


def cmd_daily(args, service=None):
    site = site_url(args.site)
    start, end = period(args)
    puller = Puller(site, service, args.refresh)
    dates, series = daily_series(puller.rows(start, end, ["date", "page"], query_equals=args.query), args.pages)
    if not dates:
        sys.exit(f"no rows for '{args.query}' in {start} → {end} (exact match, case-sensitive)")
    s = shape(dates, series)
    print(f"{args.site} · '{args.query}' · {start} → {end} · impressions per page per day\n")
    for p, vals in series.items():
        print(f"  {short(p)[:50]:<50} {spark(vals)}  total {sum(vals):,}")
    print(f"\n  {'date':<11}" + "".join(f"{('page ' + str(i + 1)):>9}" for i in range(len(series))))
    for i, d in enumerate(dates):
        print(f"  {d:<11}" + "".join(f"{vals[i]:>9}" for vals in series.values()))
    corr = f"{s['correlation']:+.2f}" if s["correlation"] is not None else "–"
    print(f"\n  two biggest pages: correlation {corr} · leader switches {s['switches']} · days both shown {s['days_both']}")
    print(f"  → {s['verdict']}")
    print("\n  Check 3 is yours: open both pages. Same question, same person? Then see the decision tree.")
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["date"] + list(series))
            for i, d in enumerate(dates):
                w.writerow([d] + [vals[i] for vals in series.values()])
        print(f"\nwrote {args.csv} — plot it as a line chart, one line per page.")
    return dates, series, s


# ----------------------------------------------------------------------------- selftest
class _FakeQuery:
    def __init__(self, resp): self.resp = resp
    def execute(self): return self.resp


class _FakeSearchAnalytics:
    """A tiny fake site: keyword-825 = two pages shown together (parallel), keyword-465 = two pages taking turns."""
    BASE = "https://example-city-stats.com"
    QP = [  # query, page, impressions, clicks, position
        ("keyword-825", "/", 104, 3, 3.4), ("keyword-825", "/p-31959/", 68, 2, 3.7), ("keyword-825", "/p-aa111/", 3, 0, 9.0),
        ("keyword-465", "/p-31959/p-91ea0/", 2836, 0, 9.6), ("keyword-465", "/p-31959/p-8d197/", 500, 0, 9.3),
        ("keyword-200", "/p-bb222/", 900, 40, 2.1), ("keyword-200", "/p-cc333/", 40, 0, 8.0),   # 2nd page < 10 %
        ("keyword-300", "/p-dd444/", 10, 0, 12.0), ("keyword-300", "/p-ee555/", 9, 0, 13.0),    # under the floor
    ]
    Q = {"keyword-825": 107, "keyword-465": 3300, "keyword-200": 930, "keyword-300": 15}

    def __init__(self): self.calls = 0

    def daily(self, query):
        days = [(dt.date(2026, 9, 10) + dt.timedelta(days=i)).isoformat() for i in range(14)]
        rows = []
        for i, d in enumerate(days):
            if query == "keyword-825":                  # move together
                v = 5 + (i % 4)
                pairs = [("/", v + 1), ("/p-31959/", v)]
            else:                                       # take turns: A, then B for a week, then A again
                a_on = i < 3 or i >= 10
                pairs = [("/p-31959/p-91ea0/", 5 if a_on else 300), ("/p-31959/p-8d197/", 200 if a_on else 4)]
            rows += [{"keys": [d, self.BASE + p], "impressions": imp, "clicks": 0, "position": 9.5} for p, imp in pairs]
        return rows

    def query(self, siteUrl, body):
        self.calls += 1
        dims = body["dimensions"]
        if dims == ["query", "page"]:
            rows = [{"keys": [q, self.BASE + p], "impressions": i, "clicks": c, "position": pos} for q, p, i, c, pos in self.QP]
        elif dims == ["query"]:
            rows = [{"keys": [q], "impressions": i, "clicks": 0, "position": 5.0} for q, i in self.Q.items()]
        else:
            rows = self.daily(body["dimensionFilterGroups"][0]["filters"][0]["expression"])
        s = body["startRow"]
        part = rows[s:s + body["rowLimit"]]
        return _FakeQuery({"rows": part} if part else {})


class _FakeService:
    def __init__(self): self.sa = _FakeSearchAnalytics()
    def searchanalytics(self): return self.sa


def cmd_selftest(_args):
    global CACHE_DIR, ROW_LIMIT
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="cannibal-selftest-"))
    CACHE_DIR, ROW_LIMIT = tmp / "cache", 4                          # tiny limit forces pagination
    svc = _FakeService()
    a = argparse.Namespace(site="example-city-stats.com", start="2026-09-10", end="2026-10-07", days=28, lag=3,
                           min_share=0.10, min_impressions=20, top=4, limit=20, csv=str(tmp / "cands.csv"), refresh=False)
    n, cands = cmd_scan(a, svc)
    assert n == 4 and [c["query"] for c in cands] == ["keyword-465", "keyword-825"], (n, cands)
    c825 = cands[1]
    assert c825["together_at_least"] == 65 and c825["status"].startswith("low"), c825      # 104 + 68 − 107
    assert len(c825["pages"]) == 2 and c825["pages_seen"] == 3, c825                      # 3-impression page < 10 %
    assert cands[0]["status"] == "check time + intent", cands[0]
    calls = svc.sa.calls
    cmd_scan(a, svc)                                                                     # same period: cache
    assert svc.sa.calls == calls, (svc.sa.calls, calls)
    d = argparse.Namespace(site="example-city-stats.com", query="keyword-465", start="2026-09-10", end="2026-09-23",
                           days=28, lag=3, pages=3, csv=str(tmp / "daily.csv"), refresh=False)
    _, _, s = cmd_daily(d, svc)
    assert s["verdict"].startswith("taking turns") and s["switches"] == 2, s
    d.query, d.csv = "keyword-825", None
    _, _, s = cmd_daily(d, svc)
    assert s["verdict"].startswith("parallel"), s
    assert site_url("https://example-city-stats.com") == "https://example-city-stats.com/"
    print(f"\nselftest OK · shares, floor, overlap, position check, pagination, cache, turn-taking vs parallel "
          f"(temp files in {tmp})")


# ----------------------------------------------------------------------------- main
def add_period(p):
    p.add_argument("--site", default=os.environ.get("GSC_SITE"))
    p.add_argument("--days", type=int, default=28, help="period length (default 28)")
    p.add_argument("--lag", type=int, default=3, help="end the period N days ago — recent days aren't final (default 3)")
    p.add_argument("--start", help="YYYY-MM-DD (overrides --lag)")
    p.add_argument("--end", help="YYYY-MM-DD (default: start + days - 1)")
    p.add_argument("--csv", help="also write the result to this CSV")
    p.add_argument("--refresh", action="store_true", help="ignore the cache and pull again")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="queries with 2+ of your pages sharing the impressions (check 1)")
    add_period(s)
    s.add_argument("--min-share", type=float, default=0.10, help="a page counts from this share of impressions (default 0.10)")
    s.add_argument("--min-impressions", type=int, default=20, help="ignore queries below this total (default 20)")
    s.add_argument("--top", type=int, default=4, help="best page at or above this position = low priority (default 4)")
    s.add_argument("--limit", type=int, default=20, help="candidates to print (default 20; the CSV gets all)")
    d = sub.add_parser("daily", help="impressions per page per day for one query (check 2)")
    add_period(d)
    d.add_argument("--query", required=True, help="the exact query (case-sensitive, as Search Console shows it)")
    d.add_argument("--pages", type=int, default=3, help="number of pages to show (default 3)")
    sub.add_parser("selftest", help="offline test with a fake API")
    args = ap.parse_args()
    {"scan": cmd_scan, "daily": cmd_daily, "selftest": cmd_selftest}[args.cmd](args)


if __name__ == "__main__":
    main()
