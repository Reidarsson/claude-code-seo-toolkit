# serp_snapshot.py: live results pages as dated snapshots

> Explained in [episode 27: DataForSEO SERP API: Get Live Google Results in Python](https://aiseoindetail.com/episodes/27-dataforseo-serp-api-live/?utm_source=github&utm_medium=repo&utm_campaign=ep27-readme) (video, transcript and free download).

From **AI SEO In Detail, Episode 27: Live SERP API, Get Real Results Programmatically** (youtube.com/@AISEOInDetail)

A screenshot of a results page can't be sorted, filtered or compared. This script fetches live Google results through the
DataForSEO API, sorts each page by item type, and stores it twice: the raw response as a file, the parsed items as rows.

**Cost: one live request per keyword, about $0.004 at depth 10, $0.006 at depth 20 and $0.008 at depth 30** (December
2026, check current pricing). 400 keywords is about $1.60 at depth 10, $2.40 at depth 20 and $3.20 at depth 30. The default
is a **dry run** that prints keywords x price, and the minimum run time, and calls nothing. `--live` prints the same sum and waits for you to type `yes`. `parse`, `report`
and `selftest` cost nothing.

```bash
export DATAFORSEO_LOGIN="your-api-login"        # environment variables only; never in the file
export DATAFORSEO_PASSWORD="your-api-password"

python3 serp_snapshot.py selftest                # offline, stub API, no key needed
python3 serp_snapshot.py fetch --keywords keywords.txt --location-code 2840 \
    --language en --device mobile --depth 10    # dry run, $0
python3 serp_snapshot.py fetch ... --live        # asks for a yes, then spends the money
python3 serp_snapshot.py parse                   # rebuild the tables from cache/, $0
python3 serp_snapshot.py report                  # who ranks, features, first organic, $0
```

- `keywords.txt`: one keyword per line, exactly as a person would type it.
- **Location, language, device and depth have no defaults.** Forgetting one gives no error, only slightly wrong
  conclusions. Give the location as `--location-code` (2840 = United States) or `--location-name`, and use the same form
  every run: it is stored as you passed it, so `2840` and a name count as two different settings.
- **Depth is 10, 20 or 30**, the three depths with a known price. Depth counts every element on the page, features
  included, so depth 10 often returns only 6 to 9 organic results. Use 10 for reading features, intent and who ranks,
  **20 when an exact position or an absence matters** ("are we in the top 10?"), 30 when you need pages two and three.
- Stdlib only, Python 3.9+. One task per request, with a pause of 0.5 seconds between requests (`--pause`).
- **Run time: each request takes at least about 40 seconds**, up to 260, because DataForSEO waits while it resolves Google's
  redirect links (`resolve_goto_urls`, see the update below). Requests run one at a time, so 100 keywords take over an
  hour and 400 keywords take five hours or more. Split a big list into batches you can leave running. Cached pages are
  skipped, so a stopped run can be restarted with the same command.
- After a run it prints the real price per task. If it differs from the estimate, the price list has changed: pass `--price`.

## What is stored

`cache/serp/YYYY-MM/<keyword>_<location>_<device>_<date>_<hash>.json` is your receipt: the raw response, written before any
parsing. A field you did not parse today can be parsed later without paying again. Run the same command twice on one day
and the cached pages are skipped, so you never pay twice for the same page.

`seo.db` (SQLite) has two tables. One results page is one snapshot.

| Table | Columns |
|---|---|
| `serp_items`, one row per item | snapshot_id, keyword, location, device, date, type, rank_group, rank_absolute, domain, url, title |
| `serp_snapshots`, one row per page | snapshot_id, keyword, location, language, device, depth, date, status_code, status_message, cost, item_types, cache_file |

`snapshot_id` is a hash of keyword, location, language, device, depth and date. The settings are on every row because
snapshots taken with different settings must never be compared.

## Reading the data

- **`rank_group`** is the position within its own type. **`rank_absolute`** is the position among all elements on the page.
  The third organic result has rank group 3, and rank absolute 6 if three elements come first. Never mix them in one report.
- Never assume the first item is the first organic result. The parser sorts by type first, positions kept.
- Neither position matches Search Console's average position. Search Console averages over many searches, devices and
  days; the API gives one snapshot. Use the API to see what the page looks like and Search Console to see what happened.
- `item_types` lists a page's elements without opening any item: a quick way to flag keywords with a map, a video row or
  an AI summary.

```sql
-- One location, one device, the latest date. Change the two values, then run the queries below.
CREATE TEMP VIEW k AS SELECT * FROM serp_items
WHERE location = '2840' AND device = 'mobile'
  AND date = (SELECT MAX(date) FROM serp_items WHERE location = '2840' AND device = 'mobile');

-- Who ranks most often across my keywords?
SELECT domain, COUNT(*) AS slots FROM k WHERE type = 'organic' AND rank_group <= 10
GROUP BY domain ORDER BY slots DESC LIMIT 30;

-- Which keywords have a video row?
SELECT DISTINCT keyword FROM k WHERE type = 'video';

-- Where does the first organic result start?
SELECT keyword, MIN(rank_absolute) AS first_organic FROM k WHERE type = 'organic'
GROUP BY keyword ORDER BY first_organic DESC;

-- The latest date against the one before, keyword by keyword, same settings only
SELECT a.keyword, a.rank_group AS before, b.rank_group AS after
FROM serp_items a JOIN k b
  ON a.keyword = b.keyword AND a.location = b.location AND a.device = b.device AND a.domain = b.domain AND a.type = b.type
WHERE a.date = (SELECT MAX(date) FROM serp_items WHERE date < (SELECT MAX(date) FROM k) AND location = '2840' AND device = 'mobile')
  AND a.type = 'organic' AND a.domain = 'example-shop.test';
```

## When a task fails

A request can succeed while a single task fails, for example because of a misspelled location. The script checks every
task. Failed keywords go to `failed_tasks.txt` and their response is kept as `*.failed.json`. Retry only those:
`--keywords failed_tasks.txt` with the same settings. After 5 failed requests in a row it stops and lists the rest; that
number is a rule of thumb of this kit.

## What was and was not checked

The selftest runs offline against a stub. **This kit was built without a live call**, so nothing here was confirmed against
a real response or the current documentation. The endpoint, `rank_group`, `rank_absolute`, `type`, `items`, `item_types`,
`cost`, per-task `status_code` and location code 2840 follow the episode and earlier kits in this series. Before a big run,
fetch one keyword and open the file in `cache/`. If a task has no `cost` of its own, the script uses the response total.

---
All domains and keywords in the selftest are made up. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.

## Update, November 2026: real URLs instead of google.com/goto

Since August 2026 Google wraps the links in its results in `google.com/goto` redirects, so a Live SERP request can return `google.com` as the domain of every result. The scripts now send `"resolve_goto_urls": true`, which makes DataForSEO follow the redirects and return the real destination URLs. It adds at least 40 seconds per Live request (at most 260), so the network timeout is 300 seconds. There is no extra charge. If you already have results with goto links, the free endpoint `POST /v3/appendix/goto_url_converter` converts up to 100 of them per request.

## Update, December 2026: poisoned results and current prices

Google can serve automated requests a results page that differs from what people see. The scripts now also send `"resolve_poisoned_results": true`, which makes DataForSEO detect and fix such pages. It adds one base price per request. The base price for live results is now $0.002 per 10 results, so one request costs about **$0.004 at depth 10, $0.006 at depth 20 and $0.008 at depth 30**. The videos quote the prices from when they were recorded ($0.003 at depth 10). Check the current price list before a large run.
