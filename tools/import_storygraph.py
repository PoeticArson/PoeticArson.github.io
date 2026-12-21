"""Add books from a StoryGraph export to data/books/.

Usage:  py -I -X utf8 tools/import_storygraph.py path/to/storygraph_export.csv [--dry-run]

Only adds: a book that already has a file in data/books/ (same ISBN, or same title) is
left alone, so your edits are never overwritten. Takes books marked read,
currently-reading or did-not-finish; to-read and everything else is skipped.

Don't commit the export itself: it holds your whole to-read list and tags.
"""
import csv
import html
import re
import sys
import unicodedata
from pathlib import Path

BOOKS = Path(__file__).resolve().parent.parent / "data" / "books"
STATUS = {"read": "finished", "currently-reading": "reading", "did-not-finish": "abandoned"}


def slugify(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def norm_title(t):
    return slugify(re.sub(r"\s*\(.*?\)", "", t).split(":")[0])


def review_text(raw):
    """StoryGraph's review HTML -> one paragraph per line, quotations as '> ' lines."""
    s = raw.replace("\r", "")
    s = re.sub(r"<blockquote>(.*?)</blockquote>",
               lambda m: "\n" + "\n".join("> " + p for p in re.split(r"<br\s*/?>|</?div>", m.group(1)) if p.strip()) + "\n",
               s, flags=re.S)
    s = re.sub(r"<br\s*/?>|</?div>|</?p>", "\n", s)
    s = re.sub(r"<(?!/?(?:i|b|em|strong)>)[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ")
    lines = [l.strip() for l in s.split("\n")]
    return "\n".join(l for l in lines if l)


def dates(value):
    """'2023/07/21-2023/07/29' or '2023/07/28' (finish only); several reads are comma-separated."""
    out = []
    for part in [p.strip() for p in value.split(",") if p.strip()]:
        a, _, b = part.partition("-")
        a, b = a.replace("/", "-"), b.replace("/", "-")
        out.append((a, b) if b else ("", a))
    return out


def file_text(b):
    lines = [f"{k}: {v}" for k, v in b["meta"] if v]
    for r in b["reads"]:
        lines += ["", "== Read"] + [f"{k}: {v}" for k, v in r["meta"] if v]
        if r.get("review"):
            lines += ["", "-- review", r["review"]]
    return "\n".join(lines) + "\n"


# Only the general medium is kept, never the edition; comics are physical or digital
FORMAT = {"paperback": "physical", "hardcover": "physical", "digital": "ebook", "audio": "audiobook"}
COMIC_FORMAT = {"paperback": "physical", "hardcover": "physical", "digital": "digital"}


def from_row(row):
    title, subtitle = row["Title"].strip(), ""
    series = number = ""
    kind = "book"
    m = re.match(r"^(.*?)\s*(\(\d{4}(?:-\d{4})?\))?\s*#(\d+)$", title)
    artists = [c.split(" (")[0] for c in row["Contributors"].split(", ") if "(Illustrator)" in c]
    if m:
        kind, number = "issue", m.group(3)
        series = m.group(1) + (" " + m.group(2).replace("-", "–") if m.group(2) else "")
        title = f"{m.group(1)} #{number}"
    elif ": " in title:
        title, subtitle = title.split(": ", 1)
    meta = [("title", title), ("subtitle", subtitle)]
    if kind == "issue":
        meta += [("writer", row["Authors"]), ("artist", ", ".join(artists))]
    else:
        meta += [("author", row["Authors"])]
    meta += [("series", series), ("number", number), ("kind", kind if kind != "book" else ""),
             ("isbn", row["ISBN/UID"] if re.fullmatch(r"\d{9}[\dX]|\d{13}", row["ISBN/UID"]) else "")]
    status = STATUS[row["Read Status"]]
    spans = dates(row["Dates Read"]) or [("", "")]
    reads = []
    for i, (start, finish) in enumerate(spans):
        last = i == len(spans) - 1
        rmeta = [("started", start), ("finished", finish if status == "finished" or not last else ""),
                 ("rating", row["Star Rating"].rstrip("0").rstrip(".") if last else ""),
                 ("format", (FORMAT if kind == "book" else COMIC_FORMAT).get(row["Format"].lower(), "")), ("status", status if last and status != "finished" else "")]
        reads.append({"meta": rmeta, "review": review_text(row["Review"]) if last else ""})
    return {"meta": meta, "reads": reads, "title": title, "isbn": row["ISBN/UID"]}


def existing():
    isbns, titles = set(), set()
    for p in BOOKS.glob("*.txt"):
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            k, _, v = line.partition(":")
            if k.strip() == "isbn" and v.strip():
                isbns.add(v.strip())
            if k.strip() == "title":
                titles.add(norm_title(v.strip()))
            if line.startswith("=="):
                break
    return isbns, titles


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    if len(args) != 1:
        sys.exit(__doc__)
    BOOKS.mkdir(parents=True, exist_ok=True)
    isbns, titles = existing()
    with open(args[0], encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["Read Status"] in STATUS]
    added = 0
    for row in rows:
        b = from_row(row)
        if (b["isbn"] and b["isbn"] in isbns) or norm_title(b["title"]) in titles:
            continue
        slug = slugify(b["title"])
        path = BOOKS / f"{slug}.txt"
        n = 2
        while path.exists():
            path = BOOKS / f"{slug}-{n}.txt"
            n += 1
        titles.add(norm_title(b["title"]))
        added += 1
        print(("would add " if dry else "added ") + path.name)
        if not dry:
            path.write_text(file_text(b), encoding="utf-8")
    print(f"{added} added, {len(rows) - added} already there.")


if __name__ == "__main__":
    main()
