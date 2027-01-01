/* The rules for changing one entry in data/viewings.csv, for the Write page. No page code in here.
   A score is written at the start of the review, like {85} or {85, down from 90}, and again in the score column,
   as tools/sync_letterboxd_rss.py does. The page shows the score, the note and the review as separate boxes. */
"use strict";
const FilmLog = (() => {
  const MARKER = /^\s*\{\s*(\d{1,3}(?:\.\d+)?)\s*(?:\/\s*100\s*)?(?:,([^}]*))?\}\s*/;
  const SYNCED = 10;      // Letterboxd's feed holds this many, and the sync puts its version of them back
  const TAGS = ["i", "b", "em", "strong", "blockquote"];
  const flat = s => s.replace(/\r\n?/g, "\n");

  /* The boxes for one row */
  function open(row) {
    const m = row.review.match(MARKER);
    return { date: row.date, stars: row.stars, score: row.score, note: m && m[2] ? m[2].trim() : "", rewatch: row.rewatch === "yes", spoilers: row.spoilers === "yes",
      review: flat(row.review.slice(m ? m[0].length : 0)) };
  }

  /* The row with the boxes' changes put in. Whatever wasn't changed keeps its exact old text. */
  function apply(row, now) {
    const was = open(row), m = row.review.match(MARKER), crlf = row.review.includes("\r\n");
    const score = now.score.trim(), note = now.note.trim();
    let mark = m ? m[0] : "", body = row.review.slice(mark.length);
    if (score !== was.score || note !== was.note) mark = score ? `{${score}${note ? ", " + note : ""}}${/\s+$/.exec(mark)?.[0] || (crlf ? "\r\n\r\n" : "\n\n")}` : "";
    if (flat(now.review) !== was.review) {
      body = flat(now.review).split("\n").map(l => l.trimEnd()).join("\n").trim();
      if (crlf) body = body.replace(/\n/g, "\r\n");
    }
    return { ...row, date: now.date, stars: now.stars, score, rewatch: now.rewatch ? "yes" : "", spoilers: now.spoilers ? "yes" : "",
      review: body.trim() ? mark + body : mark.trim() };
  }

  function problems(now, today) {
    const out = [], score = now.score.trim(), note = now.note.trim();
    const real = /^\d{4}-\d{2}-\d{2}$/.test(now.date) && !isNaN(new Date(now.date + "T00:00:00Z")) && new Date(now.date + "T00:00:00Z").toISOString().startsWith(now.date);
    if (!real) out.push(["date", "Choose the date you watched it."]);
    else if (now.date > today) out.push(["date", "That date is in the future."]);
    if (score && (!/^\d{1,3}$/.test(score) || +score > 100)) out.push(["score", "The score should be a whole number from 0 to 100, or blank."]);
    if (note && !score) out.push(["note", "This sits beside a score, so it needs one."]);
    if (/[{}\n]/.test(note)) out.push(["note", "Leave out the { and }."]);
    if (MARKER.test(now.review)) out.push(["review", "Put the score in its own box, not at the start of the review."]);
    if (/<\/?spoiler>/i.test(now.review)) out.push(["review", "Film reviews can't hide just a part. Take out <spoiler> and tick “contains spoilers” instead."]);
    for (const t of TAGS) if (now.review.split(`<${t}>`).length !== now.review.split(`</${t}>`).length) { out.push(["review", `There's a <${t}> without its matching </${t}>, or the other way round.`]); break; }
    return out;
  }

  /* A review as the site will show it (see review_html() in tools/build.py) */
  function html(text) {
    const paras = flat(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#x27;")
      .replace(/&lt;(\/?(?:i|b|em|strong|blockquote))&gt;/g, "<$1>").split("\n").map(p => p.trim()).filter(Boolean);
    return paras.map(p => `<p>${p}</p>`).join("\n").replaceAll("<p><blockquote>", "<blockquote><p>").replaceAll("</blockquote></p>", "</p></blockquote>");
  }

  const order = (a, b) => a < b ? -1 : a > b ? 1 : 0;
  const newestFirst = rows => [...rows].sort((a, b) => order(b.row.date, a.row.date) || order(b.row.title, a.row.title));
  /* The entries the nightly sync still updates: a change made here would be undone */
  const synced = rows => new Set(newestFirst(rows).slice(0, SYNCED).map(r => r.raw));

  const swap = (table, entry, row) => table.text.slice(0, entry.start) + Csv.line(table.fields, row) + table.text.slice(entry.end);

  /* The new text of viewings.csv, and of films.csv if this was the film's latest viewing and its stars changed
     (films.csv keeps your current stars for each film). */
  function save(viewings, films, entry, row) {
    const out = { viewings: swap(viewings, entry, row) };
    const same = r => r.title === row.title && r.year === row.year;
    const later = viewings.rows.some(r => r !== entry && same(r.row) && r.row.date > row.date), film = films.rows.find(r => same(r.row));
    if (film && !later && row.stars !== entry.row.stars && row.stars && film.row.stars !== row.stars) out.films = swap(films, film, { ...film.row, stars: row.stars });
    return out;
  }

  return { open, apply, problems, html, newestFirst, synced, save };
})();
