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
        return f"Started {h.nice_date(s)}" if s else "Reading now"
    if r["status"] == "abandoned":
        return "Didn't finish" + (f" · started {h.nice_date(s)}" if s else "")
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
    return {"issue": ' <span class="tag">comic</span>', "volume": ' <span class="tag">collected volume</span>'}.get(b["kind"], "")


def read_tags(r):
    t = ""
    if r["n"] > 1:
        t += ' <span class="tag">reread</span>'
    if r["status"] == "abandoned":
        t += ' <span class="tag">didn\'t finish</span>'
    if r["spoilers"]:
        t += ' <span class="tag spoiler">contains spoilers</span>'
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


def cover_src(b, h):
    """A book page's cover: your own (data/books/covers), else Open Library's, else none."""
    if b["cover"].lower() == "none":
        return ""
    if (COVERS / f"{b['slug']}.jpg").exists():
        return f"../covers/{h.esc(b['slug'])}.jpg"
    if b["cover"].isdigit():
        return f"https://covers.openlibrary.org/b/id/{h.esc(b['cover'])}-M.jpg"
    return ""


def build_book_pages(books, h):
    for b in books:
        rel = "../"
        head = []
        src = cover_src(b, h)
        if src:
            head.append(f'<img class="cover" src="{src}" alt="" loading="lazy">')
        head.append(f'<h1>{esc_title(b, h)}{kind_tag(b)}</h1>')
        if b["subtitle"]:
            head.append(f'<p class="subtitle">{h.esc(b["subtitle"])}</p>')
        bits = [byline(b, rel, h)]
        if b["year"]:
            bits.append(b["year"])
        if b["series"]:
            num = f' #{h.esc(b["number"])}' if b["number"] and b["kind"] != "volume" else \
                  (f', Vol. {h.esc(b["number"])}' if b["number"] else "")
            bits.append(f'<a href="{rel}series/{series_slug(b, h)}.html">{h.esc(b["series"])}</a>{num}')
        head.append(f'<p class="meta">{" · ".join(x for x in bits if x)}</p>')
        if b["collects_nums"]:
            head.append(f'<p class="meta">Collects issues {h.esc(b["collects"])}</p>')
        links = f' · <a href="https://www.goodreads.com/book/show/{h.esc(b["goodreads"])}">Goodreads</a>' if b["goodreads"] else ""
        head.append(f'<p class="meta">My rating: {stars_html(b["rating"], h)}{links}</p>')

        many = len(b["reads"]) > 1
        sections = []
        for r in reversed(b["reads"]):
            label = (f"Read {r['n']} · " if many else "") + read_dates(r, h)
            rating = f' · {stars_html(r["rating"], h)}' if r["rating"] is not None else ""
            fmt = f' <span class="muted">({FORMAT_LABELS[r["format"]]})</span>' if r["format"] else ""
            parts = [f'<section class="read" id="read-{r["n"]}">',
                     f'<h2>{label}{rating}{fmt}{read_tags(r)}</h2>']
            for e in r["entries"]:
                lab = f' · {h.esc(e["label"])}' if e["label"] else ""
                parts.append(f'<article class="entry jnote" id="read-{r["n"]}-{e["date"]}">\n'
                             f'<p class="date">{h.nice_date(e["date"])}{lab}</p>\n{text_html(e["text"], h)}\n</article>')
            if r["review"]:
                parts.append(f'<article class="entry" id="read-{r["n"]}-review">\n<p class="date">Review</p>\n'
                             f'{text_html(r["review"], h)}\n</article>')
            elif not r["entries"]:
                parts.append('<p class="muted">Nothing written about this read.</p>')
            parts.append("</section>")
            sections.append("\n".join(parts))
        if not sections:
            sections.append('<p class="muted">No reads logged yet.</p>')
        body = "\n".join(head) + "\n" + "\n".join(sections)
        crumbs = [("Books", "books/index.html")]
        if b["series"]:
            crumbs.append((b["series"], f"books/series/{series_slug(b, h)}.html"))
        h.write(f"books/titles/{b['slug']}.html", h.page("../../", b["title"], body, crumbs))


def read_entry(r, h, rel, show_review=True):
    """One read, as it appears on a year page or the landing page."""
    b = r["book"]
    rating = f' · {stars_html(r["rating"], h)}' if r["rating"] is not None else ""
    who = f' <span class="muted">{byline(b, rel, h)}</span>' if b["authors"] or b["artists"] else ""
    more = f'{rel}titles/{b["slug"]}.html#read-{r["n"]}'
    review = text_html(r["review"], h, more) if show_review and r["review"] else ""
    date_line = f'<p class="date">{h.nice_date(r["finished"])}</p>\n' if r["finished"] else ""
    return (f'<article class="entry" id="{b["slug"]}-{r["n"]}">\n{date_line}'
            f'<h3>{book_link(b, rel)}{kind_tag(b)}{who}{rating}{read_tags(r)}</h3>\n{review}\n</article>')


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
        prev = f'<a href="{pages[i-1]}.html">← {names[pages[i-1]]}</a>' if i else "<span></span>"
        nxt = f'<a href="{pages[i+1]}.html">{names[pages[i+1]]} →</a>' if i + 1 < len(pages) else "<span></span>"
        pager = f'<nav class="pager">{prev}{nxt}</nav>'
        n_comics = sum(1 for r in rs if is_comic(r["book"]))
        n_books = len(rs) - n_comics
        count = " · ".join(x for x in (plural(n_books, "book") if n_books else "",
                                       plural(n_comics, "comic") if n_comics else "") if x)
        intro = (f'<p class="meta">{count} · {rated} rated</p>' if y != "earlier" else
                 f'<p class="meta">{count} I read before I started logging dates.</p>')
        body = f"<h1>{titles[y]}</h1>\n{intro}\n{pager}\n" + "\n".join(read_entry(r, h, "../") for r in rs) + f"\n{pager}"
        h.write(f"books/years/{y}.html", h.page("../../", titles[y], body,
                [("Books", "books/index.html"), ("Years", "books/years/index.html")]))
    items = "".join(f'<li><a href="{y}.html">{names[y]}</a> <span class="muted">'
                    f'({len(years[y]) if y != "earlier" else len(undated)})</span></li>' for y in reversed(pages))
    h.write("books/years/index.html", h.page("../../", "Books by year read",
            f'<h1>Books by the year I read them</h1>\n<ul class="years">{items}</ul>', [("Books", "books/index.html")]))
    return pages


TIERS = [5, 4.5, 4, 3.5, 3, 2.5, 2, 1.5, 1, 0.5, 0]


def book_row_html(b, rel, h, show_author=True):
    yr = last_finished_year(b)
    who = f' <span class="muted">· {people_links(b["authors"] or b["artists"], rel, h)}</span>' if show_author and (b["authors"] or b["artists"]) else ""
    read = f' <span class="muted">· read {yr}</span>' if yr else ""
    return f"<li>{book_link(b, rel)}{kind_tag(b)}{who}{read}</li>"


def last_finished_year(b):
    ys = [finished_year(r) for r in b["reads"] if finished_year(r)]
    return ys[-1] if ys else ""


def by_rating(books, rel, h, show_author=True):
    """Rated books grouped into star tiers, then the unrated ones."""
    out = []
    for t in TIERS:
        bs = sorted((b for b in books if b["rating"] == t), key=lambda b: b["title"].lower())
        if bs:
            out.append(f'<h2>{stars_html(t, h)} <span class="muted">({len(bs)})</span></h2>\n'
                       f'<ul class="tier">{"".join(book_row_html(b, rel, h, show_author) for b in bs)}</ul>')
    unrated = sorted((b for b in books if b["rating"] is None and any(r["status"] == "finished" for r in b["reads"])),
                     key=lambda b: b["title"].lower())
    if unrated:
        out.append(f'<h2>Read, not rated <span class="muted">({len(unrated)})</span></h2>\n'
                   f'<ul class="unrated">{"".join(book_row_html(b, rel, h, show_author) for b in unrated)}</ul>')
    return "\n".join(out)


def finished_books(books):
    return [b for b in books if any(r["status"] == "finished" for r in b["reads"])]


def plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def build_all(books, h):
    comics = [b for b in finished_books(books) if is_comic(b)]
    n_rated = sum(1 for b in comics if b["rating"] is not None)
    body = (f"<h1>Comics</h1>\n<p class=\"meta\">{plural(len(comics), 'comic')}, {n_rated} rated, grouped by my most recent "
            f"rating. <a href=\"series/index.html\">Series pages</a> go issue by issue.</p>\n" + by_rating(comics, "", h))
    h.write("books/comics.html", h.page("../", "Comics", body, [("Books", "books/index.html")]))

    done = [b for b in finished_books(books) if not is_comic(b)]
    rated = sum(1 for b in done if b["rating"] is not None)
    body = (f"<h1>Every book I've read</h1>\n<p class=\"meta\">{len(done)} books, {rated} rated, "
            f"grouped by my most recent rating. There's also a <a href=\"list.html\">sortable table</a>, and <a href=\"comics.html\">comics have their own page</a>.</p>\n"
            + by_rating(done, "", h))
    h.write("books/all.html", h.page("../", "Every book", body, [("Books", "books/index.html")]))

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
    body = ("<h1>Every book, in a table</h1>\n<p class=\"meta\">Click a column heading to sort by it.</p>\n"
            '<table class="ranking sortable"><thead><tr><th>Title</th><th>Author</th>'
            '<th class="num" data-type="number">Published</th><th class="num" data-type="number" data-first="desc">Read</th>'
            '<th class="num" data-type="number" data-first="desc" aria-sort="descending">Rating</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table>\n<script src="../sortable.js"></script>')
    h.write("books/list.html", h.page("../", "Every book, in a table", body, [("Books", "books/index.html")]))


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
        avg_note = f" · average {stars_html(avg, h)} <span class=\"muted\">({avg:.1f} from {len(ratings)} rated)</span>" if ratings else ""
        current = [b for b in bs if b not in done]
        body = (f"<h1>{h.esc(name)}</h1>\n<p class=\"meta\">{len(done)} read{avg_note}</p>\n"
                + by_rating(done, "../", h, show_author=False))
        if current:
            body += ("\n<h2>Reading now, or put down</h2>\n<ul>" +
                     "".join(f"<li>{book_link(b, '../')}</li>" for b in current) + "</ul>")
        h.write(f"books/authors/{h.slugify(name)}.html", h.page("../../", name, body,
                [("Books", "books/index.html"), ("Authors", "books/authors/index.html")]))
        rows.append(f'<tr data-order="{order}"><td data-sort="{h.esc(" ".join(h.surname_key(name)))}">'
                    f'<a href="{h.slugify(name)}.html">{h.esc(name)}</a></td><td class="num">{len(done)}</td>'
                    f'<td class="num" data-sort="{f"{avg:.3f}" if avg is not None else ""}">'
                    f'{stars_html(avg, h) if avg is not None else ""}</td></tr>')
    body = (f"<h1>Authors and artists</h1>\n<p class=\"meta\">{len(by)} people. Average is of the books I've rated. "
            "Click a column heading to sort by it.</p>\n"
            '<table class="ranking sortable"><thead><tr><th aria-sort="ascending">Name</th>'
            '<th class="num" data-type="number" data-first="desc">Read</th>'
            '<th class="num" data-type="number" data-first="desc">Average</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table>\n<script src="../../sortable.js"></script>')
    h.write("books/authors/index.html", h.page("../../", "Authors", body, [("Books", "books/index.html")]))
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
        body = f"<h1>{h.esc(name)}</h1>\n"
        people = list(dict.fromkeys(p for b in bs for p in b["authors"]))
        if people:
            body += f'<p class="meta">{people_links(people, rel, h)}</p>\n'
        if items:
            body += ('<table class="ranking"><thead><tr><th>#</th><th>Title</th><th class="num">Read</th>'
                     f'<th class="num">Rating</th></tr></thead><tbody>{"".join(items)}</tbody></table>')
        if volumes:
            body += "\n<h2>Collected volumes</h2>\n<ul>" + "".join(
                f'<li>{book_link(v, rel)}' + (f' <span class="muted">(issues {h.esc(v["collects"])})</span>' if v["collects"] else "")
                + (f' · {stars_html(v["rating"], h)}' if v["rating"] is not None else "") + "</li>" for v in volumes) + "</ul>"
        h.write(f"books/series/{slug_of(name, h)}.html", h.page("../../", name, body,
                [("Books", "books/index.html"), ("Series", "books/series/index.html")]))
    items = "".join(f'<li><a href="{slug_of(n, h)}.html">{h.esc(n)}</a> <span class="muted">({len(by[n])})</span></li>'
                    for n in sorted(by, key=lambda s: re.sub(r"^(the|a|an) ", "", s.lower())))
    h.write("books/series/index.html", h.page("../../", "Series", f"<h1>Series</h1>\n<ul>{items}</ul>",
            [("Books", "books/index.html")]))
    return by


def build_home(books, reads, h):
    current = [r for r in reads if r["status"] == "reading"]
    current.sort(key=lambda r: (r["entries"][-1]["date"] if r["entries"] else r["started"] or ""), reverse=True)
    cur = []
    for r in current:
        b = r["book"]
        who = f' <span class="muted">· {people_links(b["authors"] or b["artists"], "", h)}</span>' if b["authors"] or b["artists"] else ""
        since = f' <span class="muted">· since {h.nice_date(r["started"])}</span>' if r["started"] else ""
        notes = f' <span class="muted">· {len(r["entries"])} journal entr{"y" if len(r["entries"]) == 1 else "ies"}</span>' if r["entries"] else ""
        cur.append(f"<li>{book_link(b, '')}{kind_tag(b)}{who}{since}{notes}</li>")
    done = sorted((r for r in reads if r["status"] == "finished" and r["finished"]),
                  key=lambda r: (r["finished"], r["book"]["title"]), reverse=True)[:8]
    n_comics = sum(1 for b in finished_books(books) if is_comic(b))
    n_done = len(finished_books(books)) - n_comics
    body = f"""<h1>Books</h1>
<p>Books and comics I've read, and what I made of them. Ratings are out of five stars.</p>
<ul class="sections">
<li><a href="years/index.html">By year read</a> — what I read each year, with my reviews</li>
<li><a href="all.html">Books, by rating</a> — all {n_done}</li>
<li><a href="list.html">Books, in a table</a> — sortable by author, publication year, rating</li>
<li><a href="comics.html">Comics</a> — all {n_comics}, by rating</li>
<li><a href="authors/index.html">Authors and artists</a></li>
<li><a href="series/index.html">Series</a> — including comics, issue by issue</li>
</ul>
""" + (f'<h2>Reading now</h2>\n<ul class="recent">{"".join(cur)}</ul>\n' if cur else "") + \
        '<h2>Recently finished</h2>\n' + "\n".join(read_entry(r, h, "", show_review=False) for r in done)
    h.write("books/index.html", h.page("../", "Books", body))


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
    """Write every books page. Returns the search index pieces and a one-line summary."""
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
    return search_index(books, h), summary
