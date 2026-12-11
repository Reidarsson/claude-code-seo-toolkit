# Zero-volume decision sheet + zero_volume_check.py

> Explained in [episode 19: Zero Search Volume Keywords: Is There Really No Demand?](https://aiseoindetail.com/episodes/19-zero-search-volume-keywords/?utm_source=github&utm_medium=repo&utm_campaign=ep19-readme) (video, transcript and free download).
> Not in this repo: `zero-volume-decision-sheet.xlsx`. It is in the free download on that page.

From **AI SEO In Detail, Episode 19: Why "0 Volume" Doesn't Mean No Demand** — youtube.com/@AISEOInDetail

Zero means "below the floor" (about ten searches a month), or grouped with a close variant, or not measured yet. It is
an absence of measurement, not a measurement of absence, and you cannot add zeros up to a number. Three kinds of evidence
turn "zero" into "small but real":

1. **Your own impressions** (Search Console, 4 weeks). Proof of demand. Read them together with position: a page at
   position 40 is almost never seen.
2. **The results page:** autocomplete, "People also ask", a forum or Q&A thread ranking high.
3. **The parent topic:** a broader topic with solid volume above your specific, zero-volume phrases.

## `zero-volume-decision-sheet.xlsx`

**Decision** tab: one row per keyword (tool volume, impressions, position, three yes/no SERP columns, parent topic and
its volume). The formulas give BUILD / IMPROVE (impressions), SUPPORT (SERP signals plus a strong parent: one page for
the cluster, not one per phrase), SKIP for now (none of the three) and WATCH (partial evidence; this sheet's own bucket).
The two thresholds (strong parent, low-visibility position) are yellow cells: the episode gives no numbers, so they are
your call. **Impression split** tab: the three group totals from the script. Zero-volume topics make good supporting
pages and a poor foundation for a whole new project.

## `zero_volume_check.py`

Matches your Search Console queries against your own volume list and splits the impressions into three groups: volume 0,
volume > 0, not in the list at all. It reads two CSV files and calls **no API. Cost: $0.**

```bash
python3 zero_volume_check.py selftest
python3 zero_volume_check.py run --gsc queries.csv --volumes volumes.csv --top 15 --out zero_volume_groups.csv
```

`queries.csv`: `query, impressions` (+ `clicks, position`). `volumes.csv`: `keyword, volume`. An empty volume cell counts
as 0: DataForSEO returns no value below its floor of about ten searches a month, so a keyword that is in the file with an
empty volume lands in "volume 0". Only a keyword that is missing from the file is "not in list". Matching is exact on
lower-cased text, so check singular/plural pairs first (episode 20). Anonymised queries never appear as rows in Search
Console exports. Zeros can bring almost nothing and the third group can still be huge: that is the long tail, measured
directly.

---
All keywords and numbers in the sheet are made up (`example-shop.test`). No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
