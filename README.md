# Claude Code SEO toolkit

30 Python scripts, SQL schemas and Claude Code templates for SEO analysis with your own data: Google Search Console, GA4 and
DataForSEO, stored in SQLite. They find pages stuck on page two, titles people skip, pages Google hasn't indexed, keywords your
competitors rank for and you don't, and pages that are buried too deep.

Each folder belongs to an episode of [AI SEO In Detail](https://aiseoindetail.com/?utm_source=github&utm_medium=repo&utm_campaign=readme-top), a free video
course that explains the method behind it: **Traffic, then SERP, then Gap**.

## Try one now, without keys

```bash
cd 10-striking-distance
python3 striking_distance.py selftest
```

The scripts have an offline test with made-up data. To run all of them: `python3 tests/run_selftests.py`.

## Use it with your own site

1. Follow [`04-gsc-pull`](04-gsc-pull/) to create a read-only Search Console key. It's free.
2. Find pages stuck on page two:

```bash
python3 -m venv ~/gsc-venv && source ~/gsc-venv/bin/activate
pip install google-api-python-client google-auth
export GSC_KEY_FILE="$HOME/.gsc-service-account.json"
export GSC_SITE="example.com"
python3 10-striking-distance/striking_distance.py run
```

## Use it with Claude Code

Start Claude Code in this folder. [`CLAUDE.md`](CLAUDE.md) tells it never to spend money or read a key on its own.
Then ask one question at a time:

- *Which pages on example.com are closest to page one?*
- *Which of my pages did Google leave out of the index, and why?*
- *What would it cost to see which keywords these three competitors rank for?*

To build your own project, start from [`06-seo-workspace`](06-seo-workspace/) or [`48-automation-starter`](48-automation-starter/).

## Want the finished report instead?

[![Three pages of a sample report: summary, recommendations and re-measure plan](docs/sample-report.png)](https://aiseoindetail.com/files/ai-seo-in-detail-sample-report.pdf)

Here you run one step at a time, and you decide what the numbers mean. The **Pro Kit** does the rest. You type one sentence in Claude Code,
*run the SEO In Detail method on example.com*, and it works through the method in order, asks before it spends anything and writes the report above.

| | This repo | Pro Kit |
|---|---|---|
| How it runs | One script at a time | The whole analysis, in order |
| Who reads the numbers | You, with the episode as a guide | The skill, with the evidence for each conclusion |
| What you get | Tables and CSV files | A PDF report in your language, with up to five ranked actions and a date to measure each one |
| For clients | Build your own report | Your name on the report |
| Also answers | | Why did traffic drop? Is this niche worth a site? Did the change work? |
| Worksheets and checklists | One by one, from the episode pages | All in one download |
| The handbook | [Chapter 10 as a sample](https://aiseoindetail.com/files/seo-in-detail-handbook-chapter-10.pdf) | The whole method as a book: 50 chapters in English, German, Spanish and French |
| Price | Free | $49 once, VAT included. 12 months of updates, 14-day refund |

**[See the sample report (PDF)](https://aiseoindetail.com/files/ai-seo-in-detail-sample-report.pdf)** · **[Get the Pro Kit](https://aiseoindetail.com/pro-kit/?utm_source=github&utm_medium=repo&utm_campaign=readme-pro-kit)**

The sample was written by the skill. The shop and its numbers are made up. The Pro Kit isn't part of this repo, and everything here works without it.

## What's inside

### Foundations

Accounts, keys, one database, a cost gate.

| Episode | Folder | What it does | Data |
|---|---|---|---|
| [1](https://aiseoindetail.com/episodes/01-seo-analysis-framework/?utm_source=github&utm_medium=repo&utm_campaign=ep01-index) · [video](https://youtu.be/ecLH4muIZ58) | [download](https://aiseoindetail.com/episodes/01-seo-analysis-framework/?utm_source=github&utm_medium=repo&utm_campaign=ep01-sheet) | **The 3-Part SEO Analysis Checklist.** Traffic, SERP, Gap — always in that order. Two printable pages. | none |
| [2](https://aiseoindetail.com/episodes/02-seo-data-and-api-costs/?utm_source=github&utm_medium=repo&utm_campaign=ep02-index) · [video](https://youtu.be/vX9vPhP1nFw) | [download](https://aiseoindetail.com/episodes/02-seo-data-and-api-costs/?utm_source=github&utm_medium=repo&utm_campaign=ep02-sheet) | **SEO Data Budget Calculator.** Keywords × frequency × depth → your real monthly SEO data cost. Spreadsheet + one-page guide. | none |
| [3](https://aiseoindetail.com/episodes/03-dataforseo-api-from-zero/?utm_source=github&utm_medium=repo&utm_campaign=ep03-index) · [video](https://youtu.be/yYE3N9WQ-5A) | [`03-dfs-first-call`](03-dfs-first-call/) | **DataForSEO First Call Starter Script.** Credentials outside the code, a free check first, one live call, cache before you parse. Python, standard library only. | DataForSEO, paid |
| [4](https://aiseoindetail.com/episodes/04-google-search-console-api/?utm_source=github&utm_medium=repo&utm_campaign=ep04-index) · [video](https://youtu.be/IZKCmHf2b-Q) | [`04-gsc-pull`](04-gsc-pull/) | **Search Console Daily Pull Script + SQLite Schema.** Stop exporting 1 000-row CSVs: a daily Search Console pull into SQLite, with pagination, cache and a sanity check. | GSC or GA4, free |
| [5](https://aiseoindetail.com/episodes/05-ga4-search-console-dataforseo-data-model/?utm_source=github&utm_medium=repo&utm_campaign=ep05-index) · [video](https://youtu.be/eqbtp-7OZzg) | [`05-seo-data-model`](05-seo-data-model/) | **SEO Data Model: SQLite Schema + URL Normalizer.** One data model for Search Console, GA4 and DataForSEO: the SQLite schema, the page_summary view and the URL normalizer from episode 5. | GSC or GA4, free |
| [6](https://aiseoindetail.com/episodes/06-seo-analysis-workspace-python-sqlite/?utm_source=github&utm_medium=repo&utm_campaign=ep06-index) · [video](https://youtu.be/HwUHos1dGVA) | [`06-seo-workspace`](06-seo-workspace/) | **SEO Workspace Template with a Cost Gate.** One folder, one database, a cache for everything, secrets outside, and a gate in front of every paid call. Unzip and start. | DataForSEO, paid |
| [7](https://aiseoindetail.com/episodes/07-dataforseo-claude-code-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep07-index) · [video](https://youtu.be/bFZl3topeME) | [`07-first-analysis`](07-first-analysis/) | **First-Analysis Prompt + Cost-Gate & Verification Checklist.** The prompt, the four-part cost gate and the five-minute verification routine from your first DataForSEO + Claude Code analysis. | your own files |

### Part 1: Traffic

What is happening on your site? Runs on Search Console and GA4, free.

| Episode | Folder | What it does | Data |
|---|---|---|---|
| [8](https://aiseoindetail.com/episodes/08-read-search-console-metrics/?utm_source=github&utm_medium=repo&utm_campaign=ep08-index) · [video](https://youtu.be/wLhOek5j7mM) | [download](https://aiseoindetail.com/episodes/08-read-search-console-metrics/?utm_source=github&utm_medium=repo&utm_campaign=ep08-sheet) | **Search Console Reading Checklist.** Four metrics, two averaging traps, whole weeks and a reading order. One printable page. | none |
| [9](https://aiseoindetail.com/episodes/09-search-console-page-vs-query-data/?utm_source=github&utm_medium=repo&utm_campaign=ep09-index) · [video](https://youtu.be/eihPm_QSu2s) | [`09-hidden-query-share`](09-hidden-query-share/) | **Hidden Query Share Script for Search Console.** Why Search Console numbers never add up: measure the visible share of every page's clicks and impressions. Python script + README. | GSC or GA4, free |
| [10](https://aiseoindetail.com/episodes/10-find-striking-distance-pages-search-console/?utm_source=github&utm_medium=repo&utm_campaign=ep10-index) · [video](https://youtu.be/Gax_3auaSlQ) | [`10-striking-distance`](10-striking-distance/) | **Striking Distance Finder + Worksheet.** Find the pages stuck on page two, rank them by the striking-distance impressions they collect, and log every change. Python script + Excel worksheet. | GSC or GA4, free |
| [11](https://aiseoindetail.com/episodes/11-find-low-ctr-pages-rewrite-titles/?utm_source=github&utm_medium=repo&utm_campaign=ep11-index) · [video](https://youtu.be/ZmxHEcZwqbY) | [`11-ctr-underperformers`](11-ctr-underperformers/) | **CTR Underperformer Finder + Title Change Log.** Ranks well, gets skipped: find the titles to rewrite with your own CTR curve, then log and re-measure every change. | GSC or GA4, free |
| [12](https://aiseoindetail.com/episodes/12-keyword-cannibalization-detect-fix/?utm_source=github&utm_medium=repo&utm_campaign=ep12-index) · [video](https://youtu.be/7ayc5UTmXis) | [`12-cannibalization`](12-cannibalization/) | **Keyword Cannibalization Checker + Decision Tree.** Most flagged cannibalization is healthy overlap. Find the real cases in Search Console: position, time, intent — then the right fix. | GSC or GA4, free |
| [13](https://aiseoindetail.com/episodes/13-seasonality-trend-analysis-organic-traffic/?utm_source=github&utm_medium=repo&utm_campaign=ep13-index) · [video](https://youtu.be/5_74k-Kcjf4) | [`13-seasonality`](13-seasonality/) | **Season vs SEO Trend Template.** Rolling averages, year over year, a demand index from monthly volumes, and clicks per unit of demand. Excel/Sheets template + Python script. | your own files |
| [14](https://aiseoindetail.com/episodes/14-branded-vs-non-branded-traffic/?utm_source=github&utm_medium=repo&utm_campaign=ep14-index) · [video](https://youtu.be/rSWGGNXIYuE) | [`14-brand-regex`](14-brand-regex/) | **Brand Regex Starter Kit.** Split brand from non-brand, catch the misspellings, report non-brand as your SEO number. Regex templates + Python script + checklist. | your own files |
| [15](https://aiseoindetail.com/episodes/15-filter-bot-traffic-ga4/?utm_source=github&utm_medium=repo&utm_campaign=ep15-index) · [video](https://youtu.be/yw1uDUmaVzI) | [download](https://aiseoindetail.com/episodes/15-filter-bot-traffic-ga4/?utm_source=github&utm_medium=repo&utm_campaign=ep15-sheet) | **GA4 Bot-Filter Checklist.** Hostname first, bot patterns in clusters, GA4 against Search Console. One printable page. | none |
| [16](https://aiseoindetail.com/episodes/16-website-traffic-drop-diagnosis/?utm_source=github&utm_medium=repo&utm_campaign=ep16-index) · [video](https://youtu.be/mp88Khj_08A) | [download](https://aiseoindetail.com/episodes/16-website-traffic-drop-diagnosis/?utm_source=github&utm_medium=repo&utm_campaign=ep16-sheet) | **Traffic Drop Diagnostic Checklist.** Six steps, always in the same order, and a one-line diagnosis template. One printable page. | none |
| [17](https://aiseoindetail.com/episodes/17-crawl-vs-index-vs-rank/?utm_source=github&utm_medium=repo&utm_campaign=ep17-index) · [video](https://youtu.be/o7gn8yGMoxs) | [`17-crawl-index-rank-funnel`](17-crawl-index-rank-funnel/) | **Crawl > Index > Rank Funnel Worksheet + Index Sampling Script.** Measure crawl, index and rank separately and see where pages get stuck. Excel funnel worksheet + Python index-sampling script. | GSC or GA4, free |

### Part 2: SERP

What does Google show for these searches, and can you win there?

| Episode | Folder | What it does | Data |
|---|---|---|---|
| [18](https://aiseoindetail.com/episodes/18-search-volume-explained/?utm_source=github&utm_medium=repo&utm_campaign=ep18-index) · [video](https://youtu.be/O8O1nSqPJ90) | [download](https://aiseoindetail.com/episodes/18-search-volume-explained/?utm_source=github&utm_medium=repo&utm_campaign=ep18-sheet) | **Search Volume Sanity Checklist.** Source, time window, grouping, location, rounding: five checks before you trust a volume. One printable page. | none |
| [19](https://aiseoindetail.com/episodes/19-zero-search-volume-keywords/?utm_source=github&utm_medium=repo&utm_campaign=ep19-index) · [video](https://youtu.be/MqfQzj_w2wE) | [`19-zero-volume-decision-sheet`](19-zero-volume-decision-sheet/) | **Zero-Volume Decision Sheet + Impression Check Script.** Zero means below the floor, not no demand. Decide Build, Support or Skip from impressions, the results page and the parent topic. Excel sheet + Python script. | your own files |
| [20](https://aiseoindetail.com/episodes/20-singular-vs-plural-keywords/?utm_source=github&utm_medium=repo&utm_campaign=ep20-index) · [video](https://youtu.be/21yGUSfcjF8) | [`20-singular-plural-validation`](20-singular-plural-validation/) | **Singular vs Plural Validation Script + Decision Sheet.** Test the form before the big pull: one validation task, a verdict, and the rule for combining volumes. Python script + Excel decision sheet. | DataForSEO, paid |
| [21](https://aiseoindetail.com/episodes/21-keyword-intent-classification/?utm_source=github&utm_medium=repo&utm_campaign=ep21-index) · [video](https://youtu.be/xJAaZqExeFg) | [`21-intent-classifier-kit`](21-intent-classifier-kit/) | **Intent Classifier Kit: Rules, Prompt, Validation and Sample Sheet.** Rules for the obvious keywords, a fixed-label prompt for the rest, automatic validation and a sample check. Python script, prompt, rule file + Excel sheet. | your own files |
| [22](https://aiseoindetail.com/episodes/22-rank-keywords-by-cpc-value/?utm_source=github&utm_medium=repo&utm_campaign=ep22-index) · [video](https://youtu.be/AdJA_Dq318U) | [download](https://aiseoindetail.com/episodes/22-rank-keywords-by-cpc-value/?utm_source=github&utm_medium=repo&utm_campaign=ep22-sheet) | **Keyword Value Score Sheet.** Rank keywords by money, not just volume: volume x your own CTR x CPC, sorted into three tiers. Excel sheet. | none |
| [23](https://aiseoindetail.com/episodes/23-keyword-ideas-related-keywords-dataforseo/?utm_source=github&utm_medium=repo&utm_campaign=ep23-index) · [video](https://youtu.be/M6sMVK2s2cg) | [`23-keyword-discovery`](23-keyword-discovery/) | **Keyword Discovery Script.** From a few seeds to one clean master list: three Labs endpoints, a limit on every call, a careful merge and flags instead of deletions. Python script. | DataForSEO, paid |
| [24](https://aiseoindetail.com/episodes/24-keyword-clustering-serp-overlap/?utm_source=github&utm_medium=repo&utm_campaign=ep24-index) · [video](https://youtu.be/FVzv5On32rk) | [`24-serp-overlap-clustering`](24-serp-overlap-clustering/) | **SERP Overlap Clustering Script + Cluster Table.** Let the results page decide how many pages to build: three shared URLs, one page. Python script + Excel cluster table. | your own files |
| [25](https://aiseoindetail.com/episodes/25-buyer-intent-keywords-head-terms/?utm_source=github&utm_medium=repo&utm_campaign=ep25-index) · [video](https://youtu.be/XWbyG4pwPH8) | [download](https://aiseoindetail.com/episodes/25-buyer-intent-keywords-head-terms/?utm_source=github&utm_medium=repo&utm_campaign=ep25-sheet) | **Buying-Modifier List + Decomposition Sheet.** A big head term is a sum of many intents. Break it down, measure the buying phrases and plan from the real number. Excel sheet. | none |
| [26](https://aiseoindetail.com/episodes/26-serp-analysis-step-by-step/?utm_source=github&utm_medium=repo&utm_campaign=ep26-index) · [video](https://youtu.be/hn2ZGnOYXHg) | [download](https://aiseoindetail.com/episodes/26-serp-analysis-step-by-step/?utm_source=github&utm_medium=repo&utm_campaign=ep26-sheet) | **SERP Analysis Worksheet (10 Keywords).** Same settings, same six columns, and a verdict that names a page type. Excel worksheet for ten keywords. | none |
| [27](https://aiseoindetail.com/episodes/27-dataforseo-serp-api-live/?utm_source=github&utm_medium=repo&utm_campaign=ep27-index) · [video](https://youtu.be/krG7HL5HULg) | [`27-live-serp-snapshots`](27-live-serp-snapshots/) | **Live SERP Fetch + Parse + SQLite Snapshot Script.** Store every results page as a dated snapshot you can sort and compare. Python script with a cost gate, a cache folder and a SQLite table. | DataForSEO, paid |
| [28](https://aiseoindetail.com/episodes/28-serp-features-paa-snippets-ai-overviews/?utm_source=github&utm_medium=repo&utm_campaign=ep28-index) · [video](https://youtu.be/qP5CCWKCOPM) | [download](https://aiseoindetail.com/episodes/28-serp-features-paa-snippets-ai-overviews/?utm_source=github&utm_medium=repo&utm_campaign=ep28-sheet) | **SERP Feature Cheat Sheet.** Nine SERP features: clicks, intent, DataForSEO item type and what to store. One printable page. | none |
| [29](https://aiseoindetail.com/episodes/29-serp-analysis-site-types/?utm_source=github&utm_medium=repo&utm_campaign=ep29-index) · [video](https://youtu.be/Ue6-8mtZ-0I) | [`29-domain-type-taxonomy`](29-domain-type-taxonomy/) | **Domain-Type Taxonomy + Labeling Rules.** Eight fixed site types, labeling rules, and SQL for the share of the top 10 per type. One-page PDF + SQL file. | your own files |
| [30](https://aiseoindetail.com/episodes/30-search-intent-serp-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep30-index) · [video](https://youtu.be/iiZjfOS2gAs) | [download](https://aiseoindetail.com/episodes/30-search-intent-serp-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep30-sheet) | **Page Type to Intent Mapping Sheet + Comparison Template.** Read intent from the page types in the top ten, flag mixed results, and compare with your text labels. Excel sheet. | none |
| [31](https://aiseoindetail.com/episodes/31-keyword-difficulty-serp-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep31-index) · [video](https://youtu.be/GxX-dQkClDY) | [download](https://aiseoindetail.com/episodes/31-keyword-difficulty-serp-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep31-sheet) | **DIY Keyword Difficulty Scoring Sheet.** Four signals from the SERP, scored 0 to 3, put in a band: a difficulty score you can explain line by line. Excel sheet. | none |
| [32](https://aiseoindetail.com/episodes/32-weak-serp-hunting-winnable-keywords/?utm_source=github&utm_medium=repo&utm_campaign=ep32-index) · [video](https://youtu.be/xuSdoZqbZ1Y) | [download](https://aiseoindetail.com/episodes/32-weak-serp-hunting-winnable-keywords/?utm_source=github&utm_medium=repo&utm_campaign=ep32-sheet) | **Weak-SERP Hunting Checklist + Weakness Index Sheet.** Four weak signals, weighted by position and checked against intent and demand. One-page PDF checklist + Excel sheet. | none |
| [33](https://aiseoindetail.com/episodes/33-serp-volatility-freshness-signals/?utm_source=github&utm_medium=repo&utm_campaign=ep33-index) · [video](https://youtu.be/9DF1_gvyo3k) | [`33-serp-snapshot-churn`](33-serp-snapshot-churn/) | **SERP Snapshot & Churn Kit.** Weekly snapshots, two churn numbers, a control set and a freshness label. SQLite schema + Python script + one-page checklist. | your own files |
| [34](https://aiseoindetail.com/episodes/34-mobile-desktop-location-serp-differences/?utm_source=github&utm_medium=repo&utm_campaign=ep34-index) · [video](https://youtu.be/6ow3QzAcNdk) | [`34-device-location-sampling`](34-device-location-sampling/) | **Device & Location SERP Sampling Plan.** Sample, then decide: which keywords need their own device or location. Excel sampling plan + Python overlap script. | your own files |
| [35](https://aiseoindetail.com/episodes/35-serp-validation-gates-before-building/?utm_source=github&utm_medium=repo&utm_campaign=ep35-index) · [video](https://youtu.be/089l-P6FrOM) | [download](https://aiseoindetail.com/episodes/35-serp-validation-gates-before-building/?utm_source=github&utm_medium=repo&utm_campaign=ep35-sheet) | **SERP Gate Checklist (Go / No-Go / Park).** Three gates, decided in advance: demand, a winnable SERP and a page type you can build. Go, no-go or park. One printable page. | none |
| [36](https://aiseoindetail.com/episodes/36-competitor-website-analysis-serp/?utm_source=github&utm_medium=repo&utm_campaign=ep36-index) · [video](https://youtu.be/WKBUGsjubKg) | [`36-competitor-serp-kit`](36-competitor-serp-kit/) | **Competitor SERP Kit.** Find who really ranks across your keywords, then pick three to five competitors with a role for each. Python script + Excel scorecard. | your own files |

### Part 3: Gap

What do competitors have that you don't, and what do you do first?

| Episode | Folder | What it does | Data |
|---|---|---|---|
| [37](https://aiseoindetail.com/episodes/37-content-gap-analysis-three-types/?utm_source=github&utm_medium=repo&utm_campaign=ep37-index) · [video](https://youtu.be/M3KYT7m64c0) | [download](https://aiseoindetail.com/episodes/37-content-gap-analysis-three-types/?utm_source=github&utm_medium=repo&utm_campaign=ep37-sheet) | **Gap Analysis Process Map.** Three gaps with input, method and output, the false-gap filter, and the whole process on one printable page. | none |
| [38](https://aiseoindetail.com/episodes/38-competitor-ranked-keywords-export/?utm_source=github&utm_medium=repo&utm_campaign=ep38-index) · [video](https://youtu.be/IXvcFc0nfDg) | [`38-ranked-keywords-export`](38-ranked-keywords-export/) | **Ranked Keywords Export Script + SQLite Schema.** Export what your competitors rank for: filtered, cached and stored with dates so you can compare. Python script + SQLite schema. | DataForSEO, paid |
| [39](https://aiseoindetail.com/episodes/39-competitor-keyword-gap-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep39-index) · [video](https://youtu.be/CU6rTKvN7iY) | [`39-keyword-gap-queries`](39-keyword-gap-queries/) | **Keyword Gap Query Pack.** Turn their keywords minus yours into a short, verified gap list: missing, weak, shared. SQL + Python script. | DataForSEO, paid |
| [40](https://aiseoindetail.com/episodes/40-page-type-gap-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep40-index) · [video](https://youtu.be/V1tMmii3rRw) | [`40-page-type-inventory`](40-page-type-inventory/) | **Sitemap Page-Type Inventory Script + Matrix.** Group URLs instead of keywords and find the page types your competitors have and you don't. Python script + Excel matrix. | your own files |
| [41](https://aiseoindetail.com/episodes/41-internal-linking-depth-breadth-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep41-index) · [video](https://youtu.be/6B6bNnZ4088) | [`41-internal-link-crawler`](41-internal-link-crawler/) | **Internal Link Crawler + Depth Report.** Measure the structural gap: click depth, inbound links and orphans, compared with a competitor per page type. Python script, no API. | your own files |
| [42](https://aiseoindetail.com/episodes/42-backlink-authority-gap-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep42-index) · [video](https://youtu.be/9FVvgxvONUc) | [download](https://aiseoindetail.com/episodes/42-backlink-authority-gap-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep42-sheet) | **Authority Gap Check.** Is it really links? Count domains, compare ranking pages, and get a yes, partly or no per keyword group. Excel sheet. | none |
| [43](https://aiseoindetail.com/episodes/43-seo-gap-sizing-volume-winnability-value/?utm_source=github&utm_medium=repo&utm_campaign=ep43-index) · [video](https://youtu.be/vaYMcUfy4n0) | [download](https://aiseoindetail.com/episodes/43-seo-gap-sizing-volume-winnability-value/?utm_source=github&utm_medium=repo&utm_campaign=ep43-sheet) | **Gap Sizing Sheet.** Volume times winnability times value, with honest rounding, ranges and a sensitivity check. Excel sheet with a worked example. | none |
| [44](https://aiseoindetail.com/episodes/44-seo-prioritization-framework/?utm_source=github&utm_medium=repo&utm_campaign=ep44-index) · [video](https://youtu.be/790tbpu-jgE) | [download](https://aiseoindetail.com/episodes/44-seo-prioritization-framework/?utm_source=github&utm_medium=repo&utm_campaign=ep44-sheet) | **SEO Prioritization Sheet.** Turn a scored gap list into a ranked plan of five, with a reason and a re-measure date for each. Excel sheet. | none |
| [45](https://aiseoindetail.com/episodes/45-gap-analysis-report-template/?utm_source=github&utm_medium=repo&utm_campaign=ep45-index) · [video](https://youtu.be/dhcSUDihfuk) | [download](https://aiseoindetail.com/episodes/45-gap-analysis-report-template/?utm_source=github&utm_medium=repo&utm_campaign=ep45-sheet) | **Gap Analysis Report Template.** Decision first, evidence for every claim, honest numbers: seven sections, recommendation cards and an appendix. Editable template. | none |
| [46](https://aiseoindetail.com/episodes/46-measure-seo-changes-before-after/?utm_source=github&utm_medium=repo&utm_campaign=ep46-index) · [video](https://youtu.be/6iq1c21kyzc) | [`46-change-log-re-measure`](46-change-log-re-measure/) | **Change Log + Re-Measure Sheet.** Metric chosen in advance, window from the recrawl, always a control group. Excel sheet + CSV + SQLite schema. | your own files |

### The whole loop

Run it, automate it, watch it.

| Episode | Folder | What it does | Data |
|---|---|---|---|
| [47](https://aiseoindetail.com/episodes/47-full-seo-analysis-real-site/?utm_source=github&utm_medium=repo&utm_campaign=ep47-index) · [video](https://youtu.be/UH8Dyc2GXfM) | [download](https://aiseoindetail.com/episodes/47-full-seo-analysis-real-site/?utm_source=github&utm_medium=repo&utm_campaign=ep47-sheet) | **Full SEO Analysis Checklist.** The whole loop, step by step, with the episode for each step and a blank template for the plan of five. Two printable pages. | none |
| [48](https://aiseoindetail.com/episodes/48-seo-automation-claude-code/?utm_source=github&utm_medium=repo&utm_campaign=ep48-index) · [video](https://youtu.be/jNSwqjWpg6Q) | [`48-automation-starter`](48-automation-starter/) | **Automation Starter: CLAUDE.md Rules + Cost Gate.** Automate the collecting, gate the spending, keep the decisions human. CLAUDE.md template, weekly skill, folder layout and a Python cost gate. | DataForSEO, paid |
| [49](https://aiseoindetail.com/episodes/49-seo-monitoring-dashboard/?utm_source=github&utm_medium=repo&utm_campaign=ep49-index) · [video](https://youtu.be/_-G0uIHcghg) | [`49-monthly-seo-dashboard`](49-monthly-seo-dashboard/) | **One-Page Monthly SEO Dashboard.** One page, one funnel, a health check and one decision a month. Excel template + SQLite views. | your own files |
| [50](https://aiseoindetail.com/episodes/50-seo-data-analysis-mistakes/?utm_source=github&utm_medium=repo&utm_campaign=ep50-index) · [video](https://youtu.be/cJ-foxtkjZM) | [download](https://aiseoindetail.com/episodes/50-seo-data-analysis-mistakes/?utm_source=github&utm_medium=repo&utm_campaign=ep50-sheet) | **10 SEO Data Mistakes Checklist.** Ten mistakes, one habit: check where every number comes from. One printable page with the episode for each fix. | none |

"download" means a worksheet, a template or a checklist without code. It's free on the episode page.

## Cost and safety

- **Search Console and GA4 are free**, and the scripts ask for read-only access.
- **DataForSEO is paid and optional.** Read the folder's README before the first run. Most paid scripts show the cost and stop, and only call the API with `--live`.
- **Keys never go in the code.** The scripts read them from environment variables or from a file outside the project.
- **Nothing here changes your website.** The scripts read, calculate and report.
- Prices change. Check the provider's price list before a large pull.

## Requirements

Python 3.9 or newer. Most scripts need nothing else. The ones that read Search Console or GA4 need `google-api-python-client` and `google-auth`.

## Questions and bugs

Open an issue and say which folder, which command and what it printed. **Remove keys, domains and search terms you don't want public.**

## Licence

MIT, see [LICENSE](LICENSE). Example domains and numbers are made up. The narration of the course is AI-generated; the analysis and data are real.
