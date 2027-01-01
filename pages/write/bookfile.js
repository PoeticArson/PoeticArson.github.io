/* Reads, checks and writes the text files in data/books/, for the Write page.
   The same rules as parse_file() in tools/books.py, which has the last word when the site is built:
   if you change the format there, change it here too. No page code in here, only the format.

   A book is { meta: [[key, value], …], reads: [{ head, meta, blocks: [{ type, date, label, text, raw }] }] }.
   Lines this page has no box for (goodreads, calibre) and the order of every line are kept as they were. */
"use strict";
const BookFile = (() => {
  const BOOK_KEYS = ["title", "subtitle", "author", "writer", "artist", "year", "series", "number", "kind",
    "collects", "isbn", "cover", "goodreads", "calibre"];
  const READ_KEYS = ["started", "finished", "rating", "format", "status", "spoilers"];
  const FORMATS = { physical: "physical", "hard copy": "physical", print: "physical", paperback: "physical",
    hardcover: "physical", hardback: "physical", ebook: "ebook", "e-book": "ebook", digital: "ebook",
    kindle: "ebook", audiobook: "audiobook", audio: "audiobook" };
  const READ_LINE = /^==\s*Read\b.*$/i;
  const ENTRY_LINE = /^--\s*(review|\d{4}-\d{2}-\d{2})\s*[·:,\-–—]*\s*(.*)$/i;
  const KEY_LINE = /^([a-z]+)\s*:\s*(.*)$/;
  const TAGS = ["i", "b", "em", "strong", "blockquote", "spoiler"];

  const get = (meta, key) => (meta.findLast(([k]) => k === key) || ["", ""])[1];

  /* Change one line, leaving the others where they are. A blank value takes the line out. */
  function set(meta, key, value) {
    const at = meta.findIndex(([k]) => k === key);
    const rest = meta.filter(([k]) => k !== key);
    if (value) {
      const order = BOOK_KEYS.includes(key) ? BOOK_KEYS : READ_KEYS;
      const after = rest.findLastIndex(([k]) => order.indexOf(k) < order.indexOf(key)) + 1;
      rest.splice(at >= 0 ? at : after, 0, [key, value]);
    }
    meta.splice(0, meta.length, ...rest);
  }

  const cleanText = text => (text || "").replace(/\r\n?/g, "\n").split("\n").map(l => l.trimEnd()).join("\n").trim();

  function parse(source) {
    const book = { meta: [], reads: [] };
    let read = null, block = null, lines = null;
    const close = () => { if (block) block.text = cleanText(lines.join("\n")); block = null; };
    source.replace(/^\uFEFF/, "").replace(/\r\n?/g, "\n").split("\n").forEach((line, i) => {
      const s = line.trim();
      if (READ_LINE.test(s)) {
        close();
        read = { head: s, meta: [], blocks: [] };
        book.reads.push(read);
        return;
      }
      const m = read && s.match(ENTRY_LINE);
      if (m) {
        close();
        const review = m[1].toLowerCase() === "review";
        block = { type: review ? "review" : "entry", date: review ? "" : m[1], label: review ? "" : m[2].trim(), text: "", raw: s };
        lines = [];
        read.blocks.push(block);
        return;
      }
      if (block) { lines.push(line); return; }
      if (!s) return;
      const k = s.match(KEY_LINE);
      if (!k || !(read ? READ_KEYS : BOOK_KEYS).includes(k[1])) throw new Error(`Line ${i + 1} isn't something this page understands: ${s.slice(0, 60)}`);
      (read ? read.meta : book.meta).push([k[1], k[2].trim()]);
    });
    close();
    return book;
  }

  const cleanLabel = label => (label || "").trim().replace(/^[·:,\-–—\s]+/, "");
  const metaLines = meta => meta.filter(([, v]) => v.trim()).map(([k, v]) => `${k}: ${v.trim()}`);

  function blockHead(b) {
    const was = b.raw && b.raw.match(ENTRY_LINE);
    if (b.type === "review") return b.raw || "-- review";
    const label = cleanLabel(b.label);
    return was && was[1] === b.date && was[2].trim() === label ? b.raw : `-- ${b.date}${label ? " · " + label : ""}`;
  }

  function serialize(book) {
    const parts = [metaLines(book.meta).join("\n")];
    for (const r of book.reads) {
      parts.push([r.head || "== Read", ...metaLines(r.meta)].join("\n"));
      for (const b of r.blocks) {
        const text = cleanText(b.text);
        if (b.type === "review" && !text) continue;
        parts.push(blockHead(b) + "\n" + text);
      }
    }
    return parts.join("\n\n") + "\n";
  }

  /* What a book says, ignoring layout: used to make sure a file reads back exactly as written. */
  const essence = book => JSON.stringify([metaLines(book.meta), book.reads.map(r => [metaLines(r.meta),
    r.blocks.map(b => [b.type, b.date, cleanLabel(b.label), cleanText(b.text)]).filter(b => b[0] !== "review" || b[3])])]);

  function readsBack(book) {
    try { return essence(parse(serialize(book))) === essence(book); } catch { return false; }
  }

  function realDate(s) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(s) || s < "0001") return false;
    const d = new Date(s + "T00:00:00Z");
    return !isNaN(d) && d.toISOString().slice(0, 10) === s;
  }

  const isComic = book => ["issue", "volume"].includes(get(book.meta, "kind").toLowerCase());

  function format(value, comic) {
    const f = FORMATS[value.toLowerCase()];
    return comic ? { physical: "physical", ebook: "digital" }[f] : f;
  }

  function textProblem(text) {
    for (const line of text.split("\n").map(l => l.trim()))
      if (READ_LINE.test(line) || ENTRY_LINE.test(line))
        return `The line “${line.slice(0, 40)}” would be mistaken for the start of a new section. Take out the == or -- it starts with.`;
    for (const t of TAGS) {
      const count = re => (text.match(new RegExp(re, t === "spoiler" ? "gi" : "g")) || []).length;
      if (count(`<${t}>`) !== count(`</${t}>`)) return `There's a <${t}> without its matching </${t}>, or the other way round.`;
    }
    return "";
  }

  /* Everything wrong with a book, as [where, what to do] pairs. `today` is YYYY-MM-DD. */
  function problems(book, today) {
    const out = [], v = k => get(book.meta, k).trim(), comic = isComic(book);
    if (!v("title")) out.push(["title", "Give it a title."]);
    if (v("kind") && !["book", "issue", "volume"].includes(v("kind").toLowerCase())) out.push(["kind", "Choose book, comic issue or collected volume."]);
    if (v("year") && !/^-?\d{1,4}$/.test(v("year"))) out.push(["year", "The year should be a number, like 1929."]);
    if (v("cover") && !/^(\d+|none)$/i.test(v("cover"))) out.push(["cover", "Choose the cover again."]);
    if (v("calibre") && !/^(\d+|none)$/i.test(v("calibre"))) out.push(["title", "The calibre line in this book's file should be a number or none. Fix it on GitHub."]);
    for (const part of v("collects").split(",").map(p => p.trim().replace(/^#+/, "")).filter(Boolean)) {
      const m = part.match(/^(\d+)(?:\s*[-–]\s*#?(\d+))?$/);
      if (!m || (m[2] && (+m[2] < +m[1] || +m[2] - +m[1] > 2000))) { out.push(["collects", "Issues collected should look like 1-6, or 1-6, 8."]); break; }
    }
    book.reads.forEach((r, i) => {
      const at = k => `read.${i}.${k}`, rv = k => get(r.meta, k).trim();
      for (const [k, name] of [["started", "start"], ["finished", "finish"]]) {
        if (rv(k) && !realDate(rv(k))) out.push([at(k), `The ${name} date isn't a real date.`]);
        else if (rv(k) > today) out.push([at(k), `The ${name} date is in the future.`]);
      }
      if (rv("started") && rv("finished") && rv("finished") < rv("started")) out.push([at("finished"), "The finish date is before the start date."]);
      if (rv("format") && !format(rv("format"), comic)) out.push([at("format"), `Choose ${comic ? "physical or digital" : "physical, ebook or audiobook"}.`]);
      const m = rv("rating").match(/^(\d(?:\.\d+)?)\s*(?:\/\s*5)?$/);
      if (rv("rating") && (!m || +m[1] > 5 || (+m[1] * 2) % 1)) out.push([at("rating"), "Choose the stars again."]);
      if (rv("status") && !["finished", "reading", "abandoned"].includes(rv("status").toLowerCase())) out.push([at("status"), "Choose reading, finished or didn't finish."]);
      if (r.blocks.filter(b => b.type === "review").length > 1) out.push([at("review"), "This read has two reviews in its file, and only the last would show. Join them on GitHub."]);
      r.blocks.forEach((b, j) => {
        const key = b.type === "review" ? at("review") : at(`entry.${j}`), text = cleanText(b.text);
        if (b.type === "entry") {
          if (!realDate(b.date)) out.push([key + ".date", "Give the journal entry a date."]);
          else if (b.date > today) out.push([key + ".date", "The journal entry's date is in the future."]);
          if (!text) out.push([key, "Write something in the journal entry, or remove it."]);
        }
        const bad = textProblem(text);
        if (bad) out.push([key, bad]);
      });
    });
    return out;
  }

  /* The same as slugify() in tools/build.py: a title as a web address */
  const slugify = s => s.normalize("NFKD").replace(/[^\x00-\x7f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");

  /* A review or entry as the site will show it (see text_html() in tools/books.py) */
  function html(text) {
    let inside = false;
    const paras = cleanText(text).split("\n").map(l => l.trim()).filter(Boolean).map(line => {
      let s = (inside ? "<spoiler>" : "") + line;
      for (const t of line.match(/<\/?spoiler>/gi) || []) inside = t[1] !== "/";
      if (inside) s += "</spoiler>";
      const quote = /^(<spoiler>)?>/i.test(s);
      if (quote) s = s.replace(/^(<spoiler>)?>\s*/i, "$1");
      s = s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;")
        .replace(/&lt;(\/?(?:i|b|em|strong|blockquote))&gt;/g, "<$1>")
        .replace(/&lt;spoiler&gt;/gi, '<span class="spoiler-text" tabindex="0" role="button" title="Spoiler: click to show">')
        .replace(/&lt;\/spoiler&gt;/gi, "</span>");
      return quote ? `<blockquote><p>${s}</p></blockquote>` : `<p>${s}</p>`;
    });
    return paras.join("\n");
  }

  return { get, set, parse, serialize, readsBack, problems, slugify, html, isComic, format, cleanText };
})();
if (typeof module !== "undefined") module.exports = BookFile;
