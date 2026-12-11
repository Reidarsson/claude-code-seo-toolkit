#!/usr/bin/env python3
"""validate_form.py — test singular vs plural (or any near-twin) BEFORE the big keyword pull.

From "AI SEO In Detail", Episode 20: Singular vs Plural, The Mistake That Ruins Datasets
(youtube.com/@AISEOInDetail).

What it does: takes your keyword template and a list of locations, draws a RANDOM sample (default 40 rows),
builds both forms for each row, sends them all in ONE DataForSEO Google Ads search volume task, and compares row by
row: how often the two forms are identical (grouped), how often singular wins, how often plural wins. It prints
a verdict, writes the comparison to a CSV and a SQLite table, and keeps the raw response in cache/.

COST (read this first): one task, up to 1 000 keywords, about $0.09 on DataForSEO. A sample of 40 rows = 80
keywords = ONE task = about $0.09. The default is a DRY RUN: it shows the keywords and the estimate and calls
nothing. Add --live to actually spend the money. --from-response analyses an already-saved response for free.
The API allows about 12 requests per minute; this script sends one.

Credentials (environment variables only - nothing secret in this file):
  export DATAFORSEO_LOGIN="your-api-login"
  export DATAFORSEO_PASSWORD="your-api-password"

Input: the two form templates and a locations file (one location per line; an optional second CSV column with a
size such as population lets the sample cover small AND large places).
  --singular "espresso machine repair shop in {location}"
  --plural   "espresso machine repair shops in {location}"
Location names are cleaned first: the endpoint rejects a keyword containing a comma, "&" or "/" - and ONE bad
keyword fails the WHOLE task. By default "Springfield, IL" becomes "Springfield" (--keep-state keeps it as
"Springfield IL"). Keywords over 80 characters are skipped with a warning.

Verdict rules (rules of thumb of this kit - the episode says "clearly" and "most"; adjust with the flags):
  grouped share >= --grouped-share (0.7)       -> either form works: pull ONE form
  one form wins >= --clear-share (0.7) of the pairs that differ -> use that form for the whole run
  otherwise                                    -> mixed: pull BOTH forms and combine (equal = take once;
                                                  different = take the higher, store the other; NEVER sum)
Validate at the level you will build for: the winning form can flip between national and state level.
Both forms at 0 is the measurement floor (about 10 a month), not a form signal: see episode 19.

Examples:
  python3 validate_form.py selftest                                       # offline, stub API, no key needed
  python3 validate_form.py run --locations places.txt --singular "..." --plural "..."          # dry run, $0
  python3 validate_form.py run --locations places.txt --singular "..." --plural "..." --live   # spends ~ $0.09
  python3 validate_form.py run --locations places.txt --singular "..." --plural "..." --from-response cache/x.json

Requires: Python 3.9+, standard library only.
"""
import argparse, base64, csv, datetime as dt, json, os, pathlib, random, re, sqlite3, sys, tempfile, urllib.request

sys.dont_write_bytecode = True
ENDPOINT = "https://api.dataforseo.com/v3/keywords_data/google_ads/search_volume/live"
COST_PER_TASK = 0.09
MAX_KEYWORDS_PER_TASK = 1000


def clean_location(name, keep_state=False):
    name = name.strip()
    if "," in name:
        head, tail = name.split(",", 1)
        name = f"{head} {tail}" if keep_state else head
    name = re.sub(r"[,&/]", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def read_locations(path, keep_state):
    out = []
    for line in pathlib.Path(path).read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        parts = next(csv.reader([line]))
        size = None
        if len(parts) > 1:
            try:
                size = float(parts[-1]); parts = parts[:-1]
            except ValueError:
                pass
        loc = clean_location(",".join(parts), keep_state)
        if loc and loc.lower() not in {l.lower() for l, _ in out}:
            out.append((loc, size))
    return out


def draw_sample(locs, n, seed):
    rng = random.Random(seed)
    n = min(n, len(locs))
    if all(s is not None for _, s in locs) and n >= 8:
        ordered = sorted(locs, key=lambda x: x[1])           # four size bands, equal picks from each
        bands = [ordered[i * len(ordered) // 4:(i + 1) * len(ordered) // 4] for i in range(4)]
        picks = []
        for i, b in enumerate(bands):
            picks += rng.sample(b, min(len(b), n // 4 + (1 if i < n % 4 else 0)))
        return [l for l, _ in picks]
    return [l for l, _ in rng.sample(locs, n)]


def build_pairs(sample, t_sing, t_plur):
    pairs, skipped = [], []
    for loc in sample:
        s, p = t_sing.replace("{location}", loc), t_plur.replace("{location}", loc)
        if len(s) > 80 or len(p) > 80 or re.search(r"[,&/]", s + p):
            skipped.append(loc); continue
        pairs.append((loc, s, p))
    return pairs, skipped


def call_api(keywords, location_code, language_code):
    login, pw = os.environ.get("DATAFORSEO_LOGIN"), os.environ.get("DATAFORSEO_PASSWORD")
    if not login or not pw:
        sys.exit("Missing credentials: set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD as environment variables.")
    body = json.dumps([{"keywords": keywords, "location_code": location_code, "language_code": language_code}]).encode()
    req = urllib.request.Request(ENDPOINT, data=body, headers={
        "Authorization": "Basic " + base64.b64encode(f"{login}:{pw}".encode()).decode(),
        "Content-Type": "application/json", "User-Agent": "validate-form-script/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def volumes_from_response(resp):
    if resp.get("status_code") not in (None, 20000):
        sys.exit(f"API request failed: {resp.get('status_code')} {resp.get('status_message')}. No volumes were measured.")
    if not resp.get("tasks"):
        sys.exit("The response has no tasks, so no volumes were measured.")
    task = (resp.get("tasks") or [{}])[0]
    if task.get("status_code") not in (None, 20000):
        sys.exit(f"API task failed: {task.get('status_code')} {task.get('status_message')} (a bad keyword fails the whole task)")
    return {(r.get("keyword") or "").lower(): (r.get("search_volume") or 0) for r in (task.get("result") or [])}


def compare(pairs, vols):
    rows = []
    for loc, s, p in pairs:
        vs, vp = vols.get(s.lower()), vols.get(p.lower())
        if vs is None or vp is None:
            res = "no answer"
        elif vs == 0 and vp == 0:
            res = "both zero"
        elif vs == vp:
            res = "grouped"
        else:
            res = "singular wins" if vs > vp else "plural wins"
        comb = None if res == "no answer" else (vs if vs == vp else max(vs, vp))   # equal: once; different: higher; never a sum
        chosen = {"grouped": "either", "singular wins": "singular", "plural wins": "plural"}.get(res, "")
        variant = min(vs, vp) if res in ("singular wins", "plural wins") else ""
        rows.append({"location": loc, "singular": s, "singular_volume": vs, "plural": p, "plural_volume": vp,
                     "result": res, "combined_volume": comb, "form_chosen": chosen, "variant_volume": variant})
    return rows


def verdict(rows, grouped_share, clear_share):
    c = {k: sum(r["result"] == k for r in rows) for k in ("grouped", "singular wins", "plural wins", "both zero", "no answer")}
    with_vol = len(rows) - c["both zero"] - c["no answer"]
    diff = c["singular wins"] + c["plural wins"]
    if with_vol == 0:
        v = "No volume in either form: that is the measurement floor, not the form. Use other evidence (episode 19)."
    elif c["grouped"] / with_vol >= grouped_share:
        v = "Mostly grouped: either form works. Pull ONE form."
    elif diff and max(c["singular wins"], c["plural wins"]) / diff >= clear_share:
        v = ("Singular" if c["singular wins"] > c["plural wins"] else "Plural") + " wins clearly: use it for the WHOLE run."
    else:
        v = "Mixed: pull BOTH forms and combine (equal = once, different = the higher, NEVER sum)."
    return c, v


def save(rows, out_dir, tag):
    out = pathlib.Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    csv_path = out / f"form_check_{tag}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    db = sqlite3.connect(out / "validation.db")
    db.execute("""CREATE TABLE IF NOT EXISTS form_check(run TEXT, location TEXT, singular TEXT, singular_volume INT, plural TEXT,
                  plural_volume INT, result TEXT, combined_volume INT, form_chosen TEXT, variant_volume INT)""")
    db.executemany("INSERT INTO form_check VALUES(?,?,?,?,?,?,?,?,?,?)",
                   [(tag, r["location"], r["singular"], r["singular_volume"], r["plural"], r["plural_volume"], r["result"],
                     r["combined_volume"], r["form_chosen"], None if r["variant_volume"] == "" else r["variant_volume"]) for r in rows])
    db.commit(); db.close()
    return csv_path


def report(rows, a, tag):
    c, v = verdict(rows, a.grouped_share, a.clear_share)
    print(f"{'location':<22}{'singular':>10}{'plural':>10}  result")
    for r in rows:
        print(f"{r['location']:<22}{str(r['singular_volume']):>10}{str(r['plural_volume']):>10}  {r['result']}")
    print("\n" + "  ".join(f"{k}: {n}" for k, n in c.items()) + f"   (n = {len(rows)})")
    print("VERDICT:", v)
    print("Written:", save(rows, a.out_dir, tag), "+", pathlib.Path(a.out_dir) / "validation.db")
    if len(rows) < 30:
        print("Note: fewer than 30 rows. The episode suggests 30-50 spread across small and large locations.")


def cmd_run(a):
    locs = read_locations(a.locations, a.keep_state)
    sample = draw_sample(locs, a.n, a.seed)
    pairs, skipped = build_pairs(sample, a.singular, a.plural)
    if skipped:
        print("Skipped (comma/&/slash or over 80 characters):", ", ".join(skipped))
    kws = [k for _, s, p in pairs for k in (s, p)]
    if len(kws) > MAX_KEYWORDS_PER_TASK:
        sys.exit(f"{len(kws)} keywords exceed one task ({MAX_KEYWORDS_PER_TASK}). Lower --n.")
    tag = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    if a.from_response:
        resp = json.loads(pathlib.Path(a.from_response).read_text())
        print(f"Analysing saved response {a.from_response} (no API call, $0).")
    elif a.live:
        print(f"LIVE: sending ONE task with {len(kws)} keywords (about ${COST_PER_TASK:.2f}).")
        resp = call_api(kws, a.location_code, a.language)
        cache = pathlib.Path(a.out_dir) / "cache"; cache.mkdir(parents=True, exist_ok=True)
        (cache / f"search_volume_{tag}.json").write_text(json.dumps(resp, indent=1))   # raw response BEFORE parsing
    else:
        print(f"DRY RUN: {len(pairs)} rows -> {len(kws)} keywords -> 1 task -> estimated cost about ${COST_PER_TASK:.2f}. Nothing sent.")
        for _, s, p in pairs[:6]:
            print("  ", s, " | ", p)
        print("   ... Add --live to run it (needs DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD), or --from-response FILE for a saved response.")
        return
    report(compare(pairs, volumes_from_response(resp)), a, tag)


def cmd_selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="vf-"))
    assert clean_location("Springfield, IL") == "Springfield" and clean_location("Rock & Roll/Town, XX", True) == "Rock Roll Town XX"
    places = [f"Town{i}, ZZ,{(i + 1) * 1000}" for i in range(40)] + ["Town1, ZZ,1000"]
    (t / "places.txt").write_text("\n".join(places) + "\n")
    locs = read_locations(t / "places.txt", False)
    assert len(locs) == 40 and all("," not in l for l, _ in locs)                      # cleaned, duplicate dropped
    s1, s2 = draw_sample(locs, 20, 7), draw_sample(locs, 20, 7)
    assert s1 == s2 and len(set(s1)) == 20                                             # reproducible, no repeats
    sizes = {l: sz for l, sz in locs}
    assert sum(sizes[l] <= 10000 for l in s1) == 5 and sum(sizes[l] > 30000 for l in s1) == 5   # four bands, 5 each
    pairs, skipped = build_pairs(s1, "repair shop in {location}", "repair shops in {location}")
    assert len(pairs) == 20 and not skipped
    def stub(mode):                                                                    # fake API response for 3 scenarios
        res = []
        for i, (_, s, p) in enumerate(pairs):
            if mode == "plural": vs, vp = (0, 90 + i) if i % 5 else (50, 50)
            elif mode == "grouped": vs = vp = 10 * (i + 1)
            else: vs, vp = ((100, 10), (10, 100), (30, 30), (0, 0))[i % 4]
            res += [{"keyword": s, "search_volume": vs or None}, {"keyword": p, "search_volume": vp or None}]
        return {"tasks": [{"status_code": 20000, "result": res}]}
    class A: grouped_share = 0.7; clear_share = 0.7; out_dir = str(t / "out")
    got = {}
    for mode in ("plural", "grouped", "mixed"):
        rows = compare(pairs, volumes_from_response(stub(mode)))
        got[mode] = verdict(rows, 0.7, 0.7)[1]
        for r in rows:
            if r["result"] == "grouped": assert r["combined_volume"] == r["singular_volume"] and r["variant_volume"] == ""   # not summed
            if r["result"] in ("singular wins", "plural wins"): assert r["combined_volume"] == max(r["singular_volume"], r["plural_volume"])
    assert got["plural"].startswith("Plural wins clearly"), got
    assert got["grouped"].startswith("Mostly grouped"), got
    assert got["mixed"].startswith("Mixed"), got
    report(compare(pairs, volumes_from_response(stub("plural"))), A, "selftest")
    n = sqlite3.connect(t / "out" / "validation.db").execute("select count(*) from form_check").fetchone()[0]
    assert n == 20
    bad = {"tasks": [{"status_code": 40501, "status_message": "Invalid Field: keywords."}]}
    try: volumes_from_response(bad); raise AssertionError("should exit")
    except SystemExit: pass
    print("\nselftest OK: cleaning, banded random sample, both forms, stub API (plural / grouped / mixed verdicts), max-not-sum, SQLite + CSV, task failure.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    r = sub.add_parser("run")
    r.add_argument("--locations", required=True); r.add_argument("--singular", required=True); r.add_argument("--plural", required=True)
    r.add_argument("--n", type=int, default=40, help="rows in the sample (30-50 is enough); 2 keywords per row")
    r.add_argument("--seed", type=int, default=2026); r.add_argument("--keep-state", action="store_true")
    r.add_argument("--location-code", type=int, default=2840, help="DataForSEO location code (default 2840 = United States)")
    r.add_argument("--language", default="en")
    r.add_argument("--live", action="store_true", help="actually call the API (about $0.09 per task)")
    r.add_argument("--from-response", help="analyse a saved API response instead of calling the API ($0)")
    r.add_argument("--grouped-share", type=float, default=0.7); r.add_argument("--clear-share", type=float, default=0.7)
    r.add_argument("--out-dir", default=".")
    a = ap.parse_args()
    cmd_selftest() if a.cmd == "selftest" else cmd_run(a)


if __name__ == "__main__":
    main()
