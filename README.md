# Site builder

- `data/viewings.csv`: one row per viewing (date, title, year, rewatch, stars, score out of 100, review).
- `data/films.csv`: one row per film (title, year, director, stars, score out of 100, Letterboxd link, TMDb id).
- `data/books/`: one text file per book or comic (see "Books" below).
- `data/boardgames/`: board game plays, games and covers (see "Board games" below).
- `pages/`: hand-written pages. Edit these freely: `style.css` (the look of every page), and the TV, games and writing sections.
  Each page is a `<title>…</title>` line followed by its own content; the header, menu and footer are added when the site is built.
  The home page is made automatically from your latest reviews, films, books and board game plays.
- The site's name and subtitle are `SITE_NAME` and `SUBTITLE` near the top of `tools/build.py`.
- `tools/`: the scripts that build the site.
- `site/`: the finished website, rebuilt from scratch every time. Never edit it; it isn't saved to GitHub.

The site is hosted on GitHub Pages. Every push to GitHub rebuilds and republishes it automatically
(see `.github/workflows/deploy.yml`), so you never upload `site/` yourself.

## Day to day

Log on Letterboxd as usual. Start a review with `{85}` (or `{85, down from 90}`) to give that viewing a score.
That's all: three times a night (set for about 8:15 p.m., 10:15 p.m. and 12:15 a.m. Central, an hour later during daylight saving, though GitHub often starts them hours late) GitHub reads your Letterboxd RSS feed
(`tools/sync_letterboxd_rss.py`), saves any changes to `data/` with a "Nightly sync from Letterboxd" commit, and republishes the site.

What the nightly sync handles, for your 10 most recent diary entries (Letterboxd's feed only holds 10):
- new viewings and new films (with TMDb id and director),
- edits you make on Letterboxd: review text, `{85}` score, stars, rewatch, spoiler flag (Letterboxd wins),
- spoiler-flagged reviews get a "contains spoilers" tag on the site.

What it doesn't handle:
- entries you delete on Letterboxd (delete the row in `data/viewings.csv`),
- edits to entries older than your newest 10. Use "Fix an older review" on the Write page, or edit `data/viewings.csv` (a full export won't bring it in:
  it only adds missing viewings).

Run it now instead of waiting: "Sync now" on the Write page, or GitHub repository > Actions > "Build and publish site" > Run workflow.
Tick "dry run" to only see what would change. If a nightly run fails, GitHub emails you.
GitHub pauses nightly runs after 60 days without any repository activity; it emails you, and one click re-enables it.

Because the nightly sync commits to GitHub, run `git pull` before editing files on your computer.

## Full export (occasionally)

1. Export from Letterboxd, then merge it in (existing rows and your edits are never changed):
   `py tools/import_letterboxd.py "path\to\letterboxd-export-folder"`
2. Fill in directors for any new films: `py tools/fill_from_tmdb.py`
   This needs your TMDb key in `tmdb_key.txt` in your home folder (GitHub has its own copy as the `TMDB_API_KEY` secret). Never commit it.
3. Preview locally if you like: `py tools/build.py`, then open `site/index.html`.
4. Commit and push to GitHub. The live site updates a minute or two later.

You can also edit the CSVs directly (Excel works): fill in a missing `director`, or a `score`.
Separate co-directors with commas (`Joel Coen, Ethan Coen`): each gets their own director page.
A name must be spelled the same way on every film for those films to share one director page.

## Search

`search.html` searches films, directors, books, authors and years, plus the text of every review and reading-journal entry, so it also finds films you mention in other films' reviews.
It runs in the visitor's browser from `search-index.js`, which every build regenerates.

## Scores

- A film's current score is the 100-point score from its most recent scored viewing. If no viewing has one, the film's own `score` cell is used.
- Only 100-point scores are ranked. Films with only Letterboxd stars show their stars and are listed below every ranked film, under "Star rating only". Films with no rating at all come last.
- To move a star-only film into the rankings, give it a score: in a new review (`{85}`), or in the film's `score` cell in `films.csv`.

## The Write page

https://poeticarson.github.io/write/ adds and updates books and comics, fixes movie reviews, and brings in board game plays, from a phone or PC, without editing files.
Nothing on the site links to it, so bookmark it or add it to your home screen. New viewings still come from Letterboxd.

**Once, to set up:** open the page and follow its four steps. You make a key on GitHub that only works on this repository,
and paste it in. Do the paste on each device you write from, and let the browser save it as a password.

- **Add or find a book**: type a title or author. Books already on the site appear as you type. "Look up a new book" searches Open Library
  and fills in the author, year and cover. "Type in a book" and "Type in a comic" start from a blank form.
- **Reading now**: "Journal" adds a dated entry, "Finished" takes the date, stars and review, and "Edit" shows everything.
- **Drafts** save on that device as you type and wait under "Not published yet". They don't move between devices.
- **Publish** saves the book's file to GitHub and the site rebuilds. The page tells you when it's live, or if the build failed.
- If the book changed somewhere else in the meantime, nothing is replaced: you're asked which version to keep.
- **Board games**: export all your data from BG Stats, press "Update from BG Stats" and choose the file. It's read on your device and never
  uploaded. You see every new and changed play, with its note, before you press Publish. Plays that are on the site but not in the
  export are only removed if you tick the box. For a new game's cover, save the BoardGameGeek picture it shows you and choose it there.
- **Movies**: "Sync now" reads Letterboxd right away instead of waiting for the night. "Fix an older review" edits a viewing's review, score,
  stars, date, rewatch and spoiler mark on your site (Letterboxd isn't changed). Your newest 10 entries aren't offered, because
  the sync would undo it: edit those on Letterboxd, then press Sync now.
- It can't delete a book or viewing, or change a cover file of your own: delete the file on GitHub, or see the Calibre tool below.

**The key** lasts a year. When it stops working, the page says so and shows the steps again; your drafts stay. Anyone with the key could
change the site's files, so only use it on your own devices. Lost a device? Delete the key at GitHub > Settings > Developer settings >
Personal access tokens > Fine-grained tokens. Every change is in the repository's history, so it can be undone.

If the page ever breaks, edit the files directly, as below. They're the same files.

## Books

Goodreads switched off its RSS feeds in October 2026, so books don't sync by themselves. Each book is a
text file in `data/books/`, which the Write page edits for you, and the file name is the page's address (`red-harvest.txt` becomes
`books/titles/red-harvest.html`). To add or update a book, edit its file on GitHub (the web editor or the
GitHub mobile app work) and commit: the site rebuilds in a minute or two. If a file has a mistake, the build
stops and GitHub emails you the file name and line number.

```
title: Red Harvest
author: Dashiell Hammett
year: 1929
series: The Continental Op
number: 1
isbn: 9780752852614

== Read
started: 2024-04-18
finished: 2024-09-09
rating: 3.5
format: ebook

-- 2024-05-02 · p. 80
A journal entry written mid-read. As many of these as you like, each starting with "-- " and a date.

-- review
The final review. Every line is a paragraph.
> A line starting with > is a quotation.
Wrap a spoiler like <spoiler>this</spoiler> (as on Goodreads): it stays hidden until clicked.
```

- **Book lines** (top of the file): `title` (required), `subtitle`, `author` (comma-separated), `year` (first
  published), `series` and `number`, `isbn`, `cover` (an Open Library cover id, or `none` for no cover), `goodreads` (the number in
  the book's Goodreads address), `calibre` (the book's Calibre id, or `none` to not use its Calibre cover). Leave out anything you don't have.
- **Comics**: `kind: issue` with `writer:` and `artist:` instead of `author:`, plus `series:` and `number:`
  (the issue). A collected edition is `kind: volume` with `number:` (the volume) and `collects: 1-6`; the
  series page then shows those issues as "read in Vol. 1". Comics are listed on their own page, not with the books.
- **Reads**: each `== Read` starts one read of the book, oldest first; add a new `== Read` at the bottom for a
  reread. Read lines: `started`, `finished` (dates as 2024-09-11), `rating` (0-5 in half stars),
  `format` (`physical`, `ebook` or `audiobook`: just the medium, not the edition; for comics, `physical` or `digital`),
  `status: reading` (still reading) or `status: abandoned` (didn't finish), `spoilers: yes`.
- A book's rating is the rating of its most recent rated read. Ratings are never converted to anything else.
- Reads with no finish date are listed under "Earlier" on the year pages.

Tools (each only fills in or adds, never changes what's there):
- `py -I -X utf8 tools/import_storygraph.py export.csv`: adds books from a StoryGraph export that don't have a
  file yet. Don't commit the export: it holds your whole to-read list.
- `py -I -X utf8 tools/fill_from_openlibrary.py`: fills blank `year` and `cover` lines. Check the years it
  prints; it sometimes picks a later edition's year. To change a cover, open the book on openlibrary.org,
  pick an edition you like, and use the number in its cover image address (covers.openlibrary.org/b/id/NUMBER-L.jpg).
- `py -I -X utf8 tools/covers_from_calibre.py`: on the PC with Calibre, copies covers for books that don't
  have one yet into `data/books/covers/` (shrunk to 600px tall) and writes the match as a `calibre:` line.
  It matches by title and author, so check what it prints; fix a wrong match by changing the `calibre:` number.
  A cover in `data/books/covers/` is used before the Open Library one. Commit the new .jpg files.

## Board games

Log plays in BG Stats as usual. To update the site, export from BG Stats and use the Write page (above).
Or do the same thing on the PC:

1. `py -I -X utf8 tools/import_bgstats.py "path\to\BGStatsExport.json"` (add `--dry-run` to only see the totals).
   It rewrites `plays.csv` and `games.csv` in `data/boardgames/` from the export.
2. `py -I -X utf8 tools/covers_from_bgg.py "path\to\BGStatsExport.json"` downloads covers for games that don't have one.
3. Commit the changes in `data/boardgames/` and push.

- **Never commit the export.** It lists who you played with and where. The import takes only the date, game,
  number of players, whether you won, length and your note.
- **Notes** keep first names. A full name is cut to the first name. A note that uses a player's last name by itself,
  or their BoardGameGeek username, is left out and listed, so you can reword it in BG Stats and import again.
  Your own name becomes "Me", and a sentence with "my birthday" in it is dropped.
- **Reviews** are your BoardGameGeek comments, as dated entries (`August 2022 | 10 plays | 9/10 | text`).
  Ratings stay out of 10.
- Every note shows on its game's page. The monthly journal shows only notes with a line of 40 characters or more.
- `bgg_extras.csv`: ratings, reviews and owned games that BoardGameGeek has but the export leaves out. Edit by hand.
- `top_ten.txt`: your top ten, one BoardGameGeek id per line, best first. Edit by hand.
- `covers/`: box covers, named by BoardGameGeek id (`198953.jpg`). Swap one to change it. To leave a game without one, delete it
  and add its id to `no_cover.txt`.
- To change how a title reads, edit it in `games.csv`; later imports keep it.
