"""The Board games pages, from data/boardgames/. Called by build.py; `h` is the build module.

plays.csv and games.csv come from a BG Stats export (see import_bgstats.py). top_ten.txt is one game
id per line, best first. covers/<id>.jpg or .png are the box covers.

Ratings are whole numbers out of 10, never converted. Starbursts here hold a count of plays or games.
A game's review is a log of dated entries, newest first, the way they're written on BoardGameGeek:
    August 2022 | 10 plays | 9/10 | What I thought...
"""
import csv
import re
import shutil
from collections import Counter, defaultdict

SECTION = "Board games"
SHORT_NOTE = 40          # a note with no line this long (scores, setup lists) shows on the game's page, not in the journal
BIG = "font-size:clamp(36px,4.4vw,50px)"
MONTHS = "January February March April May June July August September October November December".split()
ENTRY = re.compile(rf"(?:^[ \t]*|(?<=[^\s\d/]))((?:{'|'.join(MONTHS)})(?: \d{{1,2}},)? \d{{4}}|\d{{1,2}}/\d{{1,2}}/\d{{2,4}})[ \t]*\|", re.M)
RATING = re.compile(r"(?:Rating: )?(\d+(?:\.\d+)?)(?:/10)?$")


def plural(n, w):
    return f"{n:,} {w}{'' if n == 1 else 's'}"


def parse_date(s):
    """'August 2022' -> ('2022-08', 'August 2022'); '8/23/20' -> ('2020-08-23', 'August 23, 2020')"""
    if "/" in s:
        m, d, y = (int(x) for x in s.split("/"))
        y += 2000 if y < 100 else 0
        return f"{y}-{m:02}-{d:02}", f"{MONTHS[m - 1]} {d}, {y}"
    m, *d, y = s.replace(",", "").split()
    return f"{y}-{MONTHS.index(m) + 1:02}" + (f"-{int(d[0]):02}" if d else ""), s


def parse_review(text):
    """The dated entries of a review, newest first. Anything before the first date (lists of
    expansions, condition notes) isn't shown."""
    heads, out = list(ENTRY.finditer(text)), []
    for i, m in enumerate(heads):
        date, label = parse_date(m.group(1))
        parts = [p.strip() for p in text[m.end():heads[i + 1].start() if i + 1 < len(heads) else None].split("|")]
        plays = rating = ""
        if len(parts) > 1 and re.match(r"\d+ plays?\b", parts[0]):
            plays = parts.pop(0)
        r = RATING.match(parts[0]) if len(parts) > 1 else None
        if r:
            rating = r.group(1)
            parts.pop(0)
        body = " | ".join(parts).strip()
        r = re.match(r"Updated (?:rating )?to (?:a )?(\d+)", body)
        if r and not rating:
            rating = r.group(1)
        if body or rating:
            out.append({"date": date, "label": label, "plays": plays, "rating": rating, "text": body, "note": "",
                        "anchor": date + (f"-{n + 1}" if (n := sum(e["date"] == date for e in out)) else "")})
    out.sort(key=lambda e: e["date"], reverse=True)
    last = ""
    for e in reversed(out):   # oldest to newest, noting when the rating moved
        if e["rating"]:
            if last and float(last) != float(e["rating"]):
                e["note"] = f"{'up' if float(e['rating']) > float(last) else 'down'} from {last}"
            last = e["rating"]
    return out


def load(h):
    folder = h.DATA / "boardgames"

    def read(name):
        with open(folder / name, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    covers = {p.stem: p.name for p in (folder / "covers").glob("*.*")} if (folder / "covers").is_dir() else {}
    games, slugs = {}, set()
    for g in read("games.csv"):
        slug = h.slugify(g["title"]) or f"game-{g['id']}"
        for extra in (g["year"], g["id"]):
            if slug in slugs:
                slug = f"{slug}-{extra}"
        slugs.add(slug)
        g.update(slug=slug, plays=[], entries=parse_review(g["review"]), cover=covers.get(g["id"], ""),
                 people=[d.strip() for d in g["designers"].split(",") if d.strip() and d.strip() != "(Uncredited)"])
        games[g["id"]] = g
    plays = sorted(read("plays.csv"), key=lambda p: p["date"])
    for p in plays:
        p["g"] = games[p["id"]]
        p["players"] = int(p["players"])
        p["g"]["plays"].append(p)
        same = sum(1 for q in p["g"]["plays"] if q["date"] == p["date"])   # several plays in one day
        p["anchor"] = f'play-{p["date"]}' + (f"-{same}" if same > 1 else "")
    top = [games[x] for x in (folder / "top_ten.txt").read_text(encoding="utf-8").split()]
    return list(games.values()), plays, top


# ---------------------------------------------------------------- pieces


def link(g, rel, h):
    return f'<a href="{rel}games/{g["slug"]}.html">{h.esc(g["title"])}</a>'


def score(rating, note=""):
    if not rating:
        return ""
    return f'<span class="score">{rating}</span>' + (f' <span class="muted">({note})</span>' if note else "")


def right(x):
    return f'<span class="right">{x}</span>' if x else ""


def played(g):
    return plural(len(g["plays"]), "play") if g["plays"] else "No logged plays"


def by_title(g):
    return re.sub(r"^(the|a|an) ", "", g["title"].lower())


def cover_grid(items, rel, h):
    """Box covers standing on a common baseline: (game, small line) for each."""
    out = []
    for g, small in items:
        img = (f'<img src="{rel}covers/{g["cover"]}" alt="" loading="lazy">' if g["cover"]
               else '<span class="nocover" aria-hidden="true"></span>')
        out.append(f'<li><div class="box">{img}</div>{link(g, rel, h)}<small>{small}</small></li>')
    return f'<ul class="boxes">{"".join(out)}</ul>'


def day_list(plays):
    days = sorted({int(p["date"][8:10]) for p in plays})
    return ", ".join(map(str, days[:-1])) + (" and " if len(days) > 1 else "") + str(days[-1])


def text(s, h):
    return h.paragraphs_html(h.review_paragraphs(s))


def one_line(s):
    return " ".join(s.split())


def has_story(p):
    return any(len(line.strip()) >= SHORT_NOTE for line in p["note"].splitlines())


def note_html(s, h):
    """A play note. Runs of short lines (scores, setup) stay together as one block."""
    blocks, short = [], []
    for line in [x.strip() for x in s.splitlines() if x.strip()] + [None]:
        if line is not None and len(line) < SHORT_NOTE:
            short.append(line)
            continue
        if short:
            blocks.append("<p>" + "<br>".join(h.esc(x) for x in short) + "</p>")
            short = []
        if line:
            blocks.append(text(line, h))
    return "".join(blocks)


def page(path, title, body, h):
    h.write(f"boardgames/{path}", h.page("../" * (path.count("/") + 1), title, body + "\n" + CREDIT, SECTION))


CREDIT = '<p class="credit">Game data and box covers from <a href="https://boardgamegeek.com">BoardGameGeek</a></p>'


# ---------------------------------------------------------------- pages


def build_games(games, top, h):
    for g in games:
        out = []
        for e in g["entries"]:
            tag = f' <span class="tag">{h.esc(e["plays"])}</span>' if e["plays"] else ""
            body = h.text_block(text(e["text"], h), h.plain_length(e["text"])) if e["text"] else ""
            out.append(f'<article class="entry" id="{e["anchor"]}">\n<h2>{e["label"]}{tag}{right(score(e["rating"], e["note"]))}</h2>\n{body}\n</article>')
        log = []
        for p in reversed(g["plays"]):
            facts = "Solo" if p["players"] == 1 else f'{p["players"]} players'
            facts += f', {p["minutes"]} minutes' if p["minutes"] else ""
            facts += ' <span class="tag">First play</span>' if p["new"] else ""
            note = f'<div class="playnote">{note_html(p["note"], h)}</div>' if p["note"] else ""
            log.append(f'<li id="{p["anchor"]}"><div>{h.nice_date(p["date"])}<small>{facts}</small>{note}</div>{right("Won" if p["won"] else "")}</li>')
        if log:
            wordy = any(len(p["note"]) > 200 for p in g["plays"])
            out.append(f'<section class="{"wide" if g["entries"] else "first"}"><h2>Every play</h2>\n'
                       f'<div class="{"" if wordy else "two"}"><ul class="rows">{"".join(log)}</ul></div></section>')
        side = []
        if g["rating"]:
            side.append(f'<span class="score big">{g["rating"]}</span> <span class="muted">out of 10</span>')
        if g["people"]:
            side.append("Designed by " + ", ".join(f'<a href="../designers/{h.slugify(d) or "x"}.html">{h.esc(d)}</a>' for d in g["people"]))
        if g["year"] and int(g["year"]) > 1900:
            side.append(f'Published in {g["year"]}')
        won = sum(1 for p in g["plays"] if p["won"])
        if won:
            side.append(f'Won {won} of {len(g["plays"])}')
        if g["owned"]:
            side.append('On <a href="../shelf.html">my shelf</a>')
        if g in top:
            side.append(f"Number {top.index(g) + 1} in my top ten")
        side.append(f'<a href="https://boardgamegeek.com/boardgame/{g["id"]}">BoardGameGeek</a>')
        cover = f'<img class="cover" src="../covers/{g["cover"]}" alt="">' if g["cover"] else ""
        n = len(g["plays"])
        page(f'games/{g["slug"]}.html', g["title"],
             h.sheet(g["title"], h.starburst(n, "play" if n == 1 else "plays") if n else "",
                     cover + "".join(f"<p>{x}</p>" for x in side),
                     "\n".join(out) or '<p class="muted">Nothing written or logged yet.</p>'), h)


def build_journal(games, plays, h):
    months, written = defaultdict(list), defaultdict(list)
    for p in plays:
        months[p["date"][:7]].append(p)
    for g in games:
        for e in g["entries"]:
            if e["text"]:
                written[e["date"][:7]].append((g, e))
    keys = sorted(set(months) | set(written))
    for i, ym in enumerate(keys):
        ps, mon = months[ym], h.month_name(ym).split()[0]
        by = defaultdict(list)
        for p in ps:
            by[p["id"]].append(p)
        new = {k for k, x in by.items() if any(p["new"] for p in x)}
        reviews, done = [], set()
        for g, e in sorted(written[ym], key=lambda x: (-len(x[1]["date"]), x[1]["date"], -float(x[1]["rating"] or 0), by_title(x[0])), reverse=False):
            facts = ", ".join(x for x in (g["year"] if g["year"] and int(g["year"]) > 1900 else "",
                                          f'{h.esc(e["plays"])} when I wrote this' if e["plays"] else "") if x)
            if g["id"] in by:
                facts += f'<br>Played {mon} {day_list(by[g["id"]])}'
            done.add(g["id"])
            reviews.append(h.journal_row(f'{e["anchor"]}-{g["slug"]}', link(g, "../", h), facts, score(e["rating"], e["note"]),
                                         h.review_html(e["text"], f'../games/{g["slug"]}.html#{e["anchor"]}')))
        notes = []
        for p in reversed(ps):
            if has_story(p):
                g = p["g"]
                facts = f'{h.short_date(p["date"])}, ' + ("solo" if p["players"] == 1 else f'{p["players"]} players') + (", won" if p["won"] else "")
                facts += ' <span class="tag">New to me</span>' if p["new"] else ""
                notes.append(h.journal_row(f'play-{p["date"]}-{g["slug"]}-{len(notes)}', link(g, "../", h), facts, "",
                                           note_html(p["note"], h) if len(p["note"]) <= 1200 else
                                           h.review_html(p["note"], f'../games/{g["slug"]}.html#{p["anchor"]}')))
        # Every game played but not written about above, plus plays the notes don't cover
        noted = Counter(p["id"] for p in ps if has_story(p))
        rest = []
        for k, x in sorted(by.items(), key=lambda kv: (-len(kv[1]), by_title(kv[1][0]["g"]))):
            if k in done or noted[k] == len(x):
                continue
            won = sum(1 for p in x if p["won"])
            short = "; ".join(dict.fromkeys(one_line(p["note"]).rstrip(".") for p in x if p["note"] and len(one_line(p["note"])) < SHORT_NOTE))
            rest.append((link(x[0]["g"], "../", h) + (' <span class="tag">New to me</span>' if k in new else ""),
                         f"{mon} {day_list(x)}" + (f". Won {won}" if won else "") + (f". {h.esc(short)}" if short else ""),
                         right(plural(len(x), "play"))))
        prev = f'<a href="{keys[i-1]}.html">← {h.month_name(keys[i-1])}</a>' if i else "<span></span>"
        nxt = f'<a href="{keys[i+1]}.html">{h.month_name(keys[i+1])} →</a>' if i + 1 < len(keys) else "<span></span>"
        pager = f'<nav class="pager">{prev}{nxt}</nav>'
        meta = '<a href="index.html">Play journal</a>'
        if ps:
            meta += f'<br>{plural(len(by), "game")}' + (f", {len(new)} new to me" if new else "")
        body = h.hero(h.month_name(ym), meta, h.starburst(len(ps), "play" if len(ps) == 1 else "plays") if ps else "") + f"\n{pager}\n" + "\n".join(reviews)
        if notes:
            body += '\n<section class="wide lined"><h2>Notes from the table</h2>\n' + "\n".join(notes) + "</section>"
        if rest:
            body += f'\n<section class="wide"><h2>{"Also played" if reviews or notes else "Played"}</h2>\n<div class="two">{h.rows(rest)}</div></section>'
        page(f"journal/{ym}.html", h.month_name(ym), body + f"\n{pager}", h)
    years = defaultdict(list)
    for ym in reversed(keys):
        years[ym[:4]].append(ym)
    shelves = "".join(
        f'<section class="shelf"><h2>{y} <small>{plural(sum(len(months[m]) for m in yms), "play")}</small></h2>\n<ul class="months">'
        + "".join(f'<li><a href="{m}.html">{h.month_name(m).split()[0]}</a> <span class="muted">({len(months[m])})</span></li>' for m in yms)
        + "</ul></section>" for y, yms in years.items())
    page("journal/index.html", "Play journal", h.hero("Play journal", "Every play since January 2020, month by month") + "\n" + shelves, h)
    return keys


def build_lists(games, h):
    rated = [g for g in games if g["rating"]]
    tiers = defaultdict(list)
    for g in rated:
        tiers[float(g["rating"])].append(g)
    shelves = "\n".join(
        f'<section class="shelf"><h2><span class="score big">{t:g}</span> <small>{plural(len(gs), "game")}</small></h2>\n<ul class="tier">'
        + "".join(f'<li>{link(g, "", h)} <small class="muted">{played(g)}</small></li>' for g in sorted(gs, key=by_title)) + "</ul></section>"
        for t, gs in sorted(tiers.items(), reverse=True))
    page("rated.html", "Every game, rated",
         h.hero("Every game, rated", 'Grouped by my most recent rating.<br><a href="table.html">Every game in a table</a> you can sort.',
                h.starburst(len(rated), "games")) + "\n" + shelves, h)

    many = sorted((g for g in games if len(g["plays"]) >= 10), key=lambda g: (-len(g["plays"]), by_title(g)))
    page("most-played.html", "Most played",
         h.hero("Most played", "Every game I've played ten times or more", h.starburst(len(many), "games"))
         + '\n<div class="two">' + h.rows((link(g, "", h), f'{g["rating"]} out of 10' if g["rating"] else "", right(plural(len(g["plays"]), "play"))) for g in many) + "</div>", h)

    own = sorted((g for g in games if g["owned"]), key=by_title)
    page("shelf.html", "My shelf",
         h.hero("My shelf", "Every game I own, with how often I've played it", h.starburst(len(own), "games"))
         + "\n" + cover_grid([(g, played(g)) for g in own], "", h), h)

    rows = []
    for i, g in enumerate(sorted(games, key=lambda g: (-len(g["plays"]), by_title(g)))):
        last = g["plays"][-1]["date"] if g["plays"] else ""
        rows.append(f'<tr data-order="{i}"><td data-sort="{h.esc(by_title(g))}">{link(g, "", h)}</td>'
                    f'<td class="num">{len(g["plays"]) or ""}</td><td class="num" data-sort="{last.replace("-", "")}">{h.nice_date(last) if last else ""}</td>'
                    f'<td class="num">{g["year"] if g["year"] and int(g["year"]) > 1900 else ""}</td>'
                    f'<td class="num" data-sort="{g["rating"]}">{score(g["rating"])}</td></tr>')
    page("table.html", "Every game, in a table",
         h.hero("Every game, in a table", "Click a column heading to sort by it.") + "\n"
         '<div class="scroll"><table class="ranking sortable"><thead><tr><th>Game</th>'
         '<th class="num" data-type="number" data-first="desc" aria-sort="descending">Plays</th>'
         '<th class="num" data-type="number" data-first="desc">Last played</th><th class="num" data-type="number">Published</th>'
         f'<th class="num" data-type="number" data-first="desc">Rating</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>\n'
         '<script src="../sortable.js"></script>', h)


def group_designers(games):
    people = defaultdict(list)
    for g in games:
        for d in g["people"]:
            people[d].append(g)
    return people


def build_designers(games, h):
    pages = defaultdict(list)   # two spellings of a name can share a page
    for d, gs in group_designers(games).items():
        pages[h.slugify(d) or "x"].append((d, gs))
    rows = []
    for slug, group in pages.items():
        name, gs = group[0][0], sorted({g["id"]: g for _, x in group for g in x}.values(), key=lambda g: (-len(g["plays"]), by_title(g)))
        n = sum(len(g["plays"]) for g in gs)
        page(f"designers/{slug}.html", name,
             h.hero(name, f'{plural(len(gs), "game")}<br><a href="index.html">All designers</a>', h.starburst(n, "play" if n == 1 else "plays") if n else "")
             + "\n" + h.rows((link(g, "../", h), ", ".join(x for x in (g["year"] if g["year"] and int(g["year"]) > 1900 else "", played(g)) if x),
                              right(score(g["rating"]))) for g in gs), h)
        rows.append((h.surname_key(name), f'<td data-sort="{h.esc(" ".join(h.surname_key(name)))}"><a href="{slug}.html">{h.esc(name)}</a></td>'
                     f'<td class="num">{len(gs)}</td><td class="num">{n or ""}</td>', n))
    rows.sort(key=lambda r: (-r[2], r[0]))
    page("designers/index.html", "Designers",
         h.hero("Designers", "Everyone whose games I've played or own. Click a column heading to sort by it.", h.starburst(len(rows), "designers")) + "\n"
         '<div class="scroll"><table class="ranking sortable"><thead><tr><th>Designer</th>'
         '<th class="num" data-type="number" data-first="desc">Games</th><th class="num" data-type="number" data-first="desc" aria-sort="descending">Plays</th>'
         '</tr></thead><tbody>' + "".join(f'<tr data-order="{i}">{r[1]}</tr>' for i, r in enumerate(rows)) + "</tbody></table></div>\n"
         '<script src="../../sortable.js"></script>', h)
    return len(pages)


def lately(plays, rel, h):
    """The six games played most recently, as covers (the home page shows them too)."""
    late = {}
    for p in reversed(plays):
        late.setdefault(p["id"], (p["g"], f'{h.short_date(p["date"])}<br>{played(p["g"])}'))
        if len(late) == 6:
            break
    return cover_grid(late.values(), rel, h)


def build_front(games, plays, top, months, h):
    own = sum(1 for g in games if g["owned"])
    n_played = sum(1 for g in games if g["plays"])
    links = h.section_links([
        ("journal/index.html", "Play journal", "Month by month: what I played and what I thought"),
        ("most-played.html", "Most played", f'{sum(1 for g in games if len(g["plays"]) >= 10)} games I\'ve played ten times or more'),
        ("rated.html", "Every game, rated", f'{sum(1 for g in games if g["rating"])} games on a 10-point scale'),
        ("shelf.html", "My shelf", f"The {own} games I own")])
    latest = plays[-1]["date"][:7]
    most = h.rows((link(g, "", h), "", right(plural(len(g["plays"]), "play")))
                  for g in sorted(games, key=lambda g: (-len(g["plays"]), by_title(g)))[:10])
    ten = h.rows((f"{i}. {link(g, '', h)}", "", right(score(g["rating"]))) for i, g in enumerate(top, 1))
    recent = sorted(((g, e) for g in games for e in g["entries"] if e["text"] and e["rating"]), key=lambda x: x[1]["date"], reverse=True)[:2]
    written = "\n".join(h.journal_row(g["slug"], link(g, "", h), ", ".join(x for x in (g["year"], h.esc(e["plays"])) if x) + f'<br>{e["label"]}',
                                      score(e["rating"], e["note"]), h.review_html(e["text"], f'games/{g["slug"]}.html#{e["anchor"]}')) for g, e in recent)
    burst = h.starburst(f"{len(plays):,}", "plays").replace("<b>", f'<b style="{BIG}">')
    page("index.html", SECTION,
         h.hero(SECTION, f"{n_played} games played since January 2020", burst)
         + f'\n{links}\n<section class="even"><h2>On the table lately</h2>\n{lately(plays, "", h)}'
         f'<p class="all"><a href="journal/{latest}.html">Everything I played in {h.month_name(latest).split()[0]}</a></p></section>\n'
         f'<div class="split even wide"><section><h2>Most played</h2>\n{most}<p class="all"><a href="designers/index.html">Designers</a></p></section>\n'
         f'<section><h2>My top ten</h2>\n{ten}</section></div>\n<section class="wide lined"><h2>Latest write-ups</h2>\n{written}</section>', h)


def search_index(games, h):
    entries = []
    for g in games:
        for e in g["entries"]:
            if e["text"]:
                entries.append([g["slug"], e["anchor"], e["date"], one_line(e["text"])])
        for p in g["plays"]:
            if has_story(p):
                entries.append([g["slug"], p["anchor"], p["date"], one_line(p["note"])])
    return {"games": [[g["title"], ", ".join(g["people"]), g["slug"], g["rating"], g["year"], len(g["plays"])] for g in games],
            "gameEntries": entries}


def build(h):
    """Write every board games page. Returns the search index pieces, a one-line summary and every play
    (the home page shows the latest)."""
    games, plays, top = load(h)
    covers = h.DATA / "boardgames" / "covers"
    if covers.is_dir():
        shutil.copytree(covers, h.SITE / "boardgames" / "covers", dirs_exist_ok=True)
    build_games(games, top, h)
    months = build_journal(games, plays, h)
    build_lists(games, h)
    designers = build_designers(games, h)
    build_front(games, plays, top, months, h)
    return search_index(games, h), (f"Built {len(games)} board game pages from {len(plays)} plays, {len(months)} journal months, "
                                    f"{designers} designer pages, {sum(1 for g in games if g['cover'])} covers."), plays
