-- schema.sql — SQLite tables for daily Google Search Console pulls
-- From "AI SEO In Detail", Episode 4: Google Search Console API — Pull Your Own Data
-- (youtube.com/@AISEOInDetail). Used by gsc_pull.py; you can also load it by hand:
--     sqlite3 gsc.db < schema.sql
--
-- Why several tables? The dimensions you ask for change the totals:
--   date only           -> counted per site: the complete daily total (matches the interface)
--   date + page         -> counted per page: complete page totals
--   date + page + query -> rare and private queries are left out: always LOWER than the totals above
-- Store them separately and never "fix" one with the other.
--
-- Keys: the date plus the other dimensions form the primary key, so pulling the same day twice
-- replaces the rows instead of doubling them. `site` is part of every key, so one database can hold
-- every property your service account can read.
-- ctr is stored as a fraction (0.182 = 18.2 %). position is Google's impression-weighted average.

PRAGMA journal_mode = WAL;

-- 1) Date only: one row per site and day. Used for the sanity check against the interface.
CREATE TABLE IF NOT EXISTS gsc_site_day (
    site        TEXT    NOT NULL,   -- the property as you query it (domain property or URL prefix)
    date        TEXT    NOT NULL,   -- YYYY-MM-DD (Search Console reports in Pacific Time)
    clicks      INTEGER NOT NULL,
    impressions INTEGER NOT NULL,
    ctr         REAL,
    position    REAL,
    data_state  TEXT,               -- 'final' or 'all' (fresh, preliminary data that can still change)
    pulled_at   TEXT    NOT NULL,   -- UTC timestamp of the pull
    PRIMARY KEY (site, date)
);

-- 2) Date + page: complete page totals.
CREATE TABLE IF NOT EXISTS gsc_page_day (
    site        TEXT    NOT NULL,
    date        TEXT    NOT NULL,
    page        TEXT    NOT NULL,
    clicks      INTEGER NOT NULL,
    impressions INTEGER NOT NULL,
    ctr         REAL,
    position    REAL,
    data_state  TEXT,
    pulled_at   TEXT    NOT NULL,
    PRIMARY KEY (site, date, page)
);

-- 3) Date + page + query: the detail. Hidden (anonymized) and very rare queries are not in here.
CREATE TABLE IF NOT EXISTS gsc_query_day (
    site        TEXT    NOT NULL,
    date        TEXT    NOT NULL,
    page        TEXT    NOT NULL,
    query       TEXT    NOT NULL,
    clicks      INTEGER NOT NULL,
    impressions INTEGER NOT NULL,
    ctr         REAL,
    position    REAL,
    data_state  TEXT,
    pulled_at   TEXT    NOT NULL,
    PRIMARY KEY (site, date, page, query)
);

CREATE INDEX IF NOT EXISTS idx_query_day_query ON gsc_query_day (site, query, date);
CREATE INDEX IF NOT EXISTS idx_page_day_page   ON gsc_page_day  (site, page, date);

-- Sanity check per day: site total vs page sum vs query sum, plus row counts.
-- The query sum is expected to be lower (hidden queries). A day with far fewer query rows while
-- clicks look normal usually means a pagination bug, not an SEO event.
CREATE VIEW IF NOT EXISTS v_daily_check AS
SELECT s.site,
       s.date,
       s.clicks                                              AS site_clicks,
       (SELECT SUM(clicks) FROM gsc_page_day p  WHERE p.site = s.site AND p.date = s.date) AS page_clicks,
       (SELECT SUM(clicks) FROM gsc_query_day q WHERE q.site = s.site AND q.date = s.date) AS query_clicks,
       (SELECT COUNT(*)    FROM gsc_page_day p  WHERE p.site = s.site AND p.date = s.date) AS page_rows,
       (SELECT COUNT(*)    FROM gsc_query_day q WHERE q.site = s.site AND q.date = s.date) AS query_rows,
       s.data_state
FROM gsc_site_day s;

-- Example: page totals for the last 28 complete days
--   SELECT page, SUM(clicks) AS clicks, SUM(impressions) AS impressions,
--          ROUND(1.0 * SUM(clicks) / SUM(impressions), 3) AS ctr
--   FROM gsc_page_day
--   WHERE site = 'https://www.example-shop.test/' AND date >= date('now', '-31 days') AND date < date('now', '-3 days')
--   GROUP BY page ORDER BY clicks DESC LIMIT 20;
