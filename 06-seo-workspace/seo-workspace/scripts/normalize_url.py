#!/usr/bin/env python3
"""normalize_url.py — one URL function for every import (Search Console, GA4, DataForSEO).

From "AI SEO In Detail", Episode 5: GA4 + GSC + DataForSEO — One Data Model (youtube.com/@AISEOInDetail).

    from normalize_url import normalize_url
    host, path = normalize_url("https://www.Example-Shop.test/Burr-Grinders/?utm_source=news#top")
    # ('www.example-shop.test', '/Burr-Grinders/')

Rules (change them if you must — but then change them for EVERY source):
  * hostname separated from the path and lowercased; the path is NOT lowercased by default
    (most servers treat /A and /a as different pages; set LOWERCASE_PATH if yours doesn't)
  * fragment (#...) removed
  * tracking parameters removed (utm_*, gclid, fbclid, msclkid, mc_cid, mc_eid, ref, _ga)
  * remaining parameters kept, sorted, because they can change the page (page=2, filter=...)
  * one trailing-slash rule: a path without a file extension always ends with '/'
  * a bare path ('/burr-grinders/') returns host '' — join it to the host you pulled it for

Run `python3 normalize_url.py` to execute the self-test.
"""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, unquote

TRACKING = {"gclid", "fbclid", "msclkid", "mc_cid", "mc_eid", "ref", "_ga", "yclid", "dclid"}
TRACKING_PREFIXES = ("utm_",)
LOWERCASE_PATH = False
TRAILING_SLASH = True          # True: '/a' -> '/a/' ; False: '/a/' -> '/a'
_EXT = re.compile(r"\.[A-Za-z0-9]{1,5}$")


def normalize_url(url: str) -> tuple[str, str]:
    """Return (host, path_with_kept_query). Accepts full URLs and bare paths."""
    url = (url or "").strip()
    if url and not url.startswith(("http://", "https://", "/")):
        url = "https://" + url                       # 'example-shop.test/x' -> full URL
    parts = urlsplit(url)
    host = parts.netloc.lower().split("@")[-1].split(":")[0]
    path = unquote(parts.path) or "/"
    if LOWERCASE_PATH:
        path = path.lower()
    path = re.sub(r"/{2,}", "/", path)
    if TRAILING_SLASH:
        if not path.endswith("/") and not _EXT.search(path):
            path += "/"
    else:
        if len(path) > 1 and path.endswith("/"):
            path = path[:-1]
    kept = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                  if k.lower() not in TRACKING and not k.lower().startswith(TRACKING_PREFIXES))
    if kept:
        path += "?" + urlencode(kept)
    return host, path


def _selftest():
    cases = [
        ("https://example-shop.test/burr-grinders/", ("example-shop.test", "/burr-grinders/")),
        ("http://www.example-shop.test/burr-grinders", ("www.example-shop.test", "/burr-grinders/")),
        ("/burr-grinders/?utm_source=news&utm_medium=email", ("", "/burr-grinders/")),
        ("/burr-grinders/#reviews", ("", "/burr-grinders/")),
        ("/burr-grinders/?page=2&utm_campaign=x", ("", "/burr-grinders/?page=2")),
        ("/burr-grinders/?b=2&a=1", ("", "/burr-grinders/?a=1&b=2")),
        ("https://Example-Shop.test:443//feed.xml", ("example-shop.test", "/feed.xml")),
        ("example-shop.test/", ("example-shop.test", "/")),
        ("", ("", "/")),
    ]
    bad = [(u, normalize_url(u), want) for u, want in cases if normalize_url(u) != want]
    for u, got, want in bad:
        print(f"FAIL {u!r}: got {got}, want {want}")
    print("selftest:", "OK" if not bad else f"{len(bad)} failed")
    return not bad


if __name__ == "__main__":
    raise SystemExit(0 if _selftest() else 1)
