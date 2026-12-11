#!/usr/bin/env python3
"""brand_regex.py - build a brand pattern, test it on your queries, split brand from non-brand.

From "AI SEO In Detail", Episode 14: Branded vs Non-Branded Traffic (youtube.com/@AISEOInDetail).

Commands
  build     build a case-insensitive pattern from your names, domain and misspellings
  test      run a pattern on a Search Console queries export and print the two lists that matter:
            everything it MATCHED (look for false alarms) and the top queries it did NOT match
            (look for brand searches you missed, incl. home-page-ranks-first queries)
  classify  store every query in SQLite with an is_brand column and print the split:
            brand / non-brand / competitor / unclassified (anonymized queries Search Console hides)
  selftest  offline test on a built-in fixture

Patterns are written for RE2, the syntax Search Console uses ("Custom (regex)" in the interface;
`includingRegex` / `excludingRegex` in the API): no lookahead/lookbehind, no backreferences.
`build` refuses to produce anything else. Python's `re` is used for local testing; for the constructs
used here the two behave the same.

Examples (example-city-stats.com is a placeholder - use your own names)
  python3 brand_regex.py build --name "example city stats" --domain example-city-stats.com \
        --alias examplecitystats --misspelling "exmaple city stats" --misspelling "example city stat"
  python3 brand_regex.py test --pattern-file brand.txt --queries queries.csv
  python3 brand_regex.py classify --pattern-file brand.txt --competitor-pattern-file competitors.txt \
        --queries queries.csv --db brand.db --total-clicks 12345

`queries.csv` = a Search Console export of the Queries table (Top queries, Clicks, Impressions, CTR,
Position); an extra `page` column (query + page export) enables the home-page check. Pure standard
library, Python 3.9+, no keys, no network.
"""
import argparse, csv, re, sqlite3, sys, tempfile, pathlib

sys.dont_write_bytecode = True
GENERIC = {"city", "stats", "data", "shop", "store", "free", "online", "best", "the", "app", "site",
           "web", "info", "news", "tools", "guide", "list", "search"}
RE2_BAD = [r"\(\?=", r"\(\?!", r"\(\?<=", r"\(\?<!", r"\\[1-9]", r"\(\?P=", r"\(\?>"]


def check_re2(pattern):
    for bad in RE2_BAD:
        if re.search(bad, pattern):
            raise SystemExit(f"Not RE2-compatible (Search Console would reject it): {bad}")
    re.compile(pattern)


def name_forms(name):
    """'example city stats' -> spaced/hyphenated/joined forms as one regex fragment list."""
    words = [re.escape(w) for w in re.split(r"[\s\-_]+", name.strip()) if w]
    if not words:
        return []
    forms = ["[ -]?".join(words)]          # spaces, hyphen or nothing between the words
    return forms


def build_pattern(names, domains=(), aliases=(), misspellings=()):
    parts = []
    for n in names:
        parts += name_forms(n)
    parts += [re.escape(a.strip().lower()) for a in aliases if a.strip()]
    parts += [re.escape(d.strip().lower()) for d in domains if d.strip()]
    for m in misspellings:
        parts += name_forms(m)
    seen, uniq = set(), []
    for p in parts:
        if p not in seen:
            seen.add(p); uniq.append(p)
    pat = "(?i)" + "|".join(uniq)
    check_re2(pat)
    return pat


def warn_broad(parts_source):
    out = []
    for p in parts_source:
        words = [w for w in re.split(r"[\s\-_.]+", p.lower()) if w]
        if len(words) == 1 and (words[0] in GENERIC or len(words[0]) < 5):
            out.append(f"'{p}' is short or a common word - it will match generic searches. Use the full name plus seen misspellings.")
        elif words and all(w in GENERIC for w in words):
            out.append(f"'{p}' only has generic words - too broad.")
    return out


def read_pattern(args, attr="pattern"):
    pat = getattr(args, attr)
    f = getattr(args, attr + "_file")
    if f:
        pat = pathlib.Path(f).read_text(encoding="utf-8").strip().splitlines()[0]
    if pat:
        check_re2(pat)
    return pat


def num(x):
    x = (x or "").replace("%", "").replace(",", "").replace(" ", "").strip()
    try:
        return float(x)
    except ValueError:
        return 0.0


def read_queries(path):
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        cols = {c.lower().strip(): c for c in rd.fieldnames}
        def pick(*names):
            for n in names:
                if n in cols: return cols[n]
        q = pick("query", "top queries", "queries")
        if not q:
            raise SystemExit(f"No query column in {path}: columns are {rd.fieldnames}")
        c, i, p, pg = pick("clicks"), pick("impressions"), pick("position"), pick("page", "top pages", "pages")
        for r in rd:
            rows.append({"query": r[q].strip(), "clicks": num(r.get(c)) if c else 0.0,
                         "impressions": num(r.get(i)) if i else 0.0,
                         "position": num(r.get(p)) if p else 0.0, "page": r.get(pg, "") if pg else ""})
    return rows


def bucket(query, brand, comp):
    if brand and re.search(brand, query):
        return "brand"
    if comp and re.search(comp, query):
        return "competitor"
    return "non-brand"


def is_home(page, domain_hint=""):
    if not page:
        return False
    path = re.sub(r"^https?://[^/]+", "", page.strip()) or "/"
    return path in ("/", "")


def cmd_test(a):
    pat = read_pattern(a)
    rows = read_queries(a.queries)
    matched = [r for r in rows if re.search(pat, r["query"])]
    unmatched = sorted([r for r in rows if not re.search(pat, r["query"])], key=lambda r: -r["clicks"])
    print(f"{len(rows)} queries; {len(matched)} matched by the brand pattern\n")
    print("== MATCHED (read these for false alarms) ==")
    for r in sorted(matched, key=lambda r: -r["clicks"]):
        print(f"  {r['clicks']:>7.0f} clicks  pos {r['position']:>5.1f}  {r['query']}")
    print(f"\n== TOP {a.top} NOT MATCHED (read these for brand searches you missed) ==")
    for r in unmatched[:a.top]:
        print(f"  {r['clicks']:>7.0f} clicks  pos {r['position']:>5.1f}  {r['query']}")
    cand = [r for r in unmatched if r["impressions"] and r["position"] and r["position"] <= 1.5
            and r["clicks"] / r["impressions"] >= a.ctr and (not r["page"] or is_home(r["page"]))]
    print(f"\n== LIKELY MISSED BRAND: position <= 1.5, CTR >= {a.ctr:.0%}" + (", home page" if any(r["page"] for r in rows) else "") + " ==")
    for r in sorted(cand, key=lambda r: -r["clicks"]):
        print(f"  {r['clicks']:>7.0f} clicks  pos {r['position']:>4.1f}  {r['query']}")
    if not cand:
        print("  (none - this site may live on non-brand search)")


def cmd_classify(a):
    brand, comp = read_pattern(a), read_pattern(a, "competitor_pattern")
    rows = read_queries(a.queries)
    db = sqlite3.connect(a.db)
    db.execute("DROP TABLE IF EXISTS gsc_queries")
    db.execute("CREATE TABLE gsc_queries (query TEXT, page TEXT, clicks REAL, impressions REAL, position REAL, bucket TEXT, is_brand INTEGER)")
    tot = {"brand": 0.0, "non-brand": 0.0, "competitor": 0.0}
    for r in rows:
        b = bucket(r["query"], brand, comp)
        tot[b] += r["clicks"]
        db.execute("INSERT INTO gsc_queries VALUES (?,?,?,?,?,?,?)",
                   (r["query"], r["page"], r["clicks"], r["impressions"], r["position"], b, 1 if b == "brand" else 0))
    db.commit(); db.close()
    visible = sum(tot.values())
    unclassified = max(0.0, a.total_clicks - visible) if a.total_clicks else None
    classified = tot["brand"] + tot["non-brand"]
    print(f"Wrote {len(rows)} queries to {a.db} (table gsc_queries; re-run after you change the pattern)\n")
    print(f"brand        {tot['brand']:>10.0f}")
    print(f"non-brand    {tot['non-brand']:>10.0f}")
    print(f"competitor   {tot['competitor']:>10.0f}")
    if unclassified is not None:
        print(f"unclassified {unclassified:>10.0f}   (total clicks - clicks in visible query rows; anonymized queries)")
    if classified:
        print(f"\nbrand share of classified clicks: {tot['brand'] / classified:.1%}")
    if unclassified is not None and a.total_clicks:
        print(f"unclassified share of all clicks: {unclassified / a.total_clicks:.1%}")
    print("Report non-brand as the SEO number; brand and competitor on their own lines.")


def selftest():
    pat = build_pattern(["example city stats"], ["example-city-stats.com"], ["examplecitystats"],
                        ["exmaple city stats", "example city stat"])
    assert pat.startswith("(?i)") and "example[ -]?city[ -]?stats" in pat
    for q in ["Example City Stats", "example-city-stats", "examplecitystats login", "exmaple city stats",
              "example-city-stats.com contact", "example city stat"]:
        assert re.search(pat, q), q
    for q in ["city stats by state", "stats", "example city"]:
        assert not re.search(pat, q), q
    for bad in ["(?=x)a", r"(a)\1"]:
        try:
            check_re2(bad); raise AssertionError("should refuse " + bad)
        except SystemExit:
            pass
    assert warn_broad(["stats", "city stats", "example city stats"]) and len(warn_broad(["stats", "city stats", "example city stats"])) == 2
    comp = r"(?i)competitor[ -]?a"
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        q = d / "q.csv"
        q.write_text("query,page,clicks,impressions,ctr,position\n"
                     "example city stats,/,40,50,80%,1.0\n"
                     "exmaple city stats login,/login,6,8,75%,1.2\n"
                     "exampel city stats,/,9,10,90%,1.0\n"
                     "city stats by state,/states,30,900,3.3%,7.5\n"
                     "competitor-a pricing,/pricing,2,200,1%,9.0\n"
                     "keyword-001,/p-xxxxx,12,400,3%,6.0\n")
        class A: pass
        a = A(); a.pattern = pat; a.pattern_file = None; a.queries = str(q); a.top = 5; a.ctr = 0.3
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cmd_test(a)
        out = buf.getvalue()
        assert "LIKELY MISSED BRAND" in out and out.split("LIKELY MISSED BRAND")[1].count("exampel city stats") == 1
        print(out)
        a.competitor_pattern = comp; a.competitor_pattern_file = None; a.db = str(d / "b.db"); a.total_clicks = 1000
        cmd_classify(a)
        db = sqlite3.connect(a.db)
        got = dict(db.execute("SELECT bucket, SUM(clicks) FROM gsc_queries GROUP BY bucket").fetchall())
        assert got == {"brand": 46.0, "non-brand": 51.0, "competitor": 2.0}, got
        assert db.execute("SELECT COUNT(*) FROM gsc_queries WHERE is_brand=1").fetchone()[0] == 2
        db.close()                                                     # Windows can't delete an open file
    print("\nselftest OK")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    b = sub.add_parser("build")
    b.add_argument("--name", action="append", default=[], help="brand name, spaces ok (repeatable)")
    b.add_argument("--domain", action="append", default=[])
    b.add_argument("--alias", action="append", default=[], help="joined / product / trademark forms")
    b.add_argument("--misspelling", action="append", default=[], help="misspellings you have actually SEEN")
    for n in ("test", "classify"):
        t = sub.add_parser(n)
        t.add_argument("--pattern"); t.add_argument("--pattern-file")
        t.add_argument("--queries", required=True)
        if n == "test":
            t.add_argument("--top", type=int, default=100)
            t.add_argument("--ctr", type=float, default=0.3, help="CTR floor for 'likely missed brand'")
        else:
            t.add_argument("--competitor-pattern"); t.add_argument("--competitor-pattern-file")
            t.add_argument("--db", default="brand.db")
            t.add_argument("--total-clicks", type=float, default=0,
                           help="total clicks for the period (from the chart/Pages table) to size the unclassified group")
    a = ap.parse_args()
    if a.cmd == "selftest":
        return selftest()
    if a.cmd == "build":
        if not (a.name or a.alias or a.domain):
            raise SystemExit("Give at least one --name, --alias or --domain")
        pat = build_pattern(a.name, a.domain, a.alias, a.misspelling)
        for w in warn_broad(a.name + a.alias + a.misspelling):
            print("WARNING:", w, file=sys.stderr)
        print(pat)
        return
    if not (a.pattern or a.pattern_file):
        raise SystemExit("Give --pattern or --pattern-file")
    (cmd_test if a.cmd == "test" else cmd_classify)(a)


if __name__ == "__main__":
    main()
