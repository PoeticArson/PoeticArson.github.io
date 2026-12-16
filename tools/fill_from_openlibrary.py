"""Fill blank `year:` (first publication) and `cover:` lines in data/books/*.txt from Open Library.

Usage:  py -I -X utf8 tools/fill_from_openlibrary.py [--dry-run]

No key needed. Only fills blanks; a year or cover you've set is never changed.
Comic issues are skipped (Open Library rarely has them): set their year by hand.
Looks up by ISBN first, then by title and author. Check what it prints: a
title search can pick the wrong edition's year, and the fix is to edit the file.
"""
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

BOOKS = Path(__file__).resolve().parent.parent / "data" / "books"
UA = {"User-Agent": "personal-reading-site/1.0 (book metadata lookup)"}


def get(params):
    url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode(
        dict(params, fields="title,author_name,first_publish_year,cover_i", limit=5))
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return json.load(r).get("docs", [])


def header(text):
    head = text.split("\n== Read")[0]
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"^([a-z]+):(.*)$", head, re.M)}


def set_key(text, key, value, after):
    """Add `key: value` to the book's header, after the last of the keys in `after` that's present."""
    head, sep, rest = text.partition("\n== Read")
    lines = head.rstrip("\n").split("\n")
    pos = 0
    for i, line in enumerate(lines):
        if line.split(":")[0] in after:
            pos = i + 1
    lines.insert(pos, f"{key}: {value}")
    return "\n".join(lines) + "\n" + sep + rest


def main():
    dry = "--dry-run" in sys.argv
    for path in sorted(BOOKS.glob("*.txt")):
        text = path.read_text(encoding="utf-8-sig")
        h = header(text)
        if h.get("kind") in ("issue",) or (h.get("year") and h.get("cover")):
            continue
        docs = get({"isbn": h["isbn"]}) if h.get("isbn") else []
        if not docs:
            author = (h.get("author") or h.get("writer") or "").split(",")[0]
            docs = get({"title": h["title"], "author": author})
        time.sleep(1)
        if not docs:
            print(f"  no match   {path.name}")
            continue
        d = docs[0]
        changes = []
        if not h.get("year") and d.get("first_publish_year"):
            text = set_key(text, "year", d["first_publish_year"], ("title", "subtitle", "author", "writer", "artist"))
            changes.append(f"year {d['first_publish_year']}")
        if not h.get("cover") and d.get("cover_i"):
            text = set_key(text, "cover", d["cover_i"], ("title", "subtitle", "author", "writer", "artist", "year",
                                                          "series", "number", "kind", "collects", "isbn"))
            changes.append("cover")
        print(f"  {', '.join(changes) or 'nothing new':18} {path.name}  <- {d.get('title')} / {', '.join(d.get('author_name', [])[:2])}")
        if changes and not dry:
            path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
