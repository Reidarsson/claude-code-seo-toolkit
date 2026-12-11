#!/usr/bin/env python3
"""serp_check.py — example of a gated, cache-first paid script. Copy it as the pattern for your own.

From "AI SEO In Detail", Episode 6: Set Up Your SEO Analysis Workspace (youtube.com/@AISEOInDetail).

For a list of keywords: one live Google results page each (DataForSEO, paid), cache-first,
into the serp_snapshot table, plus a dated report in reports/.

  python3 scripts/serp_check.py keywords.example.txt                 # prints the plan and the cost. No call.
  python3 scripts/serp_check.py keywords.example.txt --go            # after YOUR go: runs the plan
  python3 scripts/serp_check.py keywords.example.txt --site example-shop.test --date 2026-10-10
                                                                     # re-read an earlier day from cache, free

Without --go the script never spends money: it shows what it would call, how many requests,
the cache hits and the estimated cost, and stops. That output is what the assistant shows you
before it asks for your GO.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import pathlib
import re
import sqlite3
import sys
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from normalize_url import normalize_url  # noqa: E402
from paid import ROOT, DB_PATH, SCHEMA_FILE, SERP_LIVE, ApiError, PaidCallRefused, estimate, paid_call, show_plan  # noqa: E402


def slug(text):
    """File-name version of a keyword. When something is lost (c++, non-Latin letters, very long phrases) a short hash
    is added, so two different keywords never share a cache file."""
    clean = " ".join(text.lower().split())
    s = re.sub(r"[^a-z0-9]+", "-", clean).strip("-")[:80]
    return s if s.replace("-", " ") == clean else f"{s or 'keyword'}-{hashlib.sha1(clean.encode('utf-8')).hexdigest()[:8]}"


def cache_file(day, keyword, location, language, depth, device):
    dev = "" if device == "desktop" else f"_{device}"
    return ROOT / "cache" / "dfs" / "serp" / day / f"{slug(keyword)}_{location}_{language}_d{depth}{dev}.json"


def own(domain, site):
    """True for the site itself and its subdomains, not for other names that happen to end the same way."""
    site = (site or "").lower().removeprefix("www.")
    return bool(domain and site) and (domain == site or domain.endswith("." + site))


def parse(resp, keyword, location, device, day):
    """-> rows for serp_snapshot. rank = rank_absolute: it counts EVERY element on the page,
    so at depth 10 a page full of features can hold fewer than ten organic results."""
    rows = []
    for task in resp.get("tasks") or []:
        for res in task.get("result") or []:
            for it in res.get("items") or []:
                url = it.get("url") or ""
                p = urllib.parse.urlsplit(url)
                rows.append((keyword.lower().strip(), str(location), device, day, it.get("rank_absolute"),
                             it.get("type"), (it.get("domain") or p.hostname or "").lower() or None,
                             normalize_url(url)[1] if url else None,
                             dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")))
    return [r for r in rows if r[4] is not None]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("keywords", help="text file, one keyword per line")
    ap.add_argument("--go", action="store_true", help="make the paid calls - only after an explicit GO for this plan")
    ap.add_argument("--depth", type=int, default=10)
    ap.add_argument("--location", type=int, default=2840, help="DataForSEO location code (2840 = United States)")
    ap.add_argument("--language", default="en")
    ap.add_argument("--device", default="desktop", choices=["desktop", "mobile"])
    ap.add_argument("--date", default=dt.date.today().isoformat(), help="cache day to use (default: today)")
    ap.add_argument("--site", help="your domain, to report your organic rank per keyword")
    a = ap.parse_args()

    kws = [k.strip() for k in pathlib.Path(a.keywords).read_text(encoding="utf-8").splitlines()
           if k.strip() and not k.lstrip().startswith("#")]
    files = {k: cache_file(a.date, k, a.location, a.language, a.depth, a.device) for k in kws}
    misses = [k for k in kws if not files[k].exists()]
    est = estimate(SERP_LIVE, len(misses), depth=a.depth)
    show_plan([(f"live SERP, depth {a.depth}, loc {a.location}/{a.language}, {a.device}", len(misses), est)],
              cache_hits=len(kws) - len(misses))

    if misses and not a.go:
        print("Nothing was called. Re-run with --go after an explicit GO for this plan.")
        return
    for k in misses:
        payload = [{"keyword": k, "location_code": a.location, "language_code": a.language,
                    "device": a.device, "depth": a.depth,
                    "resolve_goto_urls": True,            # real URLs instead of google.com/goto redirects
                    "resolve_poisoned_results": True}]    # fixes results pages Google altered for bots (+1 base price)
        try:
            paid_call(SERP_LIVE, payload, files[k], est_cost=estimate(SERP_LIVE, 1, depth=a.depth), confirm=a.go)
        except PaidCallRefused as e:
            sys.exit(str(e))
        except ApiError as e:
            print(f"  FAILED {k}: {e} (not cached, run the same command again to retry)")
            continue
        print(f"  cache miss → fetched → saved {files[k].relative_to(ROOT)}")

    kws = [k for k in kws if files[k].exists()]
    if not kws:
        sys.exit("no results to report")
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    report = []
    for k in kws:
        rows = parse(json.loads(files[k].read_text(encoding="utf-8")), k, a.location, a.device, a.date)
        con.execute("DELETE FROM serp_snapshot WHERE keyword=? AND location=? AND device=? AND date=?",
                    (k.lower().strip(), str(a.location), a.device, a.date))
        con.executemany("INSERT OR REPLACE INTO serp_snapshot VALUES (?,?,?,?,?,?,?,?,?)", rows)
        organic = [r for r in rows if r[5] == "organic"]
        mine = next((i + 1 for i, r in enumerate(organic) if own(r[6], a.site)), None)
        report.append({"keyword": k, "elements": len(rows), "organic_results": len(organic),
                       "top3_organic": " · ".join(r[6] or "" for r in organic[:3]),
                       "features": ", ".join(sorted({r[5] for r in rows if r[5] != "organic"})),
                       "your_organic_rank": mine if mine else (f"not in the {len(organic)} organic results fetched"
                                                               if a.site else "")})
    con.commit()
    con.close()

    out = ROOT / "reports" / f"{a.date}_serp_check.csv"
    out.parent.mkdir(exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(report[0]))
        w.writeheader()
        w.writerows(report)
    short = [r["keyword"] for r in report if r["organic_results"] < 10]
    print(f"report: {out.relative_to(ROOT)} · made by: scripts/serp_check.py {' '.join(sys.argv[1:])}")
    if short:
        print(f"note: {len(short)} page(s) hold fewer than 10 organic results at depth {a.depth} "
              f"(features count as elements) - 'not in the top 10' is not proven there: {', '.join(short)}")


if __name__ == "__main__":
    main()
