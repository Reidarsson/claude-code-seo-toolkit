# ctr_underperformers.py + title change log — which titles to rewrite

> Explained in [episode 11: Low CTR Pages: Find Underperformers and Rewrite Titles](https://aiseoindetail.com/episodes/11-find-low-ctr-pages-rewrite-titles/?utm_source=github&utm_medium=repo&utm_campaign=ep11-readme) (video, transcript and free download).
> Not in this repo: `title-change-log.xlsx`. It is in the free download on that page.

From **AI SEO In Detail, Episode 11: CTR Underperformers — Which Titles to Rewrite** —
youtube.com/@AISEOInDetail

Two pages at the same position, shown just as often — one gets clicked, the other is skipped.
This kit finds the skipped ones with your own Search Console data, and helps you measure whether
a new title actually fixed them.

| File | What it is |
|---|---|
| `ctr_underperformers.py` | Builds your site's own CTR curve, flags queries under half of it, lists their landing pages, and re-measures before vs after |
| `title-change-log.xlsx` | One row per changed title: before/after period, position, CTR, curve CTR, share of curve (formulas), control flag |

## The method

1. **Your own curve, not an industry chart.** All queries in the top ten, average position rounded to a
   whole number, then per position: sum of clicks ÷ sum of impressions. An impression-weighted CTR for
   this site only.
2. **Flag under half.** A query with less than 50 % of the curve's CTR at its position is a candidate.
   Half is deliberately crude — you're looking for results that are clearly being skipped.
3. **Impressions floor.** Default 80 impressions in the period, so a query with twelve impressions and
   zero clicks doesn't send you chasing noise. On a low-CTR site that isn't enough on its own, so a query
   must also be expected to get at least 3 clicks at the curve's CTR (`--min-expected-clicks`): at a 1 %
   curve, 0 clicks on 100 impressions is noise. The script tells you how many queries were too small to judge.
4. **Check the results page before you rewrite.** SERP features above you, the wrong page type, a brand
   query, or a title Google already rewrote — a new title can't fix any of those.
5. **Rewrite, log, re-measure** against the curve, not raw CTR: if the position moved, raw CTR moves anyway.

## 1. Access and install (same as Episode 4)

A Google Cloud service account with the Search Console API enabled, added as a **Restricted** user on
your property. The script uses the read-only scope.

```bash
python3 -m venv ~/gsc-venv
~/gsc-venv/bin/pip install google-api-python-client google-auth
source ~/gsc-venv/bin/activate          # in every new terminal; Windows: %USERPROFILE%\gsc-venv\Scripts\activate

export GSC_KEY_FILE="$HOME/.gsc-service-account.json"   # key OUTSIDE the project, chmod 600, never commit it
export GSC_SITE="example-city-stats.com"                 # replace with your own property
```

`GSC_SITE` / `--site` is a bare domain (the domain property: every subdomain and protocol) or a URL
prefix with protocol and trailing slash. Query the property you look at in the interface.

## 2. Find the underperformers

```bash
python3 ctr_underperformers.py selftest                    # offline, fake API, no key needed
python3 ctr_underperformers.py find                        # last 28 complete days (ends 3 days ago)
python3 ctr_underperformers.py find --country usa --device desktop --exclude-regex "example ?shop"   # one market, no brand
python3 ctr_underperformers.py find --start 2026-09-10 --end 2026-10-07 --csv flagged.csv
python3 ctr_underperformers.py find --min-impressions 150 --threshold 0.4   # stricter
python3 ctr_underperformers.py find --days 90 --lag 3                       # small site: a longer period
```

It prints the curve per position, then the flagged queries sorted by rough missed clicks:
position, impressions, clicks, CTR, curve CTR, share of curve, and the page(s) each query lands on.
Many flagged queries landing on the home page is worth a look: a home page shown for a specific search
is often the wrong kind of page for it.

Every API response is saved as raw JSON in `cache/ctr/` before it is parsed; running the same period
again reads the cache instead of calling the API (`--refresh` forces a new pull). Full pagination: all
rows, not the first 1 000.

## 3. Rewrite and log

`find --csv flagged.csv` also writes `flagged_for_log.csv`, with the columns in the same order as the sheet: paste its
rows starting in column B. The titles and the ship date are yours to fill in.

Open `title-change-log.xlsx`. One row per changed title: query, landing page, old title, new title,
date shipped, and the BEFORE numbers. Change one thing at a time, on a handful of pages. Mark a few
flagged queries you leave unchanged as **controls**.

A typical fix, as a template: `[City] – [Site name]` → `[City] [what the searcher asked for]: [concrete promise], [year]`.
Use the searcher's own words near the start, promise something specific the page delivers, keep it short
enough not to be cut off — and don't oversell: a click that bounces straight back is a lost visitor.

## 4. Re-measure (at least four weeks later)

```bash
python3 ctr_underperformers.py compare --before 2026-09-10:2026-10-07 --after 2026-10-21:2026-11-17 \
       --queries-file flagged.csv
```

Equal periods, same queries. It shows position, CTR and **share of the curve** before → after.
From 40 % of the expected CTR to 90 % is the title working. If the controls improve just as much,
your change isn't the reason. If nothing changed, go back to the results page — the cause is probably
the page, not the title.

## Pitfalls

- **Small samples swing.** With a few dozen queries the curve is rough — treat flags as "where to look",
  not as verdicts. The missed-clicks total is a crude estimate.
- **The curve includes the flagged queries themselves**, which pulls it down a little. That's fine for
  finding the clear cases; don't over-read borderline ones.
- **Brand queries** (another company's name) have a low CTR by nature — split brand from non-brand (Episode 14).
- **Position is an impression-weighted average** (Episode 8); a query that moves between pages blurs it.

---
`example-city-stats.com`, `keyword-NNN` and `p-xxxxx` are placeholders — replace them with your own
property. Free API, no cost. No keys included. No warranty.
Free to use and modify. The Pro Kit (aiseoindetail.com/pro-kit/) bundles every script and template
from the series, maintained.
