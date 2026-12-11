# cannibalization.py + decision tree — find real keyword cannibalization, ignore the rest

> Explained in [episode 12: Keyword Cannibalization: How to Detect and Fix It](https://aiseoindetail.com/episodes/12-keyword-cannibalization-detect-fix/?utm_source=github&utm_medium=repo&utm_campaign=ep12-readme) (video, transcript and free download).
> Not in this repo: `cannibalization-decision-tree.pdf`. It is in the free download on that page.

From **AI SEO In Detail, Episode 12: Keyword Cannibalization — Detect and Fix** —
youtube.com/@AISEOInDetail

Tools flag cannibalization everywhere, because they see the overlap but not the outcome. Two of your
pages sharing a query is not a problem in itself. The test is: **does the sharing hurt?**
This kit finds the shared queries in your own Search Console data and runs the checks that tell a real
case from healthy overlap.

| File | What it is |
|---|---|
| `cannibalization.py` | `scan`: every query where 2+ of your pages share the impressions, with the position check applied · `daily`: impressions per page per day for one query, to see whether the pages take turns |
| `cannibalization-decision-tree.pdf` | One page: position → time → intent → merge / re-target / internal links / canonical, plus the before- and after-merge checklists |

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
prefix with protocol and trailing slash.

## 2. Find the shared queries (check 1: position)

```bash
python3 cannibalization.py selftest                       # offline, fake API, no key needed
python3 cannibalization.py scan                           # last 28 complete days (ends 3 days ago)
python3 cannibalization.py scan --start 2026-09-10 --end 2026-10-07 --csv candidates.csv
```

It pulls query **and** page as two dimensions in the same request, with **all** rows (full pagination —
cannibalization often hides in the middle of the list). For each query, a page counts when it has at
least 10 % of the impressions (`--min-share`), so a page that shows up twice by accident doesn't count.
Share = the page's impressions ÷ the sum of all pages' impressions for that query.

Queries with two or more such pages are candidates. If the best page already ranks in the top four
(`--top`), the candidate is marked **low priority**: whatever is happening, it isn't costing much.

The scan also prints "both shown together in ≥ N searches" = the two biggest pages' impressions minus
the query's own total. An impression is counted per page, so when both pages are on the same results
page, both get one — page sums can be higher than the query total (Episode 9).

## 3. Check 2: time

```bash
python3 cannibalization.py daily --query "keyword-465" --csv keyword-465-daily.csv
```

Impressions per page per day for that one query (exact match, as Search Console shows it), the biggest
three pages, a mini chart per page, and for the two biggest: the correlation and how often the leader
changes. Plot the CSV as a line chart.

- **Taking turns** — one line goes up when the other goes down: the shape of real cannibalization.
- **Parallel** — the lines move together, often with the same impressions on the same day: two results
  shown together. Leave it alone, and watch whether that changes.

The verdict line is a heuristic (negative correlation and 2+ leader switches = taking turns; correlation
≥ 0.5 = parallel). Always look at the lines yourself.

## 4. Check 3: intent — then fix

Open both pages. Are they answering the same question, for the same person? If not, re-target one. If
yes, it's a real case — pick the fix by what the pages are (see the decision tree):

- **Merge** — two pages that say roughly the same thing: keep the better address, move the useful
  content over, 301-redirect the other permanently.
- **Internal links** — both should exist, one should own the query: point links with the query's
  wording at that page, stop linking the other with the same wording.
- **Canonical** — near-identical versions (the same list sorted two ways): canonical on the copy. It's a
  hint; Google can ignore it if the pages differ too much.

**Before you merge:** list every query the page gets clicks from — it may win on five others.
**After a merge:** update internal links to the final page, remove the old address from the sitemap,
keep the 301 for good, expect a short dip, and measure the query as a whole, not each page.

## Notes

- Every API response is saved as raw JSON in `cache/cannibalization/` before parsing; the same request
  again reads the cache (`--refresh` forces a new pull).
- `--min-impressions` (default 20) skips queries too small to judge. Raise it on a big site.
- Anonymized queries are left out by Google in query-level data, so very rare queries won't show up.

**More than one language?** The same page in several languages is often listed as a candidate. With correct `hreflang`
tags that is not cannibalization: Google shows each reader the right version. Skip those rows.

---
`example-city-stats.com`, `keyword-NNN` and `p-xxxxx` are placeholders — replace them with your own
property. Free API, no cost. No keys included. No warranty.
Free to use and modify. The Pro Kit (aiseoindetail.com/pro-kit/) bundles every script and template
from the series, maintained.
