# seo-workspace — a clean SEO analysis workspace with a cost gate

From **AI SEO In Detail, Episode 6: Set Up Your SEO Analysis Workspace (Python + SQLite + Claude Code)** —
youtube.com/@AISEOInDetail

One folder, one database, a cache for everything, secrets outside, and a gate in front of every paid call.
Unzip it, rename it after your project, and start working.

## What's in it

```
seo-workspace/
├── CLAUDE.md              instructions for Claude Code: layout, secrets, cache-first, the cost gate
├── requirements.txt       three packages; SQLite is built into Python
├── schema.sql             the Episode 5 tables + api_log (one row per paid call)
├── keywords.example.txt   five made-up keywords for the example
├── scripts/
│   ├── paid.py            paid_call(): refuses without a confirmation flag, cache-first, logs the cost
│   ├── serp_check.py      example paid script built on paid_call(): plan → GO → cache → database → report
│   ├── normalize_url.py   the Episode 5 URL function, so pages join across tables
│   ├── init_db.py         creates data/seo.db from schema.sql
│   └── set_key.sh         stores your DataForSEO key outside the project, without showing it
├── cache/  dfs/ gsc/ ga4/ raw API responses, untouched — the most valuable folder
├── data/                  seo.db
└── reports/               dated outputs, written by scripts
```

The rule behind the layout is one direction of flow: **cache → database → reports**.
Nothing is edited by hand in the middle, so every number in a report traces back to a script and a cache file.

## 1. Python and a virtual environment

```bash
cd seo-workspace
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
python3 scripts/init_db.py          # creates data/seo.db
python3 scripts/paid.py selftest    # offline check of the gate, no key needed
```

## 2. Keys live outside the project

```bash
bash scripts/set_key.sh                              # run it yourself; the password is not shown
set -a; source ~/.seo-secrets/dataforseo.env; set +a   # load it into this terminal session
```

Keys never go into a script, a config file or `CLAUDE.md`, and never into a chat with an AI assistant —
anything typed into a chat ends up in a log. Scripts read them as environment variables
(`DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD`; for Search Console, `GSC_KEY_FILE` pointing at a JSON key in
your home folder). The project can then be synced, shared or put in version control safely.

## 3. The cost gate, in two layers

**The rule** (in `CLAUDE.md`) handles intent. Before any paid call the assistant shows what it will call,
how many requests, and the estimated cost — then stops and waits for your explicit GO.

**The code** (`scripts/paid.py`) handles mistakes. `paid_call()` returns the cached response if there is one;
otherwise it refuses unless the caller passes `confirm=True`, saves the raw response before anything is
parsed, and writes the cost to `api_log`. Gate before, log after.

```bash
python3 scripts/serp_check.py keywords.example.txt          # shows the plan and the cost, calls nothing
#   Paid calls planned:
#       5 × live SERP, depth 10, loc 2840/en, desktop   ≈ $0.020
#     Total ≈ $0.020 · cache hits: 0
python3 scripts/serp_check.py keywords.example.txt --go     # only after your GO
python3 scripts/serp_check.py keywords.example.txt          # again: 5 cache hits, 0 paid calls, $0.000
```

Made-up example: 200 keywords at depth 10, about four tenths of a cent each, is around $0.80
(unit prices as of Dec 2026 — check current pricing and edit `PRICES` in `paid.py`).
The gate isn't about one run. It's about the loop that retries, or the script that gets ten thousand
keywords instead of a hundred.

What did it cost? One query:

```sql
SELECT substr(ts, 1, 7) AS month, ROUND(SUM(cost), 3) AS usd, COUNT(*) AS calls FROM api_log GROUP BY month;
```

Free calls — Search Console, Analytics, the DataForSEO balance check — run without the gate.

## 4. A day in the workspace

1. Write the question in one sentence ("Which pages lost clicks in the last four weeks, and did their position change?").
2. Give it to Claude Code. It reads `CLAUDE.md`, finds the tables and writes a short script.
3. Read the script before it runs. Never skip that step.
4. It runs: free data from the cache and the database; a paid call stops at the gate and asks.
5. The result lands in `reports/` as a dated file, with the script next to it. Next month, same script, honest comparison.

## Related kits

- Episode 3 — DataForSEO first call: credentials, balance check, one live call, cache before parse.
- Episode 4 — `gsc_pull.py`: every row of your Search Console data into its own `gsc.db`. Keep that folder as it is.
- Episode 5 — the data model: `page_summary` view and `normalize_url()`. Its `load_gsc.py` and `ga4_pull.py` fill this
  workspace: `python3 load_gsc.py --from /path/to/04-gsc-pull/gsc.db --to /path/to/seo-workspace/data/seo.db`.

---
Free to use and modify. No keys included, no sign-up. The Pro Kit (aiseoindetail.com/pro-kit/) bundles
every script and template from the series, maintained.

## Update, November 2026: real URLs instead of google.com/goto

Since August 2026 Google wraps the links in its results in `google.com/goto` redirects, so a Live SERP request can return `google.com` as the domain of every result. The scripts now send `"resolve_goto_urls": true`, which makes DataForSEO follow the redirects and return the real destination URLs. It adds at least 40 seconds per Live request (at most 260), so the network timeout is 300 seconds. There is no extra charge. If you already have results with goto links, the free endpoint `POST /v3/appendix/goto_url_converter` converts up to 100 of them per request.

## Update, December 2026: poisoned results and current prices

Google can serve automated requests a results page that differs from what people see. The scripts now also send `"resolve_poisoned_results": true`, which makes DataForSEO detect and fix such pages. It adds one base price per request. The base price for live results is now $0.002 per 10 results, so one request costs about **$0.004 at depth 10, $0.006 at depth 20 and $0.008 at depth 30**. The videos quote the prices from when they were recorded ($0.003 at depth 10). Check the current price list before a large run.
