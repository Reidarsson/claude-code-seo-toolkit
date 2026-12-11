-- Keyword gap query pack. From "AI SEO In Detail", Episode 39 (youtube.com/@AISEOInDetail).
-- Reads the ranked_keywords table from episode 38. keyword_gap.py runs these statements by name, so keep the
-- "-- name:" lines. You can also run them yourself in any SQLite client by setting the parameters below.
--
-- Parameters:
--   :snapshot_date   e.g. '2026-11-01'
--   :location        e.g. '2840'
--   :own             your domain, e.g. 'example-shop.test'
--   :competitors     a JSON list, e.g. '["competitor-b.test","competitor-d.test","competitor-a.test"]'
--   :weak_top        10   best competitor must be at least this good for a keyword to count as weak
--   :weak_behind     10   and you must be MORE than this many positions behind it
--   :competitor_top  10   filter: at least one competitor at this position or better
--   :min_volume      the volume floor you chose
--   :min_competitors 2    filter: at least this many competitors rank

-- name: gap_input
-- One snapshot, one location, you plus the chosen competitors. Every comparison reads this table, not the raw one.
CREATE TEMP TABLE gap_input AS
SELECT domain, keyword, keyword_norm, search_volume, rank_group, url
FROM ranked_keywords
WHERE snapshot_date = :snapshot_date AND location = :location
  AND (domain = :own OR domain IN (SELECT value FROM json_each(:competitors)));

-- name: keyword_split
-- Every keyword any competitor ranks for, split into missing / weak / shared. Joined on the normalized keyword.
-- Volume is the highest value seen for the keyword, never a sum.
CREATE TEMP TABLE gap_keywords AS
WITH own AS (
    SELECT keyword_norm, MIN(rank_group) AS own_position
    FROM gap_input WHERE domain = :own GROUP BY keyword_norm
), per_domain AS (
    SELECT keyword_norm, domain, MIN(rank_group) AS position
    FROM gap_input WHERE domain <> :own GROUP BY keyword_norm, domain
), best AS (
    SELECT keyword_norm, COUNT(*) AS competitors_ranking, MIN(position) AS best_competitor_position,
           GROUP_CONCAT(domain) AS competitor_domains
    FROM per_domain GROUP BY keyword_norm
), top_url AS (
    SELECT keyword_norm, domain AS best_competitor, url AS competitor_url,
           ROW_NUMBER() OVER (PARTITION BY keyword_norm ORDER BY rank_group, domain) AS n
    FROM gap_input WHERE domain <> :own
), volume AS (
    SELECT keyword_norm, MAX(search_volume) AS search_volume FROM gap_input GROUP BY keyword_norm
)
SELECT b.keyword_norm AS keyword,
       CASE WHEN o.own_position IS NULL THEN 'missing'
            WHEN b.best_competitor_position <= :weak_top
                 AND o.own_position - b.best_competitor_position > :weak_behind THEN 'weak'
            ELSE 'shared' END AS gap_group,
       o.own_position AS own_position,
       CASE WHEN o.own_position IS NULL THEN '' ELSE 'export' END AS own_source,
       b.competitors_ranking, b.best_competitor_position, t.best_competitor, t.competitor_url,
       v.search_volume AS volume, b.competitor_domains
FROM best b
JOIN volume v ON v.keyword_norm = b.keyword_norm
JOIN top_url t ON t.keyword_norm = b.keyword_norm AND t.n = 1
LEFT JOIN own o ON o.keyword_norm = b.keyword_norm;

-- name: gsc_join
-- Check your own data first. Search Console queries, normalized, in a table gsc_queries(query_norm, impressions, position).
-- A "missing" keyword with real impressions moves to weak: you do not need a new page, you need a better one.
UPDATE gap_keywords
SET gap_group = 'weak', own_source = 'search console',
    own_position = (SELECT ROUND(position) FROM gsc_queries g WHERE g.query_norm = gap_keywords.keyword)
WHERE gap_group = 'missing'
  AND keyword IN (SELECT query_norm FROM gsc_queries WHERE impressions >= :min_impressions);

-- name: shortlist
-- The filters. Competitor in the top ten, volume over your floor, two or more competitors ranking.
-- Brand and topic rows are deleted from gap_keywords before this runs. The order is only for choosing what to verify:
-- a real score comes in episode 43.
SELECT keyword, gap_group, own_position, own_source, competitors_ranking, best_competitor_position,
       best_competitor, competitor_url, volume, competitor_domains
FROM gap_keywords
WHERE gap_group IN ('missing', 'weak')
  AND best_competitor_position <= :competitor_top
  AND volume >= :min_volume
  AND competitors_ranking >= :min_competitors
ORDER BY competitors_ranking DESC, volume DESC, keyword;
