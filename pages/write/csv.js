/* Reading and writing the site's CSV files, for the Write page. Quotes cells the way Python's csv does. */
"use strict";
const Csv = (() => {
  /* Every record, with where it starts and ends in the text (not counting its line ending), so that one
     record can be replaced and everything else left exactly as it was. */
  function scan(text) {
    const out = [];
    let cells = [], cell = "", quoted = false, fresh = true, start = text[0] === "\uFEFF" ? 1 : 0;
    const finish = end => { cells.push(cell); if (cells.length > 1 || cells[0]) out.push({ start, end, cells }); cells = []; cell = ""; fresh = true; };
    for (let i = start; i < text.length; i++) {
      const c = text[i];
      if (quoted) {
        if (c !== '"') cell += c;
        else if (text[i + 1] === '"') { cell += c; i++; }
        else quoted = false;
      } else if (c === '"' && fresh) { quoted = true; fresh = false; }
      else if (c === ",") { cells.push(cell); cell = ""; fresh = true; }
      else if (c === "\n" || c === "\r") {
        finish(i);
        if (c === "\r" && text[i + 1] === "\n") i++;
        start = i + 1;
      } else { cell += c; fresh = false; }
    }
    if (cell || cells.length) finish(text.length);
    return out;
  }

  const cell = v => /[",\r\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
  const line = (fields, row) => fields.map(f => cell(row[f])).join(",");

  /* The rows as objects. `raw` is the row's own text, `start` and `end` where it sits. */
  function table(text) {
    const [head, ...rest] = scan(text), fields = head.cells;
    return { text, fields, rows: rest.map(r => ({ start: r.start, end: r.end, raw: text.slice(r.start, r.end),
      row: Object.fromEntries(fields.map((f, i) => [f, r.cells[i] || ""])) })) };
  }

  return { table, line, read: text => table(text).rows.map(r => r.row),
    write: (fields, rows) => "\uFEFF" + [fields.map(cell).join(","), ...rows.map(r => line(fields, r))].map(l => l + "\n").join("") };
})();
