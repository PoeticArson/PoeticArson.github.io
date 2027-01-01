"""Build the site from data/*.csv into site/.

Usage:  py tools/build.py

site/ is rebuilt from scratch every time, so never edit files there.
Hand-written pages (tv/, games/, writing/) live in pages/ as a <title> line and the
page's own content; the header, menu and footer are added here, so they're only
written once. style.css is copied as it is. The home page, the movie pages (from
data/*.csv), the book pages (from data/books/*.txt, see books.py) and the board game pages
(from data/boardgames/, see boardgames.py) are generated.
"""
import calendar
import csv
import hashlib
import html
import json
import math
import re
import shutil
import sys
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # books.py sits beside this file
import boardgames  # noqa: E402
import books  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SITE = ROOT / "site"
PAGES = ROOT / "pages"
SITE_NAME = "Poetic Arson"
SUBTITLE = "My thoughts among the flames"
SECTIONS = [("Movies", "movies"), ("TV", "tv"), ("Video games", "games"), ("Board games", "boardgames"),
            ("Books", "books"), ("Poetry", "writing")]
FONTS = ("https://fonts.googleapis.com/css2?family=Jost:wght@500;600;700"
         "&family=Libre+Caslon+Text:ital,wght@0,400;0,700;1,400&family=Oleo+Script:wght@700&display=swap")
EXCERPT_OVER = 1200               # reviews longer than this get an excerpt on month pages
EXCERPT_TARGET = 600
COLUMNS_OVER = 600                # reviews longer than this are set in two columns on film and book pages

# ---------------------------------------------------------------- data


def read_csv(name):
    with open(DATA / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def slugify(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def star_text(stars):
    s = float(stars)
    return "★" * int(s) + ("½" if s % 1 else "")


class Score:
    """A rating: either a score out of 100 (`value`), or only a Letterboxd star rating.
    Star ratings are never converted to numbers and never ranked."""

    def __init__(self, value=None, stars=""):
        self.value, self.stars = value, stars

    @property
    def ranked(self):
        return self.value is not None

    @classmethod
    def from_row(cls, row):
        if row.get("score", "").strip():
            return cls(round(float(row["score"])))
        if row.get("stars", "").strip():
            return cls(stars=row["stars"].strip())
        return None

    def text(self):
        return str(self.value) if self.ranked else star_text(self.stars)

    def html(self):
        if self.ranked:
            return f'<span class="score">{self.value}</span>'
        return (f'<span class="stars" title="Letterboxd star rating; no 100-point score yet">'
                f'{star_text(self.stars)}</span>')


SCORE_MARKER = re.compile(r"^\s*\{\s*\d{1,3}(?:\.\d+)?\s*(?:/\s*100\s*)?(?:,([^}]*))?\}")


def viewing_score(v):
    """Score HTML for one viewing, with a note like '(down from 90)' if the review had one."""
    if not v["rating"]:
        return '<span class="muted">unrated</span>'
    note = f' <span class="muted">({esc(v["note"])})</span>' if v["note"] else ""
    return v["rating"].html() + note


def load():
    films = {}
    for f in read_csv("films.csv"):
        f["slug"] = slugify(f"{f['title']} {f['year']}")
        f["viewings"] = []
        films[(f["title"], f["year"])] = f
    viewings = sorted(read_csv("viewings.csv"), key=lambda v: (v["date"], v["title"]))
    for v in viewings:
        key = (v["title"], v["year"])
        if key not in films:  # logged but missing from films.csv: add a bare record
            films[key] = {"title": v["title"], "year": v["year"], "director": "", "stars": "",
                          "score": "", "letterboxd": "", "viewings": [],
                          "slug": slugify(f"{v['title']} {v['year']}")}
        v["film"] = films[key]
        v["rating"] = Score.from_row(v)
        # The score marker at the start of a review ({85}, {85, down from 90}) is shown
        # in the entry's heading, so take it out of the text and keep any note.
        m = SCORE_MARKER.match(v["review"])
        v["note"] = ""
        if m:
            v["review"] = v["review"][m.end():].lstrip()
            v["note"] = (m.group(1) or "").strip()
        films[key]["viewings"].append(v)
    for f in films.values():
        # Current rating: the most recent 100-point score (from a viewing, else the film's
        # own row). Without one, the film only has stars: the film row's (Letterboxd's
        # current rating), else the latest viewing's.
        own = Score.from_row(f)
        scored = [v["rating"] for v in f["viewings"] if v["rating"] and v["rating"].ranked]
        starred = [v["rating"] for v in f["viewings"] if v["rating"]]
        if scored:
            f["rating"] = scored[-1]
        elif own:
            f["rating"] = own
        else:
            f["rating"] = starred[-1] if starred else None
    return list(films.values()), viewings


# ---------------------------------------------------------------- html helpers

ALLOWED_TAGS = re.compile(r"&lt;(/?(?:i|b|em|strong|blockquote))&gt;")


def esc(s):
    return html.escape(s or "", quote=True)


def review_paragraphs(text):
    text = ALLOWED_TAGS.sub(r"<\1>", esc(text.replace("\r\n", "\n")))
    return [p.strip() for p in text.split("\n") if p.strip()]


def paragraphs_html(paras):
    out = "\n".join(f"<p>{p}</p>" for p in paras)
    return out.replace("<p><blockquote>", "<blockquote><p>").replace("</blockquote></p>", "</p></blockquote>")


def balanced(paras):
    joined = "".join(paras)
    return all(joined.count(f"<{t}>") == joined.count(f"</{t}>") for t in ("i", "b", "em", "strong", "blockquote"))


def review_html(text, more_href=None):
    paras = review_paragraphs(text)
    if not paras:
        return '<p class="muted">No review written.</p>'
    plain_len = len(re.sub(r"<[^>]+>", "", "".join(paras)))
    if more_href is None or plain_len <= EXCERPT_OVER:
        return paragraphs_html(paras)
    shown, n = [], 0
    for p in paras:
        shown.append(p)
        n += len(re.sub(r"<[^>]+>", "", p))
        if n >= EXCERPT_TARGET and balanced(shown):
            break
    if len(shown) == len(paras):
        return paragraphs_html(paras)
    return paragraphs_html(shown) + f'\n<p><a class="more" href="{more_href}">Continue reading →</a></p>'


def month_name(ym):
    y, m = ym.split("-")
    return f"{calendar.month_name[int(m)]} {y}"


def short_date(d):
    dt = date.fromisoformat(d)
    return f"{calendar.month_name[dt.month]} {dt.day}"


def nice_date(d):
    dt = date.fromisoformat(d)
    return f"{calendar.month_name[dt.month]} {dt.day}, {dt.year}"


def version(path):
    """A few characters that change when the file does. Added to its address so browsers fetch the
    new one instead of reusing an old copy with new pages."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:8]


STYLE_VERSION = version(PAGES / "style.css")


def page(rel_root, title, body, section="", head=""):
    """The frame around every page. `section` is the menu item to mark as current; `head` is extra lines for <head>."""
    nav = "".join(f'<a href="{rel_root}{folder}/index.html"{" aria-current=\"true\"" if label == section else ""}>{label}</a>'
                  for label, folder in SECTIONS)
    full_title = SITE_NAME if title == SITE_NAME else f"{title} · {SITE_NAME}"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">{head}
<title>{esc(full_title)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{esc(FONTS)}">
<link rel="stylesheet" href="{rel_root}style.css?v={STYLE_VERSION}">
</head>
<body>
<header class="site">
<a class="masthead" href="{rel_root}index.html">{esc(SITE_NAME)}</a>
<nav aria-label="Sections">{nav}</nav>
<form class="search" action="{rel_root}search.html" role="search"><input type="search" name="q" placeholder="Search…" aria-label="Search the site"></form>
</header>
<main>
{body}
</main>
<footer class="site"><a class="masthead" href="{rel_root}index.html">{esc(SITE_NAME)}</a> <span>{esc(SUBTITLE)}</span></footer>
</body>
</html>
"""


def starburst(big, small):
    """The yellow starburst: a big number with a few words under it."""
    points = " ".join(f"{100 + d * math.cos(a):.1f},{100 + d * math.sin(a):.1f}"
                      for i in range(32) for d, a in [(98 if i % 2 == 0 else 76.4, i * math.pi / 16)])
    size = " three" if len(str(big)) > 2 else ""
    return (f'<div class="burst{size}"><svg viewBox="0 0 200 200" aria-hidden="true"><polygon points="{points}"/></svg>'
            f'<p><b>{big}</b> <span>{small}</span></p></div>')


def heading(title, cls="title"):
    """An <h1>, set smaller the longer it is. --w is its longest word, so that always fits the screen."""
    n = len(title)
    size = "xl" if n <= 12 else "l" if n <= 34 else "m" if n <= 60 else "s"
    return f'<h1 class="{cls} {size}" style="--w:{max(map(len, re.split(r"[ -]", title)))}">{esc(title)}</h1>'


def hero(title, meta="", badge=""):
    """The top of a page: title, a line or two under it, and a starburst on the right."""
    return (f'<div class="hero">{heading(title)}' + (f'<div class="meta">{meta}</div>' if meta else "")
            + (f'<div class="badge">{badge}</div>' if badge else "") + "</div>")


def sheet(title, badge, side, body, under_title=""):
    """A film or book page: title across the top, facts in a side column, writing beside them."""
    return (f'<div class="sheet{"" if badge else " no-badge"}"><div class="title">{heading(title, "")}{under_title}</div>'
            + (f'<div class="badge">{badge}</div>' if badge else "")
            + f'<aside>{side}</aside>\n<div class="body">\n{body}\n</div></div>')


def text_block(content, length, drop=False):
    """A review's paragraphs: long ones in two columns, optionally with a big first letter."""
    cls = "text" + (" cols" if length > COLUMNS_OVER else "") + (" drop" if drop and length > COLUMNS_OVER else "")
    return f'<div class="{cls}">\n{content}\n</div>'


def rows(items):
    """A ruled list: (title html, small line html, right-hand html) for each row."""
    return '<ul class="rows">' + "".join(
        f'<li><div>{title}' + (f'<small>{sub}</small>' if sub else "") + f'</div>{right}</li>'
        for title, sub, right in items) + "</ul>"


def write(path, content):
    path = SITE / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def ranked(films):
    """Three groups: films with a 100-point score, best first, with competition ranks
    (ties share a rank); films with only stars (never ranked), most stars first;
    and films with no rating at all."""
    scored = sorted((f for f in films if f["rating"] and f["rating"].ranked),
                    key=lambda f: (-f["rating"].value, f["title"].lower()))
    out, prev, rank = [], None, 0
    for i, f in enumerate(scored, 1):
        if f["rating"].value != prev:
            rank, prev = i, f["rating"].value
        out.append((rank, f))
    stars_only = sorted((f for f in films if f["rating"] and not f["rating"].ranked),
                        key=lambda f: (-float(f["rating"].stars), f["title"].lower()))
    unrated = sorted((f for f in films if not f["rating"]), key=lambda f: f["title"].lower())
    return out, stars_only, unrated


def plain_length(text):
    return len(re.sub(r"</?(?:i|b|em|strong|blockquote|spoiler)>", "", text or ""))


def film_link(f, rel):
    return f'<a href="{rel}films/{f["slug"]}.html">{esc(f["title"])}</a>'


def directors_of(f):
    """A film's directors as a list. Co-directors are separated by commas in films.csv."""
    return [d.strip() for d in f["director"].split(",") if d.strip()]


def director_links(f, rel):
    """`rel` is the path from the current page to the movies/ folder."""
    return ", ".join(f'<a href="{rel}directors/{slugify(d)}.html">{esc(d)}</a>' for d in directors_of(f))


def surname_key(name):
    # fold accents so "Álvarez" sorts with the A's
    name = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    words = name.split()
    if len(words) > 1 and words[-1].lower() in ("brothers", "jr.", "jr", "iii", "ii"):
        words = words[:-1]
    return (words[-1].lower(), name.lower()) if words else ("", "")


# ---------------------------------------------------------------- pages


def newest_first(viewings):
    """Viewings by date, latest first; films seen on the same day stay in title order."""
    return sorted(viewings, key=lambda v: v["date"], reverse=True)


def viewing_tags(v):
    return (' <span class="tag">Rewatch</span>' if v["rewatch"] else "") + \
           (' <span class="tag spoiler">Contains spoilers</span>' if v.get("spoilers") else "")


def build_films(films):
    for f in films:
        entries = []
        lengths = [plain_length(v["review"]) for v in f["viewings"]]
        # Several short reviews sit next to each other; otherwise each gets the full width
        together = len(lengths) > 1 and max(lengths) <= EXCERPT_OVER
        for v in newest_first(f["viewings"]):
            n = 0 if together else plain_length(v["review"])
            entries.append(f"""<article class="entry" id="{v['date']}">
<h2><a href="../journal/{v['date'][:7]}.html">{nice_date(v['date'])}</a>{viewing_tags(v)}<span class="right">{viewing_score(v)}</span></h2>
{text_block(review_html(v['review']), n)}
</article>""")
        body = "\n".join(entries) or '<p class="muted">No journal entries yet.</p>'
        if together:
            body = f'<div class="pair">{body}</div>'
        side = []
        if f["director"]:
            side.append(f"Directed by {director_links(f, '../')}")
        side.append(f'Released in <a href="../years/{f["year"]}.html">{f["year"]}</a>')
        badge = ""
        if not f["rating"]:
            side.append("Not rated")
        elif f["rating"].ranked:
            badge = starburst(f["rating"].value, "out of 100")
        else:
            side.append(f'{f["rating"].html()}<br><small>Letterboxd stars only, not ranked</small>')
        if f["letterboxd"]:
            side.append(f'<a href="{esc(f["letterboxd"])}">Letterboxd</a>')
        write(f"movies/films/{f['slug']}.html",
              page("../../", f"{f['title']} ({f['year']})",
                   sheet(f["title"], badge, "".join(f"<p>{x}</p>" for x in side), body), "Movies"))


def journal_row(anchor, title, meta, score, text):
    """One film or book in a journal: title, date and score on the left, the review beside them.
    One per row, so a month reads straight down the page."""
    return (f'<article class="jrow" id="{anchor}">\n<h2>{title}</h2>\n<p class="facts">{meta}</p>\n'
            f'<p class="mark">{score}</p>\n<div class="text">\n{text}\n</div>\n</article>')


def build_journal(viewings):
    months = defaultdict(list)
    for v in viewings:
        months[v["date"][:7]].append(v)
    keys = sorted(months)
    for i, ym in enumerate(keys):
        entries = []
        for v in newest_first(months[ym]):
            f = v["film"]
            more = f"../films/{f['slug']}.html#{v['date']}"
            entries.append(journal_row(f"{v['date']}-{f['slug']}", film_link(f, "../"),
                                       f"{f['year']}, watched {short_date(v['date'])}{viewing_tags(v)}",
                                       viewing_score(v), review_html(v["review"], more)))
        prev = f'<a href="{keys[i-1]}.html">← {month_name(keys[i-1])}</a>' if i else "<span></span>"
        nxt = f'<a href="{keys[i+1]}.html">{month_name(keys[i+1])} →</a>' if i + 1 < len(keys) else "<span></span>"
        pager = f'<nav class="pager">{prev}{nxt}</nav>'
        count = len(months[ym])
        body = (hero(month_name(ym), '<a href="index.html">Movie journal</a>',
                     starburst(count, "film" if count == 1 else "films"))
                + f"\n{pager}\n" + "\n".join(entries) + f"\n{pager}")
        write(f"movies/journal/{ym}.html",
              page("../../", month_name(ym), body, "Movies"))

    by_year = defaultdict(list)
    for ym in reversed(keys):
        by_year[ym[:4]].append(ym)
    sections = []
    for y, yms in by_year.items():
        items = "".join(f'<li><a href="{ym}.html">{calendar.month_name[int(ym[5:])]}</a> '
                        f'<span class="muted">({len(months[ym])})</span></li>' for ym in yms)
        sections.append(f'<section class="shelf"><h2>{y}</h2>\n<ul class="months">{items}</ul></section>')
    write("movies/journal/index.html",
          page("../../", "Movie journal", hero("Movie journal", "Every viewing, month by month")
               + "\n" + "\n".join(sections), "Movies"))


def rank_table(films, rel, show_year, show_director=True):
    """Scored films (ranked), star-only films and unrated films, each its own list. The first two
    lists sit next to each other on a wide screen; a third goes underneath."""
    scored, stars_only, unrated = ranked(films)

    def table(items, with_rank, label):
        head = (('<th class="rank">No.</th>' if with_rank else "") + "<th>Film</th>"
                + ("<th>Year</th>" if show_year else "") + f'<th class="num">{label}</th>')
        body = []
        for rank, f in items:
            num = f'<td class="rank">{rank}</td>' if with_rank else ""
            who = f"<small>{director_links(f, rel)}</small>" if show_director and f["director"] else ""
            year = f'<td class="year"><a href="{rel}years/{f["year"]}.html">{f["year"]}</a></td>' if show_year else ""
            body.append(f'<tr>{num}<td class="name">{film_link(f, rel)}{who}</td>{year}'
                        f'<td class="num">{f["rating"].html()}</td></tr>')
        return f'<table class="ranking"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'

    parts = []
    if scored:
        parts.append("<h2>Scored out of 100</h2>\n" + table(scored, True, "Score"))
    if stars_only:
        note = "Rated on Letterboxd before I started scoring out of 100."
        if scored:
            note += " These aren't ranked against the scored films."
        parts.append(f'<h2>Star rating only</h2>\n<p class="note">{note}</p>\n'
                     + table([(None, f) for f in stars_only], False, "Stars"))
    if unrated:
        items = "".join(f'<li>{film_link(f, rel)}<small>' + ", ".join(
            x for x in (f["year"] if show_year else "", director_links(f, rel) if show_director else "") if x)
            + "</small></li>" for f in unrated)
        parts.append(f'<h2>Seen, not rated</h2>\n<ul class="unrated">{items}</ul>')
    side_by_side = "".join(f"<section>{p}</section>" for p in parts[:2])
    return (f'<div class="{"split" if len(parts) > 1 else "single"}">{side_by_side}</div>'
            + "".join(f'\n<section class="wide">{p}</section>' for p in parts[2:]))


def build_years(films):
    years = defaultdict(list)
    for f in films:
        years[f["year"]].append(f)
    for y, fs in years.items():
        body = hero(f"Films of {y}", '<a href="index.html">All years</a>', starburst(len(fs), "seen")) + "\n" + rank_table(fs, "../", False)
        write(f"movies/years/{y}.html",
              page("../../", f"Films of {y}", body, "Movies"))
    decades = defaultdict(list)
    for y in sorted(years, reverse=True):
        decades[y[:3] + "0s"].append(y)
    sections = "\n".join(
        f'<section class="shelf"><h2>{d}</h2>\n<ul class="years">' +
        "".join(f'<li><a href="{y}.html">{y}</a> <span class="muted">({len(years[y])})</span></li>' for y in ys) +
        "</ul></section>" for d, ys in decades.items())
    write("movies/years/index.html",
          page("../../", "Films by year", hero("Films by release year") + "\n" + sections, "Movies"))


def group_directors(films):
    by = defaultdict(list)
    for f in films:
        for d in directors_of(f):
            by[d].append(f)
    return by


def build_directors(films):
    by = group_directors(films)
    rows = []
    for order, name in enumerate(sorted(by, key=surname_key), 1):
        fs = by[name]
        scores = [f["rating"].value for f in fs if f["rating"] and f["rating"].ranked]
        exact = f"{sum(scores) / len(scores):.3f}" if scores else ""
        avg = f"{sum(scores) / len(scores):.0f}" if scores else ""
        meta = f"{len(fs)} film{'s' if len(fs) != 1 else ''} seen"
        if avg and len(scores) != len(fs):
            meta += f", {len(scores)} scored"
        body = (hero(name, f'{meta}<br><a href="index.html">All directors</a>', starburst(avg, "average") if avg else "")
                + "\n" + rank_table(fs, "../", True, show_director=False))
        write(f"movies/directors/{slugify(name)}.html",
              page("../../", name, body, "Movies"))
        rows.append(f'<tr data-order="{order}"><td data-sort="{esc(" ".join(surname_key(name)))}">'
                    f'<a href="{slugify(name)}.html">{esc(name)}</a></td>'
                    f'<td class="num">{len(fs)}</td><td class="num" data-sort="{exact}">{avg}</td></tr>')
    body = (hero("Directors", "Averages are of films scored out of 100. Click a column heading to sort by it.",
                 starburst(len(by), "directors")) + "\n"
            '<table class="ranking sortable"><thead><tr>'
            '<th aria-sort="ascending">Director</th>'
            '<th class="num" data-type="number" data-first="desc">Films</th>'
            '<th class="num" data-type="number" data-first="desc">Average</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table>\n'
            '<script src="../../sortable.js"></script>')
    write("movies/directors/index.html",
          page("../../", "Directors", body, "Movies"))


def build_all(films):
    body = (hero("Every film I've seen", "Ranked by my most recent score", starburst(len(films), "films"))
            + "\n" + rank_table(films, "", True))
    write("movies/all.html", page("../", "Every film", body, "Movies"))


def watched_rows(viewings, rel, n):
    """The latest viewings as a ruled list. `rel` is the path to the movies/ folder."""
    return rows((film_link(v["film"], rel), f'{v["film"]["year"]}, watched {short_date(v["date"])}',
                 f'<span class="right">{v["rating"].html() if v["rating"] else ""}</span>')
                for v in newest_first(viewings)[:n])


def section_links(items):
    return f'<ul class="sections{" three" if len(items) % 3 == 0 else ""}">' + "".join(
        f'<li><a href="{href}">{label}</a><small>{note}</small></li>' for href, label, note in items) + "</ul>"


def build_movies_home(films, viewings):
    links = section_links([
        ("journal/index.html", "Journal", "Every viewing, month by month, with what I thought"),
        ("years/index.html", "By release year", "Each year's films, ranked"),
        ("directors/index.html", "Directors", "Everyone whose films I've seen, with my average score"),
        ("all.html", "Everything, ranked", f"All {len(films)} films I've seen")])
    body = (hero("Movies", "", starburst(len(films), "films"))
            + f'\n{links}\n<section class="two even"><h2>Recently watched</h2>\n{watched_rows(viewings, "", 12)}</section>')
    write("movies/index.html", page("../", "Movies", body, "Movies"))


def lead_story(viewings, reads):
    """The home page's cover story: the latest film or book review, skipping viewings with only a
    score and anything marked as containing spoilers."""
    film = next((v for v in newest_first(viewings) if v["review"].strip() and not v.get("spoilers")), None)
    book = max((r for r in reads if r["finished"] and r["review"] and not r["spoilers"]),
               key=lambda r: r["finished"], default=None)
    if book and (not film or book["finished"] > film["date"]):
        b = book["book"]
        title, href, day = b["title"], f"books/titles/{b['slug']}.html", book["finished"]
        src = books.cover_src(b, sys.modules[__name__], "books/")
        badge = f'<img class="cover" src="{src}" alt="">' if src else ""
        extra = books.stars_html(book["rating"], None) if book["rating"] is not None else ""
        text = books.text_html(book["review"], sys.modules[__name__], href)
    elif film:
        f = film["film"]
        title, href, day = f["title"], f"movies/films/{f['slug']}.html", film["date"]
        ranked_score = film["rating"] and film["rating"].ranked
        badge = starburst(film["rating"].value, "out of 100") if ranked_score else ""
        extra = film["rating"].html() if film["rating"] and not ranked_score else ""
        text = review_html(film["review"], href)
    else:
        return ""
    title_html = heading(title).replace(esc(title) + "</h1>", f'<a href="{href}">{esc(title)}</a></h1>') \
        .replace("<h1", "<h2").replace("</h1>", "</h2>")
    return (f'<article class="hero lead">{title_html}<div class="meta"><strong>Latest review, {nice_date(day)}</strong>{extra}</div>'
            + (f'<div class="badge">{badge}</div>' if badge else "") + f'<div class="text">\n{text}\n</div></article>')


def build_home(films, viewings, reads, plays):
    h = sys.modules[__name__]
    now, done = books.reading_now(reads, "books/", h), books.finished_rows(reads, "books/", h, 4)
    body = (f'<h1 class="tagline">{esc(SUBTITLE)}</h1>\n{lead_story(viewings, reads)}\n'
            f'<div class="split even"><section><h2>Recently watched</h2>\n{watched_rows(viewings, "movies/", 12)}'
            f'<p class="all"><a href="movies/all.html">All {len(films)} films</a></p></section>\n<section>'
            + (f"<h2>Reading now</h2>\n{now}\n" if now else "") + f"<h2>Recently finished</h2>\n{done}"
            '<p class="all"><a href="books/all.html">All books</a></p></section></div>\n'
            f'<section class="even wide"><h2>Recently played</h2>\n{boardgames.lately(plays, "boardgames/", h)}'
            f'<p class="all"><a href="boardgames/index.html">All board games</a></p></section>\n{boardgames.CREDIT}')
    write("index.html", page("", SITE_NAME, body))


def build_search(films, viewings, book_index):
    """search.html + search-index.js: every film and every review, searched in the browser."""
    def plain(text):
        return " ".join(re.sub(r"<[^>]+>", "", p) for p in review_paragraphs(text)).replace("&amp;", "&") \
            .replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&#x27;", "'")
    index = {
        "films": [[f["title"], f["year"], f["director"], f["slug"],
                   f["rating"].value if f["rating"] and f["rating"].ranked else "",
                   star_text(f["rating"].stars) if f["rating"] and not f["rating"].ranked else ""]
                  for f in films],
        "entries": [[v["film"]["slug"], v["date"], plain(v["review"])] for v in viewings if v["review"].strip()],
        "directors": [[name, slugify(name), len(fs)] for name, fs in group_directors(films).items()],
        **book_index,
    }
    write("search-index.js", "window.SEARCH_INDEX = " + json.dumps(index, ensure_ascii=False, separators=(",", ":")) + ";\n")
    shutil.copy(Path(__file__).parent / "search.js", SITE / "search.js")
    shutil.copy(Path(__file__).parent / "sortable.js", SITE / "sortable.js")
    body = hero("Search") + """
<p><input id="q" type="search" class="big" placeholder="A film, a book, a game, a director…" aria-label="Search"></p>
<div id="results"></div>
<script src="search-index.js"></script>
<script src="search.js"></script>"""
    write("search.html", page("", "Search", body))


def copy_pages():
    """The hand-written pages: each file is a <title> line, any <meta> lines, then the page's own content."""
    shutil.copytree(PAGES, SITE)
    labels = {folder: label for label, folder in SECTIONS}
    for path in sorted(SITE.rglob("*.html")):
        text = path.read_text(encoding="utf-8")
        m = re.match(r"\s*<title>(.*?)</title>\s*((?:<meta [^>]*>\s*)*)", text)
        if not m:
            raise SystemExit(f"pages/{path.relative_to(SITE).as_posix()} should start with a <title>…</title> line")
        parts = path.relative_to(SITE).parts
        # Scripts and styles kept beside the page get a version in their address, like style.css
        body = re.sub(r'((?:src|href)=")([\w-]+\.(?:js|css))(?=")',
                      lambda f: f"{f[1]}{f[2]}?v={version(path.parent / f[2])}", text[m.end():].rstrip())
        path.write_text(page("../" * (len(parts) - 1), html.unescape(m.group(1)), body, labels.get(parts[0], ""),
                             "".join("\n" + line for line in m.group(2).split("\n") if line)), encoding="utf-8")


def main():
    films, viewings = load()
    # Start from a clean site/: your hand-written pages, then everything generated on top
    shutil.rmtree(SITE, ignore_errors=True)
    copy_pages()
    build_films(films)
    build_journal(viewings)
    build_years(films)
    build_directors(films)
    build_all(films)
    build_movies_home(films, viewings)
    book_index, book_summary, reads = books.build(sys.modules[__name__])
    game_index, game_summary, plays = boardgames.build(sys.modules[__name__])
    build_home(films, viewings, reads, plays)
    build_search(films, viewings, {**book_index, **game_index})
    scored = sum(1 for f in films if f["rating"] and f["rating"].ranked)
    stars = sum(1 for f in films if f["rating"] and not f["rating"].ranked)
    print(f"Built {len(films)} film pages, {len({v['date'][:7] for v in viewings})} journal months, "
          f"{len({f['year'] for f in films})} year pages into {SITE}")
    print(f"{scored} films scored out of 100 (ranked), {stars} with stars only, "
          f"{len(films) - scored - stars} unrated.")
    print(book_summary)
    print(game_summary)


if __name__ == "__main__":
    main()
