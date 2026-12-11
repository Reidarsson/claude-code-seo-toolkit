# CLAUDE.md — SEO analysis workspace

Instructions for Claude Code. It reads this file at the start of every session.
Rules, not essays: keep it short enough that every line gets followed.
(Example project: example-shop.test, a made-up coffee equipment shop. Replace with your own site.)

## Layout — one direction of flow: cache → database → reports

- `scripts/` — every pull and every analysis is a script, not a click. If it was done twice, it becomes a script.
- `cache/<source>/` — raw API responses, untouched (`dfs/`, `gsc/`, `ga4/`). Never edit, rename or delete files here.
- `data/seo.db` — one SQLite database, schema in `schema.sql`. Tables are filled by scripts only.
- `reports/` — dated outputs (`YYYY-MM-DD_<name>.csv` / `.md`), written by scripts.
- Nothing is edited by hand in the middle. To change a number, change the script and re-run it.

## Secrets

- Keys live OUTSIDE the project, in `~/.seo-secrets/`, readable only by the user (chmod 600).
  Scripts read them as environment variables (`DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD`, `GSC_KEY_FILE`).
- Never read, open, print or echo a key file or an environment variable that holds a key.
- Never write a key into any file in this project, and never ask the user to paste a key into the chat.
  If a key must be set, tell the user to run `bash scripts/set_key.sh` themselves.

## Cache-first for all API calls

- Every script checks `cache/` before it calls an API, and saves the raw response to `cache/`
  BEFORE it parses anything.
- Cache file names say what's inside: dated folder + keyword, location, language and depth in the name.
- Re-parsing, a different summary or a follow-up question reads from the cache, never from the API.

## The cost gate — no paid call without an explicit GO + cost estimate

Free calls may run without asking: Search Console API, GA4 Data API, the DataForSEO balance check.

Every other DataForSEO endpoint (and any other paid API) is a paid call. Before ANY paid call:

1. Show **what** will be called: endpoint and parameters (depth, location, language, device).
2. Show **how many** requests or tasks, after cache hits are subtracted.
3. Show the **estimated cost** in USD (unit prices are in `scripts/paid.py`, `PRICES`).
4. **Stop and wait** for the user to type GO. "ok", "sounds good", silence, or a GO for a different
   run is not a GO.

- Paid calls go through `paid_call()` in `scripts/paid.py` — never call a paid endpoint any other way.
  Scripts print the plan without `--go`; run them with `--go` only after the user's GO for that exact plan.
- If the run would cost more than the plan said (more keywords, retries, deeper results), stop and ask again.
- After the call the cost is written to the `api_log` table. Gate before, log after.

## Working style

- Show the script, or the diff, before running it. The user reviews it — that step is never skipped.
- Every report says which script and command produced it.
- If a conclusion depends on request parameters (depth, location, device), say so in the report.
