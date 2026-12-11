# SEO Workspace Template with a Cost Gate

> Explained in [episode 6: SEO Analysis Workspace: Python, SQLite and Claude Code Setup](https://aiseoindetail.com/episodes/06-seo-analysis-workspace-python-sqlite/?utm_source=github&utm_medium=repo&utm_campaign=ep06-readme) (video, transcript and free download).

The folder layout from episode 6, ready to unzip: scripts, a cache per source, one SQLite database with an api_log table, dated reports, a CLAUDE.md with cache-first and cost-gate rules, and paid_call() — a Python helper that refuses to spend money without a confirmation flag.

- [`seo-workspace/.gitignore`](seo-workspace/.gitignore)
- [`seo-workspace/CLAUDE.md`](seo-workspace/CLAUDE.md)
- [`seo-workspace/README.md`](seo-workspace/README.md)
- [`seo-workspace/keywords.example.txt`](seo-workspace/keywords.example.txt)
- [`seo-workspace/requirements.txt`](seo-workspace/requirements.txt)
- [`seo-workspace/schema.sql`](seo-workspace/schema.sql)
- [`seo-workspace/scripts/init_db.py`](seo-workspace/scripts/init_db.py)
- [`seo-workspace/scripts/normalize_url.py`](seo-workspace/scripts/normalize_url.py)
- [`seo-workspace/scripts/paid.py`](seo-workspace/scripts/paid.py)
- [`seo-workspace/scripts/serp_check.py`](seo-workspace/scripts/serp_check.py)
- [`seo-workspace/scripts/set_key.sh`](seo-workspace/scripts/set_key.sh)
