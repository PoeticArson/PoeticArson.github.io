"""Merge a Letterboxd export into data/viewings.csv and data/films.csv.

Usage:  py tools/import_letterboxd.py "path/to/letterboxd-export-folder"

Safe to re-run with a newer export: rows already in the data files are kept
exactly as you edited them; only new viewings and new films are added.
"""
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

VIEWING_FIELDS = ["date", "title", "year", "rewatch", "stars", "score", "spoilers", "review",
                  "letterboxd_entry", "letterboxd_id"]
FILM_FIELDS = ["title", "year", "director", "stars", "score", "letterboxd", "tmdb_id"]

# Tags that are not directors. Anything left over is treated as a director.
GENRES = {
    "action", "adventure", "animation", "animated", "comedy", "crime", "documentary", "drama",
    "family", "fantasy", "history", "historical", "horror", "music", "musical", "mystery",
    "romance", "science fiction", "sci-fi", "scifi", "thriller", "war", "western", "tv movie",
    "biography", "biopic", "sport", "sports", "noir", "superhero", "satire", "short",
    # other non-director tags found in the export
    "super hero", "marvel", "father-son", "low-budget", "spy", "james bond", "animals",
    "christmas", "biographical", "drugs", "slasher", "screwball", "mo-cap", "football",
    "profile", "london", "grime", "debut film", "in theaters", "b&b", "silent", "camp",
    "kung fu", "martial arts", "found footage", "las vegas", "magic", "baseball",
    "beastiality?", "england", "great child performance", "devotchka",
}


# A score at the start of a review: {85}, {85/100}, {85, down from 90}
SCORE_IN_REVIEW = re.compile(r"^\s*\{\s*(\d{1,3}(?:\.\d+)?)\s*(?:/\s*100\s*)?(?:,[^}]*)?\}")


def squash(s):
    """Letters and digits only, for loose title matching ("I Robot" == "I, Robot")."""
    return re.sub(r"[^0-9a-z]", "", re.sub(r"\(\d{4}\)", "", s.lower()))
NOT_DIRECTOR = [
    re.compile(r"^\d{4}s?$"),                    # 1994, 1990s
    re.compile(r"^watched (in|with)\b"),         # watched in 2023, watched with ...
    re.compile(r"^new to me"),
    re.compile(r"^rewatch"),
    re.compile(r"^\.?\d*(\.5)?\s*stars?$"),      # 3 stars, .5 star, 3.5 stars
    re.compile(r"project$|^theater|^theatre|^cinema"),
]


def read_csv(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig so Excel shows accented names correctly
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def nice_name(tag):
    if any(c.isupper() for c in tag):
        return tag
    return " ".join(p[:1].upper() + p[1:] for p in tag.split(" "))


def guess_directors(title, year, tag_strings):
    found = []
    for tags in tag_strings:
        for tag in (t.strip() for t in tags.split(",")):
            low = tag.lower()
            if not tag or low in GENRES or squash(tag) == squash(title) or low == year:
                continue
            if any(p.search(low) for p in NOT_DIRECTOR):
                continue
            name = nice_name(tag)
            if name.lower() not in (f.lower() for f in found):
                found.append(name)
    return ", ".join(found)


def main(export_dir):
    export = Path(export_dir)
    diary = read_csv(export / "diary.csv")
    reviews = {r["Letterboxd URI"]: r for r in read_csv(export / "reviews.csv")}
    ratings = {(r["Name"], r["Year"]): r for r in read_csv(export / "ratings.csv")}
    watched = read_csv(export / "watched.csv")

    viewings = read_csv(DATA / "viewings.csv")
    films = read_csv(DATA / "films.csv")
    have_entries = {v["letterboxd_entry"] for v in viewings if v.get("letterboxd_entry")}
    film_index = {(f["title"], f["year"]): f for f in films}

    # --- viewings: diary entries, with review text merged in where there is one
    entries = {r["Letterboxd URI"]: r for r in diary}
    entries.update({uri: r for uri, r in reviews.items() if uri not in entries})
    tags_by_film = {}
    added_v = 0
    for uri, r in entries.items():
        key = (r["Name"], r["Year"])
        tags_by_film.setdefault(key, []).append(r.get("Tags", ""))
        if r.get("Tags", "") == "" and uri in reviews:
            tags_by_film[key].append(reviews[uri].get("Tags", ""))
        if uri in have_entries:
            continue
        viewings.append({
            "date": r["Watched Date"] or r["Date"],
            "title": r["Name"],
            "year": r["Year"],
            "rewatch": "yes" if r.get("Rewatch") == "Yes" else "",
            "stars": r.get("Rating", ""),
            "score": "",
            "review": reviews.get(uri, {}).get("Review", ""),
            "letterboxd_entry": uri,
        })
        added_v += 1

    # --- films: everything ever marked watched
    added_f = 0
    for r in watched:
        key = (r["Name"], r["Year"])
        stars = ratings.get(key, {}).get("Rating", "")
        if key in film_index:
            f = film_index[key]
            if not f.get("director"):
                f["director"] = guess_directors(*key, tags_by_film.get(key, []))
            if not f.get("stars"):
                f["stars"] = stars
            continue
        f = {
            "title": r["Name"],
            "year": r["Year"],
            "director": guess_directors(*key, tags_by_film.get(key, [])),
            "stars": stars,
            "score": "",
            "letterboxd": r["Letterboxd URI"],
        }
        films.append(f)
        film_index[key] = f
        added_f += 1

    # Reviews that start with a score like {85} or {85/100} fill in that viewing's score
    for v in viewings:
        m = SCORE_IN_REVIEW.search(v.get("review", ""))
        if m and not v.get("score"):
            v["score"] = m.group(1)

    viewings.sort(key=lambda v: (v["date"], v["title"]))
    films.sort(key=lambda f: (f["title"].lower(), f["year"]))
    write_csv(DATA / "viewings.csv", VIEWING_FIELDS, viewings)
    write_csv(DATA / "films.csv", FILM_FIELDS, films)

    no_dir = sum(1 for f in films if not f["director"])
    print(f"Added {added_v} viewings and {added_f} films "
          f"({len(viewings)} viewings, {len(films)} films in total).")
    print(f"{no_dir} films have no director yet.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
