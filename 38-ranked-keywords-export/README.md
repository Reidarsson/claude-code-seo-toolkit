# ranked_keywords_export.py: what your competitors rank for, filtered and stored

> Explained in [episode 38: Competitor Ranked Keywords Export with the DataForSEO API](https://aiseoindetail.com/episodes/38-competitor-ranked-keywords-export/?utm_source=github&utm_medium=repo&utm_campaign=ep38-readme) (video, transcript and free download).

From **AI SEO In Detail, Episode 38: Ranked Keywords Export: What Your Competitors Rank For** — youtube.com/@AISEOInDetail

You can't get a competitor's Search Console. DataForSEO Labs has an endpoint that returns the keywords a domain ranks for, from
its own stored results pages. It is fast and cheap, but it is a snapshot: treat each row as "was seen ranking here", not
"ranks here now".

**Cost: about $0.012 per request + $0.00012 per row on DataForSEO** when the episode was made. Check the current price list.
Four competitors at 5 000 rows each: 20 000 rows over 20 requests = **about $2.64**. A probe (the same call with limit 10) is
about one cent per domain. The default **calls nothing**: it prints the requests and the estimate. Write the estimate down
before the call. `--live` spends the money. `load` and `report` are free.

```bash
export DATAFORSEO_LOGIN="your-api-login"        # environment variables only; never in the file
export DATAFORSEO_PASSWORD="your-api-password"

python3 ranked_keywords_export.py selftest       # offline, stub API, no key needed
python3 ranked_keywords_export.py export --own example-shop.test \
    --competitors competitor-b.test competitor-d.test competitor-a.test big-marketplace.test    # estimate only, $0
python3 ranked_keywords_export.py export --own ... --competitors ... --probe --live              # about 1 cent per domain
python3 ranked_keywords_export.py export --own ... --competitors ... --live                      # the full pull
python3 ranked_keywords_export.py report         # rows and staleness per domain, $0
python3 ranked_keywords_export.py load           # rebuild the table from the cache, $0
```

Always run the probe first. It tells you if the location is right, the domain is spelled right, and the filters do what you
think. It also shows how many rows match, and what the full pull would cost at your cap. Probe rows are not stored in the table.

- **Filters run on DataForSEO's side, before you pay for rows.** Defaults from the episode: rank group 30 or better
  (`--max-rank`), volume at least 10 (`--min-volume`), organic only for the first pass (`--item-type`). Order: volume, highest first.
- `--max-rows-per-domain` (default 5 000, the episode's example) caps each domain. `--max-cost` (default $5) refuses a run with a
  higher estimate; that number is **a rule of thumb of this kit**. The estimate is an upper bound: it assumes every domain reaches its cap.
- **Paging:** one request per 1 000 rows, with an offset.
- **Target:** a bare domain, no `https`, no trailing slash. The script cleans this for you. Decide up front whether subdomains
  count: `--no-subdomains` limits the pull to the host itself and its `www` version. Look at the URLs in the probe: a big site can have a subdomain full of pages that have nothing to do with your topic. A full URL targets one page. `--path-like "/grinders/%"` limits a pull
  to a folder: use it when only one section of a big site competes with you, and run that domain on its own.
- **Your own domain is required** (`--own`), with the same settings. You have Search Console too, and that is better data, but
  for the comparison you want both sides from the same source, or differences in the data look like gaps.
- `--location-code` (default 2840, United States) and `--language` must match your market.

## What gets stored

`cache/raw_json/<domain>_<location>_<date>_<offset>.json`: the raw response, one file per request, written before any parsing,
next to a `.request.json` with the settings. If you need a field that wasn't parsed, you have it and don't pay again. A rerun on
the same day reuses these files, and refuses to mix them with different settings.

`ranked.db`, table `ranked_keywords`, one row per domain and keyword. The schema is in `ranked_keywords_schema.sql`:

`snapshot_date, domain, location, keyword, keyword_norm, search_volume, rank_group, rank_absolute, url, item_type, last_seen`

- `keyword_norm`: lowercase, trimmed, single spaces, punctuation stripped. The next episode joins on it.
- `rank_group` is the position among results of the same type. `rank_absolute` counts every element on the page. Sort by rank group.
- If a keyword comes back twice for a domain, the best rank group is kept.
- `export_log` is an extra table that holds each export's language and filters, so you can check they all match before you compare.
- Keep the snapshot date. Rerun in three months and compare: the schema file has a query for it.

## Staleness

`report` shows the oldest and newest `last_seen` per domain and the share older than `--stale-days` (default 90, **a rule of thumb
of this kit**). For patterns across thousands of keywords this doesn't matter. For the few keywords that drive a decision, check the
live results page. One more trap: if a competitor moved to a new domain, the old one can show rankings for a while. `report` prints
one URL per domain: open it and confirm that domain serves the page today.

## Not confirmed against the current DataForSEO documentation

The script has an offline test, and was run against the paid API in December 2026 (five domains). Before your first full pull, run the
probe and look at the first file in `cache/raw_json/`.

| Item | Status |
|---|---|
| Endpoint `/v3/dataforseo_labs/google/ranked_keywords/live`, `target`, `location_code`, `language_code`, `limit`, `order_by`, `keyword_data.keyword`, `keyword_data.keyword_info.search_volume`, `ranked_serp_element.serp_item.rank_group` and `.url` | Used by the author's own working scripts |
| `rank_absolute` and `type` under `serp_item`; `filters` syntax; `total_count` | Confirmed in a live response, December 2026 |
| `offset` | Named in the episode, not confirmed: no domain in the run needed a second page |
| `ranked_serp_element.last_updated_time` for the last seen date | Confirmed in a live response, December 2026 |
| `serp_item.domain` and `serp_item.relative_url` (used by `--no-subdomains` and `--path-like`) | Listed as filter fields by DataForSEO's `available_filters` endpoint, December 2026 |
| Offset limits on very deep paging; page or folder as `target` | Not confirmed |
| Prices and the 1 000 rows per request limit | From the episode. Check the current list |

---
All example domains are made up. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
