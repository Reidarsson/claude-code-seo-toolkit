#!/usr/bin/env python3
"""intent_kit.py - label a keyword list by intent: rules first, a fixed-label classifier for the rest, a sample to check it.

From "AI SEO In Detail", Episode 21: Keyword Intent Classification at Scale (youtube.com/@AISEOInDetail).

COST (read this first): $0. This script calls no API and needs no key. It writes the classifier prompts as files; you run
them through Claude Code or another language model yourself, on your own account, and that usage is the only cost.

What it does:
  rules     labels the obvious keywords from intent_rules.json. Whole words only, so "buy" does not fire on "buyer's guide".
            A keyword that matches two labels ("best price") is NOT decided: it is a conflict and goes to the classifier.
            Only keywords new to the database are touched: label what's new, never relabel everything.
  batches   writes the waiting keywords as ready prompts, about 100 per batch.
  validate  checks one model answer. Is every label one of the six (five core labels plus unclear)? Is every confidence
            high, medium or low? Is every keyword in the batch returned exactly once? Good rows are stored; anything
            that fails stays waiting and is re-sent by the next "batches" run.
  sample    draws a random sample (default 50) to a blind CSV with no model answers in it. Label it yourself.
  score     compares your labels with the model's, shows where you disagree, logs the agreement rate with the date and
            the prompt version, and writes a CSV you can paste into intent-sample-sheet.xlsx.
  requeue   after you fix a definition: sends only the uncertain model rows back (default confidence low).
  export    writes intent_labels.csv and serp_list.csv (the "unclear" rows: check those on the results page).

Storage: SQLite table keyword_intent(keyword, label, confidence, source, prompt_version, labeled_at). source is "rule"
or "model". For rule rows prompt_version holds the version of the rule file, and confidence is "high" (a convention of
this kit: a rule either fires or it does not). Keywords are stored normalised: lowercase, trimmed, single spaces.

Typical run:
  python3 intent_kit.py selftest                                  # offline, no key, proves the logic on stub answers
  python3 intent_kit.py rules --input keywords.csv                # CSV with a "keyword" column, or plain first column
  python3 intent_kit.py batches --prompt classifier_prompt_v1.md  # writes batches/batch_0001.md + .json
  # run each batch_NNNN.md through your model, save the answer as answers/batch_NNNN.jsonl
  python3 intent_kit.py validate --batch batches/batch_0001.json --answer answers/batch_0001.jsonl
  python3 intent_kit.py batches --prompt classifier_prompt_v1.md  # re-sends whatever failed
  python3 intent_kit.py sample --n 50                             # then fill in the my_label column
  python3 intent_kit.py score --sample sample_blind.csv
  python3 intent_kit.py export

Requires: Python 3.9+, standard library only.
"""
import argparse, collections, csv, datetime as dt, json, pathlib, random, re, sqlite3, sys, tempfile

sys.dont_write_bytecode = True
RULE_LABELS = ("informational", "commercial", "transactional", "navigational", "local")   # the five core labels
ALL_LABELS = RULE_LABELS + ("unclear",)
CONFIDENCE = ("high", "medium", "low")
PAGE_TYPE = {"informational": "guide", "commercial": "comparison or review", "transactional": "product or category page",
             "navigational": "brand page (leave alone unless the brand is yours)",
             "local": "location page + Google Business Profile", "unclear": "check the results page"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS keyword_intent(keyword TEXT PRIMARY KEY, label TEXT NOT NULL, confidence TEXT NOT NULL,
    source TEXT NOT NULL, prompt_version TEXT NOT NULL, labeled_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pending(keyword TEXT PRIMARY KEY, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS quality_log(checked_at TEXT, prompt_versions TEXT, n INTEGER, agreed INTEGER, rate REAL, top_boundary TEXT);
"""


def norm(k):
    return re.sub(r"\s+", " ", (k or "").strip().lower())


def today():
    return dt.date.today().isoformat()


def connect(path):
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    return db


# ---------------------------------------------------------------- rules
def load_rules(path):
    r = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    unknown = set(r["labels"]) - set(RULE_LABELS)
    if unknown:
        sys.exit(f"Unknown label in the rule file: {sorted(unknown)}. Allowed: {RULE_LABELS}")
    return r


def compile_rules(rules):
    out = {}
    for label, pats in rules["labels"].items():
        out[label] = [(p, re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, p.lower().split())) + r"(?!\w)")) for p in pats]
    return out, [norm(x) for x in rules.get("ignore", [])]


def classify_by_rules(keyword, compiled, ignore):
    """returns (labels that fired, patterns that fired)"""
    text = keyword
    for phrase in ignore:
        text = text.replace(phrase, " ")
    labels, hits = [], []
    for label, pats in compiled.items():
        fired = [p for p, rx in pats if rx.search(text)]
        if fired:
            labels.append(label); hits += fired
    return labels, hits


def read_keywords(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        return []
    head = [c.strip().lower() for c in rows[0]]
    col, start = (head.index("keyword"), 1) if "keyword" in head else (0, 0)
    seen, out = set(), []
    for r in rows[start:]:
        k = norm(r[col]) if len(r) > col else ""
        if k and k not in seen:
            seen.add(k); out.append(k)
    return out


def cmd_rules(a):
    rules = load_rules(a.rules)
    compiled, ignore = compile_rules(rules)
    db = connect(a.db)
    known = {r[0] for r in db.execute("SELECT keyword FROM keyword_intent UNION SELECT keyword FROM pending")}
    kws = read_keywords(a.input)
    new = [k for k in kws if k not in known]
    labeled, conflict, none = 0, 0, 0
    hits = collections.Counter()
    for k in new:
        labels, fired = classify_by_rules(k, compiled, ignore)
        hits.update(fired)
        if len(labels) == 1:
            db.execute("INSERT INTO keyword_intent VALUES(?,?,?,?,?,?)", (k, labels[0], "high", "rule", rules.get("version", "rules"), today()))
            labeled += 1
        elif labels:
            db.execute("INSERT INTO pending VALUES(?,?)", (k, "conflict: " + "+".join(labels)))
            conflict += 1
        else:
            db.execute("INSERT INTO pending VALUES(?,?)", (k, "no rule"))
            none += 1
    db.commit()
    print(f"{len(kws)} keywords, {len(kws) - len(new)} already known and left alone, {len(new)} new.")
    print(f"Labeled by rule: {labeled}   Conflict: {conflict}   No rule: {none}   -> {conflict + none} go to the classifier.")
    print("Pattern hits (a pattern with a surprising count is the first thing to read):")
    for p, n in hits.most_common(20):
        print(f"  {n:>6}  {p}")
    return labeled, conflict, none


# ---------------------------------------------------------------- batches
def prompt_version(text):
    m = re.search(r"^prompt_version:\s*(\S+)", text, re.M)
    if not m:
        sys.exit("The prompt file needs a line 'prompt_version: N' so every label can be traced to it.")
    return m.group(1)


def cmd_batches(a):
    template = pathlib.Path(a.prompt).read_text(encoding="utf-8")
    version = prompt_version(template)
    if "{{KEYWORDS}}" not in template:
        sys.exit("The prompt file has no {{KEYWORDS}} slot.")
    db = connect(a.db)
    waiting = [r[0] for r in db.execute("SELECT keyword FROM pending ORDER BY keyword")]
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    start = 1 + len(list(out.glob("batch_*.json")))
    files = []
    for i in range(0, len(waiting), a.size):
        chunk = waiting[i:i + a.size]
        name = f"batch_{start + i // a.size:04d}"
        (out / f"{name}.md").write_text(template.replace("{{KEYWORDS}}", "\n".join(chunk)), encoding="utf-8")
        (out / f"{name}.json").write_text(json.dumps({"prompt_version": version, "keywords": chunk}, ensure_ascii=False, indent=0), encoding="utf-8")
        files.append(name)
    print(f"{len(waiting)} waiting keywords -> {len(files)} batches in {out}/ (prompt version {version}).")
    return files


# ---------------------------------------------------------------- validate
def parse_answer(text):
    """accepts one JSON object per line, or one JSON array; a stray code fence is removed. returns (items, problems)"""
    text = re.sub(r"^\s*```[a-zA-Z]*\s*$", "", text, flags=re.M).strip()
    try:
        whole = json.loads(text)
        if isinstance(whole, list):
            return whole, []
        if isinstance(whole, dict):
            return [whole], []
    except ValueError:
        pass
    items, problems = [], []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            items.append(json.loads(line))
        except ValueError:
            problems.append(f"line {n}: not valid JSON")
    return items, problems


def check_answer(expected, items):
    """returns (good {keyword: (label, confidence)}, problems). A keyword with any problem is not good."""
    want = set(expected)
    counts = collections.Counter()
    problems, candidates = [], {}
    for it in items:
        if not isinstance(it, dict):
            problems.append(f"not an object: {it!r}"); continue
        k = norm(str(it.get("keyword", "")))
        counts[k] += 1
        if k not in want:
            problems.append(f"not in this batch: {k!r}"); continue
        label, conf = str(it.get("label", "")).lower(), str(it.get("confidence", "")).lower()
        if label not in ALL_LABELS:
            problems.append(f"{k!r}: label {label!r} is not one of {', '.join(ALL_LABELS)}"); continue
        if conf not in CONFIDENCE:
            problems.append(f"{k!r}: confidence {conf!r} is not high, medium or low"); continue
        candidates[k] = (label, conf)
    for k in sorted(want):
        if counts[k] == 0:
            problems.append(f"missing: {k!r}")
        elif counts[k] > 1:
            problems.append(f"returned {counts[k]} times: {k!r}")
            candidates.pop(k, None)
    return candidates, problems


def cmd_validate(a):
    batch = json.loads(pathlib.Path(a.batch).read_text(encoding="utf-8"))
    items, problems = parse_answer(pathlib.Path(a.answer).read_text(encoding="utf-8"))
    good, more = check_answer(batch["keywords"], items)
    problems += more
    db = connect(a.db)
    for k, (label, conf) in good.items():
        db.execute("INSERT OR REPLACE INTO keyword_intent VALUES(?,?,?,?,?,?)", (k, label, conf, "model", str(batch["prompt_version"]), today()))
        db.execute("DELETE FROM pending WHERE keyword=?", (k,))
    db.commit()
    print(f"{a.answer}: {len(good)} of {len(batch['keywords'])} stored, {len(batch['keywords']) - len(good)} still waiting.")
    for p in problems[:30]:
        print("  PROBLEM:", p)
    if len(problems) > 30:
        print(f"  ... and {len(problems) - 30} more")
    if problems:
        print("Run 'batches' again to re-send what failed.")
    return len(good), problems


# ---------------------------------------------------------------- sample + score
def cmd_sample(a):
    db = connect(a.db)
    where = "" if a.include_rules else "WHERE source='model'"
    rows = [r[0] for r in db.execute(f"SELECT keyword FROM keyword_intent {where} ORDER BY keyword")]
    if not rows:
        sys.exit("Nothing to sample yet.")
    picks = random.Random(a.seed).sample(rows, min(a.n, len(rows)))
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["keyword", "my_label"])
        w.writerows([k, ""] for k in picks)
    print(f"{len(picks)} random rows -> {a.out}. No model answers in the file: fill in my_label yourself, then run score.")
    return picks


def cmd_score(a):
    with open(a.sample, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    bad = [r["keyword"] for r in rows if norm(r.get("my_label")) not in ALL_LABELS]
    if bad:
        sys.exit(f"{len(bad)} rows have no valid my_label, for example {bad[0]!r}. Allowed: {', '.join(ALL_LABELS)}")
    db = connect(a.db)
    model = {r[0]: r[1:] for r in db.execute("SELECT keyword, label, prompt_version FROM keyword_intent")}
    compared, boundaries, versions = [], collections.Counter(), set()
    for r in rows:
        k, mine = norm(r["keyword"]), norm(r["my_label"])
        if k not in model:
            sys.exit(f"Not in the database: {k!r}")
        label, version = model[k]
        versions.add(str(version))
        compared.append((k, mine, label))
        if mine != label:
            boundaries[" vs ".join(sorted((mine, label)))] += 1
    agreed = sum(m == l for _, m, l in compared)
    rate = agreed / len(compared)
    top = boundaries.most_common(1)[0][0] if boundaries else ""
    print(f"Agreement: {agreed}/{len(compared)} = {rate:.0%}   prompt version(s): {', '.join(sorted(versions))}")
    for b, n in boundaries.most_common():
        print(f"  {n:>3} disagreements on: {b}")
    if top:
        print("Fix the definition or add an example for the top boundary, then requeue only the uncertain rows.")
    db.execute("INSERT INTO quality_log VALUES(?,?,?,?,?,?)", (today(), ",".join(sorted(versions)), len(compared), agreed, rate, top))
    db.commit()
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["keyword", "my_label", "model_label"]); w.writerows(compared)
    print(f"Written: {a.out} (paste into the Sample tab of intent-sample-sheet.xlsx). Logged in quality_log.")
    return agreed, len(compared), top


def cmd_requeue(a):
    wanted = [c.strip() for c in a.confidence.split(",") if c.strip()]
    if set(wanted) - set(CONFIDENCE):
        sys.exit("--confidence takes high, medium, low, comma separated.")
    db = connect(a.db)
    marks = ",".join("?" * len(wanted))
    rows = [r[0] for r in db.execute(f"SELECT keyword FROM keyword_intent WHERE source='model' AND label<>'unclear' AND confidence IN ({marks})", wanted)]
    for k in rows:
        db.execute("DELETE FROM keyword_intent WHERE keyword=?", (k,))
        db.execute("INSERT OR REPLACE INTO pending VALUES(?,?)", (k, "requeued"))
    db.commit()
    print(f"{len(rows)} rows back in the queue (confidence {a.confidence}). 'unclear' rows stay: they belong on the SERP list.")
    return rows


def cmd_export(a):
    db = connect(a.db)
    out = pathlib.Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    cols = ["keyword", "label", "confidence", "source", "prompt_version", "labeled_at"]
    rows = list(db.execute(f"SELECT {','.join(cols)} FROM keyword_intent ORDER BY label, keyword"))
    with open(out / "intent_labels.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(cols); w.writerows(rows)
    unclear = [r for r in rows if r[1] == "unclear"]
    with open(out / "serp_list.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["keyword", "why"]); w.writerows([r[0], "unclear from text: check the results page"] for r in unclear)
    c = collections.Counter(r[1] for r in rows)
    waiting = db.execute("SELECT count(*) FROM pending").fetchone()[0]
    print(f"{'label':<15}{'keywords':>9}  page type (a hypothesis: confirm against the results page)")
    for label in ALL_LABELS:
        print(f"{label:<15}{c[label]:>9}  {PAGE_TYPE[label]}")
    print(f"Still waiting for a label: {waiting}. Written: {out / 'intent_labels.csv'}, {out / 'serp_list.csv'}")
    return c


# ---------------------------------------------------------------- selftest
def cmd_selftest():
    t = pathlib.Path(tempfile.mkdtemp(prefix="intent-"))
    rules = {"version": "rules-test", "ignore": ["stove top"], "labels": {
        "informational": ["how", "what", "why", "guide"], "commercial": ["best", "vs", "versus", "review", "reviews", "top"],
        "transactional": ["buy", "price", "prices", "cheap", "coupon", "coupons"], "navigational": ["example-shop"],
        "local": ["near me", "nearby"]}}
    (t / "rules.json").write_text(json.dumps(rules))
    compiled, ignore = compile_rules(rules)
    lab = lambda k: classify_by_rules(k, compiled, ignore)[0]
    assert lab("buy burr grinder") == ["transactional"]
    assert lab("buyer's grinder") == []                                                 # whole word: buy does not fire on buyer's
    assert lab("buyer's guide") == ["informational"]                                    # guide fires, buy does not
    assert lab("best price") == ["commercial", "transactional"]                         # two rules: a conflict, not a pick
    assert lab("espresso repair near me") == ["local"] and lab("coffee roaster nearby") == ["local"]
    assert lab("buy grinder near me") == ["transactional", "local"]                     # two labels: a conflict
    assert lab("stove top espresso maker") == []                                        # ignore list
    assert lab("example-shop login") == ["navigational"] and lab("burr grinder") == []
    kws = ["how to descale an espresso machine", "best espresso grinder", "buy burr grinder", "example-shop login", "best price",
           "burr grinder", "espresso machine", "coffee scale", "gooseneck kettle", "coffee mill"]
    (t / "kw.csv").write_text("keyword,volume\n" + "".join(f"{k},10\n" for k in kws) + "BEST  Espresso grinder ,10\n")
    prompt = "prompt_version: 7\nLabels here.\n{{KEYWORDS}}\n"
    (t / "p.md").write_text(prompt)
    class A: pass
    a = A(); a.input = t / "kw.csv"; a.rules = t / "rules.json"; a.db = t / "i.db"
    a.prompt = t / "p.md"; a.out = t / "batches"; a.size = 4
    assert cmd_rules(a) == (4, 1, 5)                                                    # normalised duplicate dropped
    assert cmd_rules(a) == (0, 0, 0)                                                    # label only what's new
    files = cmd_batches(a)
    assert len(files) == 2                                                              # 6 waiting, 4 per batch
    b1 = json.loads((t / "batches" / "batch_0001.json").read_text())
    assert b1["prompt_version"] == "7" and "{{KEYWORDS}}" not in (t / "batches" / "batch_0001.md").read_text()
    # stub model answer with every kind of fault
    k = b1["keywords"]
    ans = [{"keyword": k[0], "label": "commercial", "confidence": "high"},
           {"keyword": k[1], "label": "shopping", "confidence": "high"},                # invented label
           {"keyword": k[2], "label": "unclear", "confidence": "maybe"},                # bad confidence
           {"keyword": "espresso tamper", "label": "commercial", "confidence": "low"}]  # not in batch; k[3] missing
    (t / "a1.jsonl").write_text("```json\n" + "\n".join(json.dumps(x) for x in ans) + "\nthis line is not json\n```\n")
    a.batch = t / "batches" / "batch_0001.json"; a.answer = t / "a1.jsonl"
    n, probs = cmd_validate(a)
    assert n == 1 and len(probs) == 5, probs
    db = connect(a.db)
    assert db.execute("SELECT count(*) FROM pending").fetchone()[0] == 5
    dup = [{"keyword": x, "label": "unclear", "confidence": "low"} for x in (k[1], k[1])]
    assert check_answer([k[1]], dup)[0] == {} and "returned 2 times" in check_answer([k[1]], dup)[1][0]
    assert parse_answer(json.dumps(ans[:1]))[0] == ans[:1]                              # a JSON array is accepted too
    loc = [{"keyword": "espresso repair near me", "label": "Local", "confidence": "high"}]
    assert check_answer(["espresso repair near me"], loc) == ({"espresso repair near me": ("local", "high")}, [])   # local is a core label
    assert "not one of" in check_answer(["x"], [{"keyword": "x", "label": "shopping", "confidence": "high"}])[1][0]
    # the failed rows are re-sent, this time answered correctly
    a.out = t / "batches2"; a.size = 100
    files = cmd_batches(a)
    b2 = json.loads((t / "batches2" / "batch_0001.json").read_text())
    assert len(files) == 1 and len(b2["keywords"]) == 5
    good = {w: ("unclear", "low") if w == "burr grinder" else ("commercial", "low" if w == "coffee mill" else "high") for w in b2["keywords"]}
    (t / "a2.jsonl").write_text("\n".join(json.dumps({"keyword": w, "label": l, "confidence": c}) for w, (l, c) in good.items()))
    a.batch = t / "batches2" / "batch_0001.json"; a.answer = t / "a2.jsonl"
    assert cmd_validate(a)[0] == 5
    assert db.execute("SELECT count(*) FROM pending").fetchone()[0] == 0
    row = db.execute("SELECT label, source, prompt_version FROM keyword_intent WHERE keyword='buy burr grinder'").fetchone()
    assert row == ("transactional", "rule", "rules-test")
    assert db.execute("SELECT source, prompt_version FROM keyword_intent WHERE keyword='coffee mill'").fetchone() == ("model", "7")
    # blind sample, score, log
    a.n = 4; a.seed = 7; a.include_rules = False; a.out = t / "blind.csv"
    picks = cmd_sample(a)
    assert picks == cmd_sample(a) and "commercial" not in (t / "blind.csv").read_text()  # reproducible and blind
    with open(t / "blind.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["keyword", "my_label"])
        labels = dict(db.execute("SELECT keyword, label FROM keyword_intent"))
        for i, p in enumerate(picks):
            w.writerow([p, "transactional" if i == 0 and labels[p] != "transactional" else labels[p]])
    a.sample = t / "blind.csv"; a.out = t / "compared.csv"
    agreed, n, top = cmd_score(a)
    assert (agreed, n) == (3, 4) and top
    assert db.execute("SELECT n, agreed FROM quality_log").fetchone() == (4, 3)
    # requeue only the uncertain rows; unclear stays
    a.confidence = "low"
    assert cmd_requeue(a) == ["coffee mill"]
    # export
    a.out_dir = t / "out"
    c = cmd_export(a)
    assert c["unclear"] == 1 and "burr grinder" in (t / "out" / "serp_list.csv").read_text()
    with open(t / "local.csv", "w", newline="") as f:                                   # score accepts local as my_label
        w = csv.writer(f); w.writerow(["keyword", "my_label"]); w.writerow(["espresso machine", "local"])
    a.sample = t / "local.csv"; a.out = t / "compared2.csv"
    assert cmd_score(a)[:2] == (0, 1)
    here = pathlib.Path(__file__).resolve().parent
    if (here / "intent_rules.json").exists():
        real = load_rules(here / "intent_rules.json"); cr, ig = compile_rules(real)
        assert classify_by_rules("best price", cr, ig)[0] == ["commercial", "transactional"]
        assert classify_by_rules("espresso repair near me", cr, ig)[0] == ["local"]
    if (here / "classifier_prompt_v1.md").exists():
        tx = (here / "classifier_prompt_v1.md").read_text(encoding="utf-8")
        assert prompt_version(tx) == "1" and "{{KEYWORDS}}" in tx
        assert all(f"- {lb}:" in tx for lb in ALL_LABELS), "the prompt must define every label"
        assert "bare product or category name" in tx and "is commercial" in tx
    print("\nselftest OK: whole-word rules, local label, conflicts, new rows only, batches, validation faults (label, confidence, missing, "
          "duplicate, extra, bad JSON), re-send, blind sample, agreement log, requeue, SERP list.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    def add(name, fn):
        p = sub.add_parser(name); p.set_defaults(fn=fn); p.add_argument("--db", default="intent.db"); return p
    p = add("rules", cmd_rules); p.add_argument("--input", required=True); p.add_argument("--rules", default="intent_rules.json")
    p = add("batches", cmd_batches); p.add_argument("--prompt", default="classifier_prompt_v1.md")
    p.add_argument("--size", type=int, default=100); p.add_argument("--out", default="batches")
    p = add("validate", cmd_validate); p.add_argument("--batch", required=True); p.add_argument("--answer", required=True)
    p = add("sample", cmd_sample); p.add_argument("--n", type=int, default=50); p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--out", default="sample_blind.csv"); p.add_argument("--include-rules", action="store_true", help="sample rule rows too")
    p = add("score", cmd_score); p.add_argument("--sample", required=True); p.add_argument("--out", default="sample_compared.csv")
    p = add("requeue", cmd_requeue); p.add_argument("--confidence", default="low", help="comma list, for example low,medium")
    p = add("export", cmd_export); p.add_argument("--out-dir", default=".")
    a = ap.parse_args()
    cmd_selftest() if a.cmd == "selftest" else a.fn(a)


if __name__ == "__main__":
    main()
