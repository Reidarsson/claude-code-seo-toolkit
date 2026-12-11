# Season vs SEO trend template

> Explained in [episode 13: Seasonality and Trend Analysis for Organic Traffic](https://aiseoindetail.com/episodes/13-seasonality-trend-analysis-organic-traffic/?utm_source=github&utm_medium=repo&utm_campaign=ep13-readme) (video, transcript and free download).
> Not in this repo: `trend-template.xlsx`. It is in the free download on that page.

From **AI SEO In Detail, Episode 13: Seasonality and Trend Analysis for Organic Traffic** —
youtube.com/@AISEOInDetail

Clicks are demand x visibility x click-through rate. A seasonal dip in demand looks exactly like a
ranking loss if all you watch is clicks. This kit measures demand on its own and shows what is left over.

| File | What it is |
|---|---|
| `trend-template.xlsx` | Daily → rolling averages, weekly totals, year-over-year, demand index, clicks per unit of demand. All formulas. |
| `demand_index.py` | Turns a saved DataForSEO "Google Ads search volume" response into a demand index (and a CSV for the Demand sheet) |

The demo data in the workbook is **made up** (`example-city-stats.com` is a placeholder). Replace the yellow cells.

## The workbook

| Sheet | What you paste | What it calculates |
|---|---|---|
| **Daily** | Date, Clicks, Impressions, Position (up to 900 days). Easiest: `python3 gsc_pull.py export --by date --days 480 --out daily.csv` from Episode 4. The export button in Search Console adds a **CTR** column before Position: delete it before you paste | 7-day and 28-day rolling average of clicks |
| **Weekly** | nothing (fills from Daily) | Whole Monday-start weeks only, leaving out the last N days (default 3, cell K3); clicks, impressions, impression-weighted position, 4-week average, week over week, clicks in the same week 52 weeks earlier, year over year |
| **Demand** | One row per keyword with its monthly volumes; the 12 month headers in row 6 | Basket total per month and the **demand index** (12-month average = 100); count of keywords at 0 |
| **Clicks per demand** | nothing (clicks and position come from Daily, index from Demand) | Clicks per demand unit, month-to-month changes, and a first reading: stable / A (demand fell too: season) / B (demand held, position slipped: run the traffic-drop checklist) |

### Reading it

- **Pattern A** — clicks fall, demand falls by about the same, position flat: seasonality. Nothing to fix; plan the content calendar around it.
- **Demand fell, but clicks fell more** — part of it is season, the rest is you. Treat it as pattern B.
- **Pattern B** — clicks fall, demand flat or up, position slips: you lost visibility. Go to the diagnostic checklist (Episode 16).
- **Clicks per demand unit** (column H) steady while both move = the market changed. If it moves, you changed.
- Thresholds for the reading are in `Clicks per demand!M1:N1` (10 % change, 0.5 positions). Crude on purpose.

### Traps

- **Under about 13 months of history you cannot separate seasonality from growth.** Year-over-year stays empty until you have it. Search Console keeps only 16 months, so store your own daily pulls (Episodes 4 and 6).
- **Line up weeks, not dates**, and note moving holidays (Easter) in Weekly column I.
- **Same keyword basket every time.** Fifty to a few hundred queries that bring most of your clicks is plenty; leave out brand queries (Episode 14).
- **Close variants come back with identical volumes** — one synonym group, not two searches. Set `Count?` to 0 on the duplicates (the script does it for you and prints the groups).
- **0 means "below the measurement floor" (about 10 searches a month)**, not "nobody searches".
- **Monthly volumes are rounded and arrive late.** Good for the shape of the year, not for a single week.
- **Small numbers swing by chance.** A page with 20 clicks a week can move 30 % for no reason; group pages by section and read the group.
- If your site grew a lot with many new pages, year-over-year mixes growth with season: compare the same set of pages or queries in both years.

## Getting the monthly volumes (DataForSEO)

The Google Ads search volume endpoint returns a volume per month per keyword (normally the last 12 months).
One task takes up to 1 000 keywords; check the current price on the DataForSEO pricing page before you run it
(around nine US cents per task when this episode was made). Credentials come from environment variables:

```bash
export DATAFORSEO_LOGIN="you@example.com"
export DATAFORSEO_PASSWORD="your-api-password"     # never put these in a file you share
curl -s -u "$DATAFORSEO_LOGIN:$DATAFORSEO_PASSWORD" -H "Content-Type: application/json" \
  -d '[{"location_code": 2840, "language_code": "en", "keywords": ["keyword-001","keyword-002"]}]' \
  https://api.dataforseo.com/v3/keywords_data/google_ads/search_volume/live > response.json
```

Use your own country (`location_code`) and language. Singular and plural forms can come back very different:
if your basket is built from head terms rather than your own Search Console queries, test both forms first (Episode 20).

## demand_index.py

```bash
python3 demand_index.py selftest                        # offline test, no key, no network
python3 demand_index.py build response.json             # prints the index
python3 demand_index.py build response.json --csv demand.csv
```

It reads the saved file only — it never calls any API. Paste `demand.csv` (keyword, count flag, 12 months)
into the Demand sheet from row 7, and type the 12 month headers in row 6. Python 3.9+, standard library only.

## Order of work

1. Export daily Search Console data into **Daily**.
2. Build the basket, pull volumes, load them into **Demand**.
3. Read **Clicks per demand**, then the Weekly sheet for the detail.
4. If it is pattern B, continue with Episode 16.

---
Free to use and modify. No keys included. No warranty.
The Pro Kit (aiseoindetail.com/pro-kit/) bundles every script and template from the series, maintained.
