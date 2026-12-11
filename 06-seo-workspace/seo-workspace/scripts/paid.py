#!/usr/bin/env python3
"""paid.py — the code half of the cost gate (the rule half is in CLAUDE.md).

From "AI SEO In Detail", Episode 6: Set Up Your SEO Analysis Workspace (youtube.com/@AISEOInDetail).

The rule handles intent: the assistant must show the plan and wait for your GO.
This file handles mistakes: paid_call() refuses to spend money unless the caller passes confirm=True,
and it always works cache-first and logs the cost afterwards.

    from paid import paid_call, estimate, show_plan, PaidCallRefused

    resp = paid_call(endpoint, payload, cache_file, est_cost=0.004, confirm=args.go)

What paid_call() does, in this order:
  1. cache_file exists      -> return the cached response. No call, no cost, no log row.
  2. confirm is not True    -> raise PaidCallRefused. Nothing is sent, nothing is charged.
  3. make the call, save the raw response to cache_file BEFORE anything is parsed,
  4. write one row to api_log (endpoint, tasks, estimated cost, billed cost, cache file, script),
  5. check the status codes (a request can succeed while a task inside it fails).

Credentials: environment variables DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD only (see README.md).
Standard library only. Self-test, offline, no key needed:   python3 scripts/paid.py selftest
"""
import base64
import datetime as dt
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "seo.db"
SCHEMA_FILE = ROOT / "schema.sql"
DFS_HOST = "https://api.dataforseo.com"

# Unit prices in USD, as of Dec 2026 - check current pricing and edit them HERE, in one place.
SERP_LIVE = "/v3/serp/google/organic/live/advanced"
SEARCH_VOLUME = "/v3/keywords_data/google_ads/search_volume/live"
PRICES = {
    SERP_LIVE: 0.002,        # per started 10 results, plus one for resolve_poisoned_results (depth 10 = $0.004)
    SEARCH_VOLUME: 0.09,     # per task, up to 1 000 keywords in one task
}
FREE = {"/v3/appendix/user_data"}   # balance check: free, never gated


class PaidCallRefused(Exception):
    pass


class ApiError(Exception):
    pass


# ----------------------------------------------------------------------------- estimate + plan
def estimate(endpoint, requests=1, depth=10):
    """Estimated cost in USD for `requests` calls to `endpoint`."""
    if endpoint in FREE:
        return 0.0
    if endpoint not in PRICES:
        raise ValueError(f"no unit price for {endpoint} - add it to PRICES before you call it")
    unit = PRICES[endpoint] * (-(-depth // 10) + 1 if endpoint == SERP_LIVE else 1)
    return round(unit * requests, 4)


def show_plan(lines, cache_hits=0):
    """Print the gate: what will be called, how many times, and what it will cost.
    lines = [(label, requests, est_cost), ...]. Returns the total estimate."""
    total = sum(c for _, _, c in lines)
    print("Paid calls planned:")
    for label, n, cost in lines:
        print(f"  {n:>5} × {label:<44} ≈ ${cost:.3f}")
    print(f"  Total ≈ ${total:.3f} · cache hits: {cache_hits}")
    return total


# ----------------------------------------------------------------------------- the call
def credentials():
    login, password = os.environ.get("DATAFORSEO_LOGIN"), os.environ.get("DATAFORSEO_PASSWORD")
    if not login or not password:
        sys.exit("Missing credentials: set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD as environment variables "
                 "(README.md, 'Keys'). They never go into the project.")
    return login, password


def _post(endpoint, payload):
    login, password = credentials()
    token = base64.b64encode(f"{login}:{password}".encode()).decode()
    req = urllib.request.Request(DFS_HOST + endpoint, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Authorization": f"Basic {token}", "Content-Type": "application/json",
                                          "User-Agent": "seo-workspace/1.0 (python urllib)"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:  # Live SERP with resolve_goto_urls can take up to 260 s
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise ApiError(f"HTTP {e.code} from {endpoint}: {e.read()[:300]!r}") from None


def check_status(resp):
    """20000 = OK · 40xxx = your request (bad parameter, no balance) · 50xxx = their side."""
    if resp.get("status_code") != 20000:
        raise ApiError(f"request failed: {resp.get('status_code')} {resp.get('status_message')}")
    failed = [t for t in resp.get("tasks") or [] if t.get("status_code") != 20000]
    if failed:
        raise ApiError(f"{len(failed)} of {len(resp.get('tasks') or [])} task(s) failed: "
                       f"{failed[0].get('status_code')} {failed[0].get('status_message')}")


def log_call(endpoint, tasks, est_cost, resp, cache_file, db_path=None):
    db_path = pathlib.Path(db_path or DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    if SCHEMA_FILE.exists():
        con.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    try:
        rel = str(pathlib.Path(cache_file).resolve().relative_to(ROOT))
    except ValueError:
        rel = str(cache_file)
    con.execute("INSERT INTO api_log (ts, source, endpoint, tasks, est_cost, cost, status_code, cache_file, script) "
                "VALUES (?, 'dataforseo', ?, ?, ?, ?, ?, ?, ?)",
                (dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), endpoint, tasks, est_cost,
                 resp.get("cost"), resp.get("status_code"), rel, pathlib.Path(sys.argv[0]).name))
    con.commit()
    con.close()


def paid_call(endpoint, payload, cache_file, *, est_cost=None, confirm=False, db_path=None, transport=None):
    """Cache-first, gated, logged. Returns the parsed JSON response (from cache or from the API)."""
    cache_file = pathlib.Path(cache_file)
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    if est_cost is None:
        est_cost = estimate(endpoint, 1)
    if confirm is not True:
        raise PaidCallRefused(f"paid call to {endpoint} (≈ ${est_cost:.3f}) needs an explicit GO: "
                              f"show the plan, wait for GO, then run with --go")
    resp = (transport or _post)(endpoint, payload)
    # Save the raw response BEFORE parsing anything. A parser bug now costs nothing.
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(resp, ensure_ascii=False, indent=1), encoding="utf-8")
    log_call(endpoint, len(payload) if isinstance(payload, list) else 1, est_cost, resp, cache_file, db_path)
    try:
        check_status(resp)
    except ApiError:                                    # keep the evidence, but never as a cache hit
        cache_file.replace(cache_file.with_name(cache_file.name + ".failed"))
        raise
    return resp


# ----------------------------------------------------------------------------- self-test
def selftest():
    calls = []

    def fake(endpoint, payload):
        calls.append(endpoint)
        return {"status_code": 20000, "status_message": "Ok.", "cost": 0.004,
                "tasks": [{"status_code": 20000, "result": [{"keyword": payload[0]["keyword"], "items": []}]}]}

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="paid-selftest-"))
    db, cf = tmp / "seo.db", tmp / "cache" / "dfs" / "serp" / "burr-grinder_2840_en_d10.json"
    payload = [{"keyword": "burr grinder", "location_code": 2840, "language_code": "en", "depth": 10,
                "resolve_goto_urls": True, "resolve_poisoned_results": True}]

    try:  # 1. no confirmation -> refused, nothing sent, nothing cached
        paid_call(SERP_LIVE, payload, cf, confirm=False, db_path=db, transport=fake)
        raise AssertionError("paid call went through without confirm")
    except PaidCallRefused:
        pass
    assert not calls and not cf.exists(), "refused call must not send or cache anything"
    try:  # a truthy value is not a GO either - only True is
        paid_call(SERP_LIVE, payload, cf, confirm="yes", db_path=db, transport=fake)
        raise AssertionError("confirm='yes' was accepted")
    except PaidCallRefused:
        pass

    # 2. confirmed -> one call, cached before parsing, one log row
    paid_call(SERP_LIVE, payload, cf, confirm=True, db_path=db, transport=fake)
    assert calls == [SERP_LIVE] and cf.exists()
    # 3. again -> cache hit: no call, no new log row, even with confirm
    paid_call(SERP_LIVE, payload, cf, confirm=True, db_path=db, transport=fake)
    assert calls == [SERP_LIVE], "cache hit must not call the API"
    rows = sqlite3.connect(db).execute("SELECT endpoint, tasks, est_cost, cost FROM api_log").fetchall()
    assert rows == [(SERP_LIVE, 1, 0.004, 0.004)], rows
    # 4. estimates
    assert estimate(SERP_LIVE, 200) == 0.8 and estimate(SERP_LIVE, 1, depth=20) == 0.006
    assert estimate(SEARCH_VOLUME, 1) == 0.09 and estimate("/v3/appendix/user_data") == 0.0
    print("selftest OK: refused without GO · cached before parse · logged once · cache hit is free · "
          "200 keywords at depth 10 ≈ $0.80")


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        selftest()
    else:
        print(__doc__)
