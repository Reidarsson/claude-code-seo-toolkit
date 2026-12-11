# serp_cluster.py + cluster table: one page per cluster

> Explained in [episode 24: Keyword Clustering by SERP Overlap: Group Keywords into Pages](https://aiseoindetail.com/episodes/24-keyword-clustering-serp-overlap/?utm_source=github&utm_medium=repo&utm_campaign=ep24-readme) (video, transcript and free download).
> Not in this repo: `cluster-table-template.xlsx`. It is in the free download on that page.

From **AI SEO In Detail, Episode 24: Clustering Keywords by SERP Overlap** - youtube.com/@AISEOInDetail

Group keywords by what Google shows, not by how they're spelled. If two keywords share enough of the same top ten URLs, they
belong on one page. This stops cannibalization at the planning stage, and every cluster comes with its evidence.

| File | What it is |
|---|---|
| `serp_cluster.py` | Reads cached results pages from SQLite, normalizes URLs, counts shared URLs for every pair, builds the clusters, writes them back |
| `cluster-table-template.xlsx` | Cluster table, keywords, overlap matrix, borderline pairs and a decisions log |

**Cost: $0.** The script calls no API and needs no key. It reads results pages you already pulled. Pulling them, with location,
device, depth and cost, is episode 27.

```bash
python3 serp_cluster.py selftest                                 # offline, runs the demo data
python3 serp_cluster.py demo                                     # writes demo_serps.db + demo_volumes.csv to try
python3 serp_cluster.py run --db demo_serps.db --volumes demo_volumes.csv
python3 serp_cluster.py run --db demo_serps.db --volumes demo_volumes.csv --threshold 4
python3 serp_cluster.py run --db serps.db --volumes volumes.csv --location 2840 --device desktop
```

## Input

- `--db`: SQLite with the table `serp_items`: snapshot_id, keyword, location, device, date, type, rank_group, rank_absolute,
  domain, url, title. Episode 27 fills it. Only rows with type `organic` and rank_group up to `--top` (default 10) are used.
  If a keyword has several snapshots, the latest is used.
- `--volumes`: CSV with `keyword,volume` (or `keyword,search_volume`), from one volume source. Keywords without a volume or without a results page are
  skipped and reported.

## The method

1. **Normalize the URLs:** lowercase host, tracking parameters, trailing slash and anything after `#` removed. The script also
   drops the scheme, and its list of tracking parameters is `utm_*`, `gclid`, `gbraid`, `wbraid`, `dclid`, `fbclid`, `msclkid`,
   `mc_cid`, `mc_eid`. Those two details are choices of this kit.
2. **Count the overlap** for every pair: 0 = nothing in common, 10 = identical results. Compare URLs, not domains: a few big
   sites rank for everything, so domain overlap would give you one cluster.
3. **Threshold:** three shared URLs is a good starting point (`--threshold`). It is a starting point, not a verdict.
4. **No chaining:** the highest-volume keyword goes first and takes every unassigned keyword that links to IT. Then the next
   unassigned keyword, and so on down the list. If A links to B and B links to C, C does not join A unless it links to A.
5. **The main keyword** is the highest-volume one. The others are supporting phrases the same page should also cover.
6. **Count synonym groups once:** equal volumes inside a cluster count once (episode 20). The script goes by equal volume
   alone, which errs on the cautious side, since two unrelated phrases can show the same rounded volume. The sheet's Keep
   separate column overrules it per row.

## Output

- SQLite, same database: `cluster_runs` (threshold, chaining rule, location, device, dates, counts), `cluster_table`,
  `cluster_keywords`. The decisions sit next to the result, so you can rerun in three months and compare.
- `cluster_table.csv`: Cluster, Main keyword, Supporting keywords, Cluster volume, Shared URLs, Planned page.
- `cluster_keywords.csv`, `overlap_matrix.csv` (skipped above `--matrix-max`, default 200 keywords).
- `borderline_pairs.csv`: main keyword against any keyword, with overlap at the threshold or one below (`--band`, a rule of
  thumb of this kit). If the shared URLs are broad buying guides, one page is realistic. If they're category pages from one
  big retailer, the overlap says more about the retailer than the searcher: `one_domain_only` flags the case where all shared
  URLs come from a single domain.

## Settings

A results page is a snapshot for one location, language, device and day. If the table holds more than one location or device,
the script refuses until you pass `--location` and `--device`. Snapshots more than `--max-days` apart (default 7, for "ideally
the same week") give a warning. `serp_items` has no language column, so keep one language per database.

## `cluster-table-template.xlsx`

Paste the CSVs into the matching tabs: formulas give the main keyword, the cluster volume with synonym groups counted once, and
the plain sum next to it for comparison. The overlap matrix colours pairs at the threshold you type, but only the script
rebuilds the clusters. The Decisions tab holds the threshold and chaining rule per run.

---
All keywords, URLs and numbers in the demo are made up. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
