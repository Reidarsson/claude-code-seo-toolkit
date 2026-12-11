# serp_churn.py + schema + freshness checklist: measure how much results pages move

> Explained in [episode 33: SERP Volatility and Freshness Signals: Measure Rank Churn](https://aiseoindetail.com/episodes/33-serp-volatility-freshness-signals/?utm_source=github&utm_medium=repo&utm_campaign=ep33-readme) (video, transcript and free download).
> Not in this repo: `freshness-checklist.pdf`. It is in the free download on that page.

From **AI SEO In Detail, Episode 33: SERP Volatility and Freshness Signals** (youtube.com/@AISEOInDetail)

A single SERP analysis is one photo of a moving target. This kit stores results pages as weekly snapshots, turns them
into two churn numbers per keyword, and helps you label each keyword so the plan fits: stable, volatile or freshness-driven.

## `serp_snapshots.sql`

The tables, for SQLite. `serp_items` holds one row per item on a results page: snapshot_id, keyword, location, device,
date, type, rank_group, rank_absolute, domain, url, title. In the episode's words, "position" is `rank_group` and "result
type" is `type`. `snapshot_settings` holds what `serp_items` has no column for: language and depth per snapshot. Lock your
settings and store them with every snapshot. If you fill the tables with the episode 27 script you can skip this one:
`serp_churn.py` also reads language and depth from that script's `serp_snapshots` table.

The kit does not fetch SERPs. Fill the table with your own weekly pulls, for example from the live SERP call in episode 27,
or `import` a CSV with the column names above. Save the raw response as well, so you can extract something later that you
didn't think of the first time.

## `serp_churn.py`

**Cost: $0.** It reads your local SQLite file and calls no API, so it needs no key. The snapshots are what cost money:
about $0.004 per keyword at depth 10 on DataForSEO, so 100 keywords a week is about $0.40, about $1.75 a month.
Depth 30 costs about twice as much.

```bash
python3 serp_churn.py selftest                             # offline, made-up data, no database needed
python3 serp_churn.py init --db serp.db                    # creates the tables
python3 serp_churn.py import --db serp.db --csv rows.csv   # optional
python3 serp_churn.py report --db serp.db --control control.txt --out churn.csv
```

- **turnover** = new URLs in the top 10 / 10. Three new URLs = 0.30. It catches the big movements.
- **avg_movement** = average positions moved, up or down, by the URLs of the earlier top 10. A URL that dropped out counts
  as having moved to position 11. It catches reshuffling, where the same pages swap places.
- Only `type = 'organic'` rows count. Each keyword + location + device is its own series, so those settings are never
  mixed. If `snapshot_settings` shows a different language or depth, that pair is skipped and listed.
- `control.txt`: a handful of keywords outside your niche, one per line. If the control set is turbulent too, the week is
  marked `broad_week`: probably a broad Google update, and it does not count against your keywords.
- Output: a summary per keyword in the terminal and `churn.csv` per keyword and week, with `new_top3` (new URLs in the top 3),
  `gap_days`, and `short` (a snapshot with fewer than 10 organic rows; turnover is still new URLs / 10).

**Rules of thumb of this kit** (the episode gives no numbers here, so pick yours and keep them fixed): a week is turbulent at
`--turnover 0.3` or `--movement 2.0`, and it is broad at `--broad-share 0.5` of the control set. `--run 4` is from the episode:
one turbulent week is an event, four in a row is the nature of that search. Under 4 pairs the label is `too few snapshots`.

## `freshness-checklist.pdf`

One page: the four freshness signals, the rule that three or four together mean freshness-driven, what each label changes in
your plan, and the settings to keep fixed. The script measures movement; freshness is a label you set with the checklist.

## Not confirmed by this kit

The script calls no API, and nothing here was run against a live response. Before you rely on them, check in a cached response:
the type value `organic` (used by the script); how a top stories box is typed; and which date field, if any, an organic result
carries. The episode expects dates in the data but does not name a field. Prices are the episode's figures; the response tells
you what each task actually cost.

---
All selftest data is made up. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
