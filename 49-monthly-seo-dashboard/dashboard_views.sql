-- dashboard_views.sql: the four saved queries behind the one-page dashboard, as SQLite views.
-- From "AI SEO In Detail", Episode 49: Monthly Monitoring Dashboard (youtube.com/@AISEOInDetail).
-- Cost: $0. No API calls, no keys. Add it to your database:   sqlite3 data/seo.db < dashboard_views.sql
-- Then set your hostname:
--   UPDATE dashboard_settings SET value = 'www.your-site.com' WHERE name = 'own_host';
-- Until you do, everything read from gsc_page_day stays empty: the Search Console columns of funnel_monthly
-- (with_impressions, with_clicks and the shares built on them), all of outcomes_compare, and the "Google organic
-- sessions vs clicks" check in measurement_health. The GA4 hostName check shows RED. The monthly rows, the index
-- sample check and alerts still show.
--
--   funnel_monthly      the five steps per month
--   outcomes_compare    clicks against the previous month, or the same month last year once that exists
--   measurement_health  three checks per month: GREEN, AMBER or RED (WAIT = under 3 months of history to compare with)
--   alerts              one row per alert that fired, per week
--
-- Impressions and clicks come from gsc_page_day in the data model from Episode 5
-- (host, page, date, clicks, impressions, position): fill it with load_gsc.py from the Episode 5 kit. The rest has no daily source in that model, so your
-- scripts store it in the three tables below. Save a snapshot every month: nobody can give you the history later.
-- All thresholds are illustrative or rules of thumb of this kit: change them in dashboard_settings.
-- Needs SQLite 3.25 or later (window functions).

CREATE TABLE IF NOT EXISTS monthly_snapshot (
    month                   TEXT PRIMARY KEY,   -- YYYY-MM, complete months only
    corpus_urls             INTEGER,            -- unique URLs in the live sitemap, counted by you
    crawled_urls            INTEGER,            -- fetched by IP-verified Googlebot, from the CDN log if behind one
    crawl_days              INTEGER,            -- log days behind crawled_urls; keep it the same each month
    sample_size             INTEGER,            -- URL Inspection sample
    sample_indexed          INTEGER,            -- indexed in that sample
    google_organic_sessions INTEGER,            -- Google only; the channel in ga4_page_day counts all search engines
    site_goal               REAL                -- sign-ups, sales or revenue from organic visitors
);

-- Pulled WITHOUT the hostName filter, for this one check.
CREATE TABLE IF NOT EXISTS ga4_host_month (
    month     TEXT NOT NULL,
    host      TEXT NOT NULL,
    sessions  INTEGER NOT NULL,
    PRIMARY KEY (month, host)
);

CREATE TABLE IF NOT EXISTS weekly_checks (
    week_start             TEXT PRIMARY KEY,    -- Monday, YYYY-MM-DD
    indexed_share          REAL,                -- from the weekly sample, 0.95 = 95 %
    crawled                INTEGER,
    clicks                 INTEGER,
    sitemap_urls           INTEGER,
    sitemap_change_planned INTEGER DEFAULT 0,   -- 1 = you meant to change it
    googlebot_requests     INTEGER,
    googlebot_5xx          INTEGER,
    rows_pulled            INTEGER
);

CREATE TABLE IF NOT EXISTS dashboard_settings (name TEXT PRIMARY KEY, value);
INSERT OR IGNORE INTO dashboard_settings (name, value) VALUES
    ('own_host', 'example-shop.test'),     -- your current hostname
    ('alert_indexed_points', 10),          -- illustrative: indexed share falls by 10 points
    ('alert_crawled_drop', 0.30),          -- illustrative: crawled 30 % below its 4-week average
    ('alert_clicks_drop', 0.25),           -- illustrative: clicks 25 % below it, two weeks running
    ('alert_sitemap_change', 0.05),        -- illustrative: URL count changes by over 5 %, unplanned
    ('alert_5xx_share', 0.01),             -- illustrative: server errors over 1 % of Googlebot requests
    ('host_stray_share', 0.01),            -- rule of thumb of this kit
    ('ratio_amber', 0.20),                 -- rule of thumb of this kit: off the 3-month average
    ('ratio_red', 0.50);                   -- rule of thumb of this kit

DROP VIEW IF EXISTS funnel_monthly;
CREATE VIEW funnel_monthly AS
WITH page_month AS (
    SELECT substr(date, 1, 7) AS month, page, SUM(clicks) AS clicks, SUM(impressions) AS impressions
    FROM gsc_page_day
    WHERE host = (SELECT value FROM dashboard_settings WHERE name = 'own_host')
    GROUP BY 1, 2
), pages AS (
    SELECT month,
           SUM(impressions > 0) AS with_impressions,
           SUM(clicks > 0)      AS with_clicks
    FROM page_month GROUP BY month
), f AS (
    SELECT s.month, s.corpus_urls AS corpus, s.crawled_urls AS crawled, s.crawl_days,
           ROUND(1.0 * s.corpus_urls * s.sample_indexed / NULLIF(s.sample_size, 0)) AS indexed_est,
           p.with_impressions, p.with_clicks
    FROM monthly_snapshot s LEFT JOIN pages p ON p.month = s.month
)
SELECT month, corpus, crawled, crawl_days, indexed_est, with_impressions, with_clicks,
       ROUND(1.0 * crawled / NULLIF(corpus, 0), 3)             AS crawled_share,
       ROUND(1.0 * indexed_est / NULLIF(corpus, 0), 3)         AS indexed_share,
       ROUND(1.0 * with_impressions / NULLIF(indexed_est, 0), 3) AS impressions_share,
       ROUND(1.0 * with_clicks / NULLIF(with_impressions, 0), 3) AS clicks_share
FROM f ORDER BY month;

-- The same month last year as soon as it exists; until then the previous month, and it says so.
DROP VIEW IF EXISTS outcomes_compare;
CREATE VIEW outcomes_compare AS
WITH m AS (
    SELECT substr(date, 1, 7) AS month, SUM(clicks) AS clicks, SUM(impressions) AS impressions
    FROM gsc_page_day
    WHERE host = (SELECT value FROM dashboard_settings WHERE name = 'own_host')
      AND substr(date, 1, 7) < strftime('%Y-%m', 'now')      -- complete months only: a running month always looks like a drop
    GROUP BY 1
), j AS (
    SELECT m.month, m.clicks, m.impressions, s.site_goal,
           y.month AS year_ago, y.clicks AS year_ago_clicks, sy.site_goal AS year_ago_goal,
           p.month AS prev, p.clicks AS prev_clicks, sp.site_goal AS prev_goal
    FROM m
    LEFT JOIN m y ON y.month = substr(date(m.month || '-01', '-12 months'), 1, 7)
    LEFT JOIN m p ON p.month = substr(date(m.month || '-01', '-1 months'), 1, 7)
    LEFT JOIN monthly_snapshot s  ON s.month = m.month
    LEFT JOIN monthly_snapshot sy ON sy.month = y.month
    LEFT JOIN monthly_snapshot sp ON sp.month = p.month
)
SELECT month, clicks, impressions, site_goal,
       COALESCE(year_ago, prev)                                 AS compare_month,
       COALESCE(year_ago_clicks, prev_clicks)                   AS compare_clicks,
       ROUND(1.0 * clicks / NULLIF(COALESCE(year_ago_clicks, prev_clicks), 0) - 1, 3) AS clicks_change,
       -- the goal is compared with the same month as the clicks; empty if you did not save the goal that month
       ROUND(1.0 * site_goal / NULLIF(CASE WHEN year_ago IS NOT NULL THEN year_ago_goal ELSE prev_goal END, 0) - 1, 3) AS goal_change,
       CASE WHEN year_ago IS NOT NULL THEN 'Same month last year'
            WHEN prev IS NOT NULL THEN 'Previous month: no year-ago data yet. Not season-adjusted.'
            ELSE 'No comparison month' END                      AS basis
FROM j ORDER BY month;

DROP VIEW IF EXISTS measurement_health;
CREATE VIEW measurement_health AS
WITH cfg AS (
    SELECT MAX(CASE name WHEN 'own_host' THEN value END)             AS own_host,
           MAX(CASE name WHEN 'host_stray_share' THEN value END)     AS stray,
           MAX(CASE name WHEN 'ratio_amber' THEN value END)          AS amber,
           MAX(CASE name WHEN 'ratio_red' THEN value END)            AS red,
           MAX(CASE name WHEN 'alert_indexed_points' THEN value END) AS idx
    FROM dashboard_settings
), hosts AS (
    SELECT h.month,
           SUM(CASE WHEN h.host = c.own_host THEN 0 ELSE h.sessions END) AS other,
           SUM(h.sessions) AS total
    FROM ga4_host_month h, cfg c GROUP BY h.month
), clicks AS (
    SELECT substr(date, 1, 7) AS month, SUM(clicks) AS clicks
    FROM gsc_page_day, cfg
    WHERE host = cfg.own_host GROUP BY 1
), ratio AS (
    SELECT s.month, 1.0 * s.google_organic_sessions / NULLIF(k.clicks, 0) AS r
    FROM monthly_snapshot s JOIN clicks k ON k.month = s.month
), ratio2 AS (
    SELECT month, r,
           AVG(r) OVER (ORDER BY month ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING) AS avg3,
           COUNT(r) OVER (ORDER BY month ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING) AS n
    FROM ratio
), idx AS (
    SELECT month, 1.0 * sample_indexed / NULLIF(sample_size, 0) AS share,
           LAG(1.0 * sample_indexed / NULLIF(sample_size, 0)) OVER (ORDER BY month) AS prev
    FROM monthly_snapshot
)
SELECT month, 'GA4 hostName check' AS check_name,
       ROUND(1.0 * other / NULLIF(total, 0), 4) AS value,
       CASE WHEN total IS NULL OR total = 0 THEN 'RED'
            WHEN 1.0 * other / total <= (SELECT stray FROM cfg) THEN 'GREEN' ELSE 'RED' END AS light
FROM hosts
UNION ALL
SELECT month, 'Google organic sessions vs clicks', ROUND(r, 2),
       CASE WHEN r IS NULL THEN 'RED'
            WHEN n < 3 THEN 'WAIT'
            WHEN ABS(r / avg3 - 1) > (SELECT red FROM cfg) THEN 'RED'
            WHEN ABS(r / avg3 - 1) > (SELECT amber FROM cfg) THEN 'AMBER' ELSE 'GREEN' END
FROM ratio2
UNION ALL
SELECT month, 'Index sample', ROUND(share, 3),
       CASE WHEN share IS NULL THEN 'RED'
            WHEN prev IS NOT NULL AND (prev - share) * 100 >= (SELECT idx FROM cfg) - 0.000001 THEN 'AMBER' ELSE 'GREEN' END
FROM idx
ORDER BY 1, 2;

DROP VIEW IF EXISTS alerts;
CREATE VIEW alerts AS
WITH cfg AS (
    SELECT MAX(CASE name WHEN 'alert_indexed_points' THEN value END) AS idx,
           MAX(CASE name WHEN 'alert_crawled_drop' THEN value END)   AS cr,
           MAX(CASE name WHEN 'alert_clicks_drop' THEN value END)    AS cl,
           MAX(CASE name WHEN 'alert_sitemap_change' THEN value END) AS sm,
           MAX(CASE name WHEN 'alert_5xx_share' THEN value END)      AS sx
    FROM dashboard_settings
), w AS (
    SELECT *,
           LAG(indexed_share) OVER o AS prev_share,
           LAG(sitemap_urls)  OVER o AS prev_urls,
           AVG(crawled) OVER (ORDER BY week_start ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING)   AS crawled_avg,
           COUNT(crawled) OVER (ORDER BY week_start ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING) AS crawled_n,
           AVG(clicks) OVER (ORDER BY week_start ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING)    AS clicks_avg,
           COUNT(clicks) OVER (ORDER BY week_start ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING)  AS clicks_n
    FROM weekly_checks WINDOW o AS (ORDER BY week_start)
), w2 AS (
    SELECT *, LAG(clicks) OVER o AS prev_clicks, LAG(clicks_avg) OVER o AS prev_clicks_avg,
              LAG(clicks_n) OVER o AS prev_clicks_n
    FROM w WINDOW o AS (ORDER BY week_start)
)
SELECT week_start, 'Indexed share fell' AS alert, indexed_share AS value FROM w2, cfg
    WHERE (prev_share - indexed_share) * 100 >= idx - 0.000001
UNION ALL
SELECT week_start, 'Crawled below 4-week average', crawled FROM w2, cfg
    WHERE crawled_n = 4 AND crawled < crawled_avg * (1 - cr)
UNION ALL
SELECT week_start, 'Clicks below 4-week average, 2 weeks running', clicks FROM w2, cfg
    WHERE clicks_n = 4 AND prev_clicks_n = 4 AND clicks < clicks_avg * (1 - cl) AND prev_clicks < prev_clicks_avg * (1 - cl)
UNION ALL
SELECT week_start, 'Sitemap URL count changed, unplanned', sitemap_urls FROM w2, cfg
    WHERE NOT sitemap_change_planned AND prev_urls > 0 AND ABS(1.0 * sitemap_urls / prev_urls - 1) > sm
UNION ALL
SELECT week_start, 'Server errors for Googlebot', ROUND(1.0 * googlebot_5xx / googlebot_requests, 4) FROM w2, cfg
    WHERE googlebot_requests > 0 AND 1.0 * googlebot_5xx / googlebot_requests > sx
UNION ALL
SELECT week_start, 'A data pull returned nothing', rows_pulled FROM w2
    WHERE rows_pulled = 0
ORDER BY 1, 2;
