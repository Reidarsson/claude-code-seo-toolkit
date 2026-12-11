# Brand regex starter kit

> Explained in [episode 14: Branded vs Non-Branded Traffic in Search Console (Regex Filter)](https://aiseoindetail.com/episodes/14-branded-vs-non-branded-traffic/?utm_source=github&utm_medium=repo&utm_campaign=ep14-readme) (video, transcript and free download).

From **AI SEO In Detail, Episode 14: Branded vs Non-Branded Traffic** — youtube.com/@AISEOInDetail

Brand searches are driven by awareness (ads, word of mouth, press); non-brand searches are what SEO is for.
Mixed together the averages lie: brand queries sit near position 1 with a very high CTR and can hide a slow
decline in everything else. This kit gives you the pattern templates, a script that tests and applies them,
the SQL for an `is_brand` column and a monthly review checklist.

| File | What it is |
|---|---|
| `README.md` | Pattern templates, the API filter, SQL, the monthly checklist (this file) |
| `brand_regex.py` | `build` a pattern · `test` it on your queries · `classify` into SQLite and print the split |

`example-city-stats.com`, `examplecitystats` and `keyword-NNN` are placeholders. Put your own brand in — and keep
your real pattern out of anything you publish.

## 1. Pattern templates

Search Console uses RE2: **no lookahead/lookbehind, no backreferences.** In the interface it is the query filter →
*Custom (regex)*. Case-insensitive with `(?i)` at the start.

```text
# the name: spaces, a hyphen or nothing between the words
(?i)example[ -]?city[ -]?stats

# + joined form, + the domain (people type addresses into the search box)
(?i)example[ -]?city[ -]?stats|examplecitystats|example-city-stats\.com

# + misspellings you have actually SEEN (letters swap, drop, run together)
(?i)example[ -]?city[ -]?stats|examplecitystats|example-city-stats\.com|exmaple[ -]?city|example[ -]?city[ -]?stat\b

# + product names and trademarks only you use
(?i)...|yourproduct[ -]?name
```

Rules:
- **Full name plus seen misspellings. Never a common word alone.** If your brand is "example city stats", matching
  `stats` or `city stats` pulls in generic searches that have nothing to do with you.
- Brand + a generic word ("login", "contact", the site name + "pricing") is **still a brand search** — the full-name
  alternative already catches it, because the pattern matches anywhere in the query.
- `\b` ends a word, so `stat\b` matches "stat" but not "stats"/"statistics"; drop it if you want those too.
- Other companies' names behave like brand searches, just not yours — keep them in their own *competitor* pattern.

`brand_regex.py build` writes this for you and warns about short or generic alternatives:

```bash
python3 brand_regex.py build --name "example city stats" --domain example-city-stats.com \
    --alias examplecitystats --misspelling "exmaple city stats" > brand.txt
```

## 2. Find the misspellings you would never guess

Pull every query (query + page export). Brand searches look like this: **your home page, position ≈ 1, a very
high CTR.** `test` lists them for you when your pattern did not match them:

```bash
python3 brand_regex.py test --pattern-file brand.txt --queries queries.csv
```

`queries.csv` is a Search Console query export, or `python3 gsc_pull.py export --by query,page --out queries.csv` from
the Episode 4 kit (that one has the page column, which the home page check in section 3 needs).

Read two lists, ten minutes:
1. **Matched** — false alarms? Anything generic that slipped in?
2. **The top 100 NOT matched** (and the "likely missed brand" block) — brand searches you missed?

An empty "likely missed" list is a finding too: the site may live on non-brand search. Keep the pattern anyway,
so if that changes you see it as its own line.

## 3. Apply it

**In the interface:** query filter → Custom (regex) → *Matches regex* (brand) / *Doesn't match regex* (non-brand).

**In the API** — the same pattern as a dimension filter:

```json
{"dimensionFilterGroups": [{"filters": [
   {"dimension": "query", "operator": "includingRegex", "expression": "(?i)example[ -]?city[ -]?stats|examplecitystats"}
]}]}
```
Use `"operator": "excludingRegex"` for non-brand.

**Locally (my preference):** pull all queries once, store them, classify in the database. When you improve the
pattern next month, re-run it on the whole history and see exactly which query landed where.

```bash
python3 brand_regex.py classify --pattern-file brand.txt --competitor-pattern-file competitors.txt \
    --queries queries.csv --db brand.db --total-clicks 12345
```
`--total-clicks` = the period's total from the chart / Pages table. The difference to the sum of the query rows
is the **unclassified** group: rare queries Search Console hides for privacy (Episode 9). Report them as a third
group; don't guess. Most are long-tail and probably non-brand, but you can't prove it.

SQL for your own database (SQLite shown; table `gsc_queries` as the script creates it):

```sql
ALTER TABLE gsc_queries ADD COLUMN is_brand INTEGER DEFAULT 0;      -- if you keep your own schema
-- SQLite has no built-in regex: register one from Python
--   db.create_function("regexp", 2, lambda p, s: 1 if s and re.search(p, s) else 0)
UPDATE gsc_queries SET is_brand = CASE WHEN query REGEXP '(?i)example[ -]?city[ -]?stats|examplecitystats' THEN 1 ELSE 0 END;

-- the split, per bucket
SELECT bucket, SUM(clicks) AS clicks, SUM(impressions) AS impressions
FROM gsc_queries GROUP BY bucket;

-- brand share of classified clicks
SELECT 1.0 * SUM(CASE WHEN is_brand = 1 THEN clicks END) / SUM(clicks) FROM gsc_queries WHERE bucket IN ('brand','non-brand');

-- what to review: the newest queries the home page ranks first for, with the group they landed in
SELECT query, bucket, clicks, position FROM gsc_queries
WHERE position <= 1.5 AND page = 'https://example-city-stats.com/' ORDER BY clicks DESC LIMIT 50;
```

## 4. Reading the split

- **Non-brand clicks are your main SEO number.** Brand sits on its own line, next to your marketing activity.
- Run striking distance (Episode 10) and CTR underperformers (Episode 11) on **non-brand only** — a brand query
  at position 1 is never an opportunity and distorts the curves.
- A rising brand share is not always good news for SEO: either the brand is growing or non-brand is shrinking
  and brand is all that is left.
- Competitor-brand queries have a low CTR by nature; their own group keeps them out of the underperformer list.
- On a site with a known name the total tells you more about awareness than about SEO; on a site nobody looks up
  by name, the split mainly protects you from the day that changes.

## 5. Monthly review checklist (put it in your calendar)

- [ ] Pull the newest queries where your home page ranks first — did each land in the right group?
- [ ] Read the top 100 non-brand queries by clicks — any brand search or misspelling in there?
- [ ] New product, feature or trademark launched? Add it.
- [ ] New misspellings seen in the matched list? Add them (only ones you have actually seen).
- [ ] Brand + generic word ("login", "contact", "pricing") — in the brand group?
- [ ] Anything generic matched by mistake? Tighten the pattern.
- [ ] Re-run `classify` on the whole history; note the date and what you changed.
- [ ] Update the competitor pattern.
- [ ] Brand share and unclassified share: write both down.

## Pitfalls

- Too-broad patterns are the main trap. Test on all queries before you report anything.
- Don't try to classify anonymized queries — report them as unclassified.
- If your Search Console property offers a built-in brand filter, compare it with your own pattern. Keeping your
  own means you can see exactly what it includes.
- The pattern is also a secret of sorts: a real brand pattern names the real brand. Keep it out of public decks.

---
Free to use and modify. Standard library only, no keys, no network. No warranty.
The Pro Kit (aiseoindetail.com/pro-kit/) bundles every script and template from the series, maintained.
