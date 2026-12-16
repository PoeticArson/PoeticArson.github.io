"""Fill in missing directors (and TMDb ids) in data/films.csv from TMDb.

Usage:  py tools/fill_from_tmdb.py

Your TMDb key is read from the TMDB_API_KEY environment variable, or from a
file named tmdb_key.txt next to this project's README or in your home
folder (C:\\Users\\<you>). Either the short
"API Key" or the long "API Read Access Token" works. Never upload that file.

Only empty cells are filled: a director you've typed yourself is never changed.
Films whose TMDb match wasn't certain are listed in data/tmdb_check.txt.
"""
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILMS = ROOT / "data" / "films.csv"
REPORT = ROOT / "data" / "tmdb_check.txt"
API = "https://api.themoviedb.org/3"


def get_key():
    key = os.environ.get("TMDB_API_KEY", "").strip()
    for place in (ROOT / "tmdb_key.txt", Path.home() / "tmdb_key.txt"):
        if not key and place.exists():
            key = place.read_text(encoding="utf-8-sig").strip()
    if not key:
        sys.exit("No TMDb key found. Put it in tmdb_key.txt or set TMDB_API_KEY.")
    return key


def make_get(key):
    bearer = key.startswith("eyJ")  # the long Read Access Token is a JWT

    def get(path, **params):
        if not bearer:
            params["api_key"] = key
        url = f"{API}{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        if bearer:
            req.add_header("Authorization", f"Bearer {key}")
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    sys.exit("TMDb rejected the key (401). Check tmdb_key.txt.")
                if e.code == 429 and attempt < 3:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise
    return get


def squash(s):
    return re.sub(r"[^0-9a-z]", "", s.lower())


def find_movie(get, title, year):
    """Return (tmdb result, certain?)"""
    tries = [{"primary_release_year": year}, {"year": year}] if year else [{}]
    fallback = None
    for extra in tries:
        results = get("/search/movie", query=title, include_adult="false", **extra).get("results", [])
        for r in results:
            if squash(title) in (squash(r.get("title", "")), squash(r.get("original_title", ""))):
                return r, True
        fallback = fallback or (results[0] if results else None)
    return fallback, False


def main():
    get = make_get(get_key())
    with open(FILMS, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames)
        films = list(reader)
    if "tmdb_id" not in fields:
        fields.append("tmdb_id")

    todo = [f for f in films if not f.get("director") or not f.get("tmdb_id")]
    print(f"Looking up {len(todo)} films on TMDb...")
    filled, unsure, missing = 0, [], []
    for i, film in enumerate(todo, 1):
        try:
            if film.get("tmdb_id"):
                movie, certain = {"id": film["tmdb_id"]}, True
            else:
                movie, certain = find_movie(get, film["title"], film["year"])
            if not movie:
                missing.append(f"{film['title']} ({film['year']})")
                continue
            film["tmdb_id"] = str(movie["id"])
            if not film.get("director"):
                crew = get(f"/movie/{movie['id']}/credits").get("crew", [])
                directors = [c["name"] for c in crew if c.get("job") == "Director"]
                if directors:
                    film["director"] = ", ".join(dict.fromkeys(directors))
                    filled += 1
            if not certain:
                unsure.append(f"{film['title']} ({film['year']}) -> matched "
                              f"\"{movie.get('title')}\" ({movie.get('release_date', '')[:4]}), "
                              f"https://www.themoviedb.org/movie/{movie['id']}")
        except Exception as e:  # keep going; report at the end
            missing.append(f"{film['title']} ({film['year']}): {e}")
        if i % 50 == 0:
            print(f"  {i}/{len(todo)}")
        time.sleep(0.05)

    with open(FILMS, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(films)
    lines = (["Matches to double-check (title or year differed):"] + unsure +
             ["", "Not found on TMDb:"] + missing)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Filled {filled} directors. {len(unsure)} uncertain matches and "
          f"{len(missing)} not found are listed in {REPORT.relative_to(ROOT)}.")


if __name__ == "__main__":
    main()
