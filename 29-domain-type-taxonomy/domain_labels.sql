-- domain_labels.sql: label who ranks and measure the share of the top 10 per site type.
-- From "AI SEO In Detail", Episode 29: Classify Who Ranks (youtube.com/@AISEOInDetail).
--
-- COST: $0. It only reads the serp_items table you already have from episode 27. No API calls.
--
-- Run it on your database, from the command line:
--   sqlite3 -header -column seo.db < domain_labels.sql
-- It is safe to run again. It creates the tables and views if they are missing, refreshes the history for
-- the latest date and prints reports 1 to 4. Needs SQLite 3.25 or newer.
-- Every report uses the latest date in serp_items. If that date holds several devices or locations,
-- add a filter on device and location: mixed settings compare two different things.

-- ------------------------------------------------------------------ 1. The fixed label set
CREATE TABLE IF NOT EXISTS domain_labels(
  domain     TEXT PRIMARY KEY,        -- without www. A subdomain gets its own row only when it is a different kind of site
  label      TEXT NOT NULL CHECK(label IN ('brand','marketplace','forum','niche','publisher','reference','video','unknown')),
  source     TEXT NOT NULL DEFAULT 'hand' CHECK(source IN ('hand','list','model')),   -- list = your known platforms; model = draft
  labeled_on TEXT,                    -- YYYY-MM-DD
  note       TEXT
);

-- Add your labels like this, and reuse this one table for every analysis:
-- INSERT OR REPLACE INTO domain_labels VALUES('competitor-a.test','brand','hand','2026-10-01','large retailer');
-- INSERT OR REPLACE INTO domain_labels VALUES('forum.competitor-a.test','forum','hand','2026-10-01','forum subdomain');
-- INSERT OR REPLACE INTO domain_labels VALUES('competitor-b.test','video','list','2026-10-01','known video platform');

-- ------------------------------------------------------------------ 2. The rule order
-- One row per organic result in the top 10, with its label. The first match wins:
--   1. URL pattern      2. domain label (longest match, so a subdomain row beats the main domain)
--   3. tail rules       4. unknown
DROP VIEW IF EXISTS v_labeled_results;
CREATE VIEW v_labeled_results AS
SELECT r.snapshot_id, r.keyword, r.location, r.device, r.date, r.rank_group, r.host AS domain, r.url,
       CASE
         WHEN r.url LIKE '%/forum/%' OR r.url LIKE '%/forums/%' OR r.url LIKE '%/threads/%'
           OR r.url LIKE '%/community/%' OR r.url LIKE '%/questions/%'              THEN 'forum'
         WHEN r.domain_label IS NOT NULL                                            THEN r.domain_label
         WHEN r.host LIKE '%.gov' OR r.host LIKE '%.gov.__'
           OR r.host LIKE '%.edu' OR r.host LIKE '%.edu.__'                         THEN 'reference'
         ELSE 'unknown'
       END AS label,
       CASE
         WHEN r.url LIKE '%/forum/%' OR r.url LIKE '%/forums/%' OR r.url LIKE '%/threads/%'
           OR r.url LIKE '%/community/%' OR r.url LIKE '%/questions/%'              THEN 'url pattern'
         WHEN r.domain_label IS NOT NULL                                            THEN 'domain label'
         WHEN r.host LIKE '%.gov' OR r.host LIKE '%.gov.__'
           OR r.host LIKE '%.edu' OR r.host LIKE '%.edu.__'                         THEN 'tail rule'
         ELSE 'none'
       END AS decided_by
FROM (
  SELECT h.*, (SELECT d.label FROM domain_labels d
               WHERE h.host = d.domain OR h.host LIKE '%.' || d.domain
               ORDER BY LENGTH(d.domain) DESC LIMIT 1) AS domain_label
  FROM (SELECT i.*, CASE WHEN i.domain LIKE 'www.%' THEN SUBSTR(i.domain, 5) ELSE i.domain END AS host
        FROM serp_items i WHERE i.type = 'organic' AND i.rank_group <= 10) h
) r;

-- Share per keyword. The share is count / slots: on a full page that is the episode's "divide by ten",
-- and a page with fewer organic results still adds up to 100 %.
DROP VIEW IF EXISTS v_top10_share;
CREATE VIEW v_top10_share AS
SELECT snapshot_id, keyword, location, device, date, COUNT(*) AS slots,
       SUM(label='brand') AS brand, SUM(label='marketplace') AS marketplace, SUM(label='forum') AS forum,
       SUM(label='niche') AS niche, SUM(label='publisher') AS publisher, SUM(label='reference') AS reference,
       SUM(label='video') AS video, SUM(label='unknown') AS unknown,
       ROUND(1.0 * SUM(label IN ('forum','niche')) / COUNT(*), 2) AS share_forum_niche,
       ROUND(1.0 * SUM(label = 'unknown') / COUNT(*), 2)          AS share_unknown,
       SUM(label IN ('forum','niche') AND rank_group <= 3)        AS forum_niche_top3
FROM v_labeled_results GROUP BY snapshot_id;

-- ------------------------------------------------------------------ 3. History per keyword and date
-- Old dates stay as they were labeled at the time. Only the latest date is refreshed.
CREATE TABLE IF NOT EXISTS type_share_history(
  snapshot_id TEXT PRIMARY KEY, keyword TEXT, location TEXT, device TEXT, date TEXT, slots INT,
  brand INT, marketplace INT, forum INT, niche INT, publisher INT, reference INT, video INT, unknown INT,
  share_forum_niche REAL, share_unknown REAL, forum_niche_top3 INT
);
DELETE FROM type_share_history WHERE date = (SELECT MAX(date) FROM serp_items);
INSERT OR IGNORE INTO type_share_history SELECT * FROM v_top10_share;

-- ------------------------------------------------------------------ Report 1: what to label next
-- Frequency list with running share of all slots. Label the top by hand; cumulative_share shows how far you got.
-- A blank label means the domain has no row in domain_labels yet.
SELECT '1. Domains by top-10 slots' AS report;
SELECT domain, slots, label, ROUND(1.0 * SUM(slots) OVER (ORDER BY slots DESC, domain) / SUM(slots) OVER (), 2) AS cumulative_share
FROM (SELECT domain, COUNT(*) AS slots,
             (SELECT d.label FROM domain_labels d WHERE v.domain = d.domain OR v.domain LIKE '%.' || d.domain
              ORDER BY LENGTH(d.domain) DESC LIMIT 1) AS label
      FROM v_labeled_results v WHERE date = (SELECT MAX(date) FROM serp_items) GROUP BY domain)
ORDER BY slots DESC, domain LIMIT 50;

-- ------------------------------------------------------------------ Report 2: per keyword
-- Sorted by forums + niche sites: pages where an independent site has already proved it can get in.
SELECT '2. Share of the top 10 per keyword' AS report;
SELECT keyword, slots, brand, marketplace, forum, niche, publisher, reference, video, unknown,
       share_forum_niche, share_unknown, forum_niche_top3
FROM v_top10_share WHERE date = (SELECT MAX(date) FROM serp_items)
ORDER BY share_forum_niche DESC, forum_niche_top3 DESC, keyword;

-- ------------------------------------------------------------------ Report 3: the market overall
-- Which types own the market? Keep the unknown row next to every chart.
SELECT '3. Which types own the market' AS report;
SELECT label, COUNT(*) AS slots, ROUND(1.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS share
FROM v_labeled_results WHERE date = (SELECT MAX(date) FROM serp_items)
GROUP BY label ORDER BY slots DESC;

-- ------------------------------------------------------------------ Report 4: top 3 against positions 4-10
SELECT '4. Share by position: top 3 against 4-10' AS report;
SELECT label,
       ROUND(1.0 * SUM(rank_group <= 3) / (SELECT COUNT(*) FROM v_labeled_results
             WHERE date = (SELECT MAX(date) FROM serp_items) AND rank_group <= 3), 2) AS share_top3,
       ROUND(1.0 * SUM(rank_group > 3) / (SELECT COUNT(*) FROM v_labeled_results
             WHERE date = (SELECT MAX(date) FROM serp_items) AND rank_group > 3), 2)  AS share_4_to_10
FROM v_labeled_results WHERE date = (SELECT MAX(date) FROM serp_items)
GROUP BY label ORDER BY share_top3 DESC, share_4_to_10 DESC;
