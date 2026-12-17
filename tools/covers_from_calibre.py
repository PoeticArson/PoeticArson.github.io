"""Copy book covers from your Calibre library into data/books/covers/<book>.jpg.

Usage:  py -I -X utf8 tools/covers_from_calibre.py [--dry-run] [--refresh] [--library "C:/path/Calibre Library"]

Runs on the PC that has Calibre (Windows: it uses PowerShell to shrink the images).
Calibre's library is only read, never changed.

For each book file it finds the matching Calibre book: the `calibre:` line if the file
has one, otherwise by title and author (the ISBN helps when both have it, but isn't
needed). A match is written into the file as `calibre: <id>`, so a wrong match is fixed
by editing that number (the id is in Calibre's "Book details", or right-click > Copy).
Covers are shrunk to 600 pixels tall. Books with `cover: none` are skipped, and so are
books with `calibre: none` (they keep their Open Library cover). An
existing cover file is kept unless you pass --refresh.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fill_from_openlibrary import header, set_key  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BOOKS = ROOT / "data" / "books"
COVERS = BOOKS / "covers"
HEIGHT = 600
HEADER_ORDER = ("title", "subtitle", "author", "writer", "artist", "year", "series", "number", "kind",
                "collects", "isbn", "cover", "goodreads")


def default_library():
    cfg = Path(os.environ.get("APPDATA", "")) / "calibre" / "global.py.json"
    if cfg.exists():
        path = json.loads(cfg.read_text(encoding="utf-8")).get("library_path")
        if path:
            return Path(path)
    return Path.home() / "Calibre Library"


def fold(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", "and")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def title_keys(title):
    """The ways a title might be written: whole, without a subtitle or series note, without 'The'."""
    keys = set()
    for t in (title, re.split(r"[:(\[]| - ", title)[0]):
        t = fold(t)
        if t:
            keys.add(t.replace(" ", ""))
            keys.add(re.sub(r"^(the|a|an) ", "", t).replace(" ", ""))
    return keys


def surnames(names):
    out = set()
    for n in names:
        words = [w for w in fold(n).split() if w not in ("jr", "ii", "iii", "sr")]
        if words:
            out.add(words[-1])
    return out


def isbns(text):
    return {re.sub(r"[^0-9x]", "", i.lower()) for i in re.split(r"[,;\s]+", text) if i.strip()}


def load_calibre(lib):
    db = sqlite3.connect(f"file:{(lib / 'metadata.db').as_posix()}?mode=ro", uri=True)
    books = {}
    for bid, title, path, has_cover in db.execute("select id, title, path, has_cover from books"):
        books[bid] = dict(id=bid, title=title, path=path, has_cover=has_cover, authors=[], isbns=set())
    for bid, name in db.execute("select l.book, a.name from books_authors_link l join authors a on a.id = l.author"):
        books[bid]["authors"].append(name)
    for bid, typ, val in db.execute("select book, type, val from identifiers"):
        if "isbn" in typ.lower():
            books[bid]["isbns"] |= isbns(val + " " + typ.lower().replace("urnisbn", ""))
    by_title = {}
    for b in books.values():
        b["surnames"] = surnames(b["authors"])
        for k in title_keys(b["title"]):
            by_title.setdefault(k, []).append(b)
    return books, by_title


def find(h, books, by_title):
    if h.get("calibre"):
        return books.get(int(h["calibre"])), "calibre line"
    mine = isbns(h.get("isbn", ""))
    if mine:
        hits = [b for b in books.values() if b["isbns"] & mine and b["has_cover"]]
        if hits:
            return hits[0], "isbn"
    names = surnames(re.split(r",", ",".join(h.get(k, "") for k in ("author", "writer", "artist"))))
    seen, hits = set(), []
    for k in title_keys(h["title"]):
        for b in by_title.get(k, []):
            if b["id"] not in seen and b["has_cover"] and (b["surnames"] & names or not names):
                seen.add(b["id"])
                hits.append(b)
    if not hits:
        return None, "no match"
    # Prefer the closest title: an exact match before one that only matched without its subtitle
    exact = fold(h["title"]).replace(" ", "")
    hits.sort(key=lambda b: (fold(b["title"]).replace(" ", "") != exact, b["id"]))
    return hits[0], "title" + (f" ({len(hits)} candidates, took the first)" if len(hits) > 1 else "")


RESIZE = r"""
Add-Type -AssemblyName System.Drawing
$codec = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object { $_.MimeType -eq 'image/jpeg' }
$params = New-Object System.Drawing.Imaging.EncoderParameters 1
$params.Param[0] = New-Object System.Drawing.Imaging.EncoderParameter ([System.Drawing.Imaging.Encoder]::Quality, [long]85)
foreach ($line in Get-Content -LiteralPath $args[0] -Encoding UTF8) {
  $src, $dst = $line -split "`t"
  $img = [System.Drawing.Image]::FromFile($src)
  $h = [Math]::Min(__H__, $img.Height); $w = [int][Math]::Round($img.Width * $h / $img.Height)
  $bmp = New-Object System.Drawing.Bitmap $w, $h
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
  $g.DrawImage($img, 0, 0, $w, $h)
  $bmp.Save($dst, $codec, $params)
  $g.Dispose(); $bmp.Dispose(); $img.Dispose()
}
""".replace("__H__", str(HEIGHT))


def shrink(pairs):
    with tempfile.TemporaryDirectory() as tmp:
        script, todo = Path(tmp) / "resize.ps1", Path(tmp) / "todo.txt"
        script.write_text(RESIZE, encoding="utf-8-sig")
        todo.write_text("\n".join(f"{s}\t{d}" for s, d in pairs), encoding="utf-8-sig")
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(todo)],
                       check=True)


def main():
    dry, refresh = "--dry-run" in sys.argv, "--refresh" in sys.argv
    lib = Path(sys.argv[sys.argv.index("--library") + 1]) if "--library" in sys.argv else default_library()
    books, by_title = load_calibre(lib)
    print(f"Calibre library: {lib} ({len(books)} books)")
    COVERS.mkdir(exist_ok=True)
    pairs, missing = [], []
    for path in sorted(BOOKS.glob("*.txt")):
        text = path.read_text(encoding="utf-8-sig")
        h = header(text)
        out = COVERS / f"{path.stem}.jpg"
        if "none" in (h.get("cover", "").lower(), h.get("calibre", "").lower()) or (out.exists() and not refresh):
            continue
        b, how = find(h, books, by_title)
        if not b:
            missing.append(path.stem)
            continue
        print(f"  {path.stem:45} <- {b['title']} / {', '.join(b['authors'][:2])}  [{how}]")
        if not h.get("calibre") and not dry:
            path.write_text(set_key(text, "calibre", b["id"], HEADER_ORDER), encoding="utf-8")
        pairs.append((lib / b["path"] / "cover.jpg", out))
    if pairs and not dry:
        shrink(pairs)
    print(f"{len(pairs)} covers {'would be ' if dry else ''}copied; no Calibre match for {len(missing)}:")
    for m in missing:
        print(f"  {m}")


if __name__ == "__main__":
    main()
