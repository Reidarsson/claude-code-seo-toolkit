#!/usr/bin/env python3
"""index_sample.py — estimate how many of your pages are indexed, by stratified URL Inspection sampling.

From "AI SEO In Detail", Episode 17: Crawl vs Index vs Rank (youtube.com/@AISEOInDetail).

Why sample: the "indexed" figure attached to a sitemap is unreliable, and the URL Inspection API has a daily
quota per property, so you cannot inspect a big site every day. Instead:
  1. split your URLs into strata (by section or template),
  2. pick a fixed number at random from each stratum,
  3. inspect them once a week,
  4. multiply each stratum's indexed share by the stratum's size -> an estimate of indexed pages, with a trend.

Two rules from the episode are built in:
  - coverage state is reliable in AGGREGATE, not per URL. Every URL that does not come back indexed is
    written to recheck.txt: confirm it with an exact-phrase search ("example-shop.test/some/path" in
    quotes) before you act on it.
  - the endpoint can fail for a whole day. Put pages you know are indexed in --control-urls (from
    the same property, or from another one you can read, named with --control-site); if the
    control does not come back mostly indexed, the run is marked INVALID and nothing is appended to history.

COST: $0. The Search Console / URL Inspection API is free. It has a daily quota per property that Google
can change - check the current figure in Google's documentation and set --max-inspections below it.
Nothing is sent to the API unless you run the `run` command; `plan` and `selftest` are fully offline.

Credentials (environment variables only - nothing secret in this file):
  export GSC_KEY_FILE="$HOME/.gsc-service-account.json"   # service-account JSON, kept outside the project
  The service account must be a user on the property (Restricted is enough).

Examples:
  python3 index_sample.py selftest                                   # offline, fake API, no key needed
  python3 index_sample.py plan --sitemap sitemap.xml --per-stratum 25
  python3 index_sample.py run  --site https://example-shop.test/ --sitemap sitemap.xml --per-stratum 25 \\
                              --control-urls control.txt --max-inspections 500
  python3 index_sample.py report                                     # print the history

--sitemap takes a local file or an http(s) URL. A sitemap index is followed to its child sitemaps; URLs are
counted once (the corpus is the unique URLs in the LIVE sitemap, not the sum of the sitemap entries).
Strata default to the first path segment (/section-a/... -> "section-a"); use --strata-regex for another rule
(the first capture group names the stratum).

Requires: Python 3.9+ ; for `run`: pip install google-api-python-client google-auth
"""
import argparse, csv, datetime as dt, gzip, json, math, os, pathlib, random, re, sys, tempfile, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
HISTORY = "index_samples.json"
Z = 1.96  # 95 %


# ----------------------------------------------------------------- sitemap -> corpus
def read_source(src):
    if re.match(r"https?://", src):
        req = urllib.request.Request(src, headers={"User-Agent": "index-sample-script/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
    else:
        data = pathlib.Path(src).read_bytes()
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data      # .xml.gz works too


def load_sitemap(src, seen=None, depth=0):
    """Unique URLs from a sitemap or a sitemap index (children followed). Returns a list, order kept."""
    seen = seen if seen is not None else {}
    root = ET.fromstring(read_source(src))
    tag = root.tag.split("}")[-1]
    # only <loc> directly inside <url>/<sitemap>: <image:loc> and <video:...> inside an entry are not pages
    locs = [e.text.strip() for entry in root for e in entry if e.tag.split("}")[-1] == "loc" and e.text]
    if tag == "sitemapindex":
        if depth > 2:
            sys.exit("sitemap index nested too deep")
        base = pathlib.Path(src).parent if not src.startswith("http") else None
        for child in locs:
            c = child
            if base is not None:  # local index: children live next to it (a published URL maps to its file name)
                name = pathlib.Path(urllib.parse.urlparse(child).path).name
                c = str(base / child) if (base / child).exists() else str(base / name)
            load_sitemap(c, seen, depth + 1)
    else:
        for u in locs:
            seen.setdefault(u, None)
    return list(seen)


def stratum_of(url, regex):
    path = urllib.parse.urlparse(url).path.strip("/")
    if regex:
        m = re.search(regex, url)
        return (m.group(1) if m and m.groups() else (m.group(0) if m else "other")) or "other"
    return path.split("/")[0] if path else "(home)"


def build_plan(urls, per_stratum, seed, regex=None):
    strata = {}
    for u in urls:
        strata.setdefault(stratum_of(u, regex), []).append(u)
    rng = random.Random(seed)
    plan = {}
    for name, items in sorted(strata.items()):
        k = min(per_stratum, len(items))
        plan[name] = {"size": len(items), "sample": rng.sample(items, k)}
    return plan


# ----------------------------------------------------------------- statistics
def wilson(k, n):
    """95 % Wilson interval for a share. Works at 0 % and 100 %, where the plain +/- formula gives zero width."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + Z * Z / n
    c = p + Z * Z / (2 * n)
    h = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n))
    return (max(0.0, (c - h) / d), min(1.0, (c + h) / d))


def estimate(results, plan):
    """results: {url: bool indexed}. Returns per-stratum rows + site total (size-weighted).
    A stratum where no URL was answered is NOT measured: it is listed with share None and left out of the total."""
    rows, unmeasured, tot_size, tot_est, tot_lo, tot_hi = [], 0, 0, 0.0, 0.0, 0.0
    for name, p in plan.items():
        got = [results[u] for u in p["sample"] if u in results]
        n, k = len(got), sum(got)
        if not n:
            unmeasured += p["size"]
            rows.append({"stratum": name, "size": p["size"], "n": 0, "indexed": 0, "share": None, "low": None, "high": None, "est": None})
            continue
        share = k / n
        lo, hi = wilson(k, n)
        rows.append({"stratum": name, "size": p["size"], "n": n, "indexed": k, "share": round(share, 4),
                     "low": round(lo, 4), "high": round(hi, 4), "est": round(share * p["size"])})
        tot_size += p["size"]; tot_est += share * p["size"]; tot_lo += lo * p["size"]; tot_hi += hi * p["size"]
    return rows, {"size": tot_size, "est": round(tot_est), "low": round(tot_lo), "high": round(tot_hi),
                  "share": round(tot_est / tot_size, 4) if tot_size else None, "unmeasured": unmeasured}


# ----------------------------------------------------------------- URL Inspection
def site_url(site):
    """Bare domain -> domain property id; URL prefix keeps its protocol and gets a trailing slash (same rule as gsc_pull.py)."""
    site = (site or "").strip()
    if site.startswith(("http://", "https://")):
        return site if site.endswith("/") else site + "/"
    return site if ":" in site else ":".join(("sc-domain", site))


def make_inspector(site):
    """Real client. Returns f(url) -> (indexed: bool|None, coverage_state: str). None = no answer."""
    key = os.path.expanduser(os.environ.get("GSC_KEY_FILE") or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or "")
    if not key or not os.path.exists(key):
        sys.exit("Set GSC_KEY_FILE to the path of your service-account JSON key (environment variable).")
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
    except ImportError:
        sys.exit("Missing packages: pip install google-api-python-client google-auth")
    site = site_url(site)
    creds = service_account.Credentials.from_service_account_file(
        key, scopes=["https://www.googleapis.com/auth/webmasters.readonly"])
    svc = build("searchconsole", "v1", credentials=creds, cache_discovery=False)

    def inspect(url):
        try:
            r = svc.urlInspection().index().inspect(body={"inspectionUrl": url, "siteUrl": site}).execute()
            s = r.get("inspectionResult", {}).get("indexStatusResult", {})
            return (s.get("verdict") == "PASS", s.get("coverageState", s.get("verdict", "")))
        except Exception as e:  # quota, permission, outage: record as "no answer", never as "not indexed"
            return (None, "error: " + str(e)[:200])
    return inspect


def run_inspections(urls, inspect, limit):
    out, states = {}, {}
    for i, u in enumerate(urls):
        if i >= limit:
            print(f"Stopped at --max-inspections {limit}; {len(urls) - limit} URLs not inspected.", file=sys.stderr)
            break
        ok, state = inspect(u)
        states[u] = state
        if ok is not None:
            out[u] = ok
        if (i + 1) % 10 == 0:
            print(f"  {i + 1}/{min(len(urls), limit)} inspected", file=sys.stderr)      # a few seconds each: 100 URLs take 5-10 minutes
    return out, states


# ----------------------------------------------------------------- commands
def cmd_plan(a):
    urls = load_sitemap(a.sitemap)
    plan = build_plan(urls, a.per_stratum, a.seed, a.strata_regex)
    print(f"Corpus: {len(urls)} unique URLs in {len(plan)} strata. Sample size per stratum: up to {a.per_stratum}.")
    total = 0
    for name, p in plan.items():
        print(f"  {name:<24} size {p['size']:>7}   sample {len(p['sample']):>4}")
        total += len(p["sample"])
    print(f"Inspections needed per weekly run: {total} (+ control URLs). Cost: $0 (free API; daily quota applies).")
    return plan


def cmd_run(a, inspect=None):
    urls = load_sitemap(a.sitemap)
    if not urls:
        sys.exit(f"No page URLs in {a.sitemap}.")
    plan = build_plan(urls, a.per_stratum, a.seed, a.strata_regex)
    inspect = inspect or make_inspector(a.site)
    controls = [l.strip() for l in pathlib.Path(a.control_urls).read_text().splitlines() if l.strip()] if a.control_urls else []
    if not controls:
        print("WARNING: no --control-urls. Without a known-well-indexed control you cannot tell a site problem from an API problem.")
    ctl_inspect = make_inspector(a.control_site) if getattr(a, "control_site", None) else inspect
    ctl, ctl_states = run_inspections(controls, ctl_inspect, 10 ** 9)
    ctl_share = (sum(ctl.values()) / len(ctl)) if ctl else None
    silent = [u for u in controls if u not in ctl]
    if len(silent) > len(controls) / 2:
        print(f"INVALID RUN: {len(silent)} of {len(controls)} control URLs got no answer, so nothing was measured or saved.\n"
              f"First error: {ctl_states[silent[0]]}\n"
              "Check --site (the property exactly as it is listed in Search Console), the key and the daily quota. "
              "Control URLs from another property need --control-site.")
        return 2
    valid = ctl_share is None or ctl_share >= a.control_min
    sample = [u for p in plan.values() for u in p["sample"]]
    res, states = run_inspections(sample, inspect, a.max_inspections)
    unanswered = [u for u in states if u not in res]
    if len(unanswered) > len(states) / 2:
        print(f"INVALID RUN: {len(unanswered)} of {len(states)} inspections got no answer. Nothing was saved.\n"
              f"First error: {states[unanswered[0]]}\n"
              "Check --site (the property exactly as it is listed in Search Console), the key and the daily quota.")
        return 2
    rows, tot = estimate(res, plan)
    print(f"{'stratum':<24}{'size':>8}{'n':>5}{'indexed':>8}{'share':>8}{'95% range':>16}{'est. pages':>12}")
    for r in rows:
        if r["share"] is None:
            print(f"{r['stratum']:<24}{r['size']:>8}{0:>5}   not measured")
            continue
        print(f"{r['stratum']:<24}{r['size']:>8}{r['n']:>5}{r['indexed']:>8}{r['share']:>8.1%}"
              f"{r['low']:>8.1%}-{r['high']:<6.1%}{r['est']:>12}")
    print(f"{'SITE':<24}{tot['size']:>8}{'':>5}{'':>8}{tot['share']:>8.1%}{tot['low']:>8}-{tot['high']:<7}{tot['est']:>12}  (range in pages)")
    if tot["unmeasured"]:
        print(f"Not measured: {tot['unmeasured']} pages in sections without an answer. They are left out of the SITE line.")
    if unanswered:
        print(f"{len(unanswered)} inspections got no answer and are not counted. First error: {states[unanswered[0]]}")
    if ctl_share is not None:
        print(f"Control: {sum(ctl.values())}/{len(ctl)} indexed ({ctl_share:.0%})"
              + (f", {len(silent)} without an answer." if silent else "."))
    recheck = [u for u in sample if res.get(u) is False]
    pathlib.Path(a.out_dir).mkdir(parents=True, exist_ok=True)
    (pathlib.Path(a.out_dir) / "recheck.txt").write_text("\n".join(recheck) + ("\n" if recheck else ""))
    with open(pathlib.Path(a.out_dir) / "inspections.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["url", "stratum", "indexed", "google_says"])
        w.writerows([u, name, {True: "yes", False: "no"}.get(res.get(u), "no answer"), states[u]]
                    for name, p in plan.items() for u in p["sample"] if u in states)
    why = {}
    for u in recheck:
        why[states[u]] = why.get(states[u], 0) + 1
    for reason, count in sorted(why.items(), key=lambda t: -t[1]):
        print(f"  {count:>4}  {reason}")
    print("All answers -> inspections.csv. 'Excluded by noindex' is what Google saw at its last crawl: check the live page first.")
    print(f"{len(recheck)} URLs did not come back indexed -> recheck.txt. Confirm with an exact-phrase search before acting on any one of them.")
    if not valid:
        print(f"INVALID RUN: control only {ctl_share:.0%} indexed (< {a.control_min:.0%}). The API (or its permissions) is the suspect, "
              f"not your site. Nothing was added to {HISTORY}. Run again later.")
        return 2
    hist_path = pathlib.Path(a.out_dir) / HISTORY
    hist = json.loads(hist_path.read_text()) if hist_path.exists() else []
    hist.append({"date": dt.date.today().isoformat(), "site": tot, "strata": rows, "control": ctl_share})
    hist_path.write_text(json.dumps(hist, indent=1))
    print(f"Appended to {hist_path}. Run weekly; read the trend, not one run.")
    return 0


def cmd_report(a):
    p = pathlib.Path(a.out_dir) / HISTORY
    if not p.exists():
        sys.exit("No history yet. Run `run` first.")
    for h in json.loads(p.read_text()):
        s = h["site"]
        print(f"{h['date']}  estimated indexed {s['est']} of {s['size']}  ({s['share']:.1%}; range {s['low']}-{s['high']})"
              + (f"  + {s['unmeasured']} pages not measured" if s.get('unmeasured') else ""))


def cmd_selftest():
    """Fake sitemap + fake API. Proves the sampling, the maths, the control rule and the recheck list."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="idxsample-"))
    def sm(name, urls):
        (tmp / name).write_text('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' +
                                "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>")
    sm("a.xml", [f"https://example-shop.test/alpha/p{i}" for i in range(400)])
    sm("b.xml", [f"https://example-shop.test/beta/p{i}" for i in range(100)] + ["https://example-shop.test/alpha/p1"])  # dup
    (tmp / "index.xml").write_text('<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                   "<sitemap><loc>a.xml</loc></sitemap><sitemap><loc>b.xml</loc></sitemap></sitemapindex>")
    urls = load_sitemap(str(tmp / "index.xml"))
    assert len(urls) == 500, len(urls)                      # duplicate counted once, children not double counted
    plan = build_plan(urls, 50, 1)
    assert plan["alpha"]["size"] == 400 and plan["beta"]["size"] == 100 and len(plan["beta"]["sample"]) == 50
    assert plan == build_plan(urls, 50, 1)                  # same seed -> same sample
    def fake(day_ok=True):
        def f(u):
            if not day_ok: return (False, "Unknown to Google")
            if "/beta/" in u and int(u.rsplit("p", 1)[1]) % 2 == 0: return (False, "Crawled - currently not indexed")
            return (True, "Submitted and indexed")
        return f
    res, _ = run_inspections([u for p in plan.values() for u in p["sample"]], fake(), 10 ** 9)
    rows, tot = estimate(res, plan)
    by = {r["stratum"]: r for r in rows}
    assert by["alpha"]["share"] == 1.0 and by["alpha"]["low"] > 0.92          # Wilson: 50/50 is not "exactly 100 %"
    assert 0.35 <= by["beta"]["share"] <= 0.65 and by["beta"]["est"] == round(by["beta"]["share"] * 100)
    assert tot["est"] == by["alpha"]["est"] + by["beta"]["est"]
    ctl = tmp / "control.txt"; ctl.write_text("https://example-shop.test/ok1\nhttps://example-shop.test/ok2\n")
    class A: pass
    a = A(); a.sitemap = str(tmp / "index.xml"); a.per_stratum = 50; a.seed = 1; a.strata_regex = None; a.site = "x"
    a.control_urls = str(ctl); a.max_inspections = 1000; a.control_min = 0.9; a.out_dir = str(tmp / "out")
    assert cmd_run(a, fake()) == 0 and (tmp / "out" / HISTORY).exists()
    assert len((tmp / "out" / "recheck.txt").read_text().split()) > 0
    a.out_dir = str(tmp / "out2")
    assert cmd_run(a, fake(day_ok=False)) == 2 and not (tmp / "out2" / HISTORY).exists()  # mass failure -> invalid
    print("selftest OK: dedupe, stratified sample, Wilson estimate, recheck list, control rule (invalid day not saved).")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    for name in ("plan", "run", "report"):
        p = sub.add_parser(name)
        if name != "report":
            p.add_argument("--sitemap", required=True)
            p.add_argument("--per-stratum", type=int, default=25)
            p.add_argument("--seed", type=int, default=2026, help="fixed seed = reproducible sample (default 2026)")
            p.add_argument("--strata-regex")
        if name == "run":
            p.add_argument("--site", default=os.environ.get("GSC_SITE"), help="your property: a bare domain (domain property) or a URL prefix such as https://example-shop.test/")
            p.add_argument("--control-urls", help="text file, one well-indexed URL per line")
            p.add_argument("--control-site", help="the property the control URLs belong to, if it is not --site")
            p.add_argument("--control-min", type=float, default=0.9, help="min indexed share of the control (default 0.9)")
            p.add_argument("--max-inspections", type=int, default=500, help="stay below your daily quota")
        p.add_argument("--out-dir", default=".")
    a = ap.parse_args()
    if a.cmd == "selftest": cmd_selftest()
    elif a.cmd == "plan": cmd_plan(a)
    elif a.cmd == "report": cmd_report(a)
    else:
        if not a.site: sys.exit("Give --site or set GSC_SITE.")
        sys.exit(cmd_run(a))


if __name__ == "__main__":
    main()
