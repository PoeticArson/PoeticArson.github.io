"""Bring board game data in from a BG Stats export.

Usage:  py -I -X utf8 tools/import_bgstats.py "path\\to\\BGStatsExport.json" [--dry-run]

Rewrites data/boardgames/plays.csv and games.csv from the export, which always holds everything.
Titles already in games.csv are kept, so a title you've tidied up stays that way.
bgg_extras.csv (kept by hand) fills in ratings, reviews and owned games that BoardGameGeek has but the
export leaves out. It never replaces anything the export does have.

The export also holds things that must not be published: who you played with, where, what you paid,
private comments, and other people's collections. Only the fields named below are ever read out of it.
Notes keep first names. A player's full name is cut to the first name, and a note that uses a player's
last name by itself, or their BoardGameGeek username, is left out and printed, so you can reword it in BG Stats.
Your own name becomes "Me", and a sentence that mentions your birthday is dropped.
Never commit the export itself.
"""
import csv
import json
import re
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "boardgames"
PLAY_FIELDS = ["date", "game", "id", "players", "won", "new", "minutes", "note"]
GAME_FIELDS = ["id", "title", "year", "designers", "rating", "owned", "review"]
# Players' last names that are also ordinary words or first names in the notes
NOT_LAST_NAMES = {"player", "king", "early", "peoples"}


def word(w, text):
    return re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text)


def name_rules(players, me):
    """(full name, first name) pairs, and the last names that shouldn't appear alone."""
    full, last = [], set()
    firsts = {p["name"].split()[0].lower() for p in players if p["name"].split()}
    for p in players:
        parts = p["name"].split()
        if len(parts) < 2 or p["id"] == me:
            continue
        full.append((p["name"], parts[0]))
        w = parts[-1]
        if len(w.strip(".")) > 2 and w.lower() not in NOT_LAST_NAMES | firsts:
            last.add(w)
    # Opponents' BoardGameGeek usernames point at a real person's account too
    last |= {p["bggUsername"] for p in players if p.get("bggUsername") and p["id"] != me}
    return sorted(full, key=lambda x: -len(x[0])), last


def clean_note(text, full, last, own):
    """The note with full names cut to first names, or None if a last name is left in it."""
    text = (text or "").replace("\r\n", "\n").strip()
    for name in own:
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "Me", text)
    text = re.sub(r"[^.!?\n]*\bmy birthday\b[^.!?\n]*[.!?]*", "", text, flags=re.I)
    for name, first in full:
        if word(name, text):
            text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", first, text)
    return None if any(word(w, text) for w in last) else text


def read_csv(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fields)
        w.writeheader()
        w.writerows(rows)


def main():
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    dry = "--dry-run" in sys.argv
    if len(args) != 1:
        raise SystemExit(__doc__)
    with open(args[0], encoding="utf-8-sig") as f:
        export = json.load(f)
    me, user = export["userInfo"]["meRefId"], export["userInfo"]["bggUsername"]
    full, last = name_rules(export["players"], me)
    mine = next(p["name"] for p in export["players"] if p["id"] == me)
    own = sorted({mine, mine.split()[0]}, key=len, reverse=True)
    by_ref = {g["id"]: g for g in export["games"]}
    kept_titles = {r["id"]: r["title"] for r in read_csv(DATA / "games.csv")}
    title = lambda g: kept_titles.get(str(g["bggId"])) or g["name"].strip()

    plays, held = [], []
    for p in sorted(export["plays"], key=lambda p: (p["playDate"], p["uuid"])):
        seat = next((s for s in p["playerScores"] if s["playerRefId"] == me), None)
        if not seat:
            continue
        g, date = by_ref[p["gameRefId"]], p["playDate"][:10]
        note = clean_note(p.get("comments"), full, last, own)
        if note is None:
            held.append(f"{date} {title(g)}")
        plays.append({"date": date, "game": title(g), "id": g["bggId"], "players": len(p["playerScores"]),
                      "won": "yes" if seat.get("winner") else "", "new": "yes" if seat.get("newPlayer") else "",
                      "minutes": p.get("durationMin") or "", "note": note or ""})
    played = {p["id"] for p in plays}

    extras = {r["id"]: r for r in read_csv(DATA / "bgg_extras.csv")}
    games = {}
    for g in export["games"]:
        extra = extras.get(str(g["bggId"]), {})
        # Only this account's copies: the export can hold other people's collections too
        copies = [(c, json.loads(c.get("metaData") or "{}")) for c in g.get("copies", []) if c.get("bggUserName") == user]
        copies.sort(key=lambda x: (bool(x[0].get("statusOwned")), x[0].get("modificationDate", "")), reverse=True)
        rating = next((m["Rating"] for _, m in copies if m.get("Rating")), "") or extra.get("rating", "")
        owned = any(c.get("statusOwned") for c, _ in copies) or bool(extra.get("owned"))
        # BG Stats marks some standalone games as expansions; bgg_extras.csv lists the ones that matter
        if g["bggId"] not in played and not extra and (g.get("isExpansion") or not (owned or rating)):
            continue
        review = max((m.get("PublicComment") or "" for _, m in copies), key=len, default="").replace("\r\n", "\n").strip() or extra.get("review", "")
        checked = clean_note(review, full, last, own)
        if checked is None:
            held.append(f"review of {title(g)}")
        row = {"id": g["bggId"], "title": title(g), "year": g.get("bggYear") or "", "designers": g.get("designers") or "",
               "rating": f"{float(rating):g}" if rating else "", "owned": "yes" if owned else "", "review": checked or ""}
        old = games.get(g["bggId"])
        if old:  # the same game listed twice: keep whatever either one has
            row = {k: old[k] or row[k] for k in GAME_FIELDS}
        games[g["bggId"]] = row
    games = sorted(games.values(), key=lambda r: (r["title"].lower(), r["id"]))

    before = len(read_csv(DATA / "plays.csv"))
    print(f"{len(plays)} plays ({before} before), {len(games)} games, {sum(1 for r in games if r['owned'])} owned, "
          f"{sum(1 for r in games if r['rating'])} rated, {sum(1 for p in plays if p['note'])} plays with notes.")
    for h in held:
        print(f"Left out, uses a player's last name or username: {h}")
    if dry:
        print("Dry run: nothing saved.")
        return
    write_csv(DATA / "plays.csv", PLAY_FIELDS, plays)
    write_csv(DATA / "games.csv", GAME_FIELDS, games)


if __name__ == "__main__":
    main()
