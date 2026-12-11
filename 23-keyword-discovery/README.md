# keyword_discovery.py: from a few seeds to a clean master list

> Explained in [episode 23: Keyword Ideas and Related Terms With the DataForSEO API](https://aiseoindetail.com/episodes/23-keyword-ideas-related-keywords-dataforseo/?utm_source=github&utm_medium=repo&utm_campaign=ep23-readme) (video, transcript and free download).

From **AI SEO In Detail, Episode 23: Keyword Ideas and Related Terms With the DataForSEO API** - youtube.com/@AISEOInDetail

Every keyword analysis starts with a list, and that list decides everything that follows. This script builds it with three
DataForSEO Labs endpoints, caches every raw response, merges with source tracking, and flags drift without deleting it.

| Endpoint | How it finds keywords | Use it for |
|---|---|---|
| `suggestions` | phrases that contain your seed | depth on one phrase |
| `related` | follows the related searches on the results page, a few levels deep | other wordings of the same need |
| `ideas` | works from categories, several seeds in one task | adjacent topics; it drifts the furthest |

**Cost: about $0.012 per task + $0.00012 per row on DataForSEO.** 1 000 rows is about $0.13; 10 tasks of 1 000 rows is about
$1.32. Google Ads volumes cost about $0.09 per task of up to 1 000 keywords. Check these against the current price list. The
default is a **dry run** that prints every planned call and the estimate and sends nothing. `--live` spends the money.
`--max-usd` (default 1.00, chosen by this kit) stops a run whose estimate is higher. The script counts `--limit` as the
rows you might pay for, so the estimate is a ceiling.

```bash
export DATAFORSEO_LOGIN="your-api-login"        # environment variables only; never in the file
export DATAFORSEO_PASSWORD="your-api-password"

python3 keyword_discovery.py selftest                                    # offline, stub API, no key needed

# 1. Test the seeds: one small call per seed, read the first rows
python3 keyword_discovery.py probe --seeds seeds.txt                     # dry run, $0
python3 keyword_discovery.py probe --seeds seeds.txt --live              # about $0.014 per seed

# 2. The real pull. --limit is required on purpose
python3 keyword_discovery.py pull --seeds seeds.txt --endpoints suggestions,related --limit 500         # dry run
python3 keyword_discovery.py pull --seeds seeds.txt --endpoints suggestions,related --limit 500 --live

# 3. Merge and flag ($0, reads the cache only)
python3 keyword_discovery.py merge --negative negative.txt --brands brands.txt

# 4. Optional: one volume source for the final list
python3 keyword_discovery.py volumes                                     # dry run
python3 keyword_discovery.py volumes --live
```

## Seeds

`seeds.txt`: one seed per line. Short and central. Cover different needs, not different wordings: one seed per thing the
customer wants to do. Your top Search Console queries are tested seeds. Five to ten good seeds usually beat fifty mediocre
ones. The script warns above ten seeds, and on seeds over three words (the second is a rule of thumb of this kit).

## What the steps do

- **Cache:** the raw response goes to `cache/` before parsing. Run the same request again and the file is read for $0.
- **Filters in the request:** `--exclude words.txt` and `--min-words N` on `pull`. There is deliberately no "volume greater
  than zero" option: zero means below the measurement floor, not no demand. Filter on relevance, not on volume.
- **Merge:** normalises (lowercase, trim, collapse spaces), keeps one row per keyword, and records every endpoint and seed
  that found it. A keyword found by all three endpoints from two seeds is probably central to your topic. `*` in the `seed`
  column means a multi-seed `ideas` call, which can't name one seed; `n_seeds` does not count it.
- **Singular and plural are not merged.** They may be different keywords with different volumes. Validate them (episode 20).
- **Status, not deletion:** `negative.txt` (jobs, salary, free download, categories you don't cover) gives `off-topic`.
  `brands.txt` (competitors, big retailers) gives `brand`. Both are one word or phrase per line, whole words only. Everything
  else is `keep`. A word that's off-topic today can be a new category next year, and deleted rows cost money to pull again.
- **Manual scan:** `master_list.csv` is sorted by volume. The top few hundred rows are where an off-topic keyword distorts
  your analysis most. Save your corrections as a CSV with `keyword,status` and pass it with `merge --overrides`.
- **One volume source:** `volume` holds the Labs number until you run `volumes`. After that the whole list uses Google Ads,
  and `labs_volume` stays next to it. A row with no Google Ads answer gets an empty volume, never a Labs number. `volumes`
  only prices `keep` rows, after the merge, so you pay for each keyword once. It skips keywords with a comma, `&` or `/`, or
  over 80 characters or 10 words, because one bad keyword fails the whole task.

Output: `discovery.db` (SQLite: `keywords`, plus `sightings` with one row per endpoint, seed and cache file) and
`master_list.csv` with keyword, normalized, source_endpoint, seed, n_endpoints, n_seeds, volume, volume_source, labs_volume,
ads_volume, keyword_difficulty, status, status_reason.

## What has not been verified

No live call was made while building this kit: the tests run on stub responses. Run `probe` first, it costs about $0.014 per seed and
shows at once if something has moved. `parse_items` is the one function to change if the response shape differs.

- **Field and endpoint names to check against the DataForSEO docs:** the `related_keywords` path, its `depth` field and its
  `keyword_data` nesting; the `not_like` filter operator; `keyword_properties.words_count` (used by `--min-words`);
  `keyword_properties.keyword_difficulty` (the column stays empty if it isn't there).
- **Limits to check:** 1 000 rows per Labs call, the deepest `depth` allowed, how many seeds `ideas` takes, and how many
  filter conditions a call takes. This script stops at 1 000 rows and at 8 filter conditions; both are its own caps.
- **Pause:** 6 seconds between paid calls, chosen by this kit to stay under about 12 requests a minute.

---
Keys come from the environment only. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
