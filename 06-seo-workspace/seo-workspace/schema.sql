-- schema.sql — the workspace database (data/seo.db)
-- From "AI SEO In Detail", Episode 6: Set Up Your SEO Analysis Workspace (youtube.com/@AISEOInDetail).
-- Create it with:   python3 scripts/init_db.py      (or: sqlite3 data/seo.db < schema.sql)
--
-- The five raw tables are the data model from Episode 5: one table per source, a primary key on the
-- date and dimensions, so a re-run REPLACES rows instead of doubling them.
-- New in Episode 6: api_log — one row per paid call, so "what did this analysis cost?" is a query,
-- not a guess. scripts/paid.py writes it; nothing else should.

PRAGMA journal_mode = WAL;

-- 1) Search Console, per page and day (complete page totals)
CREATE TABLE IF NOT EXISTS gsc_page_day (
    host        TEXT    NOT NULL,
    page        TEXT    NOT NULL,          -- normalized path, e.g. /p-3f9a1/
    date        TEXT    NOT NULL,
    clicks      INTEGER NOT NULL,
    impressions INTEGER NOT NULL,
    position    REAL,                      -- impression-weighted average
    pulled_at   TEXT    NOT NULL,
    PRIMARY KEY (host, page, date)
);

-- 2) Search Console, per page, query and day (hidden/rare queries are left out by Google)
CREATE TABLE IF NOT EXISTS gsc_query_day (
    host        TEXT    NOT NULL,
    page        TEXT    NOT NULL,
    query       TEXT    NOT NULL,          -- normalized: lower, trimmed, single spaces
    query_raw   TEXT    NOT NULL,          -- as reported (singular/plural matter for volume data)
    date        TEXT    NOT NULL,
    clicks      INTEGER NOT NULL,
    impressions INTEGER NOT NULL,
    position    REAL,
    pulled_at   TEXT    NOT NULL,
    PRIMARY KEY (host, page, query, date)
);

-- 3) GA4, per page and day — pulled WITH a hostName filter, never without
CREATE TABLE IF NOT EXISTS ga4_page_day (
    host        TEXT    NOT NULL,          -- GA4 hostName (the filter you can't skip)
    page        TEXT    NOT NULL,          -- normalized landing-page path
    date        TEXT    NOT NULL,
    channel     TEXT    NOT NULL,          -- e.g. 'Organic Search' (all search engines, not only Google)
    sessions    INTEGER NOT NULL,
    engaged_sessions INTEGER,
    conversions REAL,
    pulled_at   TEXT    NOT NULL,
    PRIMARY KEY (host, page, date, channel)
);

-- 4) DataForSEO SERP snapshots: for a keyword, on a date, in a location, which URLs rank where
CREATE TABLE IF NOT EXISTS serp_snapshot (
    keyword     TEXT    NOT NULL,          -- normalized
    location    TEXT    NOT NULL,          -- e.g. 'United States' or a location code
    device      TEXT    NOT NULL DEFAULT 'desktop',
    date        TEXT    NOT NULL,
    rank        INTEGER NOT NULL,          -- absolute position in the result page
    result_type TEXT,                      -- organic, featured_snippet, people_also_ask, ...
    host        TEXT,                      -- normalized hostname of the result
    page        TEXT,                      -- normalized path of the result
    pulled_at   TEXT    NOT NULL,
    PRIMARY KEY (keyword, location, device, date, rank)
);

-- 5) DataForSEO keyword volumes (one row per keyword form — singular and plural are different rows)
CREATE TABLE IF NOT EXISTS keyword_volume (
    keyword     TEXT    NOT NULL,
    location    TEXT    NOT NULL,
    month       TEXT    NOT NULL,          -- YYYY-MM
    volume      INTEGER,
    cpc         REAL,
    competition REAL,
    pulled_at   TEXT    NOT NULL,
    PRIMARY KEY (keyword, location, month)
);

CREATE INDEX IF NOT EXISTS idx_gsc_query_day_query ON gsc_query_day (host, query, date);
CREATE INDEX IF NOT EXISTS idx_serp_page          ON serp_snapshot (host, page, date);
CREATE INDEX IF NOT EXISTS idx_ga4_page           ON ga4_page_day (host, page, date);

-- 6) API log: one row per PAID call (written by paid_call() after the response is cached)
CREATE TABLE IF NOT EXISTS api_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT    NOT NULL,          -- UTC, ISO 8601
    source      TEXT    NOT NULL,          -- 'dataforseo', ...
    endpoint    TEXT    NOT NULL,          -- e.g. /v3/serp/google/organic/live/advanced
    tasks       INTEGER NOT NULL,          -- tasks in the request
    est_cost    REAL,                      -- what the gate showed before the call (USD)
    cost        REAL,                      -- what the response says it cost (USD)
    status_code INTEGER,                   -- 20000 = OK
    cache_file  TEXT,                      -- where the raw response was saved, relative to the project
    script      TEXT                       -- which script made the call
);
CREATE INDEX IF NOT EXISTS idx_api_log_ts ON api_log (ts);

-- What did it cost?
--   per month:        SELECT substr(ts, 1, 7) AS month, ROUND(SUM(cost), 3) AS usd, COUNT(*) AS calls
--                     FROM api_log GROUP BY month ORDER BY month;
--   per script:       SELECT script, ROUND(SUM(cost), 3) AS usd FROM api_log GROUP BY script;
--   estimate vs bill: SELECT ROUND(SUM(est_cost), 3) AS estimated, ROUND(SUM(cost), 3) AS billed FROM api_log;
