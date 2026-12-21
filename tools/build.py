"""Build the site from data/*.csv into site/.

Usage:  py tools/build.py

site/ is rebuilt from scratch every time, so never edit files there.
Hand-written pages (home page, style.css, tv/, games/, writing/) live in pages/
and are copied into site/ first; the movie pages (from data/*.csv) and the book
pages (from data/books/*.txt, see books.py) are generated after.
"""
import calendar
import csv
import html
import json
import re
import shutil
import sys
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # books.py sits beside this file
import books  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SITE = ROOT / "site"
PAGES = ROOT / "pages"
SITE_NAME = "My Musings"          # change this to your site's name
EXCERPT_OVER = 1200               # reviews longer than this get an excerpt on month pages
EXCERPT_TARGET = 600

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


def nice_date(d):
    dt = date.fromisoformat(d)
    return f"{calendar.month_name[dt.month]} {dt.day}, {dt.year}"


def page(rel_root, title, body, crumbs=()):
    nav = " / ".join([f'<a href="{rel_root}index.html">Home</a>'] +
                     [f'<a href="{rel_root}{href}">{esc(label)}</a>' for label, href in crumbs])
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · {esc(SITE_NAME)}</title>
<link rel="stylesheet" href="{rel_root}style.css">
</head>
<body>
<header class="site"><nav>{nav}</nav>
<form class="search" action="{rel_root}search.html" role="search"><input type="search" name="q" placeholder="Search…" aria-label="Search the site"></form></header>
<main>
{body}
</main>
<footer class="site"><a href="{rel_root}index.html">{esc(SITE_NAME)}</a></footer>
</body>
</html>
"""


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


def build_films(films):
    for f in films:
        rows = []
        for v in newest_first(f["viewings"]):
            rw = (' <span class="tag">rewatch</span>' if v["rewatch"] else "") + \
                 (' <span class="tag spoiler">contains spoilers</span>' if v.get("spoilers") else "")
            score = viewing_score(v)
            rows.append(f"""<article class="entry" id="{v['date']}">
<h3><a href="../journal/{v['date'][:7]}.html">{nice_date(v['date'])}</a>{rw} · {score}</h3>
{review_html(v['review'])}
</article>""")
        entries = "\n".join(rows) or '<p class="muted">No journal entries yet.</p>'
        director = f"Directed by {director_links(f, '../')}" if f["director"] else ""
        if not f["rating"]:
            current = '<span class="muted">unrated</span>'
        elif f["rating"].ranked:
            current = f["rating"].html()
        else:
            current = f'{f["rating"].html()} <span class="muted">(Letterboxd stars only, not ranked)</span>'
        lb = f' · <a href="{esc(f["letterboxd"])}">Letterboxd</a>' if f["letterboxd"] else ""
        body = f"""<h1>{esc(f['title'])} <span class="year">(<a href="../years/{f['year']}.html">{f['year']}</a>)</span></h1>
<p class="meta">{director}</p>
<p class="meta">Current rating: {current}{lb}</p>
<h2>Journal entries</h2>
{entries}"""
        write(f"movies/films/{f['slug']}.html",
              page("../../", f"{f['title']} ({f['year']})", body,
                   [("Movies", "movies/index.html"), (f["year"], f"movies/years/{f['year']}.html")]))


def build_journal(viewings):
    months = defaultdict(list)
    for v in viewings:
        months[v["date"][:7]].append(v)
    keys = sorted(months)
    for i, ym in enumerate(keys):
        entries = []
        for v in newest_first(months[ym]):
            f = v["film"]
            rw = (' <span class="tag">rewatch</span>' if v["rewatch"] else "") + \
                 (' <span class="tag spoiler">contains spoilers</span>' if v.get("spoilers") else "")
            score = viewing_score(v)
            more =f"../films/{f['slug']}.html#{v['date']}"
            entries.append(f"""<article class="entry" id="{v['date']}-{f['slug']}">
<p class="date">{nice_date(v['date'])}</p>
<h3>{film_link(f, '../')} <span class="year">({f['year']})</span>{rw} · {score}</h3>
{review_html(v['review'], more)}
</article>""")
        prev = f'<a href="{keys[i-1]}.html">← {month_name(keys[i-1])}</a>' if i else "<span></span>"
        nxt = f'<a href="{keys[i+1]}.html">{month_name(keys[i+1])} →</a>' if i + 1 < len(keys) else "<span></span>"
        pager = f'<nav class="pager">{prev}{nxt}</nav>'
        body = (f"<h1>{month_name(ym)}</h1>\n<p class=\"meta\">{len(months[ym])} "
                f"film{'s' if len(months[ym]) != 1 else ''} watched</p>\n{pager}\n"
                + "\n".join(entries) + f"\n{pager}")
        write(f"movies/journal/{ym}.html",
              page("../../", month_name(ym), body,
                   [("Movies", "movies/index.html"), ("Journal", "movies/journal/index.html")]))

    by_year = defaultdict(list)
    for ym in reversed(keys):
        by_year[ym[:4]].append(ym)
    sections = []
    for y, yms in by_year.items():
        items = "".join(f'<li><a href="{ym}.html">{calendar.month_name[int(ym[5:])]}</a> '
                        f'<span class="muted">({len(months[ym])})</span></li>' for ym in yms)
        sections.append(f"<h2>{y}</h2>\n<ul class=\"months\">{items}</ul>")
    write("movies/journal/index.html",
          page("../../", "Movie journal", "<h1>Movie journal</h1>\n" + "\n".join(sections),
               [("Movies", "movies/index.html")]))


def rank_table(films, rel, show_year, show_director=True):
    scored, stars_only, unrated = ranked(films)

    def table(rows, with_rank, label):
        head = (("<th>#</th>" if with_rank else "") + "<th>Film</th>" + ("<th>Year</th>" if show_year else "")
                + ("<th>Director</th>" if show_director else "") + f"<th>{label}</th>")
        body = []
        for rank, f in rows:
            year = f'<td><a href="{rel}years/{f["year"]}.html">{f["year"]}</a></td>' if show_year else ""
            num = f'<td class="rank">{rank}</td>' if with_rank else ""
            director = f'<td>{director_links(f, rel)}</td>' if show_director else ""
            body.append(f'<tr>{num}<td>{film_link(f, rel)}</td>{year}'
                        f'{director}<td class="num">{f["rating"].html()}</td></tr>')
        return f'<table class="ranking"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'

    out = table(scored, True, "Score") if scored else '<p class="muted">Nothing scored out of 100 yet.</p>'
    if stars_only:
        out += ('\n<h2>Star rating only</h2>\n<p class="note">Rated on Letterboxd before I started '
                'scoring out of 100. These aren\'t ranked against the films above.</p>\n'
                + table([(None, f) for f in stars_only], False, "Stars"))
    if unrated:
        items = "".join(f"<li>{film_link(f, rel)}" + (f' <span class="muted">({f["year"]})</span>' if show_year else "")
                        + (f' · {director_links(f, rel)}' if f["director"] and show_director else "")
                        + "</li>" for f in unrated)
        out += f'\n<h2>Seen, not rated</h2>\n<ul class="unrated">{items}</ul>'
    return out


def build_years(films):
    years = defaultdict(list)
    for f in films:
        years[f["year"]].append(f)
    for y, fs in years.items():
        body = f"<h1>Films of {y}</h1>\n<p class=\"meta\">{len(fs)} seen</p>\n{rank_table(fs, '../', False)}"
        write(f"movies/years/{y}.html",
              page("../../", f"Films of {y}", body,
                   [("Movies", "movies/index.html"), ("Years", "movies/years/index.html")]))
    decades = defaultdict(list)
    for y in sorted(years, reverse=True):
        decades[y[:3] + "0s"].append(y)
    sections = "\n".join(
        f"<h2>{d}</h2>\n<ul class=\"years\">" +
        "".join(f'<li><a href="{y}.html">{y}</a> <span class="muted">({len(years[y])})</span></li>' for y in ys) +
        "</ul>" for d, ys in decades.items())
    write("movies/years/index.html",
          page("../../", "Films by year", "<h1>Films by release year</h1>\n" + sections,
               [("Movies", "movies/index.html")]))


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
        scored_note = f" of {len(scores)} scored" if scores and len(scores) != len(fs) else ""
        body = (f"<h1>{esc(name)}</h1>\n<p class=\"meta\">{len(fs)} film{'s' if len(fs) != 1 else ''} seen"
                + (f" · average score {avg}{scored_note}" if avg else "") + "</p>\n"
                + rank_table(fs, "../", True, show_director=False))
        write(f"movies/directors/{slugify(name)}.html",
              page("../../", name, body,
                   [("Movies", "movies/index.html"), ("Directors", "movies/directors/index.html")]))
        rows.append(f'<tr data-order="{order}"><td data-sort="{esc(" ".join(surname_key(name)))}">'
                    f'<a href="{slugify(name)}.html">{esc(name)}</a></td>'
                    f'<td class="num">{len(fs)}</td><td class="num" data-sort="{exact}">{avg}</td></tr>')
    body = (f"<h1>Directors</h1>\n<p class=\"meta\">{len(by)} directors. Average is of films scored "
            "out of 100. Click a column heading to sort by it.</p>\n"
            '<table class="ranking sortable"><thead><tr>'
            '<th aria-sort="ascending">Director</th>'
            '<th class="num" data-type="number" data-first="desc">Films</th>'
            '<th class="num" data-type="number" data-first="desc">Average</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table>\n'
            '<script src="../../sortable.js"></script>')
    write("movies/directors/index.html",
          page("../../", "Directors", body, [("Movies", "movies/index.html")]))


def build_all(films):
    body = (f"<h1>Every film I've seen</h1>\n<p class=\"meta\">{len(films)} films, ranked by my most recent score</p>\n"
            f"{rank_table(films, '', True)}")
    write("movies/all.html", page("../", "Every film", body, [("Movies", "movies/index.html")]))


def build_movies_home(films, viewings):
    recent = []
    for v in reversed(viewings[-10:]):
        score = v["rating"].html() if v["rating"] else ""
        recent.append(f'<li><span class="muted">{nice_date(v["date"])}</span> — '
                      f'{film_link(v["film"], "")} ({v["film"]["year"]}) {score}</li>')
    body = f"""<h1>Movies</h1>
<ul class="sections">
<li><a href="journal/index.html">Journal</a> — every viewing, month by month, with what I thought</li>
<li><a href="years/index.html">By release year</a> — each year's films, ranked</li>
<li><a href="directors/index.html">Directors</a> — everyone whose films I've seen, with my average score</li>
<li><a href="all.html">Everything, ranked</a> — all {len(films)} films I've seen</li>
</ul>
<h2>Recently watched</h2>
<ul class="recent">{''.join(recent)}</ul>"""
    write("movies/index.html", page("../", "Movies", body))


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
    body = """<h1>Search</h1>
<p><input id="q" type="search" class="big" placeholder="A film, a book, a director, an author…" aria-label="Search"></p>
<div id="results"></div>
<script src="search-index.js"></script>
<script src="search.js"></script>"""
    write("search.html", page("", "Search", body))


def main():
    films, viewings = load()
    # Start from a clean site/: your hand-written pages, then everything generated on top
    shutil.rmtree(SITE, ignore_errors=True)
    shutil.copytree(PAGES, SITE)
    build_films(films)
    build_journal(viewings)
    build_years(films)
    build_directors(films)
    build_all(films)
    build_movies_home(films, viewings)
    book_index, book_summary = books.build(sys.modules[__name__])
    build_search(films, viewings, book_index)
    scored = sum(1 for f in films if f["rating"] and f["rating"].ranked)
    stars = sum(1 for f in films if f["rating"] and not f["rating"].ranked)
    print(f"Built {len(films)} film pages, {len({v['date'][:7] for v in viewings})} journal months, "
          f"{len({f['year'] for f in films})} year pages into {SITE}")
    print(f"{scored} films scored out of 100 (ranked), {stars} with stars only, "
          f"{len(films) - scored - stars} unrated.")
    print(book_summary)


if __name__ == "__main__":
    main()
