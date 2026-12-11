#!/usr/bin/env python3
"""init_db.py — create (or update) data/seo.db from schema.sql. Safe to re-run: every statement is IF NOT EXISTS.

From "AI SEO In Detail", Episode 6 (youtube.com/@AISEOInDetail).   python3 scripts/init_db.py
"""
import pathlib
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parent.parent
db = ROOT / "data" / "seo.db"
db.parent.mkdir(exist_ok=True)
con = sqlite3.connect(db)
con.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
con.close()
print(f"{db.relative_to(ROOT)}: {', '.join(tables)}")
