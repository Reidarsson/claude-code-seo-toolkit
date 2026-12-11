# dfs_first_call.py — your first DataForSEO call

> Explained in [episode 3: DataForSEO API From Zero: Account, Keys and Your First Call](https://aiseoindetail.com/episodes/03-dataforseo-api-from-zero/?utm_source=github&utm_medium=repo&utm_campaign=ep03-readme) (video, transcript and free download).

From **AI SEO In Detail, Episode 3: DataForSEO From Zero** — youtube.com/@AISEOInDetail

One small script that does the four things from the episode: credentials from environment
variables, a free balance check, one live results-page request (cache first, status code checked
per task), and parsing the cached JSON into a SQLite table `serp_snapshot`.

Standard library only. Python 3.9 or newer. No `pip install`.

## 1. Credentials — outside the project

In the DataForSEO dashboard you find your **API login** and **API password**. The API password is
*not* the password you use to log in to the website.

Keep them in a small file in your home folder, outside every project, readable only by you. Create it
empty and private first, then type the two lines in an editor (not on the command line: what you type
there is saved in your shell history):

```bash
touch ~/.dataforseo.env && chmod 600 ~/.dataforseo.env
nano ~/.dataforseo.env        # or any editor
```

The file holds two lines:

```
DATAFORSEO_LOGIN=your-api-login
DATAFORSEO_PASSWORD=your-api-password
```

Load them into your shell before running the script:

```bash
set -a; source ~/.dataforseo.env; set +a
```

Never paste the values into the script, a notebook, version control or a chat with an AI assistant.
If a key leaks, change the API password in the dashboard — the old one stops working.

## 2. Run it

```bash
python3 dfs_first_call.py selftest                        # offline: fake response, no credentials needed
python3 dfs_first_call.py balance --sandbox               # sandbox: test your setup for free
python3 dfs_first_call.py serp "burr grinder" --sandbox   # sandbox: dummy data, not billed, kept in seo-sandbox.db
python3 dfs_first_call.py balance                         # free: real credentials + current balance
python3 dfs_first_call.py serp "burr grinder"             # live: shows estimated cost, asks for a yes
python3 dfs_first_call.py parse                           # re-parse every cached file, no calls, no cost
```

Options for `serp`: `--location us|uk|ca|au|de|se` (default `us`), `--language en`,
`--device desktop|mobile`, `--depth 10` (first page; deeper costs more), `--refresh` (pay for a new
call even if today's file exists), `--yes` (skip the prompt — use with care).

Always set location and language explicitly: the same keyword gives different results in different
countries.

## 3. What you get

```
cache/serp/2026-10-10/burr-grinder_us_en_d10.json   raw response, one file per keyword/location/language/depth/date
seo.db                                              SQLite, table serp_snapshot (one row per item on the page)

cache/serp-sandbox/…   and   seo-sandbox.db             the same for --sandbox runs
```

Sandbox answers are dummy data. They get their own cache folder and their own database, so a test run can
never end up next to your real results in `seo.db`. Delete `seo-sandbox.db` whenever you like.

The script checks the cache first. If today's file exists, it reads it — no call, no cost. If not,
it makes one paid call and **saves the raw response before parsing**. A crash in your parser costs
nothing; you just run `parse` again. And the folder of saved pages becomes a time series.

## 4. Reading the response

Four levels: `status_code` + `cost` at the top → `tasks[]` (each with its own `status_code`) →
`result[]` → `items[]` (the results page).

- Look at each item's `type` first: `organic`, `featured_snippet`, `people_also_ask`, `local_pack`, `video`, …
- Two rank numbers: `rank_absolute` counts every element on the page, features included;
  `rank_group` counts within the same type (the first organic result is 1). Pick one for your analysis and stick to it.
- Status codes: `20000` OK · `40xxx` something wrong with your request (bad parameter, balance run out) ·
  `50xxx` a problem on their side. The script checks every task, not only the whole response.

## Prices

The estimate uses about **$0.004 per live request at depth 10** and $0.008 at depth 30 — unit prices
as of Dec 2026, check current pricing. The billed amount is printed from the response's `cost` field.
Task mode (post now, collect later) is cheaper per request for big batches; this script uses live
mode, which is simpler for learning and small checks.

---
Demo keyword and domains (`example-shop.test`, `competitor-a.test`) are made up. No warranty — check
your own usage and costs. The narration and presenter of AI SEO In Detail are AI-generated; the analysis is real.

## Update, November 2026: real URLs instead of google.com/goto

Since August 2026 Google wraps the links in its results in `google.com/goto` redirects, so a Live SERP request can return `google.com` as the domain of every result. The scripts now send `"resolve_goto_urls": true`, which makes DataForSEO follow the redirects and return the real destination URLs. It adds at least 40 seconds per Live request (at most 260), so the network timeout is 300 seconds. There is no extra charge. If you already have results with goto links, the free endpoint `POST /v3/appendix/goto_url_converter` converts up to 100 of them per request.

## Update, December 2026: poisoned results and current prices

Google can serve automated requests a results page that differs from what people see. The scripts now also send `"resolve_poisoned_results": true`, which makes DataForSEO detect and fix such pages. It adds one base price per request. The base price for live results is now $0.002 per 10 results, so one request costs about **$0.004 at depth 10, $0.006 at depth 20 and $0.008 at depth 30**. The videos quote the prices from when they were recorded ($0.003 at depth 10). Check the current price list before a large run.
