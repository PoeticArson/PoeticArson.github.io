"""Bring data/ up to date from your public Letterboxd RSS feed.

Usage:  py tools/sync_letterboxd_rss.py [--dry-run] [--feed FILE]

The feed holds your 10 most recent diary entries. For each one this:
  - adds it to data/viewings.csv if it's new,
  - otherwise updates its review text, stars, rewatch flag, spoiler flag and,
    if the review starts with {85}, its score (Letterboxd wins for these),
  - adds the film to data/films.csv if it's new, with its TMDb id,
then fills in directors for new films from TMDb (needs TMDB_API_KEY or
tmdb_key.txt, as fill_from_tmdb.py does).

Directors and film-level scores you've typed into films.csv are never changed.
Entries deleted on Letterboxd are not removed (the feed doesn't say so).
--dry-run prints what would change without writing anything.
"""
import argparse
import csv
import html
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

LETTERBOXD_USER = "poeticarson"
FEED_URL = f"https://letterboxd.com/{LETTERBOXD_USER}/rss/"

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
VIEWING_FIELDS = ["date", "title", "year", "rewatch", "stars", "score", "spoilers",
                  "review", "letterboxd_entry", "letterboxd_id"]
FILM_FIELDS = ["title", "year", "director", "stars", "score", "letterboxd", "tmdb_id"]
NS = {"lb": "https://letterboxd.com", "tmdb": "https://themoviedb.org"}
SCORE = re.compile(r"^\s*\{\s*(\d{1,3}(?:\.\d+)?)\s*(?:/\s*100\s*)?(?:,[^}]*)?\}")


# ---------------------------------------------------------------- feed

def fetch(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; personal-site-sync/1.0)",
        "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def review_from_html(desc):
    """Turn the feed's HTML into the same plain format the Letterboxd export uses:
    paragraphs separated by blank lines, italics as <i>, quotes as <blockquote>."""
    d = re.sub(r"^\s*<p>\s*<img[^>]*>\s*</p>", "", desc.strip())          # poster
    spoilers = bool(re.search(r"<p>\s*<em>\s*This review may contain spoilers\.?\s*</em>\s*</p>", d))
    d = re.sub(r"<p>\s*<em>\s*This review may contain spoilers\.?\s*</em>\s*</p>", "", d)
    if re.fullmatch(r"\s*<p>\s*Watched on [^<]*</p>\s*", d):                  # no review
        return "", spoilers
    d = re.sub(r"<(/?)em>", r"<\1i>", d)
    d = re.sub(r"<(/?)strong>", r"<\1b>", d)
    d = re.sub(r"<br\s*/?>", "\n", d)
    d = re.sub(r"<li>", "• ", d)
    d = re.sub(r"</li>", "\n", d)
    d = re.sub(r"<a\b[^>]*>|</a>|</?(?:ul|ol)>", "", d)
    d = re.sub(r"<blockquote>\s*", "<blockquote>", d)
    d = re.sub(r"\s*</blockquote>", "</blockquote>", d)
    paras = [p.strip() for p in re.split(r"</?p>", d) if p.strip()]
    return html.unescape("\n\n".join(paras)), spoilers


def tidy_stars(s):
    """'3.0' -> '3', '3.5' -> '3.5' (the export's style)."""
    return s[:-2] if s.endswith(".0") else s


def same_text(a, b):
    """Equal apart from line endings and trailing spaces."""
    def norm(s):
        return "\n".join(line.rstrip() for line in s.replace("\r\n", "\n").strip().split("\n"))
    return norm(a) == norm(b)


def parse_feed(xml_bytes):
    entries = []
    for it in ET.fromstring(xml_bytes).findall("./channel/item"):
        date = it.findtext("lb:watchedDate", "", NS)
        if not date:
            continue  # lists and other non-diary items
        review, spoilers = review_from_html(it.findtext("description", ""))
        link = it.findtext("link", "")
        m = re.search(r"/film/([^/]+)/", link)
        entries.append({
            "date": date,
            "title": it.findtext("lb:filmTitle", "", NS),
            "year": it.findtext("lb:filmYear", "", NS),
            "rewatch": "yes" if it.findtext("lb:rewatch", "", NS) == "Yes" else "",
            "stars": tidy_stars(it.findtext("lb:memberRating", "", NS)),
            "spoilers": "yes" if spoilers else "",
            "review": review,
            "letterboxd_id": re.sub(r"^letterboxd-(?:review|watch)-", "", it.findtext("guid", "")),
            "tmdb_id": it.findtext("tmdb:movieId", "", NS),
            "film_link": f"https://letterboxd.com/film/{m.group(1)}/" if m else "",
        })
    return entries


# ---------------------------------------------------------------- data

def read_csv(name, fields):
    with open(DATA / name, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in fields:
            r.setdefault(k, "")
            if r[k] is None:
                r[k] = ""
    return rows


def write_csv(name, fields, rows):
    with open(DATA / name, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def merge(entries, viewings, films):
    """Apply feed entries to the data in place. Returns a list of human-readable changes."""
    changes = []
    by_id = {v["letterboxd_id"]: v for v in viewings if v["letterboxd_id"]}
    by_key = {}
    for v in viewings:
        by_key.setdefault((v["date"], v["title"], v["year"]), []).append(v)
    film_index = {(f["title"], f["year"]): f for f in films}

    # oldest first, so a film's stars end up as its most recent rating
    for e in sorted(entries, key=lambda e: e["date"]):
        label = f'{e["title"]} ({e["year"]}), watched {e["date"]}'
        v = by_id.get(e["letterboxd_id"])
        if v is None:
            candidates = [c for c in by_key.get((e["date"], e["title"], e["year"]), [])
                          if c["letterboxd_id"] in ("", e["letterboxd_id"])]
            v = candidates[0] if candidates else None
        m = SCORE.match(e["review"])
        score = m.group(1) if m else ""

        if v is None:
            v = {k: "" for k in VIEWING_FIELDS}
            v.update({k: e[k] for k in ("date", "title", "year", "rewatch", "stars", "spoilers",
                                        "review", "letterboxd_id")})
            v["score"] = score
            viewings.append(v)
            changes.append(f"new viewing: {label}" + (f", score {score}" if score else ""))
        else:
            updates = {k: e[k] for k in ("date", "rewatch", "stars", "spoilers", "review", "letterboxd_id")}
            if score:
                updates["score"] = score
            what = []
            for k, new in updates.items():
                if k == "review" and same_text(v[k], new):
                    continue
                if v[k] != new:
                    if k not in ("letterboxd_id",):
                        what.append(f"{k} {v[k]!r}->{new!r}" if k != "review" else "review text")
                    v[k] = new
            if what:
                changes.append(f"updated {label}: " + ", ".join(what))

        key = (e["title"], e["year"])
        f = film_index.get(key)
        if f is None:
            f = {k: "" for k in FILM_FIELDS}
            f.update({"title": e["title"], "year": e["year"], "stars": e["stars"],
                      "letterboxd": e["film_link"], "tmdb_id": e["tmdb_id"]})
            films.append(f)
            film_index[key] = f
            changes.append(f"new film: {e['title']} ({e['year']})")
        else:
            if e["stars"] and f["stars"] != e["stars"]:
                f["stars"] = e["stars"]
            if not f["tmdb_id"] and e["tmdb_id"]:
                f["tmdb_id"] = e["tmdb_id"]
            if not f["letterboxd"] and e["film_link"]:
                f["letterboxd"] = e["film_link"]
    return changes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--feed", help="read the feed from a saved file instead of Letterboxd")
    args = ap.parse_args()

    raw = Path(args.feed).read_bytes() if args.feed else fetch(FEED_URL)
    entries = parse_feed(raw)
    print(f"Feed: {len(entries)} diary entries, {min(e['date'] for e in entries)} to {max(e['date'] for e in entries)}")

    viewings = read_csv("viewings.csv", VIEWING_FIELDS)
    films = read_csv("films.csv", FILM_FIELDS)
    before = (repr(viewings), repr(films))
    changes = merge(entries, viewings, films)
    changed = (repr(viewings), repr(films)) != before

    for c in changes:
        print("  " + c)
    print(f"{len(changes)} change(s)." if changes else "No changes from Letterboxd.")

    if changed and not args.dry_run:
        viewings.sort(key=lambda v: (v["date"], v["title"]))
        films.sort(key=lambda f: (f["title"].lower(), f["year"]))
        write_csv("viewings.csv", VIEWING_FIELDS, viewings)
        write_csv("films.csv", FILM_FIELDS, films)
        if any(not f["director"] for f in films):
            sys.path.insert(0, str(Path(__file__).parent))
            import fill_from_tmdb
            try:
                fill_from_tmdb.main()
            except SystemExit as e:  # no key: leave directors blank, still publish
                print(f"Directors not filled: {e}")

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"changed={'true' if changed and not args.dry_run else 'false'}\n")


if __name__ == "__main__":
    main()
