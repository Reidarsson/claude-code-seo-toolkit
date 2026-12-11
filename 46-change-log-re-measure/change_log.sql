-- change_log.sql: the change log as SQLite tables, plus a view that reads both windows.
-- From "AI SEO In Detail", Episode 46: Re-Measure After Shipping (youtube.com/@AISEOInDetail).
-- Cost: $0. No API calls, no keys. Add it to your database:   sqlite3 data/seo.db < change_log.sql
--
-- Write the row BEFORE you ship. Fill last_crawl from URL Inspection, set the windows from the recrawl,
-- and write the verdict next to the hypothesis. Metric chosen in advance; one change per page per window.
--
-- remeasure_by_group reads gsc_page_day from the data model in Episode 5
-- (host, page, date, clicks, impressions, position). Fill it from Search Console with load_gsc.py in the Episode 5 kit.

CREATE TABLE IF NOT EXISTS change_log (
    change_id      TEXT PRIMARY KEY,
    shipped_at     TEXT NOT NULL,       -- date and time it went live, ISO 8601
    urls           TEXT NOT NULL,       -- the exact URLs; one row per page in change_pages
    change         TEXT NOT NULL,       -- what changed, in one sentence
    hypothesis     TEXT NOT NULL,       -- e.g. a clearer title will raise CTR at the same position
    metric         TEXT NOT NULL CHECK (metric IN ('CTR', 'Clicks', 'Impressions', 'Position', 'Funnel')),
    control_set    TEXT,                -- similar pages you did not touch
    remeasure_at   TEXT,                -- the date set in your plan
    serp_snapshot  TEXT,                -- file with the results page for the main query, on the day you ship
    last_crawl     TEXT,                -- from URL Inspection; the clock starts here, not at the publish
    window_before  TEXT,                -- 'YYYY-MM-DD to YYYY-MM-DD'
    window_after   TEXT,                -- same format, same length, same weekdays
    result_changed REAL,                -- change in the changed group, 0.20 = +20 %
    result_control REAL,                -- change in the control group, same windows
    verdict        TEXT CHECK (verdict IN ('WORKED', 'DIDN''T', 'INCONCLUSIVE'))
);

-- Which pages belong to which group, per change. A control page is a similar page you did not touch.
CREATE TABLE IF NOT EXISTS change_pages (
    change_id  TEXT NOT NULL REFERENCES change_log (change_id),
    host       TEXT NOT NULL,           -- same hostname as gsc_page_day.host, e.g. www.example-shop.test
    page       TEXT NOT NULL,           -- same normalized path as gsc_page_day.page
    grp        TEXT NOT NULL CHECK (grp IN ('Changed', 'Control')),
    PRIMARY KEY (change_id, host, page)
);

-- One row per change, group and window: page totals, CTR and impression-weighted position.
-- Measure at page level first: query data hides a share of the queries.
DROP VIEW IF EXISTS remeasure_by_group;
CREATE VIEW remeasure_by_group AS
WITH windows AS (
    SELECT change_id, 'before' AS win, substr(window_before, 1, 10) AS d1, substr(window_before, 15, 10) AS d2
    FROM change_log WHERE window_before IS NOT NULL
    UNION ALL
    SELECT change_id, 'after', substr(window_after, 1, 10), substr(window_after, 15, 10)
    FROM change_log WHERE window_after IS NOT NULL
)
SELECT w.change_id,
       p.grp,
       w.win,
       SUM(g.clicks)                                                          AS clicks,
       SUM(g.impressions)                                                     AS impressions,
       ROUND(1.0 * SUM(g.clicks) / NULLIF(SUM(g.impressions), 0), 5)          AS ctr,
       ROUND(SUM(g.position * g.impressions) / NULLIF(SUM(g.impressions), 0), 2) AS position
FROM windows w
JOIN change_pages p ON p.change_id = w.change_id
JOIN gsc_page_day g ON g.host = p.host AND g.page = p.page AND g.date BETWEEN w.d1 AND w.d2
GROUP BY w.change_id, p.grp, w.win;

-- Effect = change in the changed group minus change in the control group, for clicks:
--   SELECT a.change_id, a.grp, ROUND(1.0 * a.clicks / b.clicks - 1, 3) AS change
--   FROM remeasure_by_group a JOIN remeasure_by_group b
--     ON a.change_id = b.change_id AND a.grp = b.grp AND a.win = 'after' AND b.win = 'before';
