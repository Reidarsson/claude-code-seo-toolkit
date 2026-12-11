# Keyword gap query pack: what they really have, that you really don't

> Explained in [episode 39: Competitor Keyword Analysis: Find Your Real Keyword Gap](https://aiseoindetail.com/episodes/39-competitor-keyword-gap-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep39-readme) (video, transcript and free download).

From **AI SEO In Detail, Episode 39: Keyword Gap: What They Have and You Don't** — youtube.com/@AISEOInDetail

Their keywords minus yours gives you thousands of "gaps". Most of them aren't: some are the same keyword written differently, some
are brand names, some you already rank for, and some are positions from months ago. This pack turns the raw difference into a short
list you can act on: normalize, split, filter, check your own data, then verify.

| File | What it does |
|---|---|
| `keyword_gap.sql` | The SQL: missing / weak / shared, the Search Console join, the shortlist. Reads `ranked_keywords` from episode 38 |
| `keyword_gap.py` | `normalize_keyword()`, the variant rule, the filters, the funnel, and the live check. Runs the SQL file, so keep them together |
| `brand_patterns.example.csv` | The format for your brand list, with made-up rows |

**Cost:** the `gap` step is local and **$0**. The `verify` step makes one live SERP call per keyword at depth 30: about $0.008 each on
DataForSEO in December 2026, so **40 keywords = about $0.32**. Check the current price list. It is a **dry run** by default;
`--live` spends the money.

```bash
python3 keyword_gap.py selftest                  # offline, stub API, no key needed
python3 keyword_gap.py gap --db ranked.db --own example-shop.test \
    --competitors competitor-b.test competitor-d.test competitor-a.test \
    --gsc queries.csv --brands brand_patterns.csv --topic-exclude off_topic.txt --min-volume 50    # $0

export DATAFORSEO_LOGIN="your-api-login"        # environment variables only; never in the file
export DATAFORSEO_PASSWORD="your-api-password"
python3 keyword_gap.py verify --own example-shop.test            # dry run, $0
python3 keyword_gap.py verify --own example-shop.test --live     # about $0.32 for 40 keywords
```

`--competitors`: your core competitors and content benchmarks from episode 36. A keyword that only a content benchmark ranks for
is weaker evidence than one a core competitor ranks for; the competitor list in the output shows which is which.

## The three groups

- **Missing:** at least one competitor ranks, you don't appear. Usually you need a page.
- **Weak:** you rank, far behind. Improve the page, don't build a new one. The rule from the episode: **the best competitor is in the
  top ten and you are more than ten positions behind.** Keep it the same on every rerun (`--weak-top`, `--weak-behind`).
- **Shared:** everything else where you both rank. Not a gap, but keep it: it shows where you're competitive (`keyword_groups.csv`).

## Normalize before you compare

`normalize_keyword()`: lowercase, trimmed, single spaces, punctuation stripped. It is the same function that filled `keyword_norm` in
episode 38. Then close variants: when two forms (a final s, or the same words in another order) show **exactly the same volume**, they
are very likely one synonym group in Google's data. They are treated as one keyword and the volume is **never added**. When the volumes
differ they are different searches and stay apart. Merged pairs go to `synonym_groups.csv`. Forms that differ in other ways are not
caught; the rule stays deliberately cautious.

## The funnel

The script prints it, from rows down to the keywords to verify. Filters, in order:

1. **Same settings:** the run stops if the exports differ in location, snapshot, language or filters. Use `--no-subdomains` on every
   export in episode 38, or on none.
2. **Search Console** (`--gsc`, free, and the best source for your own site): a query export with `query` or `Top queries`, `Impressions`
   and `Position`. Anything with real impressions moves from missing to weak. "Real" here is at least 10 impressions
   (`--gsc-min-impressions`), **a rule of thumb of this kit**.
3. **Brands** (`--brands`): rows matching a competitor's name or product lines are dropped.
4. **Topic** (`--topic-include` / `--topic-exclude`, text files with one term per line): a coffee shop doesn't need tea keywords.
5. **Competitor position:** at least one competitor in the top ten.
6. **Volume:** above a floor you choose (`--min-volume`). The default of 10 is only the measurement floor from episode 19, so set your own.
7. **Two or more competitors** (`--min-competitors`): the strongest single signal. One competitor could be luck or an old article.

## Verify with the live SERP

`verify` takes the top of `gap_shortlist.csv` (default 40, ordered by competitors ranking, then volume; that order is only for choosing
what to verify, a real score comes in episode 43). For each keyword it checks: is the competitor still there, is it the same URL, are you
in the top 30? Raw responses go to `cache/serp_live/` before parsing, and a rerun on the same day doesn't pay twice.

- **ok:** a listed competitor is in the top ten with the same URL.
- **url changed:** still in the top ten with another URL. Kept, with the new URL. The SERP can't tell you if the old page was removed: open it.
- **competitor dropped:** no listed competitor in the top ten any more. Not in the output list. Using the top ten here is this kit's choice,
  to match the filter above.
- **You were found:** your page is in the top 30, so the row moves to weak. You just saved yourself a new page.

`gap_verified.csv`, one row per keyword: keyword, group, competitors ranking, best competitor position, competitor URL, volume, verified
date, plus the check result and your position. `gap_checks.csv` holds every row checked. There is no score yet, and a keyword list can't
show a whole type of page you don't have. Those come next.

## Without the Python

`keyword_gap.sql` also runs on its own in any SQLite client: the parameters are listed at the top. You'll then skip the variant merge, and you
remove brand and topic rows yourself. The file needs SQLite 3.25+ with JSON functions.

## Not confirmed against the current DataForSEO documentation

The script was tested against a stub API only. No paid call was made to build this kit. The endpoint `/v3/serp/google/organic/live/advanced`,
the request fields `keyword`, `location_code`, `language_code`, `device`, `depth`, and the item fields `type`, `rank_group`, `domain`, `url`
follow the episode 27 script and are not confirmed against the current documentation. The price is from December 2026. The `verify` step
checks desktop results.

---
All keywords and domains in the examples are made up. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.

## Update, November 2026: real URLs instead of google.com/goto

Since August 2026 Google wraps the links in its results in `google.com/goto` redirects, so a Live SERP request can return `google.com` as the domain of every result. The scripts now send `"resolve_goto_urls": true`, which makes DataForSEO follow the redirects and return the real destination URLs. It adds at least 40 seconds per Live request (at most 260), so the network timeout is 300 seconds. There is no extra charge. If you already have results with goto links, the free endpoint `POST /v3/appendix/goto_url_converter` converts up to 100 of them per request.

## Update, December 2026: poisoned results and current prices

Google can serve automated requests a results page that differs from what people see. The scripts now also send `"resolve_poisoned_results": true`, which makes DataForSEO detect and fix such pages. It adds one base price per request. The base price for live results is now $0.002 per 10 results, so one request costs about **$0.004 at depth 10, $0.006 at depth 20 and $0.008 at depth 30**. The videos quote the prices from when they were recorded ($0.003 at depth 10). Check the current price list before a large run.
