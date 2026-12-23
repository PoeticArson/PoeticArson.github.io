"""The books section: reads data/books/*.txt and writes site/books/.

Called by build.py (which passes itself in as `h`, for page(), write(), esc() and the
other shared helpers). One text file per book; the format is described in README.md.
A file that can't be read stops the build with the file name and line number.
"""
import calendar
import html
import re
import shutil
from collections import defaultdict
from datetime import date
from pathlib import Path

BOOKS = Path(__file__).resolve().parent.parent / "data" / "books"
COVERS = BOOKS / "covers"   # <file stem>.jpg, from tools/covers_from_calibre.py; used before Open Library

BOOK_KEYS = {"title", "subtitle", "author", "writer", "artist", "year", "series", "number",
             "kind", "collects", "isbn", "cover", "goodreads", "calibre"}
READ_KEYS = {"started", "finished", "rating", "format", "status", "spoilers"}
KINDS = {"book", "issue", "volume"}
STATUSES = {"finished", "reading", "abandoned"}
# How a book was read: only the general medium, never the edition.
# Comics are physical or digital; books are physical, ebook or audiobook.
FORMATS = {"physical": "physical", "hard copy": "physical", "print": "physical", "paperback": "physical",
           "hardcover": "physical", "hardback": "physical", "ebook": "ebook", "e-book": "ebook",
           "digital": "ebook", "kindle": "ebook", "audiobook": "audiobook", "audio": "audiobook"}
FORMAT_LABELS = {"physical": "physical copy", "ebook": "ebook", "audiobook": "audiobook", "digital": "digital"}
READ_LINE = re.compile(r"^==\s*Read\b.*$", re.I)
ENTRY_LINE = re.compile(r"^--\s*(review|\d{4}-\d{2}-\d{2})\s*[·:,\-–—]*\s*(.*)$", re.I)
KEY_LINE = re.compile(r"^([a-z]+)\s*:\s*(.*)$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class BookError(ValueError):
    pass


# ---------------------------------------------------------------- reading the files


def parse_rating(value, where):
    v = value.strip()
    if not v:
        return None
    m = re.fullmatch(r"(\d(?:\.\d+)?)\s*(?:/\s*5)?", v)
    if not m or not 0 <= float(m.group(1)) <= 5 or (float(m.group(1)) * 2) % 1:
        raise BookError(f"{where}: rating should be a number of stars from 0 to 5 in half steps, like 3.5 (got {v!r})")
    return float(m.group(1))


def parse_collects(value, where):
    """'1-6' or '1-6, 8' -> the issue numbers a volume collects."""
    nums = []
    for part in value.split(","):
        part = part.strip().lstrip("#")
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*[-–]\s*#?(\d+)|(\d+)", part)
        if not m:
            raise BookError(f"{where}: collects should look like 1-6 (got {value!r})")
        if m.group(3):
            nums.append(int(m.group(3)))
        else:
            nums.extend(range(int(m.group(1)), int(m.group(2)) + 1))
    return nums


def names(value):
    return [n.strip() for n in value.split(",") if n.strip()]


def parse_file(path):
    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    book = {"slug": path.stem, "file": path.name, "reads": []}
    meta, read, entry = book, None, None   # where key lines go; the open read; the open text block
    for n, line in enumerate(text.split("\n"), 1):
        where = f"data/books/{path.name} line {n}"
        stripped = line.strip()
        if READ_LINE.match(stripped):
            read = {"entries": [], "review": "", "line": n}
            book["reads"].append(read)
            meta, entry = read, None
            continue
        m = ENTRY_LINE.match(stripped)
        if m and read is not None:
            if m.group(1).lower() == "review":
                entry = {"review": True, "date": "", "label": "", "lines": []}
                read["review_entry"] = entry
            else:
                if not valid_date(m.group(1)):
                    raise BookError(f"{where}: {m.group(1)} isn't a real date")
                entry = {"review": False, "date": m.group(1), "label": m.group(2).strip(), "lines": []}
                read["entries"].append(entry)
            meta = None
            continue
        if entry is not None:
            entry["lines"].append(line.rstrip())
            continue
        if not stripped:
            continue
        m = KEY_LINE.match(stripped)
        allowed = BOOK_KEYS if meta is book else READ_KEYS
        if not m or m.group(1).lower() not in allowed:
            if meta is book and read is None and stripped.startswith("--"):
                raise BookError(f"{where}: journal entries and reviews go after a '== Read' line")
            raise BookError(f"{where}: expected one of {', '.join(sorted(allowed))} "
                            f"followed by a colon, got {stripped[:60]!r}")
        meta[m.group(1).lower()] = m.group(2).strip()

    where = f"data/books/{path.name}"
    if not book.get("title"):
        raise BookError(f"{where}: needs a title: line")
    book.setdefault("subtitle", "")
    book["kind"] = (book.get("kind") or "book").lower()
    if book["kind"] not in KINDS:
        raise BookError(f"{where}: kind should be one of {', '.join(sorted(KINDS))}")
    book["authors"] = names(book.get("author", "")) + names(book.get("writer", ""))
    book["artists"] = names(book.get("artist", ""))
    book["collects_nums"] = parse_collects(book.get("collects", ""), where)
    for key in ("year", "series", "number", "isbn", "cover", "goodreads", "calibre"):
        book.setdefault(key, "")
    if book["year"] and not re.fullmatch(r"-?\d{1,4}", book["year"]):
        raise BookError(f"{where}: year should be a year like 1929 (got {book['year']!r})")
    if book["cover"] and not re.fullmatch(r"\d+|none", book["cover"], re.I):
        raise BookError(f"{where}: cover should be an Open Library cover id (a number) or none")
    if book["calibre"] and not re.fullmatch(r"\d+|none", book["calibre"], re.I):
        raise BookError(f"{where}: calibre should be a Calibre book id (a number) or none")
    for i, r in enumerate(book["reads"], 1):
        rw = f"{where} line {r['line']}"
        r["n"] = i
        r["book"] = book
        for key in ("started", "finished", "format"):
            r.setdefault(key, "")
        for key in ("started", "finished"):
            if r[key] and not valid_date(r[key]):
                raise BookError(f"{rw}: {key} should be a date like 2024-09-11 (got {r[key]!r})")
        if r["format"]:
            fmt = FORMATS.get(r["format"].lower())
            if is_comic(book):
                fmt = {"physical": "physical", "ebook": "digital"}.get(fmt)
            if not fmt:
                allowed = "physical or digital (it's a comic)" if is_comic(book) else "physical, ebook or audiobook"
                raise BookError(f"{rw}: format should be {allowed} (got {r['format']!r})")
            r["format"] = fmt
        r["rating"] = parse_rating(r.get("rating", ""), rw)
        r["status"] = (r.get("status") or "finished").lower()
        if r["status"] not in STATUSES:
            raise BookError(f"{rw}: status should be reading or abandoned (or leave it out when finished)")
        r["spoilers"] = r.get("spoilers", "").lower() in ("yes", "y", "true", "1")
        for e in r["entries"]:
            e["text"] = "\n".join(e["lines"]).strip()
        rev = r.pop("review_entry", None)
        r["review"] = "\n".join(rev["lines"]).strip() if rev else ""
    rated = [r["rating"] for r in book["reads"] if r["rating"] is not None]
    book["rating"] = rated[-1] if rated else None
    return book


def is_comic(b):
    return b["kind"] in ("issue", "volume")


def valid_date(s):
    if not DATE.match(s):
        return False
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def load():
    books = [parse_file(p) for p in sorted(BOOKS.glob("*.txt"))]
    reads = [r for b in books for r in b["reads"]]
    return books, reads


# ---------------------------------------------------------------- small pieces of html


def stars_html(rating, h):
    """Five stars, filled to the rating (half stars included)."""
    if rating is None:
        return '<span class="muted">unrated</span>'
    label = f"{rating:g} out of 5 stars"
    return (f'<span class="bstars" role="img" aria-label="{label}" title="{rating:g} / 5">'
            f'<span class="bstars-on" style="width:{rating / 5 * 100:.2f}%" aria-hidden="true">★★★★★</span>'
            f'<span aria-hidden="true">★★★★★</span></span>')


SPOILER = re.compile(r"</?spoiler>", re.I)
SPOILER_OPEN = ('<span class="spoiler-text" tabindex="0" role="button" title="Spoiler: click to show" '
                'onclick="this.classList.add(\'shown\')" '
                'onkeydown="if(event.key===\'Enter\'||event.key===\' \')this.classList.add(\'shown\')">')


def balance_spoilers(lines):
    """Goodreads-style <spoiler>…</spoiler> may run over several lines (paragraphs):
    close it at the end of each line and reopen it on the next, so every paragraph is whole."""
    out, inside = [], False
    for line in lines:
        prefix = "<spoiler>" if inside and line else ""
        for tag in SPOILER.findall(line):
            inside = not tag.startswith("</")
        out.append(prefix + line + ("</spoiler>" if inside and line else ""))
    return out


def text_html(text, h, more_href=None):
    """A review or journal entry. Each line is a paragraph; a line starting with '> ' is a quotation;
    text between <spoiler> and </spoiler> stays hidden until clicked."""
    lines = []
    for line in balance_spoilers([l.strip() for l in text.split("\n")]):
        s = line
        if s.startswith(">") or s.startswith("<spoiler>>"):
            s = "<blockquote>" + re.sub(r"^(<spoiler>)?>\s*", r"\1", s) + "</blockquote>"
        lines.append(s)
    out = h.review_html("\n".join(lines), more_href)
    return out.replace("&lt;spoiler&gt;", SPOILER_OPEN).replace("&lt;/spoiler&gt;", "</span>") \
              .replace("&lt;SPOILER&gt;", SPOILER_OPEN).replace("&lt;/SPOILER&gt;", "</span>")


def plain(text):
    """Text for the search index. Spoilers are left out, so search snippets can't give them away."""
    text = re.sub(r"<spoiler>.*?(</spoiler>|$)", " [spoiler] ", text, flags=re.I | re.S)
    text = re.sub(r"</?(?:i|b|em|strong|blockquote)>", "", text)
    return " ".join(l.lstrip("> ").strip() for l in text.split("\n") if l.strip())


def short_date(d):
    dt = date.fromisoformat(d)
    return f"{calendar.month_name[dt.month]} {dt.day}"


def read_dates(r, h):
    s, f = r["started"], r["finished"]
    if r["status"] == "reading":
        return f"Reading since {h.nice_date(s)}" if s else "Reading now"
    if r["status"] == "abandoned":
        return "Didn't finish" + (f", started {h.nice_date(s)}" if s else "")
    if s and f and s != f:
        if s[:4] == f[:4]:
            return f"{short_date(s)} – {h.nice_date(f)}"
        return f"{h.nice_date(s)} – {h.nice_date(f)}"
    if f:
        return h.nice_date(f)
    return "Date unknown"


def display_title(b):
    return html.escape(b["title"])


def book_link(b, rel):
    """`rel` is the path from the current page to the books/ folder."""
    return f'<a href="{rel}titles/{b["slug"]}.html">{display_title(b)}</a>'


def people_links(people, rel, h):
    return ", ".join(f'<a href="{rel}authors/{h.slugify(p)}.html">{h.esc(p)}</a>' for p in people)


def byline(b, rel, h):
    if is_comic(b) and b["artists"]:
        parts = []
        if b["authors"]:
            parts.append("written by " + people_links(b["authors"], rel, h))
        parts.append("art by " + people_links(b["artists"], rel, h))
        return "; ".join(parts)
    return ("by " + people_links(b["authors"], rel, h)) if b["authors"] else ""


def kind_tag(b):
    return {"issue": ' <span class="tag">Comic</span>', "volume": ' <span class="tag">Collected volume</span>'}.get(b["kind"], "")


def read_tags(r):
    t = ""
    if r["n"] > 1:
        t += ' <span class="tag">Reread</span>'
    if r["status"] == "abandoned":
        t += ' <span class="tag">Didn\'t finish</span>'
    if r["spoilers"]:
        t += ' <span class="tag spoiler">Contains spoilers</span>'
    return t


def series_slug(b, h):
    return slug_of(b["series"], h)


def slug_of(name, h):
    """Like slugify, but '(1990–1996)' keeps its dash: 1990-1996, not 19901996."""
    return h.slugify(re.sub(r"[–—]", "-", name))


def finished_year(r):
    return r["finished"][:4] if r["status"] == "finished" and r["finished"] else ""


def esc_title(b, h):
    return h.esc(b["title"])


# ---------------------------------------------------------------- pages


def cover_src(b, h, rel="../"):
    """A book's cover: your own (data/books/covers), else Open Library's, else none.
    `rel` is the path from the current page to the books/ folder."""
    if b["cover"].lower() == "none":
        return ""
    if (COVERS / f"{b['slug']}.jpg").exists():
        return f"{rel}covers/{h.esc(b['slug'])}.jpg"
    if b["cover"].isdigit():
        return f"https://covers.openlibrary.org/b/id/{h.esc(b['cover'])}-M.jpg"
    return ""


def build_book_pages(books, h):
    for b in books:
        rel = "../"
        many = len(b["reads"]) > 1
        src = cover_src(b, h)
        cover = f'<img class="cover" src="{src}" alt="">' if src else ""
        side = [stars_html(b["rating"], h) if b["rating"] is not None else "Not rated"]
        if b["authors"] and b["artists"]:
            side += ["Written by " + people_links(b["authors"], rel, h), "Art by " + people_links(b["artists"], rel, h)]
        elif b["authors"] or b["artists"]:
            side.append(people_links(b["authors"] or b["artists"], rel, h))
        if b["year"]:
            side.append(f"Published in {b['year']}")
        if b["series"]:
            num = f' #{h.esc(b["number"])}' if b["number"] and b["kind"] != "volume" else \
                  (f', Vol. {h.esc(b["number"])}' if b["number"] else "")
            side.append(f'<a href="{rel}series/{series_slug(b, h)}.html">{h.esc(b["series"])}</a>{num}')
        if b["collects_nums"]:
            side.append(f'Collects issues {h.esc(b["collects"])}')
        if not many and b["reads"] and b["reads"][0]["format"]:
            side.append(FORMAT_LABELS[b["reads"][0]["format"]].capitalize())
        if is_comic(b):
            side.append(kind_tag(b).strip())
        if b["goodreads"]:
            side.append(f'<a href="https://www.goodreads.com/book/show/{h.esc(b["goodreads"])}">Goodreads</a>')

        sections = []
        for r in reversed(b["reads"]):
            label = (f"Read {r['n']}, " if many else "") + read_dates(r, h)
            fmt = f' <span class="tag">{FORMAT_LABELS[r["format"]].capitalize()}</span>' if many and r["format"] else ""
            rating = f'<span class="right">{stars_html(r["rating"], h)}</span>' if many and r["rating"] is not None else ""
            parts = [f'<section class="read" id="read-{r["n"]}">', f'<h2>{label}{fmt}{read_tags(r)}{rating}</h2>']
            for e in r["entries"]:
                lab = f', {h.esc(e["label"])}' if e["label"] else ""
                parts.append(f'<article class="jnote" id="read-{r["n"]}-{e["date"]}">\n'
                             f'<h3>{h.nice_date(e["date"])}{lab}</h3>\n'
                             f'{h.text_block(text_html(e["text"], h), h.plain_length(e["text"]))}\n</article>')
            if r["review"]:
                title = "<h3>Review</h3>\n" if r["entries"] else ""
                parts.append(f'<article id="read-{r["n"]}-review">\n{title}'
                             f'{h.text_block(text_html(r["review"], h), h.plain_length(r["review"]), drop=True)}\n</article>')
            elif not r["entries"]:
                parts.append('<p class="muted">Nothing written about this read.</p>')
            parts.append("</section>")
            sections.append("\n".join(parts))
        if not sections:
            sections.append('<p class="muted">No reads logged yet.</p>')
        subtitle = f'<p class="subtitle">{h.esc(b["subtitle"])}</p>' if b["subtitle"] else ""
        h.write(f"books/titles/{b['slug']}.html", h.page("../../", b["title"], h.sheet(
            b["title"], "", cover + "<div>" + "".join(f"<p>{x}</p>" for x in side) + "</div>",
            "\n".join(sections), subtitle), "Books"))


def people_line(b, rel, h):
    """Who made it, for the small line under a title."""
    who = people_links(b["authors"] or b["artists"], rel, h)
    return ", ".join(x for x in (who, "comic" if is_comic(b) else "") if x)


def read_entry(r, h, rel):
    """One read, as it appears on a year page: like a film in the movie journal."""
    b = r["book"]
    facts = byline(b, rel, h)
    facts = facts[:1].upper() + facts[1:]
    if r["finished"]:
        facts += ("<br>" if facts else "") + f"Finished {short_date(r['finished'])}"
    more = f'{rel}titles/{b["slug"]}.html#read-{r["n"]}'
    mark = stars_html(r["rating"], h)
    return h.journal_row(f'{b["slug"]}-{r["n"]}', book_link(b, rel), facts + kind_tag(b) + read_tags(r), mark,
                         text_html(r["review"], h, more))


def read_rows(rs, h, rel, dates=True):
    """Reads with nothing written about them, as a ruled list."""
    def sub(r):
        done = f"finished {short_date(r['finished'])}" if dates and r["finished"] else ""
        return ", ".join(x for x in (people_line(r["book"], rel, h), done) if x) + read_tags(r)
    return h.rows((book_link(r["book"], rel), sub(r),
                   f'<span class="right">{stars_html(r["rating"], h) if r["rating"] is not None else ""}</span>') for r in rs)


def build_years(reads, h):
    years = defaultdict(list)
    undated = []
    for r in reads:
        if r["status"] != "finished":
            continue
        (years[finished_year(r)] if r["finished"] else undated).append(r)
    keys = sorted(years)
    pages = keys + (["earlier"] if undated else [])
    titles = {y: f"Books I read in {y}" for y in keys}
    titles["earlier"] = "Read before I kept track"
    names = {y: y for y in keys}
    names["earlier"] = "Earlier"
    for i, y in enumerate(pages):
        rs = sorted(years[y], key=lambda r: (r["finished"], r["book"]["title"])) if y != "earlier" else \
             sorted(undated, key=lambda r: r["book"]["title"].lower())
        rated = sum(1 for r in rs if r["rating"] is not None)
        written = [r for r in rs if r["review"]]
        unwritten = [r for r in rs if not r["review"]]
        prev = f'<a href="{pages[i-1]}.html">← {names[pages[i-1]]}</a>' if i else "<span></span>"
        nxt = f'<a href="{pages[i+1]}.html">{names[pages[i+1]]} →</a>' if i + 1 < len(pages) else "<span></span>"
        pager = f'<nav class="pager">{prev}{nxt}</nav>'
        n_comics = sum(1 for r in rs if is_comic(r["book"]))
        n_books = len(rs) - n_comics
        count = " and ".join(x for x in (plural(n_books, "book") if n_books else "",
                                         plural(n_comics, "comic") if n_comics else "") if x)
        intro = f"{count}, {rated} rated" if y != "earlier" else f"{count} I read before I started logging dates"
        body = h.hero(titles[y], f'{intro}<br><a href="index.html">All years</a>',
                      h.starburst(len(rs), "read")) + f"\n{pager}\n" + "\n".join(read_entry(r, h, "../") for r in written)
        if unwritten:
            body += ('\n<section class="wide">' + ("<h2>Also read</h2>\n" if written else "")
                     + '<div class="two">' + read_rows(unwritten, h, "../") + "</div></section>")
        h.write(f"books/years/{y}.html", h.page("../../", titles[y], body + f"\n{pager}", "Books"))
    items = "".join(f'<li><a href="{y}.html">{names[y]}</a> <span class="muted">'
                    f'({len(years[y]) if y != "earlier" else len(undated)})</span></li>' for y in reversed(pages))
    h.write("books/years/index.html", h.page("../../", "Books by year read",
            h.hero("Books by the year I read them") + f'\n<ul class="years big">{items}</ul>', "Books"))
    return pages


TIERS = [5, 4.5, 4, 3.5, 3, 2.5, 2, 1.5, 1, 0.5, 0]


def book_row_html(b, rel, h, show_author=True):
    yr = last_finished_year(b)
    who = people_links(b["authors"] or b["artists"], rel, h) if show_author else ""
    sub = ", ".join(x for x in (who, "comic" if is_comic(b) else "", f"read {yr}" if yr else "") if x)
    return f"<li>{book_link(b, rel)}" + (f"<small>{sub}</small>" if sub else "") + "</li>"


def last_finished_year(b):
    ys = [finished_year(r) for r in b["reads"] if finished_year(r)]
    return ys[-1] if ys else ""


def by_rating(books, rel, h, show_author=True):
    """Rated books grouped into star tiers, then the unrated ones."""
    out = []
    for t in TIERS:
        bs = sorted((b for b in books if b["rating"] == t), key=lambda b: b["title"].lower())
        if bs:
            out.append(f'<section class="shelf"><h2>{stars_html(t, h)} <small>{plural(len(bs), "title")}</small></h2>\n'
                       f'<ul class="tier">{"".join(book_row_html(b, rel, h, show_author) for b in bs)}</ul></section>')
    unrated = sorted((b for b in books if b["rating"] is None and any(r["status"] == "finished" for r in b["reads"])),
                     key=lambda b: b["title"].lower())
    if unrated:
        out.append(f'<section class="shelf"><h2>Read, not rated <small>{plural(len(unrated), "title")}</small></h2>\n'
                   f'<ul class="tier">{"".join(book_row_html(b, rel, h, show_author) for b in unrated)}</ul></section>')
    return "\n".join(out)


def finished_books(books):
    return [b for b in books if any(r["status"] == "finished" for r in b["reads"])]


def plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def build_all(books, h):
    comics = [b for b in finished_books(books) if is_comic(b)]
    n_rated = sum(1 for b in comics if b["rating"] is not None)
    body = (h.hero("Comics", f'{n_rated} rated, grouped by my most recent rating.<br>'
                   '<a href="series/index.html">Series pages</a> go issue by issue.',
                   h.starburst(len(comics), "comic" if len(comics) == 1 else "comics")) + "\n" + by_rating(comics, "", h))
    h.write("books/comics.html", h.page("../", "Comics", body, "Books"))

    done = [b for b in finished_books(books) if not is_comic(b)]
    rated = sum(1 for b in done if b["rating"] is not None)
    body = (h.hero("Every book I've read", f"{rated} rated, grouped by my most recent rating.<br>"
                   'There\'s also a <a href="list.html">sortable table</a>, and <a href="comics.html">comics have their own page</a>.',
                   h.starburst(len(done), "books")) + "\n" + by_rating(done, "", h))
    h.write("books/all.html", h.page("../", "Every book", body, "Books"))

    rows = []
    for order, b in enumerate(sorted(done, key=lambda b: (-(b["rating"] if b["rating"] is not None else -1), b["title"].lower())), 1):
        people = b["authors"] or b["artists"]
        first = h.surname_key(people[0]) if people else ("", "")
        yr = last_finished_year(b)
        rating = "" if b["rating"] is None else f"{b['rating']:g}"
        rows.append(f'<tr data-order="{order}"><td data-sort="{h.esc(b["title"].lower())}">{book_link(b, "")}{kind_tag(b)}</td>'
                    f'<td data-sort="{h.esc(" ".join(first))}">{people_links(people, "", h)}</td>'
                    f'<td class="num">{h.esc(b["year"])}</td><td class="num">{yr}</td>'
                    f'<td class="num" data-sort="{rating}">{stars_html(b["rating"], h) if b["rating"] is not None else ""}</td></tr>')
    body = (h.hero("Every book, in a table", "Click a column heading to sort by it.") + "\n"
            '<div class="scroll"><table class="ranking sortable"><thead><tr><th>Title</th><th>Author</th>'
            '<th class="num" data-type="number">Published</th><th class="num" data-type="number" data-first="desc">Read</th>'
            '<th class="num" data-type="number" data-first="desc" aria-sort="descending">Rating</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>\n<script src="../sortable.js"></script>')
    h.write("books/list.html", h.page("../", "Every book, in a table", body, "Books"))


def group_people(books):
    by = defaultdict(list)
    for b in books:
        for p in dict.fromkeys(b["authors"] + b["artists"]):
            by[p].append(b)
    return by


def build_authors(books, h):
    by = group_people(books)
    rows = []
    for order, name in enumerate(sorted(by, key=h.surname_key), 1):
        bs = by[name]
        done = finished_books(bs)
        ratings = [b["rating"] for b in done if b["rating"] is not None]
        avg = sum(ratings) / len(ratings) if ratings else None
        avg_note = f"<br>{stars_html(avg, h)} average of {len(ratings)} rated" if ratings else ""
        current = [b for b in bs if b not in done]
        body = (h.hero(name, f'{len(done)} read{avg_note}<br><a href="index.html">All authors and artists</a>')
                + "\n" + by_rating(done, "../", h, show_author=False))
        if current:
            body += ('\n<section class="shelf"><h2>Reading now, or put down</h2>\n<ul class="tier">' +
                     "".join(f"<li>{book_link(b, '../')}</li>" for b in current) + "</ul></section>")
        h.write(f"books/authors/{h.slugify(name)}.html", h.page("../../", name, body, "Books"))
        rows.append(f'<tr data-order="{order}"><td data-sort="{h.esc(" ".join(h.surname_key(name)))}">'
                    f'<a href="{h.slugify(name)}.html">{h.esc(name)}</a></td><td class="num">{len(done)}</td>'
                    f'<td class="num" data-sort="{f"{avg:.3f}" if avg is not None else ""}">'
                    f'{stars_html(avg, h) if avg is not None else ""}</td></tr>')
    body = (h.hero("Authors and artists", "Averages are of the books I've rated. Click a column heading to sort by it.",
                   h.starburst(len(by), "people")) + "\n"
            '<table class="ranking sortable"><thead><tr><th aria-sort="ascending">Name</th>'
            '<th class="num" data-type="number" data-first="desc">Read</th>'
            '<th class="num" data-type="number" data-first="desc">Average</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table>\n<script src="../../sortable.js"></script>')
    h.write("books/authors/index.html", h.page("../../", "Authors", body, "Books"))
    return by


def num_key(b):
    try:
        return (0, float(b["number"]))
    except ValueError:
        return (1, b["title"].lower())


def build_series(books, h):
    by = defaultdict(list)
    for b in books:
        if b["series"]:
            by[b["series"]].append(b)
    for name, bs in by.items():
        rel = "../"
        singles = sorted((b for b in bs if b["kind"] != "volume"), key=num_key)
        volumes = sorted((b for b in bs if b["kind"] == "volume"), key=num_key)
        own = {b["number"] for b in singles}
        in_volume = {}
        for v in volumes:
            for n in v["collects_nums"]:
                in_volume.setdefault(str(n), v)
        rows = [(num_key(b), b["number"], b) for b in singles]
        rows += [((0, float(n)), n, None) for n in in_volume if n not in own]
        rows.sort(key=lambda x: x[0])
        items = []
        for _, n, b in rows:
            num = f'<td class="rank">{"#" + h.esc(n) if n else ""}</td>'
            if b is None:
                v = in_volume[n]
                items.append(f'<tr>{num}<td class="muted">read in {book_link(v, rel)}</td><td></td><td></td></tr>')
            else:
                yr = last_finished_year(b)
                status = "" if any(r["status"] == "finished" for r in b["reads"]) else ' <span class="muted">(reading)</span>'
                items.append(f'<tr>{num}<td>{book_link(b, rel)}{status}</td><td class="num">{yr}</td>'
                             f'<td class="num">{stars_html(b["rating"], h) if b["rating"] is not None else ""}</td></tr>')
        people = list(dict.fromkeys(p for b in bs for p in b["authors"]))
        body = h.hero(name, (people_links(people, rel, h) + "<br>" if people else "")
                      + '<a href="index.html">All series</a>') + "\n"
        if items:
            body += ('<table class="ranking"><thead><tr><th class="rank">No.</th><th>Title</th><th class="num">Read</th>'
                     f'<th class="num">Rating</th></tr></thead><tbody>{"".join(items)}</tbody></table>')
        if volumes:
            body += '\n<section class="wide"><h2>Collected volumes</h2>\n' + h.rows(
                (book_link(v, rel), f'Issues {h.esc(v["collects"])}' if v["collects"] else "",
                 f'<span class="right">{stars_html(v["rating"], h) if v["rating"] is not None else ""}</span>')
                for v in volumes) + "</section>"
        h.write(f"books/series/{slug_of(name, h)}.html", h.page("../../", name, body, "Books"))
    items = "".join(f'<li><a href="{slug_of(n, h)}.html">{h.esc(n)}</a> <span class="muted">({len(by[n])})</span></li>'
                    for n in sorted(by, key=lambda s: re.sub(r"^(the|a|an) ", "", s.lower())))
    h.write("books/series/index.html", h.page("../../", "Series",
            h.hero("Series", "Including comics, issue by issue") + f'\n<ul class="tier wide">{items}</ul>', "Books"))
    return by


def reading_now(reads, rel, h):
    """Covers of what I'm reading, latest first (whole rows of three), and the rest as a line of links."""
    current = [r for r in reads if r["status"] == "reading"]
    current.sort(key=lambda r: (r["entries"][-1]["date"] if r["entries"] else r["started"] or ""), reverse=True)
    current = [r["book"] for r in current]
    if not current:
        return ""
    shown = [b for b in current if cover_src(b, h, rel)][:6]
    if len(shown) > 3:
        shown = shown[:len(shown) // 3 * 3]
    rest = [b for b in current if b not in shown]
    out = '<div class="covers">' + "".join(
        f'<a href="{rel}titles/{b["slug"]}.html"><img src="{cover_src(b, h, rel)}" alt="{h.esc(b["title"])}"></a>'
        for b in shown) + "</div>" if shown else ""
    if rest:
        links = [book_link(b, rel) for b in rest]
        text = links[0] if len(links) == 1 else ", ".join(links[:-1]) + " and " + links[-1]
        out += f'\n<p class="also">{"Also " if shown else ""}{text}</p>'
    return out


def finished_rows(reads, rel, h, n):
    done = sorted((r for r in reads if r["status"] == "finished" and r["finished"]),
                  key=lambda r: (r["finished"], r["book"]["title"]), reverse=True)[:n]
    return read_rows(done, h, rel, dates=False)


def build_home(books, reads, h):
    n_comics = sum(1 for b in finished_books(books) if is_comic(b))
    n_done = len(finished_books(books)) - n_comics
    links = h.section_links([
        ("years/index.html", "By year read", "What I read each year, with my reviews"),
        ("all.html", "Books, by rating", f"All {n_done}, from five stars down"),
        ("list.html", "Books, in a table", "Sortable by author, publication year and rating"),
        ("comics.html", "Comics", f"All {n_comics}, by rating"),
        ("authors/index.html", "Authors and artists", "Everyone I've read, with my average rating"),
        ("series/index.html", "Series", "Including comics, issue by issue")])
    now = reading_now(reads, "", h)
    body = (h.hero("Books", "Books and comics I've read, and what I made of them", h.starburst(n_done, "books"))
            + f'\n{links}\n<div class="split even">' + (f"<section><h2>Reading now</h2>\n{now}</section>\n" if now else "")
            + f'<section><h2>Recently finished</h2>\n{finished_rows(reads, "", h, 8)}</section></div>')
    h.write("books/index.html", h.page("../", "Books", body, "Books"))


def search_index(books, h):
    entries = []
    for b in books:
        for r in b["reads"]:
            for e in r["entries"]:
                if e["text"]:
                    entries.append([b["slug"], f"read-{r['n']}-{e['date']}", e["date"], plain(e["text"])])
            if r["review"]:
                entries.append([b["slug"], f"read-{r['n']}", r["finished"], plain(r["review"])])
    return {
        "books": [[b["title"], ", ".join(b["authors"] or b["artists"]), b["slug"],
                   "" if b["rating"] is None else b["rating"], b["year"], b["kind"]] for b in books],
        "bookEntries": entries,
        "authors": [[name, h.slugify(name), len(bs)] for name, bs in group_people(books).items()],
    }


def build(h):
    """Write every books page. Returns the search index pieces, a one-line summary and every read
    (the home page shows some of them)."""
    books, reads = load()
    if COVERS.is_dir():
        shutil.copytree(COVERS, h.SITE / "books" / "covers", dirs_exist_ok=True)
    build_book_pages(books, h)
    years = build_years(reads, h)
    build_all(books, h)
    people = build_authors(books, h)
    series = build_series(books, h)
    build_home(books, reads, h)
    rated = sum(1 for b in books if b["rating"] is not None)
    summary = (f"Built {len(books)} book pages ({rated} rated), {len(years)} year pages, "
               f"{len(people)} author pages, {len(series)} series pages.")
    return search_index(books, h), summary, reads
