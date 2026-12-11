#!/usr/bin/env python3
"""ga4_pull.py — pull GA4 landing-page sessions into the shared data model, always filtered on your hostname.

From "AI SEO In Detail", Episode 5: GA4 + GSC + DataForSEO — One Data Model (youtube.com/@AISEOInDetail).

  python3 ga4_pull.py hosts --property 123456789                              # sessions per hostname: do this first
  python3 ga4_pull.py pull  --property 123456789 --host www.example-shop.test --to seo.db
  python3 ga4_pull.py selftest                                                # offline, fake API, no key needed

`hosts` shows which hostnames send data to the property (old domains, test sites, spam). `pull` keeps only the one you
name and stores sessions, engaged sessions and key events per landing page, day and channel in ga4_page_day. Days that
are pulled again are replaced. Raw responses are saved in cache/ga4/ before they are parsed.

Access: the same service account as Search Console (Episode 4). Enable the Google Analytics Data API in the same Google
Cloud project, and add the account's e-mail address as Viewer in GA4 (Admin > Property access management).
  export GSC_KEY_FILE="$HOME/.gsc-service-account.json"
The property ID is the number in GA4 under Admin > Property details, not the G- measurement ID.

Cost: $0. Requires: Python 3.9+, pip install google-api-python-client google-auth
"""
import argparse
import datetime as dt
import json
import os
import pathlib
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from load_gsc import open_target  # noqa: E402
from normalize_url import normalize_url  # noqa: E402

PAGE = 100000
METRICS = ["sessions", "engagedSessions", "keyEvents"]


def get_service():
    key = os.path.expanduser(os.environ.get("GSC_KEY_FILE") or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or "")
    if not key or not os.path.exists(key):
        sys.exit("Set GSC_KEY_FILE to the path of your service account JSON key (Episode 4 shows how to make one).")
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
    except ImportError:
        sys.exit("Missing packages: pip install google-api-python-client google-auth")
    creds = service_account.Credentials.from_service_account_file(key, scopes=["https://www.googleapis.com/auth/analytics.readonly"])
    return build("analyticsdata", "v1beta", credentials=creds, cache_discovery=False)


def report(service, prop, dims, metrics, start, end, host=None, cache=None):
    rows, offset = [], 0
    while True:
        body = {"dateRanges": [{"startDate": start, "endDate": end}], "dimensions": [{"name": d} for d in dims],
                "metrics": [{"name": m} for m in metrics], "limit": PAGE, "offset": offset}
        if host:
            body["dimensionFilter"] = {"filter": {"fieldName": "hostName", "stringFilter": {"matchType": "EXACT", "value": host}}}
        r = service.properties().runReport(property=f"properties/{prop}", body=body).execute()
        if cache:
            cache.mkdir(parents=True, exist_ok=True)
            (cache / f"{prop}_{host}_{start}_{end}_{offset}.json").write_text(json.dumps(r), encoding="utf-8")
        batch = r.get("rows", [])
        rows += [[v["value"] for v in x["dimensionValues"]] + [float(v["value"]) for v in x["metricValues"]] for x in batch]
        offset += len(batch)
        if not batch or offset >= r.get("rowCount", 0):
            return rows


def window(days, lag):
    end = dt.date.today() - dt.timedelta(days=lag)
    return (end - dt.timedelta(days=days - 1)).isoformat(), end.isoformat()


def check_property(p):
    if not str(p).isdigit():
        sys.exit(f"--property {p}: use the numeric property ID (Admin > Property details), not the G- measurement ID.")
    return p


def cmd_hosts(a, service=None):
    rows = report(service or get_service(), check_property(a.property), ["hostName"], ["sessions"], *window(a.days, a.lag))
    total = sum(r[1] for r in rows) or 1
    for h, n in sorted(rows, key=lambda r: -r[1]):
        print(f"{n:>9,.0f}  {n / total:>6.1%}  {h}")
    if not rows:
        print("No sessions in the period.")
    return rows


def cmd_pull(a, service=None):
    start, end = window(a.days, a.lag)
    rows = report(service or get_service(), check_property(a.property),
                  ["date", "landingPagePlusQueryString", "sessionDefaultChannelGroup"], METRICS, start, end, a.host,
                  pathlib.Path(a.to).resolve().parent / "cache" / "ga4")
    if not rows:
        sys.exit(f"GA4 returned nothing for host {a.host}, {start} to {end}. Nothing was changed. Run `hosts` to see the exact names.")
    agg = {}
    for date, page, channel, s, e, k in rows:
        if page in ("", "(not set)"):
            page = "(not set)"                          # kept, so the totals still add up
        else:
            page = normalize_url(page)[1]
        m = agg.setdefault((a.host.lower(), page, f"{date[:4]}-{date[4:6]}-{date[6:]}", channel), [0, 0, 0])
        m[0] += s; m[1] += e; m[2] += k
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    con = open_target(a.to)
    with con:
        con.execute("DELETE FROM ga4_page_day WHERE host = ? AND date BETWEEN ? AND ?", (a.host.lower(), start, end))
        con.executemany("INSERT INTO ga4_page_day (host, page, date, channel, sessions, engaged_sessions, conversions, pulled_at) "
                        "VALUES (?,?,?,?,?,?,?,?)", [(*k, int(m[0]), int(m[1]), m[2], now) for k, m in agg.items()])
    organic = sum(m[0] for k, m in agg.items() if k[3] == "Organic Search")
    print(f"{a.host}: {len(agg)} rows, {start} to {end}, {sum(m[0] for m in agg.values()):.0f} sessions ({organic:.0f} organic)")
    return con


def selftest():
    class Svc:
        bodies = []
        def properties(self): return self
        def runReport(self, property, body):
            self.bodies.append(body)
            d = dt.date.today().strftime("%Y%m%d")
            full = [["example.test"], [9]] if len(body["dimensions"]) == 1 else None
            data = [full] if full else [[[d, "/a?utm_source=x", "Organic Search"], [3, 2, 1]], [[d, "/a/", "Organic Search"], [4, 1, 0]],
                                        [[d, "(not set)", "Direct"], [2, 0, 0]]]
            part = data[body["offset"]:body["offset"] + body["limit"]]
            r = {"rowCount": len(data), "rows": [{"dimensionValues": [{"value": v} for v in x], "metricValues": [{"value": str(v)} for v in y]} for x, y in part]}
            return type("Q", (), {"execute": lambda s: r})()
    global PAGE
    PAGE = 2                                                                  # tiny page size forces pagination
    t = pathlib.Path(tempfile.mkdtemp(prefix="ga4-"))
    a = argparse.Namespace(property="123", host="www.Example-Shop.test", to=str(t / "seo.db"), days=1, lag=0)
    svc = Svc()
    cmd_pull(a, svc); con = cmd_pull(a, svc)
    assert con.execute("SELECT sessions, engaged_sessions, conversions FROM ga4_page_day WHERE page='/a/'").fetchall() == [(7, 3, 1.0)]
    assert con.execute("SELECT SUM(sessions) FROM ga4_page_day").fetchone() == (9,)
    assert all("dimensionFilter" in b for b in svc.bodies)                    # the hostname filter is always on
    cmd_hosts(argparse.Namespace(property="123", days=1, lag=0), svc)
    print("selftest OK: hostname filter on, pages merged, pagination, reload does not double")


def main():
    if sys.argv[1:] == ["selftest"]:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("hosts", "pull"):
        p = sub.add_parser(name)
        p.add_argument("--property", required=True, help="numeric GA4 property ID")
        p.add_argument("--days", type=int, default=63 if name == "pull" else 90)
        p.add_argument("--lag", type=int, default=2, help="skip the most recent N days (default 2)")
        if name == "pull":
            p.add_argument("--host", required=True, help="your hostname, exactly as `hosts` prints it")
            p.add_argument("--to", required=True, help="the shared database, for example seo.db")
    a = ap.parse_args()
    {"hosts": cmd_hosts, "pull": cmd_pull}[a.cmd](a)


if __name__ == "__main__":
    main()
