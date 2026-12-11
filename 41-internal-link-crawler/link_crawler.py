#!/usr/bin/env python3
"""link_crawler.py - crawl a site, then report click depth, inbound internal links and orphans.

From "AI SEO In Detail", Episode 41: Internal Linking Gap: Breadth vs Depth (youtube.com/@AISEOInDetail).

COST (read this first): $0. No paid API and no API key. The only cost is time and the load you put on the site:
one request at a time with a pause (default 1 second), so 2 000 pages take about 35 minutes or more.

What it does: a breadth-first crawl from the homepage, same host only. The depth of a page is the level where the
crawler first reached it (homepage = 0). Every internal link is stored as a pair in the SQLite table `edges`
(source_url -> target_url). From that table the reports give depth per URL, inbound links per URL counted as
distinct source pages, the depth distribution, orphans against the sitemap, and a comparison per page type.

Politeness, built in:
  - robots.txt is read first and obeyed, including * and $ patterns and Crawl-delay. If robots.txt cannot be read
    because of a server error, the crawl stops instead of guessing.
  - one request at a time, with a pause (--delay, default 1.0 second, minimum 0.5).
  - a page cap (--max-pages, default 2000). 429 or 503 doubles the pause; three in a row stops the crawl.

Commands:
  python3 link_crawler.py selftest                              # offline, stubbed site, no network
  python3 link_crawler.py crawl https://example-shop.test/ --db crawl.db
  python3 link_crawler.py crawl https://competitor-d.test/ --db crawl.db --no-sitemap
  python3 link_crawler.py report --db crawl.db --site example-shop.test --types page_types.csv
  python3 link_crawler.py compare --db crawl.db --ours example-shop.test --theirs competitor-d.test \\
      --types page_types.csv --important important_pages.csv

Pitfalls (episode 41):
  - Menus inflate counts. Links inside <nav>, <header>, <footer> or a navigation role are stored with link_area 'nav',
    the rest as 'body', so you can compare body links too. Menus built from plain divs count as body: check by hand.
  - This crawler reads raw HTML only. Links added by JavaScript are not seen. Check a few important pages by hand.
  - A capped crawl cuts the tree: compare shares at depth 1 to 3 and the same page types, never totals.

Requires: Python 3.9+, standard library only.
"""
import argparse, collections, csv, datetime as dt, gzip, html.parser, http.client, pathlib, re, sqlite3, statistics, sys, tempfile
import time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
UA = "link-crawler-script/1.0"
MAX_BYTES = 5_000_000
MAX_SITEMAPS = 50                # rule of thumb of this kit: stop following a sitemap index after 50 files
TRACKING = re.compile(r"^(utm_[a-z]+|gclid|fbclid|msclkid)$", re.I)
ASSET = re.compile(r"\.(jpe?g|png|gif|webp|avif|svg|ico|css|js|pdf|zip|gz|mp3|mp4|webm|xml|json|woff2?|ttf|eot)$", re.I)
NAV_TAGS = {"nav", "header", "footer"}
NAV_ROLES = {"navigation", "banner", "contentinfo"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS crawls (crawl_id INTEGER PRIMARY KEY, site TEXT, start_url TEXT, crawl_date TEXT,
  page_cap INTEGER, capped INTEGER, complete_through_depth INTEGER, note TEXT);
CREATE TABLE IF NOT EXISTS pages (crawl_id INTEGER, url TEXT, depth INTEGER, status INTEGER, content_type TEXT,
  redirect_to TEXT, PRIMARY KEY (crawl_id, url));
CREATE TABLE IF NOT EXISTS edges (crawl_id INTEGER, source_url TEXT, target_url TEXT, link_area TEXT,
  PRIMARY KEY (crawl_id, source_url, target_url, link_area));
CREATE TABLE IF NOT EXISTS sitemap_urls (crawl_id INTEGER, url TEXT, PRIMARY KEY (crawl_id, url));
"""

# The three queries the episode needs. status 200 = a fetched HTML page, 299 = fetched but not HTML,
# -1 = blocked by robots.txt, 0 = network error.
SQL_DEPTH = """SELECT depth, COUNT(*) AS pages FROM pages WHERE crawl_id = ? AND status = 200
               GROUP BY depth ORDER BY depth"""
SQL_INBOUND = """SELECT p.url, p.depth,
       COUNT(DISTINCT e.source_url) AS inbound_links,
       COUNT(DISTINCT CASE WHEN e.link_area = 'body' THEN e.source_url END) AS inbound_body
  FROM pages p LEFT JOIN edges e
    ON e.crawl_id = p.crawl_id AND e.target_url = p.url AND e.source_url <> p.url
 WHERE p.crawl_id = ? AND p.status = 200
 GROUP BY p.url, p.depth ORDER BY p.depth, p.url"""
SQL_ORPHANS = """SELECT s.url FROM sitemap_urls s WHERE s.crawl_id = ?
   AND NOT EXISTS (SELECT 1 FROM pages p WHERE p.crawl_id = s.crawl_id AND p.url = s.url) ORDER BY s.url"""

Resp = collections.namedtuple("Resp", "status content_type body location")


# ---------------------------------------------------------------- URLs
def normalize(url, base=None):
    """Absolute, no fragment, no tracking parameters. Returns None for anything that is not http(s)."""
    url = (url or "").strip()
    try:
        if base is not None:
            url = urllib.parse.urljoin(base, url)
        p = urllib.parse.urlsplit(url)
        port = p.port
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    host = p.hostname.lower()
    if port and not ((p.scheme == "http" and port == 80) or (p.scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    path = urllib.parse.quote(p.path or "/", safe="/%:@!$&'()*+,;=~-._")
    query = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)]
    return urllib.parse.urlunsplit((p.scheme, host, path, urllib.parse.urlencode(query), ""))


def bare_host(url):
    host = urllib.parse.urlsplit(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


# ---------------------------------------------------------------- robots.txt
class Robots:
    """Longest match wins, Allow wins a tie, * and $ are understood (Python's own robotparser ignores them)."""

    def __init__(self, text, agent):
        self.delay, self.sitemaps, groups, agents, in_rules = None, [], [], [], False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, val = (x.strip() for x in line.split(":", 1))
            key = key.lower()
            if key == "sitemap":
                self.sitemaps.append(val)
            elif key == "user-agent":
                if in_rules:
                    agents, in_rules = [], False
                if not agents:
                    groups.append((agents, []))
                agents.append(val.lower())
            elif key in ("allow", "disallow", "crawl-delay") and groups:
                in_rules = True
                groups[-1][1].append((key, val))
        token = agent.split("/")[0].lower()
        chosen = [g for g in groups if any(a and a != "*" and a in token for a in g[0])]
        chosen = chosen or [g for g in groups if "*" in g[0]]
        self.rules = []
        for _, rules in chosen:
            for key, val in rules:
                if key == "crawl-delay":
                    try:
                        self.delay = float(val)
                    except ValueError:
                        pass
                elif val:
                    pat = re.escape(val).replace(r"\*", ".*")
                    pat = pat[:-2] + "$" if pat.endswith(r"\$") else pat
                    self.rules.append((key == "allow", len(val), re.compile(pat)))

    def allowed(self, url):
        p = urllib.parse.urlsplit(url)
        path = (p.path or "/") + ("?" + p.query if p.query else "")
        best = (True, -1)
        for allow, length, rx in self.rules:
            if rx.match(path) and (length > best[1] or (length == best[1] and allow)):
                best = (allow, length)
        return best[0]


# ---------------------------------------------------------------- HTML
class LinkParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.base, self.nav = [], None, []     # self.nav = stack of [tag, nested same-tag count]

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.nav and self.nav[-1][0] == tag:
            self.nav[-1][1] += 1
        elif tag in NAV_TAGS or (a.get("role") or "").lower() in NAV_ROLES:
            self.nav.append([tag, 0])
        if tag == "base" and a.get("href") and self.base is None:
            self.base = a["href"]
        if tag == "a" and a.get("href"):
            self.links.append((a["href"], "nav" if self.nav else "body"))

    def handle_endtag(self, tag):
        if self.nav and self.nav[-1][0] == tag:
            if self.nav[-1][1]:
                self.nav[-1][1] -= 1
            else:
                self.nav.pop()


def extract_links(body, content_type, page_url):
    m = re.search(r"charset=([\w-]+)", content_type or "", re.I)
    try:
        text = body.decode(m.group(1) if m else "utf-8", errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    parser = LinkParser()
    try:
        parser.feed(text)
    except (AssertionError, NotImplementedError, ValueError) as e:   # Python 3.9 raises NotImplementedError          # broken markup: keep the links found so far
        print(f"  warning: broken HTML on {page_url} ({e}), links after that point are missed")
    base = urllib.parse.urljoin(page_url, parser.base) if parser.base else page_url
    return [(normalize(href, base), area) for href, area in parser.links]


# ---------------------------------------------------------------- fetching
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def real_fetch(url, timeout=20):
    """Redirects are not followed automatically: the crawler checks robots.txt and the host for every hop."""
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.5"})
    try:
        with opener.open(req, timeout=timeout) as r:
            return Resp(r.status, r.headers.get("Content-Type", ""), r.read(MAX_BYTES), None)
    except urllib.error.HTTPError as e:
        return Resp(e.code, e.headers.get("Content-Type", ""), b"", e.headers.get("Location"))
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return Resp(0, "", b"", None)


def fetch_following(fetch, url, wait, hops=5):
    """For robots.txt and sitemaps only: a site that redirects to https or www still has its rules read."""
    r = fetch(url)
    while 300 <= r.status < 400 and r.location and hops:
        url, hops = urllib.parse.urljoin(url, r.location), hops - 1
        wait()
        r = fetch(url)
    return r


def sitemap_locs(body):
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    root = ET.fromstring(body)
    locs = [e.text.strip() for entry in root for e in entry if e.tag.rsplit("}", 1)[-1] == "loc" and e.text]   # not <image:loc>
    return root.tag.rsplit("}", 1)[-1].lower() == "sitemapindex", locs


def read_sitemaps(first, fetch, wait, robots):
    """Walks sitemap indexes up to MAX_SITEMAPS files; returns the page URLs."""
    todo, seen, urls = collections.deque(first), set(), []
    while todo and len(seen) < MAX_SITEMAPS:
        url = todo.popleft()
        if url in seen or not robots.allowed(url):
            continue
        seen.add(url)
        wait()
        r = fetch_following(fetch, url, wait)
        if r.status != 200:
            continue
        try:
            is_index, locs = sitemap_locs(r.body)
        except (ET.ParseError, OSError, EOFError):
            print(f"  warning: could not parse sitemap {url}")
            continue
        if is_index:
            todo.extend(locs)
        else:
            urls.extend(locs)
    return urls


# ---------------------------------------------------------------- crawl
def crawl(conn, start, max_pages=2000, delay=1.0, use_sitemap=True, sitemap=None, fetch=real_fetch, sleep=time.sleep):
    start = normalize(start)
    if not start:
        sys.exit("Start URL must be a full http(s) URL.")
    conn.executescript(SCHEMA)
    site, root = bare_host(start), "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(start))
    state = {"delay": delay, "first": True}

    def wait():
        if not state["first"]:
            sleep(state["delay"])
        state["first"] = False

    wait()
    r = fetch_following(fetch, root + "/robots.txt", wait)
    if r.status == 200:
        robots = Robots(r.body.decode("utf-8", errors="replace"), UA)
    elif r.status in (401, 403):
        robots = Robots("User-agent: *\nDisallow: /\n", UA)
    elif 400 <= r.status < 500:
        robots = Robots("", UA)
    else:
        sys.exit(f"robots.txt could not be read (status {r.status}). Stopping instead of guessing.")
    if robots.delay and robots.delay > state["delay"]:
        state["delay"] = robots.delay
        print(f"  robots.txt asks for Crawl-delay {robots.delay:g} s: using it")

    cid = conn.execute("INSERT INTO crawls (site, start_url, crawl_date, page_cap, capped, note) VALUES (?,?,?,?,0,?)",
                       (site, start, dt.date.today().isoformat(), max_pages, "not finished: the crawl was interrupted")).lastrowid
    queue, seen, redirects, fetched, overloaded, note = collections.deque([(start, 0)]), {start}, {}, 0, 0, None
    while queue and fetched < max_pages:
        url, depth = queue.popleft()
        if not robots.allowed(url):
            conn.execute("INSERT OR REPLACE INTO pages VALUES (?,?,?,?,?,?)", (cid, url, depth, -1, "", None))
            continue
        wait()
        r = fetch(url)
        fetched += 1
        if fetched % 50 == 0:
            conn.commit()                              # an interrupted crawl keeps what it has
        if fetched % 100 == 0:
            print(f"  {fetched} pages, {len(queue)} in the queue, depth {depth}")
        if r.status in (429, 503):
            overloaded += 1
            state["delay"] *= 2
            queue.appendleft((url, depth))           # try the same page again, more slowly
            if overloaded >= 3:
                note = f"stopped: status {r.status} three times in a row"
                break
            continue
        overloaded = 0
        if 300 <= r.status < 400 and r.location:
            target = normalize(r.location, url)
            conn.execute("INSERT OR REPLACE INTO pages VALUES (?,?,?,?,?,?)", (cid, url, depth, r.status, "", target))
            if target and bare_host(target) == site:
                redirects[url] = target
                if target not in seen:              # a redirect is not a click: same depth, next in line
                    seen.add(target)
                    queue.appendleft((target, depth))
            continue
        is_html = "html" in (r.content_type or "").lower()
        conn.execute("INSERT OR REPLACE INTO pages VALUES (?,?,?,?,?,?)",
                     (cid, url, depth, r.status if r.status != 200 or is_html else 299, r.content_type, None))
        if r.status != 200 or not is_html:
            continue
        for target, area in extract_links(r.body, r.content_type, url):
            if not target or bare_host(target) != site or ASSET.search(urllib.parse.urlsplit(target).path):
                continue
            conn.execute("INSERT OR IGNORE INTO edges VALUES (?,?,?,?)", (cid, url, target, area))
            if target not in seen:
                seen.add(target)
                queue.append((target, depth + 1))

    for src in redirects:                           # links to a redirect count for the page it ends on
        final, hops = redirects[src], 0
        while final in redirects and hops < 10:
            final, hops = redirects[final], hops + 1
        conn.execute("UPDATE OR IGNORE edges SET target_url = ? WHERE crawl_id = ? AND target_url = ?", (final, cid, src))
        conn.execute("DELETE FROM edges WHERE crawl_id = ? AND target_url = ?", (cid, src))

    capped = bool(queue)
    complete = min(d for _, d in queue) - 1 if capped else None
    conn.execute("UPDATE crawls SET capped = ?, complete_through_depth = ?, note = ? WHERE crawl_id = ?",
                 (int(capped), complete, note, cid))
    if use_sitemap:
        first = [sitemap] if sitemap else (robots.sitemaps or [root + "/sitemap.xml"])
        for loc in read_sitemaps(first, fetch, wait, robots):
            u = normalize(loc)
            if u and bare_host(u) == site:
                conn.execute("INSERT OR IGNORE INTO sitemap_urls VALUES (?,?)", (cid, u))
    conn.commit()
    print(f"Crawl {cid} of {site}: {fetched} requests, capped: {'yes' if capped else 'no'}{'; ' + note if note else ''}")
    return cid


# ---------------------------------------------------------------- reports
def latest_crawl(conn, site):
    """The newest finished crawl. An interrupted one is used only if there is nothing else, and then it says so."""
    row = conn.execute("SELECT crawl_id, capped, complete_through_depth, COALESCE(note, '') FROM crawls WHERE site = ? "
                       "ORDER BY note LIKE 'not finished%' AND note IS NOT NULL, crawl_id DESC LIMIT 1", (site,)).fetchone()
    if not row:
        sys.exit(f"No crawl for {site} in this database.")
    if row[3].startswith("not finished"):
        print(f"  warning: the only {site} crawl was interrupted. Page counts, depth and orphans are incomplete: run crawl again.")
    return row


def load_types(path):
    """CSV with page_type,pattern[,site]. Pattern = regular expression on path + query. First match wins."""
    if not path:
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [(r["page_type"].strip(), re.compile(r["pattern"].strip()), (r.get("site") or "").strip())
                for r in csv.DictReader(f)]


def classify(url, site, rules):
    p = urllib.parse.urlsplit(url)
    target = (p.path or "/") + ("?" + p.query if p.query else "")
    for name, rx, only in rules:
        if (not only or only == site) and rx.search(target):
            return name
    return "other"


def page_rows(conn, cid, site, rules):
    return [{"url": u, "page_type": classify(u, site, rules), "depth": d, "inbound_links": i, "inbound_body": b}
            for u, d, i, b in conn.execute(SQL_INBOUND, (cid,))]


def write_csv(path, header, rows):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return path


def med(values):
    values = list(values)
    return round(statistics.median(values), 1) if values else ""


def cap_warning(site, row):
    if row[1]:
        print(f"  warning: the {site} crawl hit the cap. Depth is complete through {row[2]} only; "
              "compare shares at depth 1 to 3 and the same page types, not totals.")


def report(conn, site, types=None, out="depth_report"):
    row = latest_crawl(conn, site)
    cid, rows = row[0], page_rows(conn, row[0], site, load_types(types))
    dist = conn.execute(SQL_DEPTH, (cid,)).fetchall()
    total = sum(n for _, n in dist) or 1
    orphans = [r[0] for r in conn.execute(SQL_ORPHANS, (cid,))]
    write_csv(f"{out}/{site}_pages.csv", ["url", "page_type", "depth", "inbound_links", "inbound_body"],
              [[r[k] for k in ("url", "page_type", "depth", "inbound_links", "inbound_body")] for r in rows])
    write_csv(f"{out}/{site}_depth.csv", ["depth", "pages", "share"], [[d, n, round(n / total, 3)] for d, n in dist])
    write_csv(f"{out}/{site}_orphans.csv", ["url"], [[u] for u in orphans])
    print(f"\n{site}: {total} pages")
    for d, n in dist:
        print(f"  depth {d:>2}: {n:>6}  {n / total:6.1%}")
    cap_warning(site, row)
    label = "in the sitemap, not reached (the crawl was capped, so these are candidates, not proven orphans)" \
        if row[1] else "orphans: in the sitemap, not reached by any link"
    print(f"  {len(orphans)} {label}\n  Files in {out}/")
    return {"rows": rows, "dist": dist, "orphans": orphans}


def compare(conn, ours, theirs, types=None, important=None, out="depth_report"):
    rules = load_types(types)
    ro, rt = latest_crawl(conn, ours), latest_crawl(conn, theirs)
    po, pt = page_rows(conn, ro[0], ours, rules), page_rows(conn, rt[0], theirs, rules)
    do, dt_ = dict(conn.execute(SQL_DEPTH, (ro[0],)).fetchall()), dict(conn.execute(SQL_DEPTH, (rt[0],)).fetchall())
    to, tt = sum(do.values()) or 1, sum(dt_.values()) or 1
    depth_rows = [[d, do.get(d, 0), round(do.get(d, 0) / to, 3), dt_.get(d, 0), round(dt_.get(d, 0) / tt, 3)]
                  for d in sorted(set(do) | set(dt_))]
    write_csv(f"{out}/compare_depth.csv", ["depth", "ours_pages", "ours_share", "theirs_pages", "theirs_share"], depth_rows)
    type_rows = []
    for name in sorted({r["page_type"] for r in po + pt}):
        a, b = [r for r in po if r["page_type"] == name], [r for r in pt if r["page_type"] == name]
        type_rows.append([name, len(a), len(b), med(r["depth"] for r in a), med(r["depth"] for r in b),
                          med(r["inbound_links"] for r in a), med(r["inbound_links"] for r in b),
                          med(r["inbound_body"] for r in a), med(r["inbound_body"] for r in b)])
    write_csv(f"{out}/compare_page_types.csv",
              ["page_type", "pages_ours", "pages_theirs", "median_depth_ours", "median_depth_theirs",
               "median_inbound_ours", "median_inbound_theirs", "median_inbound_body_ours", "median_inbound_body_theirs"],
              type_rows)
    print(f"\n{'depth':>5} {'ours':>8} {'theirs':>8}")
    for d, _, so, _, st in depth_rows:
        print(f"{d:>5} {so:>8.1%} {st:>8.1%}")
    print(f"\n{'page type':<18}{'median depth us/them':>22}{'median inbound us/them':>25}")
    for r in type_rows:
        print(f"{r[0]:<18}{str(r[3]) + ' / ' + str(r[4]):>22}{str(r[5]) + ' / ' + str(r[6]):>25}")
    cap_warning(ours, ro)
    cap_warning(theirs, rt)
    gap = []
    if important:
        by_url, by_type = {r["url"]: r for r in po}, {r[0]: r for r in type_rows}
        with open(important, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                url = normalize(row["url"]) or row["url"]
                page_type = (row.get("page_type") or "").strip() or classify(url, ours, rules)
                mine, ref = by_url.get(url), by_type.get(page_type)
                gap.append([url, page_type, mine["depth"] if mine else "not reached",
                            mine["inbound_links"] if mine else "", mine["inbound_body"] if mine else "",
                            ref[4] if ref else "", ref[6] if ref else "", ""])
        gap.sort(key=lambda g: (isinstance(g[2], int), -g[2] if isinstance(g[2], int) else 0))
        write_csv(f"{out}/structural_gap_list.csv",
                  ["page", "page_type", "our_depth", "our_inbound_links", "our_inbound_body",
                   "competitor_median_depth", "competitor_median_inbound", "suggested_fix"], gap)
        print(f"\nStructural gap list: {len(gap)} important pages in {out}/structural_gap_list.csv "
              "(fill in suggested_fix: hub, related links, pagination, breadcrumb)")
    return {"depth": depth_rows, "types": type_rows, "gap": gap}


# ---------------------------------------------------------------- selftest (offline)
def stub_site(pages):
    """pages: url -> html, or (status, location), or ('raw', content_type, bytes)."""
    log = []

    def fetch(url):
        log.append(url)
        v = pages.get(url)
        if v is None:
            return Resp(404, "text/html", b"", None)
        if isinstance(v, tuple) and v[0] == "raw":
            return Resp(200, v[1], v[2], None)
        if isinstance(v, tuple):
            return Resp(v[0], "text/html", b"", v[1])
        return Resp(200, "text/html; charset=utf-8", v.encode(), None)
    return fetch, log


def selftest():
    s = "https://example-shop.test"
    menu = ('<nav><a href="/">Home</a><a href="/category/grinders/">Grinders</a><a href="/guides/">Guides</a></nav>'
            '<footer><a href="/about/">About</a></footer>')
    pages = {
        f"{s}/robots.txt": ("raw", "text/plain", b"User-agent: *\nDisallow: /private/\nDisallow: /*?sort=\nAllow: /private/ok/\n"
                                                 b"Crawl-delay: 2\nSitemap: https://example-shop.test/sitemap.xml\n"),
        f"{s}/": menu + '<a href="/guides/g1/">G1</a><a href="/private/secret/">x</a><a href="/private/ok/">ok</a>'
                        '<a href="/category/grinders/?sort=price">sorted</a><a href="/logo.png">img</a>'
                        '<a href="https://competitor-d.test/">out</a><a href="mailto:a@example-shop.test">m</a>',
        f"{s}/about/": menu,
        f"{s}/private/ok/": menu,
        f"{s}/category/grinders/": menu + '<a href="/category/grinders/?page=2">2</a><a href="/product/p1/">P1</a>',
        f"{s}/category/grinders/?page=2": menu + '<a href="/category/grinders/?page=3">3</a>',
        f"{s}/category/grinders/?page=3": menu + '<a href="/product/p2/">P2</a>',
        f"{s}/guides/": menu + '<a href="/guides/g1/">G1</a><a href="/old-guide/">old</a>',
        f"{s}/guides/g1/": menu + '<a href="/guides/g1/">self</a><a href="/product/p1/">a</a><a href="/product/p1/#x">b</a>'
                                  '<a href="/product/p1/?utm_source=x">c</a>',
        f"{s}/old-guide/": (301, "/guides/g2/"),
        f"{s}/guides/g2/": menu + '<a href="/product/p1/">P1</a>',
        f"{s}/product/p1/": menu,
        f"{s}/product/p2/": menu,
        f"{s}/sitemap.xml": ("raw", "application/xml", (
            '<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            f'<sitemap><loc>{s}/sitemap-1.xml</loc></sitemap></sitemapindex>').encode()),
        f"{s}/sitemap-1.xml": ("raw", "application/xml", (
            '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            f'<url><loc>{s}/product/p1/</loc></url><url><loc>{s}/forgotten-guide/</loc></url></urlset>').encode()),
    }
    fetch, log = stub_site(pages)
    pauses = []
    conn = sqlite3.connect(":memory:")
    cid = crawl(conn, s + "/", delay=1.0, fetch=fetch, sleep=pauses.append)
    depth = dict(conn.execute("SELECT url, depth FROM pages WHERE crawl_id=? AND status=200", (cid,)).fetchall())
    inbound = {u: (i, b) for u, _, i, b in conn.execute(SQL_INBOUND, (cid,))}
    checks = [
        ("homepage is depth 0", depth[s + "/"] == 0),
        ("menu link is depth 1", depth[f"{s}/guides/"] == 1),
        ("depth is the level of first discovery", depth[f"{s}/product/p1/"] == 2 and depth[f"{s}/guides/g1/"] == 1),
        ("pagination pushes a product to depth 4", depth[f"{s}/product/p2/"] == 4),
        ("a redirect adds no depth", depth[f"{s}/guides/g2/"] == 2),
        ("inbound = distinct sources, no self-link", inbound[f"{s}/guides/g1/"][0] == 2),
        ("repeat link, fragment, tracking merged", inbound[f"{s}/product/p1/"][0] == 3),
        ("link to a redirect counts for its target", inbound[f"{s}/guides/g2/"][0] == 1),
        ("nav links stored apart from body", inbound[f"{s}/guides/"] == (10, 0)),
        ("edges have both areas", {r[0] for r in conn.execute("SELECT DISTINCT link_area FROM edges")} == {"nav", "body"}),
        ("robots: disallowed path not fetched", f"{s}/private/secret/" not in log),
        ("robots: Allow override fetched", f"{s}/private/ok/" in log),
        ("robots: wildcard rule obeyed", f"{s}/category/grinders/?sort=price" not in log),
        ("same host only, no assets", not any("competitor-d" in u or u.endswith(".png") for u in log)),
        ("Crawl-delay raises the pause; one pause per request", len(pauses) == len(log) - 1 and set(pauses) == {2.0}),
        ("orphan found through the sitemap index",
         [r[0] for r in conn.execute(SQL_ORPHANS, (cid,))] == [f"{s}/forgotten-guide/"]),
        ("complete crawl is not capped", conn.execute("SELECT capped FROM crawls").fetchone()[0] == 0),
    ]

    c = "https://competitor-d.test"
    cp = {f"{c}/robots.txt": (404, None), f"{c}/": '<a href="/product/a/">a</a><a href="/product/b/">b</a><a href="/hub/">h</a>',
          f"{c}/hub/": '<a href="/product/a/">a</a><a href="/product/b/">b</a><a href="/product/c/">c</a>',
          f"{c}/product/a/": '<a href="/product/b/">b</a>', f"{c}/product/b/": '<a href="/product/a/">a</a>',
          f"{c}/product/c/": '<a href="/product/d/">d</a>', f"{c}/product/d/": "x"}
    fc, logc = stub_site(cp)
    capped_id = crawl(conn, c + "/", max_pages=3, delay=0, use_sitemap=False, fetch=fc, sleep=lambda _: None)
    row = conn.execute("SELECT capped, complete_through_depth FROM crawls WHERE crawl_id=?", (capped_id,)).fetchone()
    checks += [("page cap holds", len([u for u in logc if not u.endswith("robots.txt")]) == 3),
               ("capped crawl is flagged with its complete depth", row == (1, 0))]
    fc2, _ = stub_site(cp)
    crawl(conn, c + "/", max_pages=100, delay=0, use_sitemap=False, fetch=fc2, sleep=lambda _: None)

    def fetch_busy(url):
        return Resp(404, "", b"", None) if url.endswith("robots.txt") else Resp(503, "text/html", b"", None)
    conn2 = sqlite3.connect(":memory:")
    cid2 = crawl(conn2, s + "/", delay=0.5, use_sitemap=False, fetch=fetch_busy, sleep=lambda _: None)
    checks.append(("503 three times stops the crawl",
                   conn2.execute("SELECT note FROM crawls WHERE crawl_id=?", (cid2,)).fetchone()[0].startswith("stopped")))
    try:
        crawl(sqlite3.connect(":memory:"), s + "/", fetch=lambda url: Resp(500, "", b"", None), sleep=lambda _: None)
        checks.append(("robots.txt server error stops the crawl", False))
    except SystemExit:
        checks.append(("robots.txt server error stops the crawl", True))
    moved, _ = stub_site({"http://example-shop.test/robots.txt": (301, f"{s}/robots.txt"),
                          f"{s}/robots.txt": ("raw", "text/plain", b"User-agent: *\nDisallow: /\n"),
                          "http://example-shop.test/": "should not be fetched"})
    conn3 = sqlite3.connect(":memory:")
    crawl(conn3, "http://example-shop.test/", use_sitemap=False, fetch=moved, sleep=lambda _: None)
    checks.append(("redirected robots.txt is still obeyed", conn3.execute("SELECT status FROM pages").fetchone()[0] == -1))

    with tempfile.TemporaryDirectory() as tmp:
        t = pathlib.Path(tmp)
        (t / "types.csv").write_text("page_type,pattern,site\nproduct,^/product/,\nguide,^/guides/.+,\n", encoding="utf-8")
        (t / "imp.csv").write_text(f"url\n{s}/product/p2/\n{s}/forgotten-guide/\n", encoding="utf-8")
        rep = report(conn, "example-shop.test", t / "types.csv", t / "out")
        cmp_ = compare(conn, "example-shop.test", "competitor-d.test", t / "types.csv", t / "imp.csv", t / "out")
        prod = next(r for r in cmp_["types"] if r[0] == "product")
        checks += [("report writes three CSV files", len(list((t / "out").glob("example-shop.test_*.csv"))) == 3),
                   ("report lists the orphan", rep["orphans"] == [f"{s}/forgotten-guide/"]),
                   ("depth shares sum to 1", abs(sum(r[2] for r in cmp_["depth"]) - 1) < 0.01),
                   ("median per page type, both sites", prod[1:7] == [2, 4, 3.0, 1.5, 2.0, 2.0]),
                   ("gap list: unreached page comes first", cmp_["gap"][0][2] == "not reached"),
                   ("gap list: depth next to competitor median",
                    cmp_["gap"][1][0] == f"{s}/product/p2/" and cmp_["gap"][1][2] == 4 and cmp_["gap"][1][5] == 1.5)]
    bad = [name for name, ok in checks if not ok]
    for name, ok in checks:
        print(f"  {'ok ' if ok else 'FAIL'} {name}")
    if bad:
        sys.exit(f"selftest FAILED: {bad}")
    print(f"selftest OK ({len(checks)} checks, no network)")


def main():
    ap = argparse.ArgumentParser(description="Internal link crawler + depth report. $0, no API. See the docstring.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    a = sub.add_parser("crawl")
    a.add_argument("start", help="homepage URL")
    a.add_argument("--db", default="crawl.db")
    a.add_argument("--max-pages", type=int, default=2000)
    a.add_argument("--delay", type=float, default=1.0, help="seconds between requests (minimum 0.5)")
    a.add_argument("--sitemap", help="sitemap URL (default: from robots.txt, then /sitemap.xml)")
    a.add_argument("--no-sitemap", action="store_true", help="skip the sitemap, for a competitor crawl")
    a = sub.add_parser("report")
    a.add_argument("--db", default="crawl.db")
    a.add_argument("--site", required=True, help="host without www")
    a.add_argument("--types", help="CSV: page_type,pattern[,site]")
    a.add_argument("--out", default="depth_report")
    a = sub.add_parser("compare")
    a.add_argument("--db", default="crawl.db")
    a.add_argument("--ours", required=True, help="host without www")
    a.add_argument("--theirs", required=True, help="host without www")
    a.add_argument("--types", help="CSV: page_type,pattern[,site]")
    a.add_argument("--important", help="CSV with a url column, optional page_type column")
    a.add_argument("--out", default="depth_report")
    args = ap.parse_args()
    if args.cmd == "selftest":
        return selftest()
    conn = sqlite3.connect(args.db)
    if args.cmd == "crawl":
        crawl(conn, args.start, args.max_pages, max(args.delay, 0.5), not args.no_sitemap, args.sitemap)
    elif args.cmd == "report":
        report(conn, args.site, args.types, args.out)
    else:
        compare(conn, args.ours, args.theirs, args.types, args.important, args.out)


if __name__ == "__main__":
    main()
