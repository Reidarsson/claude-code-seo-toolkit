#!/usr/bin/env python3
"""load_gsc.py — move your Search Console data from the Episode 4 database into the shared data model.

From "AI SEO In Detail", Episode 5: GA4 + GSC + DataForSEO — One Data Model (youtube.com/@AISEOInDetail).

gsc_pull.py (Episode 4) stores what Google sends: one row per property and full URL, in gsc.db.
The data model (Episodes 5, 6, 46 and 49) uses hostname + normalized path, in seo.db. This script converts one
into the other with normalize_url(), so every later kit reads the same table. No API calls, no cost.

  python3 load_gsc.py --from ../04-gsc-pull/gsc.db --to seo.db
  python3 load_gsc.py --from ../04-gsc-pull/gsc.db --to ../06-seo-workspace/seo-workspace/data/seo.db
  python3 load_gsc.py selftest

Run it after each gsc_pull.py pull. Days that are loaded again are replaced, never doubled. URLs that become the same
page (http/https, tracking parameters, a missing slash) are added together, position weighted by impressions.
It also sets the periods last28 and prev28, so the page_summary view works straight away.

Requires: Python 3.9+, standard library only. Keep it in the same folder as normalize_url.py and seo_data_model.sql.
"""
import argparse
import datetime as dt
import pathlib
import sqlite3
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from normalize_url import normalize_url  # noqa: E402


def open_target(path):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    cols = [r[1] for r in con.execute("PRAGMA table_info(gsc_page_day)")]
    if cols and "host" not in cols:
        sys.exit(f"{path} is an Episode 4 database (gsc.db). Give --to a different file, for example seo.db.")
    serp = [r[1] for r in con.execute("PRAGMA table_info(serp_snapshot)")]
    if serp and "host" not in serp:
        sys.exit(f"{path} was made by the Episode 3 script and has other tables. Give --to a new file, for example model.db.")
    con.executescript((HERE / "seo_data_model.sql").read_text(encoding="utf-8"))
    return con


def load(src, dst, site=None):
    if not pathlib.Path(src).exists():
        sys.exit(f"{src} not found. Run gsc_pull.py pull first (Episode 4).")
    a = sqlite3.connect(src)
    if "site" not in [r[1] for r in a.execute("PRAGMA table_info(gsc_page_day)")]:
        sys.exit(f"{src} is not an Episode 4 database: it has no gsc_page_day table with a site column.")
    sites = [r[0] for r in a.execute("SELECT DISTINCT site FROM gsc_page_day ORDER BY 1")]
    if site:
        sites = [s for s in sites if s in (site, ":".join(("sc-domain", site)), site.rstrip("/") + "/")]
    if len(sites) != 1:
        sys.exit(f"Choose one property with --site. Found: {', '.join(sites) or 'none'}. "
                 "Loading a domain property and a URL-prefix property for the same site would count clicks twice.")
    b = open_target(dst)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    done = {}
    for table, extra in (("gsc_page_day", []), ("gsc_query_day", ["query"])):
        agg = {}
        for row in a.execute(f"SELECT date, page, clicks, impressions, position{''.join(', ' + c for c in extra)} "
                             f"FROM {table} WHERE site = ?", (sites[0],)):
            date, url, clicks, impr, pos = row[:5]
            host, page = normalize_url(url)
            raw = row[5] if extra else None
            key = (host, page, date) + ((" ".join(raw.lower().split()),) if extra else ())
            m = agg.setdefault(key, [0, 0, 0.0, raw])
            m[0] += clicks
            m[1] += impr
            m[2] += (pos or 0) * impr
        with b:
            b.executemany(f"DELETE FROM {table} WHERE host = ? AND date = ?", {(k[0], k[2]) for k in agg})
            if extra:
                b.executemany("INSERT INTO gsc_query_day (host, page, date, query, query_raw, clicks, impressions, position, pulled_at) "
                              "VALUES (?,?,?,?,?,?,?,?,?)",
                              [(*k, m[3], m[0], m[1], m[2] / m[1] if m[1] else None, now) for k, m in agg.items()])
            else:
                b.executemany("INSERT INTO gsc_page_day (host, page, date, clicks, impressions, position, pulled_at) "
                              "VALUES (?,?,?,?,?,?,?)",
                              [(*k, m[0], m[1], m[2] / m[1] if m[1] else None, now) for k, m in agg.items()])
        done[table] = len(agg)
    last = b.execute("SELECT MAX(date) FROM gsc_page_day").fetchone()[0]
    if last:
        end = dt.date.fromisoformat(last)
        day = lambda n: (end - dt.timedelta(days=n)).isoformat()
        with b:
            b.executemany("INSERT OR REPLACE INTO period VALUES (?,?,?)",
                          [("last28", day(27), day(0)), ("prev28", day(55), day(28))])
    hosts = [r[0] for r in b.execute("SELECT DISTINCT host FROM gsc_page_day ORDER BY 1")]
    print(f"{sites[0]} -> {dst}: {done['gsc_page_day']} page rows, {done['gsc_query_day']} query rows, newest day {last}")
    print(f"hostnames: {', '.join(hosts)} (use the exact name as own_host in the Episode 49 dashboard)")
    a.close()
    return b


def selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="load-gsc-"))
    a = sqlite3.connect(t / "gsc.db")
    a.executescript("CREATE TABLE gsc_page_day (site, date, page, clicks, impressions, ctr, position, data_state, pulled_at);"
                    "CREATE TABLE gsc_query_day (site, date, page, query, clicks, impressions, ctr, position, data_state, pulled_at);")
    u = "https://www.example-shop.test/"
    a.executemany("INSERT INTO gsc_page_day VALUES ('https://www.example-shop.test/',?,?,?,?,0,?,'final','x')",
                  [("2026-10-01", u + "a/", 5, 100, 4.0), ("2026-10-01", u + "a?utm_source=x", 1, 300, 8.0), ("2026-10-01", u, 2, 10, 1.0)])
    a.execute("INSERT INTO gsc_query_day VALUES ('https://www.example-shop.test/','2026-10-01',?,'Burr  Grinder',3,50,0,6.0,'final','x')", (u + "a/",))
    a.commit()
    for _ in range(2):                                                       # twice: replaced, not doubled
        b = load(t / "gsc.db", t / "seo.db")
    assert b.execute("SELECT clicks, impressions, position FROM gsc_page_day WHERE page='/a/'").fetchall() == [(6, 400, 7.0)]
    assert b.execute("SELECT query, query_raw, host FROM gsc_query_day").fetchall() == [("burr grinder", "Burr  Grinder", "www.example-shop.test")]
    assert b.execute("SELECT clicks FROM page_summary WHERE period='last28' AND page='/a/'").fetchone() == (6,)
    print("selftest OK: URLs merged, position weighted, reload does not double, page_summary answers")


def main():
    if sys.argv[1:] == ["selftest"]:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--from", dest="src", required=True, help="gsc.db from the Episode 4 script")
    ap.add_argument("--to", dest="dst", required=True, help="the shared database, for example seo.db")
    ap.add_argument("--site", help="property to load, if gsc.db holds more than one")
    a = ap.parse_args()
    load(a.src, a.dst, a.site).close()


if __name__ == "__main__":
    main()
