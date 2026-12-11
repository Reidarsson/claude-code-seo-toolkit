# gsc_pull.py + schema.sql — your Search Console data, every day, in SQLite

> Explained in [episode 4: Google Search Console API: Pull Your Own Data With Python](https://aiseoindetail.com/episodes/04-google-search-console-api/?utm_source=github&utm_medium=repo&utm_campaign=ep04-readme) (video, transcript and free download).

From **AI SEO In Detail, Episode 4: Google Search Console API — Pull Your Own Data** —
youtube.com/@AISEOInDetail

The export button stops at 1 000 rows, and Search Console keeps about 16 months of history.
This script pulls every row through the API, one day at a time, into your own database — so the
history never disappears.

For each date it makes three pulls:

| Pull | Dimensions | Table | Use it for |
|---|---|---|---|
| site | date | `gsc_site_day` | the complete daily total — your sanity check against the interface |
| page | date, page | `gsc_page_day` | complete page totals |
| query | date, page, query | `gsc_query_day` | the detail (hidden and very rare queries are left out by Google, so this is always lower) |

Each pull pages through all rows (`rowLimit` 25 000 + `startRow`), saves every raw response as JSON in
`cache/` **before** parsing, and replaces that day in the database — pulling a day twice never doubles it.

## 1. Access: a service account (once)

1. In Google Cloud: create a project and **enable the Google Search Console API**.
2. Create a **service account** and download its **JSON key**.
3. In Search Console: open your property → Settings → Users and permissions → add the service
   account's e-mail address as a user. **Restricted** is enough for reading.

The script uses the read-only scope (`webmasters.readonly`), so even a bug can't change anything.
One service account can be added to many properties — one script can pull all your sites.

## 2. Install and configure

```bash
python3 -m venv ~/gsc-venv
~/gsc-venv/bin/pip install google-api-python-client google-auth
source ~/gsc-venv/bin/activate          # in every new terminal; Windows: %USERPROFILE%\gsc-venv\Scripts\activate

# keep the key OUTSIDE the project folder, readable only by you
mv ~/Downloads/your-key.json ~/.gsc-service-account.json
chmod 600 ~/.gsc-service-account.json

export GSC_KEY_FILE="$HOME/.gsc-service-account.json"   # never commit the key or paste it anywhere
export GSC_SITE="example-shop.test"                      # replace with your own property
```

`--site` / `GSC_SITE` is either a **bare domain** (`example-shop.test` → the domain property: every
subdomain and protocol) or a **URL prefix** with protocol and trailing slash
(`https://www.example-shop.test/` → only that prefix). Query the same property you look at in the interface.
`python3 gsc_pull.py sites` lists exactly what the service account can read.

## 3. Run it

```bash
python3 gsc_pull.py selftest                                 # offline, fake API, no key needed
python3 gsc_pull.py sites                                    # properties + permission level
python3 gsc_pull.py pull                                     # last 5 days, ending 2 days ago (defaults)
python3 gsc_pull.py pull --start 2026-09-01 --end 2026-09-30 # backfill a range (up to ~16 months back)
python3 gsc_pull.py pull --fresh                             # include preliminary data (dataState=all)
python3 gsc_pull.py check --days 14                          # totals and row counts per day
python3 gsc_pull.py export --by query,page --out queries.csv # last 28 stored days as CSV, no API calls
python3 gsc_pull.py reparse                                  # rebuild the tables from cache/, no API calls
```

`export` makes the file other kits ask for: `--by query,page` for brand split (Episode 14), zero-volume check
(Episode 19) and keyword gap (Episode 39), `--by date` for the Daily sheet in Episode 13. To use your data in the
shared database from Episodes 5, 6, 46 and 49, run `load_gsc.py` from the Episode 5 kit.

If Google returns nothing for a day you already have (it forgets days after about 16 months), your saved data is kept.

Files it creates next to the script: `gsc.db` (SQLite, schema from `schema.sql`) and
`cache/gsc/<property>/<date>/<pull>_NNN.json` (raw responses).

## 4. Schedule it

The last two or three days are usually missing or not final. So the daily job re-pulls the last
five days and overwrites them:

```cron
0 5 * * *  cd /path/to/gsc-pull && GSC_KEY_FILE=$HOME/.gsc-service-account.json /path/to/gsc-venv/bin/python gsc_pull.py pull >> pull.log 2>&1
```

When you compare periods, compare complete days only — a week that ends yesterday always looks like a drop.

## 5. Sanity-check the first pull

`python3 gsc_pull.py check` prints, per day: site total, sum of page rows, sum of query rows, the query
share and the number of query rows.

- The **site total** should match the interface for one complete day. If not: different property,
  different search type, or a day that isn't final yet.
- The **page sum** should be at or very close to the site total.
- The **query sum** will be lower — those are the hidden queries (Episode 9). Don't panic.
- A day with **far fewer query rows while clicks look normal** usually means a pagination bug, not an SEO event.

## Pitfalls

- Domain property vs URL-prefix property: they give different numbers. Use one, consistently.
- Position is an impression-weighted average — read it carefully (Episode 8).
- Don't judge indexing from the Sitemaps API "indexed" number — it has proven unreliable. Use URL
  Inspection (Episode 17).

---
`example-shop.test` is a placeholder — replace it with your own property. Free API, no cost. No warranty.
The narration and presenter of AI SEO In Detail are AI-generated; the analysis and data are real.
