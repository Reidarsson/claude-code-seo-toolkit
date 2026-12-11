# Sampling plan + serp_overlap.py: find out when device and location matter

> Explained in [episode 34: Mobile vs Desktop vs Location SERP Differences](https://aiseoindetail.com/episodes/34-mobile-desktop-location-serp-differences/?utm_source=github&utm_medium=repo&utm_campaign=ep34-readme) (video, transcript and free download).
> Not in this repo: `device-location-sampling-plan.xlsx`. It is in the free download on that page.

From **AI SEO In Detail, Episode 34: Mobile vs Desktop vs Location SERPs** (youtube.com/@AISEOInDetail)

Most SERP analysis is done for one device and one location without anyone deciding that on purpose. Often that is fine,
sometimes it is the whole story. Pulling everything everywhere is expensive and mostly tells you the same thing, so sample,
then decide.

## `device-location-sampling-plan.xlsx`

**Step 1 Device** (about 20 keywords on desktop and mobile, same location), **Step 2 Location** (local keywords only, 3 to 5
locations), **Step 3 Decide** (averages, cost, thresholds, your default), **Keyword profiles** (device, locations and why, per
keyword, with the cost of each profile), **How to use**. The columns are keyword, device, location, overlap_top10, local_pack,
first_organic_pos and decision.

**Cost of the sample:** 20 keywords × 2 devices = 40 requests, about 24 cents at about $0.006 per request (depth 20, DataForSEO;
depth 10 is $0.004). That assumes mobile costs the same as desktop. Check the cost your own response reports.

**Fetch the snapshots at depth 20.** Depth counts every element on the page, features included, so a depth-10 request often
holds only 6 to 9 organic results. Two near-identical pages then can't reach 8 shared URLs, and the decision comes out wrong.

## `serp_overlap.py`

**Cost: $0.** It reads your local SQLite file and calls no API, so it needs no key. It expects the `serp_items` table: snapshot_id,
keyword, location, device, date, type, rank_group, rank_absolute, domain, url, title (see episodes 27 and 33).

```bash
python3 serp_overlap.py selftest                                                # offline, stub data
python3 serp_overlap.py compare --db serp.db --by device --baseline desktop
python3 serp_overlap.py compare --db serp.db --by location --baseline "Exampleville" --out cities.csv
```

- For each keyword it takes the latest snapshot per setting (or the latest before `--date`) and counts the shared top 10
  organic URLs against the baseline. The other setting is held fixed.
- The output has the sheet's columns, so a CSV pastes straight in.
- **Rules of thumb from the episode, not a standard:** 8 or more shared URLs = the same page for planning. 5 to 7 = similar, check
  the top 3. Fewer than 5 = two different results pages. Change them with `--same` and `--similar`.
- It flags a keyword where the local pack appears in one setting and not the other, and snapshots from different dates, since
  those overlaps also contain change over time.
- It warns for every keyword and sample where either page has fewer than 10 organic results, with both counts and the highest
  overlap that is possible. Re-fetch those at depth 20.
- `first_organic_pos` is the `rank_absolute` of the first organic result. Matching URLs do not mean equal visibility: position six
  can be visible on desktop and off the first screen on mobile.

## The settings that change a SERP

Device, location and language. When you search yourself, your location, history and settings shape the results, so never use your
own browser as data. An API request with explicit settings is repeatable. Some place names exist in several countries: use a
location code, and check what the API says it used. Store the settings with every row, and don't change them mid-series.

## Not confirmed by this kit

Nothing here was run against a live response. The parameter names from the episode (`device`, `os`, `location_code`,
`location_name`, `location_coordinate`, `language_code`), the item types `organic` and `local_pack`, that mobile returns the same
item types as desktop, that mobile costs the same, and where the response repeats the location it used are all marked in the
episode's notes as things to check against the current documentation. Check them in a cached response first.

`serp_items` has no language column. If you compare snapshots, keep language fixed yourself.

---
All names and numbers in the sheet are made up; Exampleville, Sampletown and Demoford are invented. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
