# hidden_query_share.py — how much of each page's traffic can you see at query level?

> Explained in [episode 9: Search Console Page vs Query Data: Why Totals Don't Match](https://aiseoindetail.com/episodes/09-search-console-page-vs-query-data/?utm_source=github&utm_medium=repo&utm_campaign=ep09-readme) (video, transcript and free download).

From **AI SEO In Detail, Episode 9: Why Query Reports Lie — Page-Level vs Query-Level Data** —
youtube.com/@AISEOInDetail

Add up the clicks from all of a page's queries and you get less than the page's total. Search Console
leaves out rare ("anonymized") queries from the query rows, but keeps their clicks in the totals. This
script measures the gap for your whole site and for every page:

**visible share = clicks from the queries you can see ÷ the page's total clicks**

High share: query-level conclusions on that page are solid. Low share: treat any query analysis there as a
hint, not a measurement.

For one window (default: the last 28 complete days) it makes four pulls:

| Pull | Dimensions | Use |
|---|---|---|
| site | none | the site total — complete, hidden queries included |
| query | query | every visible query row, summed (the site-level gap) |
| page | page | page totals — complete |
| page_query | page, query | the visible queries of each page |

Each pull pages through all rows (`rowLimit` 25 000 + `startRow`) and saves every raw response as JSON in
`cache/` **before** parsing — so you can re-read the report later without calling the API again.

## 1. Access (once)

Same as Episode 4: a Google Cloud project with the **Google Search Console API** enabled, a **service
account** with a JSON key, and the service account's e-mail added as a user on your property
(**Restricted** is enough). The script only uses the read-only scope.

## 2. Install and configure

```bash
python3 -m venv ~/gsc-venv
~/gsc-venv/bin/pip install google-api-python-client google-auth
source ~/gsc-venv/bin/activate          # in every new terminal; Windows: %USERPROFILE%\gsc-venv\Scripts\activate

# the key lives OUTSIDE the project folder, readable only by you
chmod 600 ~/.gsc-service-account.json
export GSC_KEY_FILE="$HOME/.gsc-service-account.json"   # never commit the key or paste it anywhere
export GSC_SITE="example-city-stats.com"                 # replace with your own property
```

`--site` / `GSC_SITE` is a **bare domain** (the domain property: every subdomain and protocol) or a
**URL prefix** with protocol and trailing slash (the `https://www.` form of your address, ending in a
slash). Use the same property you look at in the interface — they give different numbers.

## 3. Run it

```bash
python3 hidden_query_share.py selftest                          # offline, fake API, no key needed
python3 hidden_query_share.py sites                             # properties + permission level
python3 hidden_query_share.py run                               # last 28 complete days
python3 hidden_query_share.py run --start 2026-09-10 --end 2026-10-07
python3 hidden_query_share.py report --top 25 --min-clicks 50   # re-read the cache, no API calls
```

Output in the terminal (site summary + the top pages) and `hidden_query_share.csv` with every page:
`page, clicks, visible_clicks, click_share, impressions, visible_impressions, impression_share,
visible_queries, verdict`.

The verdict column uses the click share: **solid** ≥ 60 %, **partial** ≥ 30 %, otherwise **hint only**.
Those thresholds are a starting point — change `SOLID` and `PARTIAL` at the top of the script.

## 4. How to read it

- **Site total vs sum of visible queries.** The gap is the traffic from queries you're not allowed to see.
  A site that lives on many specific, long-tail searches can have most of its clicks hidden; a site
  built on a few big searches usually has a smaller gap.
- **Per page.** Both numbers in each row are counted per page, so they're comparable. For pages with a
  low share, the query list is a sample of the long tail, not the whole picture.
- **Page rows vs site total.** The sum of page rows lands close to the site total for clicks, but
  impressions can go either way: by site, one search with two of your pages is one impression; by page
  it's two. Don't assume a direction — just never mix the views.

## Pitfalls

- **Summing query rows and calling it page traffic.** Always too low, and it gets worse with every
  dimension you add (country, device…).
- **Averaging position across query rows without weighting.** Weight by impressions (Episode 8).
- **Filtering on a query.** Hidden queries can't match your filter, so a filtered total drops more than
  you'd expect. Compare filtered numbers only with other filtered numbers.
- **The last two or three days** are usually missing or not final — the default window ends three days ago.
- **Very large sites.** Google caps how many rows it returns for a long window, so the page pull can stop
  short of every page. Pages that only appear in the page + query pull get no total and a `-` verdict;
  they're the smallest pages, so the ranking at the top isn't affected. Use a shorter window if you need them.

---
`example-city-stats.com` is a placeholder — replace it with your own property. Free API, no cost. No warranty.
The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
