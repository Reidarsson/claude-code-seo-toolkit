-- SQLite schema for the ranked keywords export. From "AI SEO In Detail", Episode 38 (youtube.com/@AISEOInDetail).
-- ranked_keywords_export.py creates these tables itself; this file is here so you can read them or use them elsewhere.

-- One row per domain and keyword in a snapshot. Keep snapshot_date on every row: rerun in three months and compare.
CREATE TABLE IF NOT EXISTS ranked_keywords (
    snapshot_date TEXT NOT NULL,     -- day you pulled the export, YYYY-MM-DD
    domain        TEXT NOT NULL,     -- bare domain, no scheme, no www, no trailing slash
    location      TEXT NOT NULL,     -- DataForSEO location code as text, e.g. 2840
    keyword       TEXT NOT NULL,     -- as returned
    keyword_norm  TEXT NOT NULL,     -- lowercase, trimmed, single spaces, punctuation stripped
    search_volume INTEGER,
    rank_group    INTEGER,           -- position among results of the same type; sort by this one
    rank_absolute INTEGER,           -- position counting every element on the page
    url           TEXT,              -- the page that ranks
    item_type     TEXT,              -- result type, e.g. organic
    last_seen     TEXT,              -- YYYY-MM-DD the result was last recorded; "was seen ranking here", not "ranks here now"
    PRIMARY KEY (snapshot_date, domain, location, keyword)
);
CREATE INDEX IF NOT EXISTS idx_ranked_norm ON ranked_keywords (keyword_norm);
CREATE INDEX IF NOT EXISTS idx_ranked_domain ON ranked_keywords (domain, snapshot_date);

-- One row per export: the settings it was pulled with, so you can check that all exports match before you compare them.
CREATE TABLE IF NOT EXISTS export_log (
    snapshot_date TEXT NOT NULL,
    domain        TEXT NOT NULL,
    location      TEXT NOT NULL,
    language      TEXT NOT NULL,
    request_json  TEXT NOT NULL,     -- filters and target as sent, offset and limit removed
    total_count   INTEGER,           -- rows the API said match the filters
    rows_stored   INTEGER,
    PRIMARY KEY (snapshot_date, domain, location)
);

-- Example: which domain grew most between two snapshots? Change the two dates.
-- SELECT domain,
--        SUM(snapshot_date = '2026-08-01') AS keywords_before,
--        SUM(snapshot_date = '2026-11-01') AS keywords_after
-- FROM ranked_keywords GROUP BY domain ORDER BY keywords_after - keywords_before DESC;
