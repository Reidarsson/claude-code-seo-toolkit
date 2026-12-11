# Funnel worksheet + index_sample.py — find out where your pages get stuck

> Explained in [episode 17: Crawl vs Index vs Rank: Reading Crawl and Index Signals](https://aiseoindetail.com/episodes/17-crawl-vs-index-vs-rank/?utm_source=github&utm_medium=repo&utm_campaign=ep17-readme) (video, transcript and free download).
> Not in this repo: `funnel-worksheet.xlsx`. It is in the free download on that page.

From **AI SEO In Detail, Episode 17: Crawl vs Index vs Rank** — youtube.com/@AISEOInDetail

Measure each level separately, because each level has a different cause when it is thin:

| Level | How to measure | If it is thin |
|---|---|---|
| Corpus | unique URLs in the **live** sitemap (not the sum of Search Console's sitemap rows) | — |
| Crawled | requests from **IP-verified** Googlebot, from your CDN's analytics (never the origin log, never the User-Agent) | discovery or capacity: internal links, sitemaps, server responses |
| Indexed | stratified URL Inspection sample (`index_sample.py`) | quality or duplication: thin or near-duplicate pages |
| Impressions | pages with at least one impression, 4 whole weeks | demand or ranking |

## The worksheet — `funnel-worksheet.xlsx`

Tabs: **Funnel** (the four numbers, step ratios, and a diagnosis cell per step), **Strata** (size, sample, indexed
count -> share, 95 % Wilson range, estimated indexed pages), **Weekly log**, **How to use**. Yellow cells are yours to
type, green cells are formulas. The demo numbers are made up (`example-city-stats.com`). The "thin" threshold is a
yellow cell: the episode gives no number, so pick one and keep it.

## The script — `index_sample.py`

```bash
python3 -m venv ~/gsc-venv && ~/gsc-venv/bin/pip install google-api-python-client google-auth
source ~/gsc-venv/bin/activate          # in every new terminal; Windows: %USERPROFILE%\gsc-venv\Scripts\activate
chmod 600 ~/.gsc-service-account.json                    # keep the key OUTSIDE the project folder
export GSC_KEY_FILE="$HOME/.gsc-service-account.json"   # never commit the key or paste it anywhere

python3 index_sample.py selftest                          # offline, fake API, no key needed
python3 index_sample.py plan --sitemap sitemap.xml --per-stratum 25
python3 index_sample.py run  --site https://example-shop.test/ --sitemap sitemap.xml --per-stratum 25 \
                            --control-urls control.txt --max-inspections 500
python3 index_sample.py report
```

`run` writes `inspections.csv` (what Google answered per URL), `recheck.txt` and `index_samples.json` (the history).
It takes a few seconds per URL, so 100 URLs take five to ten minutes.

- **Cost: $0.** URL Inspection is part of the free Search Console API. It has a daily quota per property that Google
  can change: check the current figure and keep `--max-inspections` below it.
- Strata default to the first path segment; `--strata-regex` changes the rule. The sample is random but seeded, so the
  same URLs are inspected every week and the trend is comparable.
- **Control site:** put 5-10 URLs you know are well indexed in `control.txt`. They can come from the same property
  (your home page and best pages), or from another site you manage: then add `--control-site` with that property. If fewer than 90 % come back indexed the
  run is marked INVALID and not saved: the endpoint can fail for a whole day.
- **Coverage state is true in aggregate, not per URL** (about 3 % false "unknown" in the author's measurements). Every URL
  that does not come back indexed goes to `recheck.txt`: confirm with an exact-phrase search in quotes before acting.
- Output: a per-stratum table in the terminal, `index_samples.json` (history) and `recheck.txt`.
- The service account needs to be a user on the property (Restricted is enough). Read-only scope.

## Reading it

Narrow at the top: Google is not finding or fetching the pages. Narrow in the middle: it fetches but does not keep.
Narrow at the bottom: indexed, but nobody sees them. Re-read weekly; the shape over time tells you more than a snapshot.
A short crawl window (for example the 9 days a CDN keeps its log) is a pace, not a verdict.

---
`example-city-stats.com` and `example-shop.test` are placeholders. Free API, no warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
