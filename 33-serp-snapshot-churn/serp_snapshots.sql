-- SERP snapshot schema. From "AI SEO In Detail", Episode 33 (youtube.com/@AISEOInDetail).
-- SQLite. One row per item on a results page. One results page = one snapshot_id.
-- Load with: python3 serp_churn.py init --db serp.db

CREATE TABLE IF NOT EXISTS serp_items (
  snapshot_id   TEXT NOT NULL,      -- one id per keyword + settings + date
  keyword       TEXT NOT NULL,
  location      TEXT NOT NULL,      -- keep it identical across a series
  device        TEXT NOT NULL,      -- desktop or mobile, identical across a series
  date          TEXT NOT NULL,      -- YYYY-MM-DD
  type          TEXT NOT NULL,      -- result type; churn only reads rows with type = 'organic'
  rank_group    INTEGER,            -- position within its own type: this is the position used for churn
  rank_absolute INTEGER,            -- position among all elements on the page
  domain        TEXT,
  url           TEXT,
  title         TEXT
);
CREATE INDEX IF NOT EXISTS idx_serp_items_series ON serp_items(keyword, location, device, date);
CREATE INDEX IF NOT EXISTS idx_serp_items_snapshot ON serp_items(snapshot_id);

-- The rest of the settings, stored with every snapshot. If language or depth changes
-- between two snapshots, serp_churn.py skips that pair: you would be measuring your settings.
CREATE TABLE IF NOT EXISTS snapshot_settings (
  snapshot_id TEXT PRIMARY KEY,
  language    TEXT,
  depth       INTEGER
);
