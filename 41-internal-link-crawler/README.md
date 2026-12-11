# link_crawler.py: internal link crawler + depth report

> Explained in [episode 41: Internal Linking Analysis: Site Depth, Breadth & Inbound Links](https://aiseoindetail.com/episodes/41-internal-linking-depth-breadth-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep41-readme) (video, transcript and free download).

From **AI SEO In Detail, Episode 41: Internal Linking Gap: Breadth vs Depth** (youtube.com/@AISEOInDetail)

Two sites can have the same page and get different results, because one reaches it in two clicks with forty links and
the other in five clicks with one. This script measures that structure: click depth, inbound internal links, and orphans.

Depth is a proxy, not a ranking factor you will find in a list. Pages close to the homepage and linked from many places
are easier for crawlers to find and revisit. That is the pattern to check for, not a magic number.

**Cost: $0.** No API, no key. It costs time and server load: one request at a time with a 1 second pause, so 2 000 pages
take 35 minutes or more.

```bash
python3 link_crawler.py selftest                                     # offline, stubbed site

python3 link_crawler.py crawl https://example-shop.test/ --db crawl.db
python3 link_crawler.py report --db crawl.db --site example-shop.test --types page_types.csv

python3 link_crawler.py crawl https://competitor-d.test/ --db crawl.db --no-sitemap
python3 link_crawler.py compare --db crawl.db --ours example-shop.test --theirs competitor-d.test \
    --types page_types.csv --important important_pages.csv
```

Requires Python 3.9+, standard library only. Keep `crawl.db` on a local disk, not a network share.

## How the crawl behaves

- Breadth-first from the homepage, same host only (`www.` counts as the same host). The depth of a page is the level
  where the crawler first found it. Homepage = 0. A redirect adds no depth, and a link to a redirect counts for the page
  it ends on.
- Obeys robots.txt, including `*`, `$` and Crawl-delay. If robots.txt gives a server error, it stops instead of guessing.
- One request at a time. `--delay` (default 1.0 second, minimum 0.5) and `--max-pages` (default 2000) are defaults of
  this kit; the episode says "a short pause" and "say two thousand pages" for a competitor.
- On status 429 or 503 it doubles the pause and retries. Three in a row stops the crawl. This is a rule of this kit.
- Tracking parameters (`utm_*`, `gclid`, `fbclid`, `msclkid`) and fragments are removed. Other query strings are kept, so
  `?page=2` counts as its own page: pagination is exactly the depth you want to see.
- rel=nofollow links are followed like other links. Links to images, PDFs, CSS and similar files are not stored.

## The tables

SQLite, one file. Every run adds a new crawl; reports use the latest one, so older crawls stay as your before-picture.

| Table | Columns |
|---|---|
| `crawls` | crawl_id, site, start_url, crawl_date, page_cap, capped, complete_through_depth, note |
| `pages` | crawl_id, url, depth, status, content_type, redirect_to |
| `edges` | crawl_id, source_url, target_url, link_area |
| `sitemap_urls` | crawl_id, url |

`link_area` is `nav` or `body`. In `pages`, status 200 is an HTML page, 299 a non-HTML file, -1 blocked by robots.txt and
0 a network error.

From `edges` and `pages`, three queries give everything. They are at the top of the script: `SQL_DEPTH` (pages per depth),
`SQL_INBOUND` (depth and inbound links per URL, counted as distinct source pages, without self-links) and `SQL_ORPHANS`.

## What you get

`report` writes to `depth_report/`:

- `<site>_pages.csv`: url, page_type, depth, inbound_links, inbound_body
- `<site>_depth.csv`: pages and share per depth
- `<site>_orphans.csv`: in the sitemap, never reached. The most extreme depth problem there is. If the crawl was capped,
  these are candidates, not proven orphans. A competitor crawl needs no sitemap: use `--no-sitemap`.

`compare` adds:

- `compare_depth.csv`: share of pages at each depth, both sites
- `compare_page_types.csv`: per page type, pages, median depth and median inbound links, us and them, plus body links
- `structural_gap_list.csv` (with `--important`): page, page_type, our_depth, our_inbound_links, our_inbound_body,
  competitor_median_depth, competitor_median_inbound, suggested_fix. Unreached pages come first, then the deepest. You
  fill in `suggested_fix`: hub, related links, pagination or breadcrumb.

**`page_types.csv`** sorts URLs into the same page types on both sites. Regular expression on path + query, first match
wins, the optional `site` column limits a row to one site:

```csv
page_type,pattern,site
product,^/product/,
guide,^/guides/.+,
product,^/shop/item-,competitor-d.test
category,^/category/,
```

**`important_pages.csv`** needs a `url` column (optional `page_type`). Look only at the pages that matter: pages that
already earn impressions in Search Console, especially those stuck on page two, and the pages you are about to build or
improve from your gap lists.

## Pitfalls

- **Menus inflate the counts.** A main menu links to the same pages from everywhere. That is why links inside `<nav>`,
  `<header>`, `<footer>` or a navigation role are stored as `nav`, so `inbound_body` shows links inside the content. This
  is a simple rule: a menu built from plain `<div>` tags counts as body, and a `<header>` inside an article counts as nav.
- **This crawler reads raw HTML.** Links added by JavaScript are not seen. Google may or may not see them. Check a few
  important pages by hand and see which links exist in the raw HTML.
- **Capped crawls cut the tree.** The deepest levels are missing, and the report says through which depth the crawl is
  complete. Compare shares at depth 1 to 3 and the same page types, not totals.
- **Don't flatten everything.** If every page links to every other page, nothing stands out. The goal is that the pages
  that matter are close and well linked, not that the whole site sits at depth 1.

To re-measure, crawl again after the change. The depth either moved or it didn't.

A competitor's site is someone else's server. Keep the cap and the pause. You need its shape, not all of it.

---
All names and numbers are made up; the domains above are demo domains. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
