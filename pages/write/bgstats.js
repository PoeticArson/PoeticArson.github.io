/* Turns a BG Stats export into the site's board game files, for the Write page. It runs on the owner's device:
   the export names other people and places, so it must never be sent or stored anywhere.
   The same rules as tools/import_bgstats.py: if you change one, change the other. No page code in here. */
"use strict";
const BGStats = (() => {
  const PLAY_FIELDS = ["date", "game", "id", "players", "won", "new", "minutes", "note"];
  const GAME_FIELDS = ["id", "title", "year", "designers", "rating", "owned", "review"];
  // Players' last names that are also ordinary words or first names in the notes
  const NOT_LAST_NAMES = new Set(["player", "king", "early", "peoples"]);

  // ---------------------------------------------------------------- csv, written the way Python writes it

  function readCsv(text) {
    const rows = [];
    let row = [], cell = "", quoted = false;
    text = text.replace(/^\uFEFF/, "");
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quoted) {
        if (c !== '"') cell += c;
        else if (text[i + 1] === '"') { cell += c; i++; }
        else quoted = false;
      } else if (c === '"') quoted = true;
      else if (c === ",") { row.push(cell); cell = ""; }
      else if (c === "\n" || c === "\r") {
        if (c === "\r" && text[i + 1] === "\n") i++;
        row.push(cell); rows.push(row); row = []; cell = "";
      } else cell += c;
    }
    if (cell || row.length) { row.push(cell); rows.push(row); }
    const [fields, ...rest] = rows.filter(r => r.length > 1 || r[0]);
    return rest.map(r => Object.fromEntries(fields.map((f, i) => [f, r[i] || ""])));
  }

  const cellText = v => /[",\r\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
  const writeCsv = (fields, rows) => "\uFEFF" + [fields, ...rows.map(r => fields.map(f => r[f]))].map(r => r.map(cellText).join(",") + "\n").join("");

  // ---------------------------------------------------------------- names

  const whole = w => new RegExp(`(?<![\\p{L}\\p{N}_])${w.replace(/[\\^$.*+?()[\]{}|/]/g, "\\$&")}(?![\\p{L}\\p{N}_])`, "gu");
  const words = s => s.trim().split(/\s+/).filter(Boolean);

  /* [full name, first name] pairs, and the last names and usernames that shouldn't appear at all. */
  function nameRules(players, me) {
    const full = [], last = new Set(), firsts = new Set(players.map(p => words(p.name)[0]).filter(Boolean).map(w => w.toLowerCase()));
    for (const p of players) {
      const parts = words(p.name);
      if (parts.length < 2 || p.id === me) continue;
      full.push([p.name, parts[0]]);
      const w = parts[parts.length - 1];
      if (w.replace(/^\.+|\.+$/g, "").length > 2 && !NOT_LAST_NAMES.has(w.toLowerCase()) && !firsts.has(w.toLowerCase())) last.add(w);
    }
    for (const p of players) if (p.bggUsername && p.id !== me) last.add(p.bggUsername);   // these point at a real person too
    full.sort((a, b) => b[0].length - a[0].length);
    return { full: full.map(([name, first]) => [whole(name), first]), last: [...last].map(whole) };
  }

  /* The note with full names cut to first names, or null if a last name or username is left in it. */
  function cleanNote(text, { full, last, own }) {
    text = (text || "").replace(/\r\n/g, "\n").trim();
    for (const re of own) text = text.replace(re, () => "Me");
    text = text.replace(/[^.!?\n]*(?<![\p{L}\p{N}_])my birthday(?![\p{L}\p{N}_])[^.!?\n]*[.!?]*/giu, "");
    for (const [re, first] of full) text = text.replace(re, () => first);
    return last.some(re => text.search(re) >= 0) ? null : text;
  }

  // ---------------------------------------------------------------- the export

  function open(text) {
    let data;
    try { data = JSON.parse(text.replace(/^\uFEFF/, "")); } catch { throw new Error("That isn't a BG Stats export. Choose the .json file that BG Stats made."); }
    const whole = data && data.userInfo && ["players", "games", "plays"].every(k => Array.isArray(data[k]) && data[k].length);
    if (!whole || !data.players.some(p => p.id === data.userInfo.meRefId)) throw new Error("That isn't a full BG Stats export. In BG Stats, export everything, not one play.");
    return data;
  }

  const before = (a, b) => a < b ? -1 : a > b ? 1 : 0;

  /* What plays.csv and games.csv should hold. `kept` is the games.csv there now (its titles win), `extras` is bgg_extras.csv. */
  function convert(data, kept, extras) {
    const me = data.userInfo.meRefId, user = data.userInfo.bggUsername;
    const mine = data.players.find(p => p.id === me).name;
    const rules = { ...nameRules(data.players, me), own: [mine, words(mine)[0]].sort((a, b) => b.length - a.length).map(whole) };
    const byRef = new Map(data.games.map(g => [g.id, g])), titles = new Map(kept.map(r => [r.id, r.title]));
    const title = g => titles.get(String(g.bggId)) || g.name.trim();
    const held = [], plays = [], pictures = {};

    for (const p of [...data.plays].sort((a, b) => before(a.playDate, b.playDate) || before(a.uuid, b.uuid))) {
      const seat = p.playerScores.find(s => s.playerRefId === me);
      if (!seat) continue;
      const g = byRef.get(p.gameRefId), date = p.playDate.slice(0, 10), note = cleanNote(p.comments, rules);
      if (note === null) held.push(`${date}, ${title(g)}`);
      plays.push({ date, game: title(g), id: String(g.bggId), players: String(p.playerScores.length), won: seat.winner ? "yes" : "",
        new: seat.newPlayer ? "yes" : "", minutes: String(p.durationMin || ""), note: note || "", held: note === null });
    }

    const played = new Set(plays.map(p => p.id)), more = new Map(extras.map(r => [r.id, r])), games = new Map();
    for (const g of data.games) {
      const id = String(g.bggId), extra = more.get(id) || {};
      // Only this account's copies: the export can hold other people's collections too
      const copies = (g.copies || []).filter(c => c.bggUserName === user).map(c => [c, JSON.parse(c.metaData || "{}")])
        .sort(([a], [b]) => Number(!!b.statusOwned) - Number(!!a.statusOwned) || before(b.modificationDate || "", a.modificationDate || ""));
      const rated = copies.find(([, m]) => m.Rating), rating = rated ? rated[1].Rating : extra.rating || "";
      const owned = copies.some(([c]) => c.statusOwned) || !!extra.owned;
      if (!played.has(id) && !more.has(id) && (g.isExpansion || !(owned || rating))) continue;
      const comment = copies.map(([, m]) => m.PublicComment || "").reduce((a, b) => [...b].length > [...a].length ? b : a, "");
      const review = comment.replace(/\r\n/g, "\n").trim() || extra.review || "", checked = cleanNote(review, rules);
      if (checked === null) held.push(`your review of ${title(g)}`);
      let row = { id, title: title(g), year: String(g.bggYear || ""), designers: g.designers || "",
        rating: rating ? String(Number(Number(rating).toPrecision(6))) : "", owned: owned ? "yes" : "", review: checked || "" };
      const old = games.get(id);
      if (old) row = Object.fromEntries(GAME_FIELDS.map(k => [k, old[k] || row[k]]));   // listed twice: keep whatever either one has
      games.set(id, row);
      if (/^https:\/\/cf\.geekdo-images\.com\//.test(g.urlImage || "")) pictures[id] = g.urlImage;
    }
    return { plays, held, pictures,
      games: [...games.values()].sort((a, b) => before(a.title.toLowerCase(), b.title.toLowerCase()) || a.id - b.id) };
  }

  // ---------------------------------------------------------------- what's different

  /* Plays have no number of their own, so leftovers on the same day for the same game are paired up as edits. */
  function comparePlays(was, now) {
    const same = r => JSON.stringify(PLAY_FIELDS.map(f => r[f])), left = new Map();
    for (const r of was) left.set(same(r), [...(left.get(same(r)) || []), r]);
    const extra = now.filter(r => { const l = left.get(same(r)); return !(l && l.length && l.pop()); });
    const gone = [...left.values()].flat(), changed = [], added = [];
    for (const r of extra) {
      const i = gone.findIndex(o => o.date === r.date && o.id === r.id);
      if (i < 0) added.push(r); else changed.push([gone.splice(i, 1)[0], r]);
    }
    return { added, changed, gone };
  }

  function compareGames(was, now) {
    const old = new Map(was.map(r => [r.id, r])), ids = new Set(now.map(r => r.id));
    return { added: now.filter(r => !old.has(r.id)), gone: was.filter(r => !ids.has(r.id)),
      changed: now.filter(r => old.has(r.id) && GAME_FIELDS.some(f => old.get(r.id)[f] !== r[f])).map(r => [old.get(r.id), r]) };
  }

  return { PLAY_FIELDS, GAME_FIELDS, readCsv, writeCsv, open, convert, comparePlays, compareGames };
})();
if (typeof module !== "undefined") module.exports = BGStats;
