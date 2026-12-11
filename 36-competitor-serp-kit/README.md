# competitor_serp.py + scorecard: find who really ranks, then pick three to five

> Explained in [episode 36: Competitor Website Analysis: Find Who Really Ranks in the SERP](https://aiseoindetail.com/episodes/36-competitor-website-analysis-serp/?utm_source=github&utm_medium=repo&utm_campaign=ep36-readme) (video, transcript and free download).
> Not in this repo: `competitor-scorecard.xlsx`. It is in the free download on that page.

From **AI SEO In Detail, Episode 36: Competitor SERP Analysis: Who Really Ranks, and Which Competitors to Pick** — youtube.com/@AISEOInDetail

Business competitors sell what you sell. Search competitors take the clicks you want. For SEO analysis the second list is the
one that counts, and the only honest way to build it is to look at who ranks across many keywords. Then narrow it down:
who ranks most is not who to copy.

| File | What it does |
|---|---|
| `competitor_serp.py` | Counts share of top 10 and visibility per domain from your cached SERP rows, and writes the long list and a scorecard draft |
| `competitor-scorecard.xlsx` | Long list, the five-line profile, the four filters as a checklist, and the scorecard: domain, role, share, model, size band, reason |

## `competitor_serp.py`

**Cost: $0.** It makes no API calls and needs no key. It reads the `serp_items` table from episode 27 (columns snapshot_id,
keyword, location, device, date, type, rank_group, rank_absolute, domain, url, title). If you need new results pages, a live
SERP at depth 10 is about $0.004 per keyword on DataForSEO (December 2026): 200 keywords = about $0.80. Check the
current price list, and reuse what you have.

```bash
python3 competitor_serp.py selftest      # offline, demo data, no key needed
python3 competitor_serp.py longlist --db seo.db --volumes volumes.csv --own example-shop.test --location 2840 --device desktop
python3 competitor_serp.py longlist ... --ctr my_ctr.csv --keywords keywords.txt
```

- `--volumes`: a CSV with `keyword,search_volume` (or `keyword,volume`). `serp_items` holds no volume, so without this file you get share only.
- `--ctr`: a CSV with `position,ctr` for positions 1 to 10. Use your own curve from episode 11. Without it the script uses a
  placeholder curve, **a rule of thumb of this kit, not a measurement**. Rough is fine: visibility ranks domains, it does not
  forecast traffic.
- `--keywords`: limits the set. Use the clustered keywords that passed your gates, plus the ones you already rank for.
- **Share of top 10** = keywords where the domain is in the organic top 10 / keywords in your set. Rank group is used, and
  www is merged with the bare domain. **Visibility** = the sum, over all appearances, of volume x expected CTR at that position.
- It uses the newest stored page per keyword, for one location and one device, and stops if your data mixes them.
- Output: `long_list.csv` (top 15, plus the facts for the profile: urls, keywords_per_url, top_folder, new_urls) and
  `scorecard_draft.csv` (domain, role, share, model, size_band, reason). If your database has `domain_labels` from episode 29,
  the model column is filled in as a draft (brand = shop, niche = publisher) and marketplaces are flagged. Check those by hand.
- Giants and aggregators are flagged, not deleted. A label in `domain_labels` is the only automatic flag; add the rest yourself.

## `competitor-scorecard.xlsx`

**Long list** (paste the CSV; share and ranks are formulas), **Scorecard** (four filters as columns, a suggested role, what each
role is used for, and checks for "three to five" and "at least two that share your model"), **Profile** (page types, coverage,
structure, authority, freshness), **Four filters** (the checklist).

**Roles:** core goes into the keyword gap. Page-type reference goes into the page-type gap. Content goes into both, with lower
weight. Business only stays out of the numbers. "Out" is this kit's name for a domain that leaves the list.

The Suggested role column is this kit's reading of the four filters, not a formula from the episode: choose the role yourself
and write the one sentence that explains it. "Three to five" is a working rule, not a measurement.

---
All names and numbers in the sheet are made up. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
