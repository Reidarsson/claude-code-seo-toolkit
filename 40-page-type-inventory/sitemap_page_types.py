#!/usr/bin/env python3
"""sitemap_page_types.py - find the page types your competitors have and you don't, from their URLs.

From "AI SEO In Detail", Episode 40: Missing Page Types: Gaps Keywords Can't Show (youtube.com/@AISEOInDetail).

COST (read this first): $0. No paid API, no key. It reads public robots.txt and sitemap files, and the ranked_keywords
table you already paid for in episode 38.

Steps, in the order of the episode:
  collect   robots.txt -> Sitemap: lines (or /sitemap.xml) -> sitemap index -> child sitemaps -> one row per URL with the date
            and last-modified. If a site has no sitemap, use the ranking URLs instead: the patterns step reads them anyway.
  patterns  turns URLs into patterns (/compare/{slug}/, /product/{id}/), folds filters and pagination into their parent,
            counts URLs per pattern, draws three random URLs per pattern to open, and joins the ranked keywords on the
            pattern: ranking keywords and volume per pattern. Writes patterns.csv and labels.csv for you to fill in.
  matrix    reads your labels and builds the matrix (page types x sites, URLs per cell) and the page-type gap list.

Be a polite guest. The script obeys robots.txt, sends one request at a time, pauses between requests (--pause, default 2
seconds, longer if robots.txt asks for it), says who it is in the user agent (--contact is required) and stops at a
file cap and a URL cap (--max-files 50, --max-urls 100000). These defaults are rules of thumb of this kit. It only
follows sitemaps on the same domain or its subdomains; add a CDN host with --allow-host.

Thresholds that are rules of thumb of this kit: a literal folder name with more than --collapse-at 5 siblings becomes {slug} (four times that at the root);
the "many URLs, few rankings" warning needs --warn-min-urls 50 URLs and under --warn-ratio 0.2 ranking keywords per URL.

Examples:
  python3 sitemap_page_types.py selftest                                 # offline, stub web server, no network
  python3 sitemap_page_types.py collect --domain competitor-b.test --contact you@example.com --db pagetypes.db
  python3 sitemap_page_types.py patterns --db pagetypes.db --ranked-db ranked.db
  python3 sitemap_page_types.py matrix --db pagetypes.db --ranked-db ranked.db --own example-shop.test --labels labels.csv

Requires: Python 3.9+, standard library only.
"""
import argparse, collections, csv, datetime as dt, pathlib, random, re, sqlite3, sys, tempfile, time, urllib.error
import urllib.parse, urllib.request, urllib.robotparser, xml.etree.ElementTree as ET, zlib

sys.dont_write_bytecode = True
MAX_FILE_BYTES = 50 * 1024 * 1024      # the sitemap protocol's limit per file, uncompressed
FILTER_WORDS = {"page", "sort", "sortby", "sort-by", "order", "orderby", "filter", "filters", "color", "colour", "size", "price"}
FILTER_PARAMS = FILTER_WORDS | {"p", "pg", "min_price", "max_price", "minprice", "maxprice", "dir", "view"}
STALE_DAYS = 730                       # episode: "a section where nothing has changed in two years"

SCHEMA = """CREATE TABLE IF NOT EXISTS urls(snapshot_date TEXT, domain TEXT, url TEXT, lastmod TEXT, sitemap TEXT,
            PRIMARY KEY(snapshot_date, domain, url));"""


# ---------------------------------------------------------------- collect
class Fetcher:
    """One request at a time, with a pause. `get` is replaced by a stub in the selftest."""
    def __init__(self, contact, pause):
        self.ua = f"page-type-inventory/1.0 (+{contact})"
        self.pause = pause
        self.requests = 0

    def get(self, url):
        if self.requests:
            time.sleep(self.pause)
        self.requests += 1
        req = urllib.request.Request(url, headers={"User-Agent": self.ua, "Accept-Encoding": "gzip"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read(MAX_FILE_BYTES + 1)
        except urllib.error.HTTPError as e:
            return e.code, b""
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"  network error on {url}: {e}")
            return 0, b""


def read_robots(fetch, domain):
    """Returns (parser, sitemap urls). A missing robots.txt allows everything; any other failure allows nothing."""
    rp = urllib.robotparser.RobotFileParser()
    status, body = fetch.get(f"https://{domain}/robots.txt")
    if status == 200:
        rp.parse(unzip(body).decode("utf-8", "replace").splitlines())
    elif 400 <= status < 500 and status not in (401, 403, 429):
        rp.allow_all = True
    else:
        print(f"  robots.txt answered {status}: stopping here, as a guest would. Use the ranking URLs instead.")
        rp.disallow_all = True
    return rp, list(rp.site_maps() or [])


def unzip(body):
    if not body[:2] == b"\x1f\x8b":
        return body
    d = zlib.decompressobj(31)
    out = d.decompress(body, MAX_FILE_BYTES + 1)
    if len(out) > MAX_FILE_BYTES:
        raise ValueError("over the 50 MB limit once unpacked")
    return out


def parse_sitemap(body):
    """Returns (child sitemaps, [(url, lastmod)]). Understands <sitemapindex> and <urlset>."""
    root = ET.fromstring(unzip(body))
    tag = root.tag.rsplit("}", 1)[-1]
    kids, urls = [], []
    for entry in root:
        fields = {c.tag.rsplit("}", 1)[-1]: (c.text or "").strip() for c in entry}
        if fields.get("loc"):
            if tag == "sitemapindex":
                kids.append(fields["loc"])
            elif tag == "urlset":
                urls.append((fields["loc"], fields.get("lastmod", "")[:10]))
    return kids, urls


def host_ok(url, domain, extra):
    parts = urllib.parse.urlsplit(url)
    h = (parts.hostname or "").lower()
    return parts.scheme in ("http", "https") and (h == domain or h.endswith("." + domain) or h in extra)


def collect(domain, fetch, a):
    rp, queue = read_robots(fetch, domain)
    if rp.disallow_all:
        return []
    if not queue:
        print("  no Sitemap: line in robots.txt, trying /sitemap.xml")
        queue = [f"https://{domain}/sitemap.xml"]
    agent = "page-type-inventory"
    delay = rp.crawl_delay(agent)
    if delay:
        fetch.pause = max(fetch.pause, float(delay))
        print(f"  robots.txt asks for {delay} seconds between requests.")
    seen, rows, files = set(), [], 0
    while queue:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        if not host_ok(url, domain, a.allow_host):
            print(f"  skipped, other host: {url} (use --allow-host if it is their CDN)")
            continue
        if not rp.can_fetch(agent, url):
            print(f"  skipped, disallowed by robots.txt: {url}")
            continue
        if files >= a.max_files:
            print(f"  stopped at --max-files {a.max_files}. {len(queue) + 1} sitemaps not read.")
            break
        files += 1
        status, body = fetch.get(url)
        if status != 200:
            print(f"  {url} answered {status}")
            continue
        try:
            kids, urls = parse_sitemap(body)
        except (ET.ParseError, ValueError, zlib.error) as e:
            print(f"  could not read {url}: {e}")
            continue
        queue += kids
        name = url.rsplit("/", 1)[-1]
        rows += [(u, lm, name) for u, lm in urls]
        print(f"  {name}: {len(urls)} URLs, {len(kids)} child sitemaps")
        if len(rows) >= a.max_urls:
            print(f"  stopped at --max-urls {a.max_urls}.")
            rows = rows[:a.max_urls]
            break
    return rows


def cmd_collect(a, fetch=None):
    domain = a.domain.lower().replace("https://", "").replace("http://", "").strip("/")
    domain = domain[4:] if domain.startswith("www.") else domain
    fetch = fetch or Fetcher(a.contact, a.pause)
    today = a.snapshot_date or dt.date.today().isoformat()
    print(f"{domain}:")
    rows = collect(domain, fetch, a)
    db = sqlite3.connect(a.db); db.executescript(SCHEMA)
    db.executemany("INSERT OR REPLACE INTO urls VALUES(?,?,?,?,?)", [(today, domain, u, lm, s) for u, lm, s in rows])
    db.commit(); db.close()
    print(f"  stored {len(rows)} URLs after {fetch.requests} requests.")
    if not rows:
        print("  No sitemap URLs. Fallback: the ranking URLs from episode 38 (patterns --ranked-db), or a small crawl (episode 41).")
    return rows


# ---------------------------------------------------------------- patterns
ID_RE = re.compile(r"^(\d+|[0-9a-f]{8}-[0-9a-f-]{27}|(?=[0-9a-f]*\d)[0-9a-f]{10,})$")


def split_url(url):
    """Returns (path segments without filters, was it a filter or pagination URL?)."""
    parts = urllib.parse.urlsplit(url)
    segs = [s for s in parts.path.lower().split("/") if s]
    filt = any(k.lower() in FILTER_PARAMS for k, _ in urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    for i, s in enumerate(segs):
        if i >= 1 and s in FILTER_WORDS:
            return segs[:i], True
    return segs, filt


def first_pass(segs):
    """Numbers become {id}. Long hyphenated words become {slug}. The first folder or two stay as they are."""
    out = []
    for i, s in enumerate(segs):
        stem = re.sub(r"\.(html?|php|aspx?)$", "", s)
        hyphens = stem.count("-")
        last = i == len(segs) - 1
        if ID_RE.match(stem):
            out.append("{id}")
        elif (i == 0 and last and hyphens >= 2) or (i == 1 and (hyphens >= 2 or (last and hyphens >= 1))) or (i >= 2 and hyphens >= 1):
            out.append("{slug}")
        else:
            out.append(stem)
    return out


def collapse(paths, limit):
    """Second pass: a literal with more than `limit` siblings in the same place is a slug too (/brands/acme/ -> /brands/{slug}/).
    The root level needs four times as many, so the handful of pages in a site's main menu stay as they are."""
    paths = [list(p) for p in paths]
    depth = max((len(p) for p in paths), default=0)
    for i in range(depth - 1, -1, -1):
        groups = collections.defaultdict(set)
        for p in paths:
            if len(p) > i and not p[i].startswith("{"):
                groups[(len(p), tuple(p[:i]), tuple(p[i + 1:]))].add(p[i])
        big = {k for k, v in groups.items() if len(v) > (limit if i else limit * 4)}
        for p in paths:
            if len(p) > i and (len(p), tuple(p[:i]), tuple(p[i + 1:])) in big and not p[i].startswith("{"):
                p[i] = "{slug}"
    return paths


def to_pattern(p):
    return "/" + "".join(s + "/" for s in p)


def build_patterns(urls, limit):
    """urls: iterable of URLs of one domain. Returns {url: (pattern, is_filter)}, built together so all share one collapse."""
    urls = list(dict.fromkeys(urls))
    split = [split_url(u) for u in urls]
    pats = collapse([first_pass(s) for s, _ in split], limit)
    return {u: (to_pattern(p), f) for u, (_, f), p in zip(urls, split, pats)}


def ranked_rows(path):
    """Newest snapshot per domain from the episode 38 table: domain -> [(keyword_norm, search_volume, url)]."""
    if not path:
        return {}
    db = sqlite3.connect(path)
    q = """SELECT domain, keyword_norm, search_volume, url FROM ranked_keywords r
           WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM ranked_keywords WHERE domain = r.domain)"""
    out = collections.defaultdict(list)
    for dom, kw, vol, url in db.execute(q):
        out[dom].append((kw, vol or 0, url))
    db.close()
    return out


def inventory(a):
    """One dict per domain + pattern."""
    db = sqlite3.connect(a.db); db.executescript(SCHEMA)
    site = collections.defaultdict(dict)
    for dom, url, lm in db.execute("""SELECT domain, url, lastmod FROM urls u
                                      WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM urls WHERE domain = u.domain)"""):
        site[dom][url] = lm
    db.close()
    ranked = ranked_rows(a.ranked_db)
    rng = random.Random(a.seed)
    rows = []
    for dom in sorted(set(site) | set(ranked)):
        rank_urls = {u for _, _, u in ranked.get(dom, []) if u}
        pats = build_patterns(list(site[dom]) + sorted(rank_urls - set(site[dom])), a.collapse_at)
        by = collections.defaultdict(lambda: {"urls": [], "filter": 0, "lastmods": [], "ranking_only": 0, "with_rank": set(), "kw": {}})
        for u, (pat, is_f) in pats.items():
            b = by[pat]
            if is_f:
                b["filter"] += 1
                continue
            b["urls"].append(u)
            if u in site[dom]:
                if site[dom][u]:
                    b["lastmods"].append(site[dom][u])
            else:
                b["ranking_only"] += 1
        for kw, vol, u in ranked.get(dom, []):
            if u and not pats[u][1]:
                b = by[pats[u][0]]
                b["with_rank"].add(u)
                b["kw"][kw] = max(vol, b["kw"].get(kw, 0))
        for pat, b in sorted(by.items(), key=lambda kv: -len(kv[1]["urls"])):
            sample = rng.sample(sorted(b["urls"]), min(3, len(b["urls"])))    # a parent can hold filters only: urls 0, filters counted
            n_site = len(b["urls"]) - b["ranking_only"]
            rows.append({"domain": dom, "pattern": pat, "urls": len(b["urls"]), "urls_in_sitemap": n_site, "ranking_only_urls": b["ranking_only"],
                         "filter_urls_folded": b["filter"], "urls_with_rankings": len(b["with_rank"]), "ranking_keywords": len(b["kw"]),
                         "ranking_volume": sum(b["kw"].values()), "newest_lastmod": max(b["lastmods"]) if b["lastmods"] else "",
                         **{f"sample_{i + 1}": sample[i] if i < len(sample) else "" for i in range(3)}})
    return rows, ranked


PATTERN_COLS = ["domain", "pattern", "urls", "urls_in_sitemap", "ranking_only_urls", "filter_urls_folded", "urls_with_rankings",
                "ranking_keywords", "ranking_volume", "newest_lastmod", "sample_1", "sample_2", "sample_3"]


def write_csv(path, rows, cols):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(rows)


def cmd_patterns(a):
    rows, ranked = inventory(a)
    if not rows:
        sys.exit("No URLs: run collect, or pass --ranked-db.")
    out = pathlib.Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "patterns.csv", rows, PATTERN_COLS)
    labels = out / "labels.csv"
    known = read_labels(labels) if labels.exists() else {}
    write_csv(labels, [{"domain": r["domain"], "pattern": r["pattern"], "urls": r["urls"], "page_type": known.get((r["domain"], r["pattern"]), "")} for r in rows],
              ["domain", "pattern", "urls", "page_type"])
    today = dt.date.today()
    per = collections.Counter(r["domain"] for r in rows)
    for dom in sorted(per):
        print(f"\n{dom}: {per[dom]} patterns")
        if not 5 <= per[dom] <= 15:
            print("  Rule of thumb from the episode: most sites collapse into five to fifteen. Check for filters, or adjust --collapse-at.")
        print(f"  {'pattern':<34}{'URLs':>8}{'filters':>9}{'ranking kws':>13}{'volume':>10}  newest lastmod")
        for r in [x for x in rows if x["domain"] == dom][:a.show]:
            old = ""
            if r["newest_lastmod"]:
                try:
                    old = "  unchanged for 2+ years" if (today - dt.date.fromisoformat(r["newest_lastmod"])).days > STALE_DAYS else ""
                except ValueError:
                    pass
            print(f"  {r['pattern']:<34}{r['urls']:>8}{r['filter_urls_folded']:>9}{r['ranking_keywords']:>13}{r['ranking_volume']:>10}  {r['newest_lastmod']}{old}")
        drift = [x for x in rows if x["domain"] == dom and x["ranking_only_urls"]]
        if drift and any(x["urls_in_sitemap"] for x in rows if x["domain"] == dom):
            print(f"  Sitemaps lie: {sum(x['ranking_only_urls'] for x in drift)} URLs rank but are not in the sitemap, for example {drift[0]['pattern']}")
    print(f"\nWritten: {out / 'patterns.csv'} and {labels}. Open the three sample URLs per pattern, then fill in page_type in labels.csv.")
    print("Same title shape, same main content, same links in all three = a real template. Three different pages = the pattern is just a folder name.")
    print("Blank page_type = left out of the matrix. Use 'skip' for patterns that are not a page type.")
    return rows


# ---------------------------------------------------------------- matrix
def read_labels(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {(r["domain"], r["pattern"]): (r.get("page_type") or "").strip() for r in csv.DictReader(f)}


def cmd_matrix(a):
    labels = read_labels(a.labels)
    rows, _ = inventory(a)
    sites = sorted({r["domain"] for r in rows}, key=lambda d: (d != a.own, d))
    if a.own not in sites:
        sys.exit(f"No data for {a.own}. Run collect on your own domain too.")
    cell = collections.defaultdict(lambda: collections.Counter())
    rank = collections.defaultdict(lambda: collections.Counter())
    vol = collections.Counter()
    example = {}
    unlabeled = 0
    for r in rows:
        t = labels.get((r["domain"], r["pattern"]), "")
        if not t:
            unlabeled += r["urls"]
            continue
        if t.lower() == "skip":
            continue
        cell[t][r["domain"]] += r["urls"]
        rank[t][r["domain"]] += r["ranking_keywords"]
        if r["domain"] != a.own:
            vol[t] += r["ranking_volume"]
            if t not in example or r["ranking_keywords"] > example[t][0]:
                example[t] = (r["ranking_keywords"], r["sample_1"])
    if not cell:
        sys.exit("No labels yet: fill in page_type in labels.csv.")
    comps = [s for s in sites if s != a.own]
    mx, gaps, adv = [], [], []
    for t in sorted(cell, key=lambda x: (cell[x][a.own] == 0, -sum(cell[x].values()))):
        has = [c for c in comps if cell[t][c]]
        status = "gap" if not cell[t][a.own] and has else "advantage" if cell[t][a.own] and not has else "shared"
        mx.append({"page_type": t, **{s: cell[t][s] for s in sites}, "ranking_keywords_competitors": sum(rank[t][c] for c in comps), "status": status})
        if status == "advantage":
            adv.append(t)
        if status == "gap":
            n_urls, n_kw = sum(cell[t][c] for c in has), sum(rank[t][c] for c in has)
            warn = "many URLs, few rankings: a warning, not a gap" if n_urls >= a.warn_min_urls and n_kw / n_urls < a.warn_ratio else ""
            gaps.append({"page_type": t, "competitors_with_it": "; ".join(has), "urls_per_competitor": "; ".join(f"{c}={cell[t][c]}" for c in has),
                         "ranking_keywords": n_kw, "ranking_volume": vol[t], "fits_our_model": "", "example_url": example.get(t, (0, ""))[1], "warning": warn})
    gaps.sort(key=lambda g: (bool(g["warning"]), -g["ranking_keywords"]))
    out = pathlib.Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "page_type_matrix.csv", mx, ["page_type", *sites, "ranking_keywords_competitors", "status"])
    write_csv(out / "page_type_gaps.csv", gaps, ["page_type", "competitors_with_it", "urls_per_competitor", "ranking_keywords", "ranking_volume", "fits_our_model", "example_url", "warning"])
    w = max(len(t) for t in cell) + 2
    print(f"{'page type':<{w}}" + "".join(f"{s[:16]:>18}" for s in sites) + f"{'ranking kws':>13}  status")
    for m in mx:
        print(f"{m['page_type']:<{w}}" + "".join(f"{m[s]:>18}" for s in sites) + f"{m['ranking_keywords_competitors']:>13}  {m['status']}")
    print(f"\nPage-type gaps: {len(gaps)}. Advantages (you have it, nobody else does): {', '.join(adv) or 'none'}. Write those down too.")
    for g in gaps:
        print(f"  {g['page_type']}: {g['urls_per_competitor']}, {g['ranking_keywords']} ranking keywords {('(' + g['warning'] + ')') if g['warning'] else ''}")
    if unlabeled:
        print(f"\n{unlabeled} URLs are in patterns without a label and left out.")
    if not a.ranked_db:
        print("No --ranked-db: without it you only know the pages exist, not that they rank.")
    print(f"\nWritten: {out / 'page_type_matrix.csv'} and {out / 'page_type_gaps.csv'}. Fill in fits_our_model yourself: copying is not fitting.")
    return mx, gaps, adv


# ---------------------------------------------------------------- selftest
class Stub:
    """A made-up web server in memory."""
    def __init__(self, pages):
        self.pages, self.pause, self.requests, self.log = pages, 0, 0, []

    def get(self, url):
        self.requests += 1; self.log.append(url)
        v = self.pages.get(url)
        return (200, v) if v is not None else (404, b"")


def urlset(urls, lastmod="2026-09-01"):
    return ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join(f"<url><loc>{u}</loc><lastmod>{lastmod}</lastmod></url>" for u in urls) + "</urlset>").encode()


def index(urls):
    return ('<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join(f"<sitemap><loc>{u}</loc></sitemap>" for u in urls) + "</sitemapindex>").encode()


def cmd_selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="pt-"))
    assert to_pattern(first_pass(split_url("https://a.test/compare/grinder-x-vs-grinder-y/")[0])) == "/compare/{slug}/"
    assert to_pattern(first_pass(split_url("https://a.test/product/12345/")[0])) == "/product/{id}/"
    assert to_pattern(first_pass(split_url("https://a.test/guides/how-to-descale-a-kettle/")[0])) == "/guides/{slug}/"
    assert to_pattern(first_pass(split_url("https://a.test/buying-guides/grinders/")[0])) == "/buying-guides/grinders/"
    assert to_pattern(first_pass(split_url("https://a.test/how-to-brew-coffee")[0])) == "/{slug}/"
    assert split_url("https://a.test/grinders/page/3/") == (["grinders"], True) and split_url("https://a.test/grinders/?sort=price")[1]
    assert not split_url("https://a.test/grinders/?utm_source=x")[1]
    menu = ["about", "contact", "terms", "privacy", "shipping", "faq", "returns"]
    pats = build_patterns([f"https://a.test/brands/brand{i}/" for i in range(12)] + [f"https://a.test/{m}/" for m in menu] + ["https://a.test/x/two/", "https://a.test/x/three/"], 5)
    assert pats["https://a.test/brands/brand3/"] == ("/brands/{slug}/", False) and pats["https://a.test/about/"][0] == "/about/" and pats["https://a.test/x/two/"][0] == "/x/two/"
    gz = zlib.compressobj(wbits=31)
    comp = [f"https://competitor-b.test/compare/grinder-{i}-vs-grinder-{i + 1}/" for i in range(50)]
    prod = [f"https://competitor-b.test/product/{1000 + i}/" for i in range(30)]
    brand = [f"https://competitor-b.test/brands/maker-{i}-co/" for i in range(12)]
    filt = [f"https://competitor-b.test/product/page/{i}/" for i in range(2, 9)] + ["https://competitor-b.test/compare/?sort=new"]
    thin = [f"https://competitor-b.test/location/city-{i}/" for i in range(60)]
    web = {"https://competitor-b.test/robots.txt": b"User-agent: *\nDisallow: /private/\nCrawl-delay: 0\nSitemap: https://competitor-b.test/sitemap_index.xml\nSitemap: https://other-host.test/x.xml\n",
           "https://competitor-b.test/sitemap_index.xml": index(["https://competitor-b.test/sm/compare.xml.gz", "https://competitor-b.test/sm/products.xml",
                                                                  "https://competitor-b.test/sm/other.xml", "https://competitor-b.test/private/secret.xml",
                                                                  "https://competitor-b.test/sm/compare.xml.gz"]),
           "https://competitor-b.test/sm/compare.xml.gz": gz.compress(urlset(comp)) + gz.flush(),
           "https://competitor-b.test/sm/products.xml": urlset(prod + filt, "2023-01-01"),
           "https://competitor-b.test/sm/other.xml": urlset(brand + thin),
           "https://competitor-b.test/private/secret.xml": urlset(["https://competitor-b.test/secret/"]),
           "https://example-shop.test/sitemap.xml": urlset([f"https://example-shop.test/category/c{i}/" for i in range(6)] + [f"https://example-shop.test/guides/how-to-buy-{i}/" for i in range(12)]),
           "https://blocked.test/robots.txt": b"User-agent: *\nDisallow: /\n"}
    cp = argparse.ArgumentParser(); add_collect(cp)
    arg = lambda d: cp.parse_args(["--domain", d, "--contact", "demo@example.test", "--db", str(t / "pt.db"), "--pause", "0"])
    b = Stub(web); rows = cmd_collect(arg("https://www.competitor-b.test/"), b)
    assert len(rows) == 50 + 30 + 8 + 12 + 60
    assert "https://competitor-b.test/private/secret.xml" not in b.log and "https://other-host.test/x.xml" not in b.log          # robots + host
    assert b.log.count("https://competitor-b.test/sm/compare.xml.gz") == 1                                                        # no repeats
    assert len(cmd_collect(arg("example-shop.test"), Stub(web))) == 18                                                            # fallback to /sitemap.xml
    x = Stub(web); assert cmd_collect(arg("blocked.test"), x) == [] and x.requests == 1                                           # Disallow: / honoured, only robots.txt fetched
    capped = cp.parse_args(["--domain", "competitor-b.test", "--contact", "x", "--db", str(t / "c.db"), "--pause", "0", "--max-urls", "60", "--max-files", "2"])
    y = Stub(web); got = cmd_collect(capped, y)
    assert len(got) == 50 and y.requests == 3                                                                                     # file cap: robots + 2 files
    y = Stub({"https://down.test/robots.txt": None}); y.get = lambda u: (503, b"")
    assert cmd_collect(arg("down.test"), y) == []                                                                                 # 5xx on robots.txt: stop
    assert parse_sitemap(b"<urlset><url><loc>https://a.test/x/</loc><lastmod>2026-01-02T10:00:00Z</lastmod></url></urlset>")[1] == [("https://a.test/x/", "2026-01-02")]
    db = sqlite3.connect(t / "ranked.db")
    db.execute("""CREATE TABLE ranked_keywords(snapshot_date TEXT, domain TEXT, location TEXT, keyword TEXT, keyword_norm TEXT, search_volume INT,
                  rank_group INT, rank_absolute INT, url TEXT, item_type TEXT, last_seen TEXT)""")
    for i in range(40):
        for snap in ("2026-08-01", "2026-11-01"):
            db.execute("INSERT INTO ranked_keywords VALUES(?, 'competitor-b.test','2840',?,?,50,4,6,?,'organic','2026-10-01')", (snap, f"grinder {i} vs", f"grinder {i} vs", comp[i % 25]))
    db.execute("INSERT INTO ranked_keywords VALUES('2026-11-01','competitor-b.test','2840','tools','tools',300,4,6,'https://competitor-b.test/tools/brew-ratio-calculator/','organic','2026-10-01')")
    db.execute("INSERT INTO ranked_keywords VALUES('2026-11-01','competitor-b.test','2840','city 1','city 1',20,4,6,?,'organic','2026-10-01')", (thin[1],))
    db.commit(); db.close()
    pp = argparse.ArgumentParser(); add_inventory(pp)
    inv = ["--db", str(t / "pt.db"), "--ranked-db", str(t / "ranked.db"), "--out-dir", str(t)]
    rows = cmd_patterns(pp.parse_args(inv))
    pat = {(r["domain"], r["pattern"]): r for r in rows}
    c = pat["competitor-b.test", "/compare/{slug}/"]
    assert c["urls"] == 50 and c["ranking_keywords"] == 40 and c["ranking_volume"] == 2000 and c["urls_with_rankings"] == 25      # newest snapshot only
    assert c["sample_3"] and len({c["sample_1"], c["sample_2"], c["sample_3"]}) == 3 
    assert pat["competitor-b.test", "/compare/"]["urls"] == 0 and pat["competitor-b.test", "/compare/"]["filter_urls_folded"] == 1   # counted under the parent
    assert pat["competitor-b.test", "/product/"]["filter_urls_folded"] == 7 and pat["example-shop.test", "/category/{slug}/"]["urls"] == 6
    p = pat["competitor-b.test", "/product/{id}/"]
    assert p["urls"] == 30 and p["newest_lastmod"] == "2023-01-01"
    assert pat["competitor-b.test", "/tools/{slug}/"]["ranking_only_urls"] == 1                                                    # ranks, not in the sitemap
    assert pat["competitor-b.test", "/brands/{slug}/"]["urls"] == 12 and pat["competitor-b.test", "/location/{slug}/"]["urls"] == 60
    with open(t / "labels.csv", newline="") as f:
        lab = list(csv.DictReader(f))
    names = {"/compare/{slug}/": "comparison", "/product/{id}/": "product", "/brands/{slug}/": "brand page", "/location/{slug}/": "location page",
             "/category/{id}/": "category", "/category/{slug}/": "category", "/tools/{slug}/": "calculator/tool", "/guides/{slug}/": "buying guide"}
    for r in lab:
        r["page_type"] = names.get(r["pattern"], "skip" if r["pattern"].startswith("/product/") else ("category" if r["pattern"].startswith("/category") else ""))
    write_csv(t / "labels.csv", lab, ["domain", "pattern", "urls", "page_type"])
    mp = argparse.ArgumentParser(); add_inventory(mp); mp.add_argument("--own", required=True); mp.add_argument("--labels", required=True)
    mp.add_argument("--warn-min-urls", type=int, default=50); mp.add_argument("--warn-ratio", type=float, default=0.2)
    mx, gaps, adv = cmd_matrix(mp.parse_args(inv + ["--own", "example-shop.test", "--labels", str(t / "labels.csv")]))
    status = {m["page_type"]: m["status"] for m in mx}
    assert status["comparison"] == "gap" and status["calculator/tool"] == "gap" and status["brand page"] == "gap", status
    assert status["buying guide"] == "advantage" and set(adv) == {"buying guide", "category"}, adv
    g = {x["page_type"]: x for x in gaps}
    assert g["comparison"]["urls_per_competitor"] == "competitor-b.test=50" and g["comparison"]["ranking_keywords"] == 40 and not g["comparison"]["warning"]
    assert g["location page"]["warning"].startswith("many URLs") and gaps[-1]["page_type"] == "location page"                      # count is not quality
    assert g["comparison"]["example_url"].startswith("https://competitor-b.test/compare/") and g["comparison"]["fits_our_model"] == ""
    print("\nselftest OK: {id}/{slug} patterns, filter folding, sibling collapse, robots.txt rules and failures, sitemap index + gzip, host check, file and URL caps, "
          "newest-snapshot ranked join, ranking-only URLs, labels, matrix, gaps, advantages, many-URLs warning.")


def add_collect(p):
    p.add_argument("--domain", required=True); p.add_argument("--contact", required=True, help="email or URL for the user agent")
    p.add_argument("--db", default="pagetypes.db"); p.add_argument("--pause", type=float, default=2.0)
    p.add_argument("--max-files", type=int, default=50); p.add_argument("--max-urls", type=int, default=100000)
    p.add_argument("--allow-host", action="append", default=[]); p.add_argument("--snapshot-date")


def add_inventory(p):
    p.add_argument("--db", default="pagetypes.db"); p.add_argument("--ranked-db", help="SQLite file with ranked_keywords from episode 38")
    p.add_argument("--collapse-at", type=int, default=5); p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--show", type=int, default=20); p.add_argument("--out-dir", default=".")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    add_collect(sub.add_parser("collect"))
    add_inventory(sub.add_parser("patterns"))
    m = sub.add_parser("matrix"); add_inventory(m)
    m.add_argument("--own", required=True); m.add_argument("--labels", default="labels.csv")
    m.add_argument("--warn-min-urls", type=int, default=50); m.add_argument("--warn-ratio", type=float, default=0.2)
    a = ap.parse_args()
    {"selftest": lambda _: cmd_selftest(), "collect": cmd_collect, "patterns": cmd_patterns, "matrix": cmd_matrix}[a.cmd](a)


if __name__ == "__main__":
    main()
