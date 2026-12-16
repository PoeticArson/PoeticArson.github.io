# Site builder

- `data/viewings.csv`: one row per viewing (date, title, year, rewatch, stars, score out of 100, review).
- `data/films.csv`: one row per film (title, year, director, stars, score out of 100, Letterboxd link, TMDb id).
- `pages/`: hand-written pages. Edit these freely: home page, `style.css`, and the TV, games, books and writing sections.
- `tools/`: the scripts that build the site.
- `site/`: the finished website, rebuilt from scratch every time. Never edit it; it isn't saved to GitHub.

The site is hosted on GitHub Pages. Every push to GitHub rebuilds and republishes it automatically
(see `.github/workflows/deploy.yml`), so you never upload `site/` yourself.

## Day to day

1. Log on Letterboxd as usual. Start a review with `{85}` (or `{85, down from 90}`) to give that viewing a score.
2. Export from Letterboxd, then merge it in (existing rows and your edits are never changed):
   `py tools/import_letterboxd.py "path\to\letterboxd-export-folder"`
3. Fill in directors for any new films: `py tools/fill_from_tmdb.py`
   This needs your TMDb key in `tmdb_key.txt` in your home folder. Never commit it.
4. Preview locally if you like: `py tools/build.py`, then open `site/index.html`.
5. Commit and push to GitHub. The live site updates a minute or two later.

You can also edit the CSVs directly (Excel works): fill in a missing `director`, or a `score`.
Separate co-directors with commas (`Joel Coen, Ethan Coen`): each gets their own director page.
A name must be spelled the same way on every film for those films to share one director page.

## Search

`search.html` searches film titles, directors and years, plus the text of every review, so it also finds films you mention in other films' reviews.
It runs in the visitor's browser from `search-index.js`, which every build regenerates.

## Scores

- A film's current score is the 100-point score from its most recent scored viewing. If no viewing has one, the film's own `score` cell is used.
- Only 100-point scores are ranked. Films with only Letterboxd stars show their stars and are listed below every ranked film, under "Star rating only". Films with no rating at all come last.
- To move a star-only film into the rankings, give it a score: in a new review (`{85}`), or in the film's `score` cell in `films.csv`.
