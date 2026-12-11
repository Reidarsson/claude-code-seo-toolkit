# sitemap_page_types.py + matrix: the gaps keyword lists can't show

> Explained in [episode 40: Page Type Gap Analysis: Find Page Types Competitors Have](https://aiseoindetail.com/episodes/40-page-type-gap-analysis/?utm_source=github&utm_medium=repo&utm_campaign=ep40-readme) (video, transcript and free download).
> Not in this repo: `page-type-matrix.xlsx`. It is in the free download on that page.

From **AI SEO In Detail, Episode 40: Missing Page Types: Gaps Keywords Can't Show** — youtube.com/@AISEOInDetail

A page type is a template: a category page, a comparison, a calculator. Sites grow by repeating templates. In a keyword list a page type
is spread over hundreds of small searches that each fail your filters. Group by URL instead of by keyword and the skeleton of a site appears.

| File | What it does |
|---|---|
| `sitemap_page_types.py` | robots.txt to sitemap index to URLs, patterns with {id} and {slug}, a count per pattern, the join on `ranked_keywords` |
| `page-type-matrix.xlsx` | An empty matrix and gap list with formulas, a filled-in made-up example, and a how-to sheet |

**Cost: $0.** No paid API, no key. It reads public files and the table you already paid for in episode 38.

```bash
python3 sitemap_page_types.py selftest           # offline, stub web server, no network
python3 sitemap_page_types.py collect --domain example-shop.test --contact you@example.com
python3 sitemap_page_types.py collect --domain competitor-b.test --contact you@example.com
python3 sitemap_page_types.py patterns --ranked-db ranked.db                                   # writes patterns.csv, labels.csv
# open three URLs per pattern, fill in page_type in labels.csv
python3 sitemap_page_types.py matrix --ranked-db ranked.db --own example-shop.test --labels labels.csv
```

## Step 1: collect, politely

You're reading public files, but you're still a guest. `collect` reads robots.txt, follows its `Sitemap:` lines (or tries `/sitemap.xml`),
and walks the index down to the child sitemaps, including `.gz`. It stores every URL with the domain, the date and the last-modified date.
That date isn't always honest, but a section where nothing has changed in two years tells you something: `patterns` marks those.

- It obeys robots.txt, and stops if robots.txt can't be read (401, 403, 429 or a server error). A missing robots.txt allows everything.
- One request at a time, `--pause 2` seconds between them, longer if robots.txt asks for a crawl delay.
- `--contact` is required: it goes in the user agent, so the site owner can see who you are.
- Caps: `--max-files 50`, `--max-urls 100000`. Files over 50 MB once unpacked (the protocol's limit) are refused.
- It only follows sitemaps on that domain and its subdomains. If they sit on a CDN, add it with `--allow-host`.

The pause and the caps are **rules of thumb of this kit**.

**No sitemap?** `patterns --ranked-db` also reads the ranking URLs from episode 38, which you already paid for. A small crawl is the other
fallback (episode 41).

## Step 2: patterns

The path is turned into a pattern. Numbers become `{id}`. Long hyphenated words become `{slug}`. The first folder or two stay as they are.
So `/compare/grinder-x-vs-grinder-y/` becomes `/compare/{slug}/`, and `/product/12345/` becomes `/product/{id}/`. A plain word with more
than `--collapse-at` 5 siblings in the same place is a slug too, and at the root it takes four times as many, so a site's menu pages
stay as they are. That number is **a rule of thumb of this kit**.

**Filters are not page types.** Sort orders, colors, price ranges and page two, page three are counted under their parent in the
`filter_urls_folded` column. The words it looks for are in `FILTER_WORDS` and `FILTER_PARAMS` at the top of the script. A filter that doesn't
use them (a color in the middle of a slug, say) shows up as a big pattern: treat one with tens of thousands of URLs as suspect.

As a rule of thumb from the episode, most sites collapse into five to fifteen patterns. The script says so if yours doesn't.

**Then open three random URLs from every pattern.** They're in `sample_1` to `sample_3`. Five minutes per competitor. Note the title across the three,
the main content (text, a table, a tool, a list of products) and which pages it links to. Three that look the same = a real template. Three that
look different = the pattern is just a folder name. Write the page type in `labels.csv`, or `skip` if it isn't one. Use the same name for the same
type across sites. A pattern with no label is left out.

## Step 3: the matrix

To paste `page_type_matrix.csv` into the workbook: page type and URL columns go in A to F, `ranking_keywords_competitors` in
column H. Columns G, I and J are formulas, so leave them alone.

`matrix` writes `page_type_matrix.csv` (page types down, sites across, URLs per cell) and `page_type_gaps.csv`: page type, competitors with it,
URLs per competitor, ranking keywords, ranking volume, fits our model (for you to fill in), example URL, warning.

- **Gap:** an empty cell in your column. **Advantage:** you have it, nobody else does. Write it down.
- **Ranking keywords:** the `ranked_keywords` join, newest snapshot per domain. It tells you if the pages rank or just exist. Volume is a sum
  across the keywords, so read it as a rough size; close variants with the same volume can count twice.
- **Many URLs, few rankings** is a warning, not a gap. Here that means at least `--warn-min-urls` 50 URLs and under `--warn-ratio` 0.2 ranking
  keywords per URL. **Both are rules of thumb of this kit.**
- **Sitemaps lie, in both directions.** Treat them as a draft. `urls_in_sitemap` and `ranking_only_urls` show pages that rank but aren't listed.
- **Copying is not fitting.** A page type only belongs on your site if it serves your visitors and your business model. Use the roles from
  episode 36. That's why `fits_our_model` is left blank for you.

Each row is a template, not one page. That's why these gaps often score high in the sizing step.

---
All names and numbers in the sheet are made up. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
