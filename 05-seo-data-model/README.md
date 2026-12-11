# seo_data_model.sql + normalize_url.py — one data model for Search Console, GA4 and DataForSEO

> Explained in [episode 5: GA4 + Search Console + DataForSEO: One SEO Data Model (SQLite)](https://aiseoindetail.com/episodes/05-ga4-search-console-dataforseo-data-model/?utm_source=github&utm_medium=repo&utm_campaign=ep05-readme) (video, transcript and free download).

From **AI SEO In Detail, Episode 5: GA4 + GSC + DataForSEO — One Data Model** —
youtube.com/@AISEOInDetail

Three sources, three join keys, one normalization function, and a hostname filter on every pull.
This kit gives you the schema and the function so you can stop copying numbers between tabs.

## What's in it

| File | What it is |
|---|---|
| `seo_data_model.sql` | SQLite schema: five raw tables (one per source and shape) + the `page_summary` view + the two example questions from the episode |
| `load_gsc.py` | Moves your Search Console data from the Episode 4 database (`gsc.db`) into this model |
| `ga4_pull.py` | Pulls GA4 landing pages into this model, always filtered on your hostname |
| `normalize_url.py` | The one URL function to use in **every** import: `normalize_url(url) -> (host, path)` with a self-test |

## The model in one picture

```
gsc_page_day ─┐
gsc_query_day ─┼─ keys: host · page · date (· query) ─►  page_summary  (one row per host, page, period)
ga4_page_day ─┤                                            clicks · impressions · position
serp_snapshot ─┤   keys: keyword · page · date              organic_sessions · conversions
keyword_volume ┘                                            main_keyword · latest_rank · competitors_above
```

What each source knows:

- **Search Console**: query, page, date — nothing after the click.
- **GA4**: hostName, page path, date, sessions, conversions — but **not** the search query.
- **DataForSEO**: keyword, location, date, rank, URL — the results page.

So: page and date join all three, query joins Search Console with DataForSEO. There is no join
from GA4 to a query, and the view never pretends otherwise.

## 1. Fill the model

```bash
python3 load_gsc.py --from ../04-gsc-pull/gsc.db --to seo.db        # creates seo.db, loads Search Console, sets last28 + prev28
source ~/gsc-venv/bin/activate                                      # GA4 needs the Google packages (Episode 4, step 2)
python3 ga4_pull.py hosts --property 123456789                      # which hostnames are in the property?
python3 ga4_pull.py pull --property 123456789 --host www.example-shop.test --to seo.db
sqlite3 seo.db "SELECT * FROM page_summary WHERE period = 'last28' ORDER BY impressions DESC LIMIT 20"
```

Using the Episode 6 workspace? Give `--to` the path to its `data/seo.db` instead. For GA4, enable the Google Analytics
Data API in your Google Cloud project and add the service account as Viewer on the property.

Only want the empty tables? `sqlite3 seo.db < seo_data_model.sql`. Other periods go in the `period` table:

```sql
INSERT OR REPLACE INTO period VALUES ('sep', '2026-09-01', '2026-09-30');
INSERT OR REPLACE INTO period VALUES ('oct', '2026-10-01', '2026-10-31');
```

## 2. Normalize every URL on the way in

```python
from normalize_url import normalize_url

host, page = normalize_url("https://www.example-shop.test/Burr-Grinders/?utm_source=news#top")
# ('www.example-shop.test', '/Burr-Grinders/')
```

Use the **same function** in the Search Console import, the GA4 import and the SERP import.
Rules it applies: hostname in its own column and lowercased · fragment removed · tracking
parameters removed · parameters that change the page kept (sorted) · one trailing-slash rule.
Change a rule? Change it once, here, and re-import everything. Run `python3 normalize_url.py` to
check the self-test after you edit it.

## 3. The three keys, and the traps

- **URL** — GA4 gives you a path (often with parameters), Search Console a full URL, DataForSEO
  whatever Google shows. Normalize before you store, never in the chart.
- **Hostname** — GA4 properties live longer than domains. Pull GA4 **with a hostName filter**
  on the current domain, every time. When a domain changes, check `hostName × sessions` before
  you reuse a property.
- **Date and query** — Search Console reports in Pacific time, GA4 in the property's time zone:
  fine weekly, risky day by day. Store queries lowercase, trimmed, single spaces — and keep the
  original form, because singular and plural are different keywords in volume data.

## 4. Ask the model a question

The two example queries from the episode are at the bottom of `seo_data_model.sql`:

1. Which pages gained impressions over the last period but not sessions? (Search Console + GA4)
2. Which pages sit on page two for a keyword with real volume, with a competitor just above?
   (Search Console + DataForSEO + volume — the next module's bread and butter)

## What will never match

Search Console clicks and GA4 organic sessions are different counts (Google vs your tag, after
consent, ad blockers and bots; GA4 organic includes every search engine). A steady ratio is
normal. Watch for a ratio that suddenly changes — that's usually measurement, not SEO.

---
Free to use and modify. No keys, no sign-up. The Pro Kit (aiseoindetail.com/pro-kit/) bundles
every script and template from the series, maintained.
