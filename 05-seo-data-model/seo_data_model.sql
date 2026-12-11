-- seo_data_model.sql — one SQLite data model for Search Console, GA4 and DataForSEO
-- From "AI SEO In Detail", Episode 5: GA4 + GSC + DataForSEO — One Data Model
-- (youtube.com/@AISEOInDetail). Load it with:   sqlite3 seo.db < seo_data_model.sql
--
-- Design: one raw table per source, each in its own natural shape, and ONE view on top
-- (page_summary) that joins them on shared keys.
--
-- Join keys
--   page        = normalized path, produced by normalize_url.py (same function for every import)
--   host        = hostname in its own column (GA4 queries are ALWAYS filtered on the current host)
--   date        = YYYY-MM-DD. Search Console reports in Pacific time, GA4 in the property's time zone.
--   query       = lowercase, trimmed, single spaces (query_raw keeps the original form)
--
-- What the model will never give you: sessions per query. GA4 does not know the search query.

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

-- Period table: fill it with the windows you compare (e.g. two consecutive 28-day periods).
CREATE TABLE IF NOT EXISTS period (
    name  TEXT PRIMARY KEY,                -- 'last28', 'prev28', '2026-09', ...
    start TEXT NOT NULL,                   -- inclusive
    stop  TEXT NOT NULL                    -- inclusive
);

-- THE VIEW: one row per host, page and period.
-- Search Console: clicks, impressions, impression-weighted position.
-- GA4: organic sessions and conversions, already hostName-filtered at pull time.
-- DataForSEO: latest rank for the page's best-ranking keyword, and how many organic results sit above it.
CREATE VIEW IF NOT EXISTS page_summary AS
WITH gsc AS (
    SELECT p.name AS period, g.host, g.page,
           SUM(g.clicks) AS clicks, SUM(g.impressions) AS impressions,
           ROUND(SUM(g.position * g.impressions) * 1.0 / NULLIF(SUM(g.impressions), 0), 1) AS position
    FROM gsc_page_day g JOIN period p ON g.date BETWEEN p.start AND p.stop
    GROUP BY p.name, g.host, g.page
),
ga4 AS (
    SELECT p.name AS period, a.host, a.page,
           SUM(a.sessions) AS organic_sessions, SUM(a.conversions) AS conversions
    FROM ga4_page_day a JOIN period p ON a.date BETWEEN p.start AND p.stop
    WHERE a.channel = 'Organic Search'
    GROUP BY p.name, a.host, a.page
),
serp_latest AS (
    SELECT s.host, s.page, s.keyword, s.rank,
           (SELECT COUNT(*) FROM serp_snapshot o
             WHERE o.keyword = s.keyword AND o.location = s.location AND o.device = s.device
               AND o.date = s.date AND o.result_type = 'organic' AND o.rank < s.rank) AS competitors_above,
           ROW_NUMBER() OVER (PARTITION BY s.host, s.page ORDER BY s.date DESC, s.rank ASC) AS rn
    FROM serp_snapshot s
    WHERE s.result_type = 'organic' AND s.host IS NOT NULL
)
SELECT gsc.period, gsc.host, gsc.page,
       gsc.clicks, gsc.impressions, gsc.position,
       COALESCE(ga4.organic_sessions, 0) AS organic_sessions,
       COALESCE(ga4.conversions, 0)      AS conversions,
       sl.keyword          AS main_keyword,
       sl.rank             AS latest_rank,
       sl.competitors_above
FROM gsc
LEFT JOIN ga4 ON ga4.period = gsc.period AND ga4.host = gsc.host AND ga4.page = gsc.page
LEFT JOIN serp_latest sl ON sl.host = gsc.host AND sl.page = gsc.page AND sl.rn = 1;

-- Question 1 (episode 5): which pages gained impressions over the last period but not sessions?
--   SELECT a.host, a.page, b.impressions AS impr_prev, a.impressions AS impr_last,
--          b.organic_sessions AS sess_prev, a.organic_sessions AS sess_last, a.position
--   FROM page_summary a JOIN page_summary b ON a.host = b.host AND a.page = b.page
--   WHERE a.period = 'last28' AND b.period = 'prev28'
--     AND a.impressions >= b.impressions * 1.3 AND a.organic_sessions <= b.organic_sessions
--   ORDER BY a.impressions - b.impressions DESC;

-- Question 2 (next module): pages on page two for a keyword with real volume, competitor just above.
--   SELECT q.host, q.page, q.query, v.volume, s.rank, s.competitors_above
--   FROM gsc_query_day q
--   JOIN keyword_volume v ON v.keyword = q.query
--   JOIN serp_snapshot s ON s.keyword = q.query AND s.host = q.host AND s.page = q.page
--   WHERE s.rank BETWEEN 11 AND 20 AND v.volume >= 500 AND s.competitors_above >= 1
--   GROUP BY q.host, q.page, q.query ORDER BY v.volume DESC;
