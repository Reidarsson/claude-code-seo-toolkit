# striking_distance.py + worksheet — find the pages stuck on page two

> Explained in [episode 10: Find Pages Stuck on Page 2 with Google Search Console](https://aiseoindetail.com/episodes/10-find-striking-distance-pages-search-console/?utm_source=github&utm_medium=repo&utm_campaign=ep10-readme) (video, transcript and free download).
> Not in this repo: `striking-distance-worksheet.xlsx`. It is in the free download on that page.

From **AI SEO In Detail, Episode 10: Find Pages Stuck on Page 2 (Striking Distance)** —
youtube.com/@AISEOInDetail

Queries where you rank between eighth and twentieth are the cheapest traffic you'll ever get: Google
already shows the page, just not high enough to be clicked. This script finds them in your Search Console
data, maps them to the page Google shows, and ranks the **pages** — because you edit pages, not queries.

For one window (default: the last 28 complete days) it makes two pulls:

| Pull | Dimensions | Use |
|---|---|---|
| query | query | every visible query with its average position — the candidate filter |
| query_page | query, page | which page gets each query's impressions |

Each pull pages through all rows (`rowLimit` 25 000 + `startRow`) and saves every raw response as JSON in
`cache/` **before** parsing — you can re-filter later without calling the API again.

Then:

1. **Candidates:** average position **8–20** and at least **50 impressions** in the window (`--low`,
   `--high`, `--min-impressions`). On a small site 50 over four weeks is a fair floor; on a big site,
   go much higher.
2. **Target page:** each candidate goes to the page that gets most of its impressions.
3. **Ranking:** pages sorted by the striking-distance impressions they collect. A page with seven
   candidates can lift all seven with one round of changes — start there.
4. **Flags:**
   - `shared` — a second page gets ≥ 20 % of the same query's impressions. That can be cannibalization
     (Episode 12). Don't fix it here.
   - `protect` — the target page already ranks above 8 for another query with ≥ 10 clicks. Look before you
     rewrite: don't trade a winner for a maybe.

## 1. Access (once)

Same as Episode 4: a Google Cloud project with the **Google Search Console API** enabled, a **service
account** with a JSON key, and the service account's e-mail added as a user on your property
(**Restricted** is enough). Read-only scope.

## 2. Install and configure

```bash
python3 -m venv ~/gsc-venv
~/gsc-venv/bin/pip install google-api-python-client google-auth openpyxl   # openpyxl only for --xlsx
source ~/gsc-venv/bin/activate          # in every new terminal; Windows: %USERPROFILE%\gsc-venv\Scripts\activate

chmod 600 ~/.gsc-service-account.json                    # the key lives OUTSIDE the project folder
export GSC_KEY_FILE="$HOME/.gsc-service-account.json"   # never commit the key or paste it anywhere
export GSC_SITE="example-city-stats.com"                 # replace with your own property
```

`--site` / `GSC_SITE` is a **bare domain** (the domain property) or a **URL prefix** with protocol and
trailing slash. Use the same property you look at in the interface.

## 3. Run it

```bash
python3 striking_distance.py selftest                         # offline, fake API, no key needed
python3 striking_distance.py sites                            # properties + permission level
python3 striking_distance.py run                              # last 28 complete days, floor 50
python3 striking_distance.py run --country usa --device desktop --exclude-regex "example ?shop"   # one market, no brand
python3 striking_distance.py run --min-impressions 200 --xlsx # bigger site + fill the worksheet
python3 striking_distance.py report --low 8 --high 15         # re-filter the cache, no API calls
```

Output:

- the ranked page list in the terminal
- `striking_distance_pages.csv` — page, number of queries, impressions, clicks, shared count, protect note, the queries
- `striking_distance_queries.csv` — every candidate query, its position, target page and any page it's shared with
- with `--xlsx`: `striking-distance-worksheet-<date>.xlsx`, a copy of the worksheet with page, queries and
  impressions filled in for the top pages

## 4. The worksheet

`striking-distance-worksheet.xlsx`: one row per page — **page · striking-distance queries · impressions
(before) · current title · planned change · date shipped · re-measure from (+4 weeks, automatic) · notes.**
The "How to use" tab has the steps.

Before you change anything, look at the results page for the main query. If the pages above you are a
different kind of page (all tools, and yours is a table), no title change will fix that. If the type
matches, work in this order:

1. **Title and main heading** — does the searcher's wording appear? Not stuffed, just present.
2. **The answer** — in the first screen, not halfway down.
3. **Coverage** — what the pages above you cover that you don't. Add what's genuinely missing.
4. **Internal links** — from stronger, related pages, with anchor text that says what the page is about.

Then write down what you changed and the date. Without that, you can't measure anything later.

## Pitfalls

- **Average position is impression-weighted** (Episode 8). A query "at 12" can be 5 on some days and
  30 on others — the filter finds candidates, it isn't the truth about each one.
- **Row limits.** If you only look at the top few hundred queries you miss most of the long tail, which is
  where many striking-distance queries live. The script pages through everything.
- **Hidden queries** never appear as rows (Episode 9), so the candidate list is the visible part only.
- **Measuring too early.** Give a change at least four weeks, and compare the same queries over windows of
  equal length.

---
`example-city-stats.com` is a placeholder — replace it with your own property. Free API, no cost. No warranty.
The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
