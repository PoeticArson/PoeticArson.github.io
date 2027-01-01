/* The Write page: add and update books from a phone or a PC, without editing files by hand.
   It reads and saves data/books/*.txt through GitHub, with a key that only the owner has. The key and any
   unpublished drafts stay in this browser. bookfile.js knows the file format; this file is the page.
   games.js adds the board games part and movies.js the movies part. */
"use strict";
(() => {
  const OWNER = "PoeticArson", REPO = "PoeticArson.github.io", BRANCH = "main", FOLDER = "data/books";
  const API = "https://api.github.com", HOME = `https://github.com/${OWNER}/${REPO}`;
  const AUTHOR = { name: OWNER, email: "355215100+PoeticArson@users.noreply.github.com" };   // never a personal address
  const KEY_LINK = "https://github.com/settings/personal-access-tokens/new?" + new URLSearchParams({
    name: "Poetic Arson Write page", description: "Lets the Write page save books to my site",
    target_name: OWNER, expires_in: 365, contents: "write" });
  const KEY = "write.key", DRAFT = "write.draft.";
  const { get, set } = BookFile;
  const root = document.getElementById("write");

  let library = {};        // slug -> { text, sha, book } (book is null if this page can't read the file)
  let ownCovers = new Set();
  let draft = null;        // the book being edited: { id, slug, isNew, sha, was, book, mode, read, work, saved }
  let notice = null;       // what the last publish did, shown at the top of the first screen
  let troubles = [];       // [where, message] pairs from the last try at publishing
  let busy = false;
  let uid = 0;

  // ---------------------------------------------------------------- small helpers

  function el(tag, props = {}, ...kids) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (v === undefined || v === null || v === false) continue;
      if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else if (k in node && k !== "spellcheck") node[k] = v;
      else node.setAttribute(k, v === true ? "" : v);
    }
    node.append(...kids.flat(Infinity).filter(k => k !== null && k !== undefined && k !== false && k !== ""));
    return node;
  }
  const button = (label, onclick, cls = "", more = {}) => el("button", { type: "button", className: cls, onclick, ...more }, label);
  const link = (label, href, cls = "") => el("a", { href, className: cls, target: "_blank", rel: "noopener" }, label);
  const show = (...nodes) => { root.replaceChildren(...nodes.flat(Infinity).filter(Boolean)); };
  const today = () => { const d = new Date(); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map(n => String(n).padStart(2, "0")).join("-"); };
  const fold = s => s.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[’']/g, "").toLowerCase();
  const title = book => get(book.meta, "title") || "Untitled";
  const people = book => ["author", "writer"].map(k => get(book.meta, k)).filter(Boolean).join(", ");
  const reading = book => book.reads.findLastIndex(r => get(r.meta, "status").toLowerCase() === "reading");
  const coverUrl = id => `https://covers.openlibrary.org/b/id/${id}-M.jpg`;
  const niceTime = t => new Date(t).toLocaleString([], { month: "long", day: "numeric", hour: "numeric", minute: "2-digit" });

  function coverOf(slug, book) {
    const id = get(book.meta, "cover").toLowerCase();
    if (id === "none") return "";
    return ownCovers.has(slug) ? `../books/covers/${slug}.jpg` : /^\d+$/.test(id) ? coverUrl(id) : "";
  }
  const thumb = src => src ? el("img", { src, alt: "", loading: "lazy" }) : el("span", { className: "none" });

  // ---------------------------------------------------------------- what this browser remembers

  const store = {
    get(k) { try { return localStorage.getItem(k) || sessionStorage.getItem(k); } catch { return null; } },
    set(k, v, keep = true) { try { (keep ? localStorage : sessionStorage).setItem(k, v); return true; } catch { return false; } },
    drop(k) { try { localStorage.removeItem(k); sessionStorage.removeItem(k); } catch { /* nothing stored */ } },
    list(prefix) {
      try {
        return Object.keys(localStorage).filter(k => k.startsWith(prefix)).map(k => { try { return JSON.parse(localStorage.getItem(k)); } catch { return null; } })
          .filter(Boolean).sort((a, b) => b.saved - a.saved);
      } catch { return []; }
    },
    drafts() { return this.list(DRAFT).filter(d => d.book); },
    draft(id) { return this.drafts().find(d => d.id === id); },
  };

  function changed() {
    draft.saved = Date.now();
    saved(store.set(DRAFT + draft.id, JSON.stringify(draft)));
  }

  function saved(ok) {
    const note = document.getElementById("saved");
    if (note) note.textContent = ok ? "Draft saved on this device." : "This browser isn't letting the page keep a draft. Publish before you leave.";
  }

  // ---------------------------------------------------------------- GitHub

  class Problem extends Error { constructor(message, status = 0) { super(message); this.status = status; } }

  async function github(path, options = {}) {
    let r;
    try {
      r = await fetch(API + path, { ...options, cache: "no-store", signal: AbortSignal.timeout(30000),
        headers: { Accept: "application/vnd.github+json", Authorization: `Bearer ${store.get(KEY)}`, ...(options.body ? { "Content-Type": "application/json" } : {}) } });
    } catch { throw new Problem("Couldn't reach GitHub. Check your connection and try again."); }
    const data = await r.json().catch(() => ({}));
    if (r.ok) return data;
    if (r.status === 401) throw new Problem("GitHub didn't accept your key. It has probably expired.", 401);
    if (r.status === 429 || /rate limit/i.test(data.message || "")) throw new Problem("GitHub is asking this page to slow down. Wait a few minutes and try again.", 429);
    if (r.status === 403 || r.status === 404) throw new Problem("Your key isn't allowed to save to the site. It needs this repository selected, and Contents set to “Read and write”.", 403);
    if (r.status >= 500) throw new Problem("GitHub is having trouble right now. Try again in a few minutes.", r.status);
    throw new Problem(`GitHub wouldn't save it: ${data.message || "error " + r.status}`, r.status);
  }

  async function loadLibrary() {
    const tree = f => `object(expression: "${BRANCH}:${f}") { ... on Tree { entries { name oid `;
    const query = `{ repository(owner: "${OWNER}", name: "${REPO}") {
      books: ${tree(FOLDER)} object { ... on Blob { text isTruncated } } } } }
      covers: ${tree(FOLDER + "/covers")} } } } } }`;
    const reply = await github("/graphql", { method: "POST", body: JSON.stringify({ query }) });
    const repo = reply.data && reply.data.repository;
    if (!repo || !repo.books) throw new Problem("GitHub didn't send the list of books. Try again in a few minutes.");
    const books = {};
    for (const e of repo.books.entries) {
      if (!e.name.endsWith(".txt") || !e.object) continue;
      const text = e.object.text || "";
      let book = null;
      if (!e.object.isTruncated) try { book = BookFile.parse(text); } catch { /* listed with a link to GitHub instead */ }
      books[e.name.slice(0, -4)] = { text, sha: e.oid, book };
    }
    library = books;
    ownCovers = new Set(((repo.covers || {}).entries || []).filter(e => e.name.endsWith(".jpg")).map(e => e.name.slice(0, -4)));
  }

  /* GitHub's public information about the site, asked for without the key */
  async function look(path) {
    const r = await fetch(`${API}/repos/${OWNER}/${REPO}${path}`, { cache: "no-store", signal: AbortSignal.timeout(20000) });
    if (!r.ok) throw new Problem("GitHub didn't answer.", r.status);
    return r.json();
  }

  const toBase64 = blob => new Promise((done, failed) => {
    const r = new FileReader();
    r.onload = () => done(r.result.slice(r.result.indexOf(",") + 1));
    r.onerror = failed;
    r.readAsDataURL(blob);
  });

  /* Saves several files ([path, blob] pairs) as one commit on top of `live` ({ head, tree }), and returns its id.
     If something else was saved in the meantime, `refresh` reads GitHub again and returns the new { head, tree },
     or null if these files themselves have changed; then nothing is saved and this returns null. */
  async function commit(live, refresh, files, message) {
    const post = (path, body, method = "POST") => github(`/repos/${OWNER}/${REPO}/git${path}`, { method, body: JSON.stringify(body) });
    const tree = [];
    for (const [path, blob] of files) {
      const { sha } = await post("/blobs", { content: await toBase64(blob), encoding: "base64" });
      tree.push({ path, mode: "100644", type: "blob", sha });
    }
    for (let tries = 0; live; tries++) {
      const made = await post("/trees", { base_tree: live.tree, tree });
      const c = await post("/commits", { message, tree: made.sha, parents: [live.head], author: AUTHOR, committer: AUTHOR });
      try { await post(`/refs/heads/${BRANCH}`, { sha: c.sha, force: false }, "PATCH"); return c.sha; } catch (err) {
        if ((err.status !== 422 && err.status !== 409) || tries > 2) throw err;
        live = await refresh();
      }
    }
    return null;
  }

  const base64 = text => { let s = ""; for (const b of new TextEncoder().encode(text)) s += String.fromCharCode(b); return btoa(s); };

  // ---------------------------------------------------------------- the key

  function setup(problem) {
    const field = el("input", { type: "password", id: "key", name: "password", autocomplete: "current-password", required: true, spellcheck: "false" });
    const keep = el("input", { type: "checkbox", checked: true });
    const trouble = el("p", { className: "problem", role: "alert" }, problem || "");
    const go = el("button", { type: "submit", className: "main" }, "Save key");
    const save = async e => {
      e.preventDefault();
      const key = field.value.trim();
      if (!key.startsWith("github_pat_")) {
        trouble.textContent = /^gh[a-z]_/.test(key) ? "That's a different kind of GitHub key, which could open everything in your account. Make one with the link above."
          : "That doesn't look like the key. It starts with github_pat_.";
        return;
      }
      go.disabled = true;
      store.drop(KEY);
      store.set(KEY, key, keep.checked);
      if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
      try { await loadLibrary(); home(); } catch (err) {
        if (err.status === 401 || err.status === 403) store.drop(KEY);
        trouble.textContent = err.status === 401 ? "GitHub didn't accept that key. Copy it again, all of it." : err.message;
        go.disabled = false;
      }
    };
    show(el("h1", { className: "l" }, "Write"),
      el("p", {}, "This page saves to your site through GitHub, so it needs a key. You make one once, then paste it here on each device you write from."),
      el("ol", {},
        el("li", {}, link("Open GitHub's new key page", KEY_LINK), " (sign in if it asks). The name, one-year expiry and permission are filled in for you."),
        el("li", {}, "Under “Repository access”, choose “Only select repositories” and pick ", el("b", {}, REPO), "."),
        el("li", {}, "Under “Permissions”, check that “Contents” says “Read and write”. Leave everything else off."),
        el("li", {}, "Press “Generate token”, copy the key, and paste it below.")),
      el("form", { onsubmit: save },
        el("input", { type: "text", name: "username", autocomplete: "username", value: "Poetic Arson Write page", hidden: true }),
        el("label", { className: "field" }, el("span", { className: "name" }, "Your key"), field,
          el("span", { className: "hint" }, "If your browser offers to save it as a password, say yes: that's the easy way back if this device forgets it.")),
        el("label", { className: "check" }, keep, "Remember it on this device"),
        trouble, el("div", { className: "acts" }, go)),
      store.drafts().length || store.list("write.film.").length ? el("p", {}, "Your unpublished drafts are still here. They'll be waiting once the key works.") : null);
  }

  // ---------------------------------------------------------------- first screen

  function home(message) {
    draft = null;
    games.leave();
    movies.leave();
    troubles = [];
    const results = el("div", { "aria-live": "polite" });
    const box = el("input", { type: "search", autocomplete: "off", enterKeyHint: "search" });
    const look = el("button", { type: "submit", className: "main" }, "Look up a new book");
    const mine = () => {
      const words = fold(box.value).split(/\s+/).filter(Boolean);
      const hits = !words.length ? [] : Object.entries(library).filter(([slug, { book }]) => {
        const hay = " " + fold(book ? [title(book), people(book), get(book.meta, "series")].join(" ") : slug.replace(/-/g, " "));
        return words.every(w => hay.includes(" " + w) || hay.includes("(" + w) || hay.includes("." + w));
      }).slice(0, 12);
      results.replaceChildren(...(hits.length ? [el("h3", {}, "Already on your site"), el("ul", { className: "found" }, hits.map(([slug]) => bookRow(slug)))] : []));
    };
    box.addEventListener("input", mine);
    const search = async e => {
      e.preventDefault();
      const q = box.value.trim();
      if (!q) { box.focus(); return; }
      mine();
      look.disabled = true;
      const wait = el("p", { className: "field" }, "Looking on Open Library…");
      results.append(wait);
      let found = [], failed = false;
      try { found = await openLibrary({ q, limit: 8 }); } catch { failed = true; }
      look.disabled = false;
      if (!wait.isConnected) return;        // typed something else, or moved on, in the meantime
      wait.replaceWith(el("h3", {}, "New, from Open Library"),
        found.length ? el("ul", { className: "found" }, found.map(foundRow))
          : el("p", {}, failed ? "Open Library isn't answering. You can still type the book in yourself." : "Nothing found there. You can type the book in yourself."),
        el("div", { className: "acts field" }, byHand(q)));
    };
    const byHand = (q = "") => [button("Type in a book", () => startNew({ title: q })), button("Type in a comic", () => startNew({ kind: "issue" }))];

    const now = Object.entries(library).filter(([, { book }]) => book && reading(book) >= 0)
      .map(([slug, { book }]) => { const r = book.reads[reading(book)];
        return [slug, r.blocks.filter(b => b.type === "entry").map(b => b.date).sort().pop() || get(r.meta, "started")]; })
      .sort((a, b) => b[1].localeCompare(a[1]));
    const drafts = store.drafts();
    show(el("h1", { className: "l" }, "Write"),
      message ? el("p", { className: "notice", role: "alert" }, message) : null,
      noticeBox(),
      drafts.length ? el("section", {}, el("h2", {}, "Not published yet"), el("ul", { className: "found" }, drafts.map(draftRow))) : null,
      el("section", {}, el("h2", {}, "Add or find a book"),
        el("form", { onsubmit: search }, el("label", { className: "field" }, el("span", { className: "name" }, "Title or author"), box),
          el("div", { className: "acts field" }, look, byHand())),
        results),
      movies.section(),
      games.section(),
      now.length ? el("section", {}, el("h2", {}, "Reading now"), el("ul", { className: "found" }, now.map(([slug]) => bookRow(slug)))) : null,
      el("section", {}, el("h2", {}, "This device"),
        button("Forget my key on this device", () => { store.drop(KEY); library = {}; setup(); }, "plain")));
  }

  function bookRow(slug) {
    const { book } = library[slug];
    if (!book) return el("li", {}, thumb(""), el("div", {}, el("b", {}, slug), "This page can't read the file. ",
      link("Open it on GitHub", `${HOME}/edit/${BRANCH}/${FOLDER}/${slug}.txt`)));
    const now = reading(book) >= 0;
    return el("li", {}, thumb(coverOf(slug, book)), el("div", {}, el("b", {}, title(book)), people(book),
      el("div", { className: "acts" }, now ? [button("Journal", () => open(slug, "journal")), button("Finished", () => open(slug, "finish"))]
        : button("Read it again", () => open(slug, "again")), button("Edit", () => open(slug, "edit")))));
  }

  const draftRow = d => el("li", {}, thumb(coverOf(d.slug, d.book)), el("div", {}, el("b", {}, title(d.book)), `Last changed ${niceTime(d.saved)}`,
    el("div", { className: "acts" }, button("Continue", () => resume(d)), button("Throw away", () => {
      if (confirm(`Throw away your unpublished draft of ${title(d.book)}? This can't be undone.`)) { store.drop(DRAFT + d.id); home(); } }))));

  function foundRow(d) {
    const authors = (d.author_name || []).slice(0, 3).map(a => a.replace(/,/g, ""));
    const slug = BookFile.slugify(d.title), have = library[slug];
    const same = have && have.book && (!authors.length || fold(people(have.book)).includes(fold(authors[0])));
    return el("li", {}, thumb(d.cover_i > 0 ? coverUrl(d.cover_i) : ""), el("div", {}, el("b", {}, d.title),
      [authors.join(", "), d.first_publish_year].filter(Boolean).join(", "),
      el("div", { className: "acts" }, same ? ["Already on your site.", button("Open it", () => open(slug, "edit"))]
        : button("Add this one", () => startNew({ title: d.title, subtitle: d.subtitle, author: authors.join(", "),
          year: String(d.first_publish_year || ""), cover: d.cover_i > 0 ? String(d.cover_i) : "" }, d.key)))));
  }

  async function openLibrary(params) {
    const r = await fetch("https://openlibrary.org/search.json?" + new URLSearchParams({ ...params,
      fields: "key,title,subtitle,author_name,first_publish_year,cover_i" }), { signal: AbortSignal.timeout(20000) });
    if (!r.ok) throw new Error("Open Library error");
    return (await r.json()).docs || [];
  }

  // ---------------------------------------------------------------- starting and resuming

  const newRead = (status, format = "") => {
    const r = { head: "== Read", meta: [], blocks: [] };
    set(r.meta, "started", today());
    set(r.meta, "format", format);
    set(r.meta, "status", status);
    return r;
  };
  const newEntry = () => ({ type: "entry", date: today(), label: "", text: "" });

  function addEntry(read) {
    const at = read.blocks.findIndex(b => b.type === "review"), entry = newEntry();
    read.blocks.splice(at < 0 ? read.blocks.length : at, 0, entry);
    return entry;
  }

  function startNew(facts, work = "") {
    const book = { meta: [], reads: [newRead("reading")] };
    for (const [k, v] of Object.entries(facts)) if (v) set(book.meta, k, v.trim());
    draft = { id: "new-" + Date.now(), slug: "", isNew: true, sha: "", was: "", book, mode: "edit", read: 0, work, auto: { "0started": true } };
    enter();
  }

  async function open(slug, mode) {
    const kept = store.draft(slug);
    if (kept) return resume(kept, kept.mode === mode ? "" : "edit");
    root.querySelectorAll("button").forEach(b => { b.disabled = true; });
    let stale = "";
    try { await loadLibrary(); } catch (err) { if (err.status === 401) return setup(err.message); stale = err.message; }
    const entry = library[slug];
    if (!entry || !entry.book) return home(entry ? "This page can't read that book's file." : "That book isn't on GitHub any more.");
    if (stale && !navigator.onLine) stale = "You're offline. You can write, and publish when you're back online.";
    const book = structuredClone(entry.book);
    let read = reading(book);
    if (mode === "again") {
      const last = book.reads[book.reads.length - 1];
      book.reads.push(newRead("reading", last ? get(last.meta, "format") : ""));
      read = book.reads.length - 1;
    }
    if (mode === "journal") addEntry(book.reads[read]);
    if (mode === "finish") { set(book.reads[read].meta, "status", ""); set(book.reads[read].meta, "finished", today()); }
    draft = { id: slug, slug, isNew: false, sha: entry.sha, was: entry.text, book, mode: mode === "again" ? "edit" : mode, read, work: "",
      auto: mode === "again" ? { [read + "started"]: true } : {} };
    enter(stale);
  }

  function resume(kept, mode = "") {
    draft = { ...kept, mode: mode || kept.mode };
    const live = library[draft.slug];
    enter(!draft.isNew && live && live.sha !== draft.sha
      ? "Picked up your draft. The book has been changed somewhere else since you started it, so you'll be asked which to keep when you publish."
      : "Picked up where you left off. This isn't published yet.");
  }

  function enter(message) {
    troubles = [];
    history.pushState({ draft: draft.id }, "");
    editor(message);
    scrollTo(0, 0);
  }

  const back = () => history.back();
  addEventListener("popstate", () => { if (store.get(KEY)) { home(); scrollTo(0, 0); } });

  // ---------------------------------------------------------------- form pieces

  const trouble = at => troubles.filter(([w]) => w === at).map(([, m]) => m).join(" ");

  /* A labelled box. `at` ties it to the checks in bookfile.js, so a mistake shows beside it. */
  function field(at, name, input, hint) {
    const bad = trouble(at), id = `f${++uid}`;
    if (bad) { input.setAttribute("aria-invalid", "true"); input.setAttribute("aria-describedby", id); }
    return el("label", { className: "field" + (bad ? " bad" : "") }, el("span", { className: "name" }, name), input,
      hint ? el("span", { className: "hint" }, hint) : null, bad ? el("span", { className: "problem", id }, bad) : null);
  }

  function line(at, name, meta, key, hint, { after, ...more } = {}) {
    const input = el("input", { type: "text", value: get(meta, key), ...more,
      oninput: () => { set(meta, key, input.value.trim()); if (after) after(); changed(); } });
    return field(at, name, input, hint);
  }

  function choice(at, name, options, value, pick) {
    const group = `g${++uid}`, bad = trouble(at);
    return el("fieldset", { className: "field" }, el("legend", {}, name), el("div", { className: "choice" }, options.map(([v, label]) =>
      el("label", {}, el("input", { type: "radio", name: group, checked: v === value, onchange: () => pick(v) }), label))),
      bad ? el("span", { className: "problem" }, bad) : null);
  }

  function stars(at, now, update) {
    const on = el("span", { className: "bstars-on", "aria-hidden": "true" }, "★★★★★"), says = el("span", { "aria-live": "polite" }), bad = trouble(at);
    const none = button("Clear", () => pick(""), "plain");
    const paint = () => {
      const v = now;
      on.style.width = `${(parseFloat(v) || 0) * 20}%`;
      says.textContent = v ? `${parseFloat(v)} out of 5` : "No rating";
      none.hidden = !v;
    };
    const pick = v => { now = v; paint(); update(v); };
    const halves = Array.from({ length: 10 }, (_, i) => String((i + 1) / 2));
    paint();
    return el("fieldset", { className: "field" }, el("legend", {}, "Stars"), el("div", { className: "stars-in" },
      el("div", { className: "pick" }, el("span", { className: "bstars", "aria-hidden": "true" }, on, "★★★★★"),
        el("div", { className: "halves" }, halves.map(v => button("", () => pick(v), "", { "aria-label": `${v} ${v === "1" ? "star" : "stars"}` })))),
      says, none), el("span", { className: "hint" }, "Tap the left side of a star for a half."), bad ? el("span", { className: "problem" }, bad) : null);
  }

  const BOOK_TOOLS = [["Italic", "<i>", "</i>"], ["Bold", "<b>", "</b>"], ["Quote"], ["Spoiler", "<spoiler>", "</spoiler>"]];

  /* A writing box with buttons for the few kinds of formatting the site understands, and a preview.
     A tool is [label, before, after]; one with only a label puts "> " before each line, as books do for a quotation. */
  function writing(at, name, value, update, hint, { html = BookFile.html, tools: kinds = BOOK_TOOLS } = {}) {
    const area = el("textarea", { value, rows: 9, oninput: () => update(area.value) });
    const shown = el("div", { className: "shown text", hidden: true });
    const put = text => { area.focus(); if (!document.execCommand("insertText", false, text)) area.setRangeText(text, area.selectionStart, area.selectionEnd, "end"); update(area.value); };
    const wrap = (open, close) => () => {
      let { selectionStart: a, selectionEnd: b } = area;
      if (close === "</blockquote>") {        // a quotation is always whole paragraphs
        a = area.value.lastIndexOf("\n", a - 1) + 1;
        b = area.value.indexOf("\n", b) < 0 ? area.value.length : area.value.indexOf("\n", b);
      }
      while (b > a && /\s/.test(area.value[b - 1])) b--;
      while (a < b && /\s/.test(area.value[a])) a++;
      area.setSelectionRange(a, b);
      const text = area.value.slice(a, b);
      put(close === "</spoiler>" || close === "</blockquote>" ? open + text + close : text.split("\n").map(l => l.trim() || !text ? open + l + close : l).join("\n"));
      if (!text) area.setSelectionRange(a + open.length, a + open.length);
    };
    const quote = () => {
      const a = area.value.lastIndexOf("\n", area.selectionStart - 1) + 1, e = area.value.indexOf("\n", area.selectionEnd), b = e < 0 ? area.value.length : e;
      area.setSelectionRange(a, b);
      put(area.value.slice(a, b).split("\n").map(l => l.trim() || a === b ? "> " + l : l).join("\n"));
    };
    const tools = kinds.map(([label, open, close]) => button(label, open ? wrap(open, close) : quote));
    const preview = button("Preview", () => {
      const on = shown.hidden;
      shown.innerHTML = html(area.value) || "<p>Nothing written yet.</p>";   // everything but the allowed tags is escaped
      shown.querySelectorAll(".spoiler-text").forEach(s => s.addEventListener("click", () => s.classList.add("shown")));
      shown.hidden = !on; area.hidden = on;
      tools.forEach(t => { t.disabled = on; });
      preview.setAttribute("aria-pressed", String(on));
    }, "", { "aria-pressed": "false" });
    const bad = trouble(at), id = `f${++uid}`;
    area.id = id;
    if (bad) area.setAttribute("aria-invalid", "true");
    return el("div", { className: "field" + (bad ? " bad" : "") }, el("label", { className: "name", htmlFor: id }, name),
      el("div", { className: "tools" }, tools, preview), area, shown,
      hint ? el("span", { className: "hint" }, hint) : null, bad ? el("span", { className: "problem" }, bad) : null);
  }

  const redraw = () => { changed(); editor(); };

  function coverPicker() {
    const { meta } = draft.book, now = get(meta, "cover").toLowerCase(), box = el("div", { "aria-live": "polite" });
    const own = !draft.isNew && ownCovers.has(draft.slug), src = coverOf(draft.slug, draft.book);
    const choose = id => { set(meta, "cover", id); redraw(); };
    const find = async () => {
      box.replaceChildren(el("p", { className: "field" }, "Looking for covers…"));
      const ids = new Set(/^\d+$/.test(now) ? [Number(now)] : []);
      try {
        let work = draft.work;
        if (!work) {
          const docs = await openLibrary({ title: get(meta, "title"), author: people(draft.book).split(",")[0], limit: 5 });
          docs.forEach(d => ids.add(d.cover_i));
          work = docs.length ? docs[0].key : "";
        }
        if (/^\/works\/OL\d+W$/.test(work)) {
          const r = await fetch(`https://openlibrary.org${work}/editions.json?limit=200`, { signal: AbortSignal.timeout(20000) });
          if (r.ok) ((await r.json()).entries || []).forEach(e => (e.covers || []).forEach(c => ids.add(c)));
        }
      } catch { if (!ids.size) { box.replaceChildren(el("p", { className: "field" }, "Open Library isn't answering. Try again in a minute.")); return; } }
      const list = [...ids].filter(c => c > 0).slice(0, 60);
      box.replaceChildren(list.length ? el("div", { className: "cover-picks" }, list.map((c, i) => button(el("img", { src: coverUrl(c), alt: `Cover ${i + 1}`, loading: "lazy" }),
        () => choose(String(c)), "", { "aria-pressed": String(String(c) === now) }))) : el("p", { className: "field" }, "No covers found for this title and author."));
    };
    const bad = trouble("cover");
    return el("fieldset", { className: "field" }, el("legend", {}, "Cover"),
      el("div", { className: "cover-now" }, src ? el("img", { src, alt: "The cover now" }) : null,
        el("div", { className: "acts" }, own && now !== "none" ? "This is your own cover file." : [src ? null : "No cover.", button(src ? "Other covers" : "Find a cover", find)],
          now === "none" ? null : button("Use no cover", () => choose("none")),
          now === "none" && own ? button("Use my own cover", () => choose("")) : null)),
      box, bad ? el("span", { className: "problem" }, bad) : null);
  }

  // ---------------------------------------------------------------- the editor

  const STATUSES = [["reading", "Reading it now"], ["", "Finished"], ["abandoned", "Didn't finish"]];

  function readFields(i, parts) {
    const r = draft.book.reads[i], m = r.meta, at = k => `read.${i}.${k}`, has = p => parts.includes(p), comic = BookFile.isComic(draft.book);
    const status = get(m, "status").toLowerCase().replace("finished", ""), over = status !== "reading";
    const date = (k, name, hint) => {
      const input = el("input", { type: "date", value: get(m, k), max: today(), oninput: () => { set(m, k, input.value); if (draft.auto) delete draft.auto[i + k]; changed(); } });
      return field(at(k), name, input, hint);
    };
    const review = r.blocks.find(b => b.type === "review");
    const setReview = text => {
      const b = r.blocks.find(x => x.type === "review");
      if (b) b.text = text; else r.blocks.push({ type: "review", date: "", label: "", text });
      changed();
    };
    const spoils = el("input", { type: "checkbox", checked: ["yes", "y", "true", "1"].includes(get(m, "spoilers").toLowerCase()),
      onchange: () => { set(m, "spoilers", spoils.checked ? "yes" : ""); changed(); } });
    const entries = r.blocks.map((b, j) => [b, j]).filter(([b]) => b.type === "entry");
    return [
      has("status") ? choice(at("status"), "Where are you with it?", STATUSES, status, v => {
        set(m, "status", v);
        // Today is filled in as the start of a book you're reading or the end of one you've finished, and
        // taken out again if the answer changes. A date you chose yourself is never touched.
        const auto = draft.auto = draft.auto || {};
        for (const [k, wanted] of [["started", v === "reading"], ["finished", v === ""]]) {
          if (wanted && !get(m, k) && (k === "finished" || auto[i + k] === false)) { set(m, k, today()); auto[i + k] = true; }
          else if (!wanted && auto[i + k]) { set(m, k, ""); auto[i + k] = false; }
        }
        redraw();
      }) : null,
      has("dates") ? el("div", { className: "pairs" }, has("status") || get(m, "started") ? date("started", "Started", has("status") ? "Leave blank if you don't remember." : "") : null,
        over || get(m, "finished") ? date("finished", "Finished", "Without this, it's listed under “Earlier”.") : null) : null,
      has("format") ? choice(at("format"), "How you read it", comic ? [["physical", "Physical"], ["digital", "Digital"]]
        : [["physical", "Physical"], ["ebook", "Ebook"], ["audiobook", "Audiobook"]], BookFile.format(get(m, "format"), comic), v => { set(m, "format", v); changed(); }) : null,
      has("entries") ? [entries.length ? el("h3", {}, "Journal entries") : null, entries.map(([b, j]) => el("div", { className: "one" }, entryFields(i, b, j),
        button("Remove this entry", () => { if (!b.text.trim() || confirm("Remove this journal entry?")) { r.blocks.splice(r.blocks.indexOf(b), 1); redraw(); } }, "plain"))),
        el("div", { className: "acts field" }, button("Add a journal entry", () => { addEntry(r); redraw(); }))] : null,
      has("review") && (over || get(m, "rating")) ? stars(at("rating"), get(m, "rating"), v => { set(m, "rating", v); changed(); }) : null,
      has("review") && (over || review) ? [writing(at("review"), "Review", review ? review.text : "", setReview, "Each line is its own paragraph. Leave it empty for a rating only."),
        el("label", { className: "check" }, spoils, "The whole review contains spoilers")] : null,
    ];
  }

  function entryFields(i, b, j) {
    const key = `read.${i}.entry.${j}`;
    const date = el("input", { type: "date", value: b.date, max: today(), oninput: () => { b.date = date.value; changed(); } });
    const how = BookFile.format(get(draft.book.reads[i].meta, "format"), BookFile.isComic(draft.book));
    const example = { ebook: "like 45%", audiobook: "like 45% or 3 hours" }[how] || "like p. 80 or 45%";   // any text is fine
    const place = el("input", { type: "text", className: "short", value: b.label, placeholder: example, oninput: () => { b.label = place.value; changed(); } });
    return [el("div", { className: "pairs" }, field(key + ".date", "Date", date), field(key + ".label", "How far in (optional)", place)),
      writing(key, "What you're thinking", b.text, text => { b.text = text; changed(); })];
  }

  function bookFields() {
    const { meta } = draft.book, kind = get(meta, "kind").toLowerCase() || "book", comic = kind !== "book";
    // A comic's title follows from its series and number, until you type a different one
    const auto = (k = kind) => { const s = get(meta, "series").replace(/\s*\(.*?\)\s*$/, ""), n = get(meta, "number"); return s && n && k !== "book" ? `${s}${k === "issue" ? " #" : ", Vol. "}${n}` : s; };
    const setKind = v => {
      if (comic && get(meta, "title") === auto()) set(meta, "title", auto(v));
      set(meta, "kind", v === "book" ? "" : v);
      const [from, to] = v === "book" ? ["writer", "author"] : ["author", "writer"];
      if (get(meta, from) && !get(meta, to)) { set(meta, to, get(meta, from)); set(meta, from, ""); }
      for (const r of draft.book.reads) set(r.meta, "format", BookFile.format(get(r.meta, "format"), v !== "book") || "");
      redraw();
    };
    let last = auto();
    const follow = () => { const t = auto(); if (comic && (!get(meta, "title") || get(meta, "title") === last)) { set(meta, "title", t); titleBox.querySelector("input").value = t; } last = t; slugNote(); };
    const address = el("input", { type: "text", value: draft.slug, autocapitalize: "none", spellcheck: "false", oninput: () => { draft.slug = BookFile.slugify(address.value); changed(); } });
    const slugNote = () => { address.placeholder = suggestSlug(); };
    const titleBox = line("title", "Title", meta, "title", "", { after: slugNote });
    const numbers = el("div", { className: "pairs" }, line("series", "Series", meta, "series", "", { after: follow }),
      line("number", comic ? (kind === "issue" ? "Issue number" : "Volume number") : "Number in the series", meta, "number", "", { after: follow }));
    slugNote();
    const open = troubles.some(([w]) => ["collects", "slug", "kind"].includes(w));
    return [
      draft.isNew || comic ? choice("kind", "What is it?", [["book", "Book"], ["issue", "Comic issue"], ["volume", "Comic collection"]], kind, setKind) : null,
      comic ? numbers : null, titleBox,
      comic ? null : line("subtitle", "Subtitle (optional)", meta, "subtitle"),
      comic ? [line("writer", "Writer", meta, "writer", "More than one? Separate them with commas.", { after: slugNote }), line("artist", "Artist", meta, "artist")]
        : line("author", "Author", meta, "author", "More than one? Separate them with commas.", { after: slugNote }),
      line("year", "Year first published", meta, "year", draft.isNew ? "Worth a glance: Open Library sometimes gives a later edition's year." : "", { className: "short", inputMode: "numeric" }),
      coverPicker(),
      el("details", { open }, el("summary", {}, "More details"),
        comic ? null : numbers,
        kind === "volume" ? line("collects", "Issues collected", meta, "collects", "Like 1-6, or 1-6, 8.") : null,
        line("isbn", "ISBN", meta, "isbn"),
        draft.isNew ? field("slug", "Page address", address, "The end of the book's web address. It can't be changed here later.")
          : el("p", { className: "field" }, link("This book's file on GitHub", `${HOME}/blob/${BRANCH}/${FOLDER}/${draft.slug}.txt`), ", for anything this page doesn't cover.")),
    ];
  }

  /* The address for a new book. Two different books with one title get the author's name added. */
  function suggestSlug() {
    const base = BookFile.slugify(get(draft.book.meta, "title")), who = people(draft.book).split(",")[0], have = library[base];
    if (!have || !who || (have.book && fold(people(have.book)).includes(fold(who)))) return base;
    return `${base}-${BookFile.slugify(who)}`;
  }

  function editor(message) {
    const { book, mode, read } = draft, name = draft.isNew ? "Add a book" : title(book);
    const size = name.length > 30 ? "s" : "m";
    const heading = el("h1", { className: size }, name);
    heading.style.setProperty("--w", Math.max(...name.split(/\s+/).map(w => w.length), 6));
    const many = book.reads.length > 1;
    const body = mode === "journal" && book.reads[read] ? (() => {
      const all = book.reads[read].blocks, j = all.findLastIndex(b => b.type === "entry");
      return j < 0 ? [] : entryFields(read, all[j], j);
    })()
      : mode === "finish" && book.reads[read] ? readFields(read, ["dates", get(book.reads[read].meta, "format") ? "" : "format", "review"])
      : [draft.isNew ? null : el("h2", {}, "Your reading"),
        draft.isNew ? [bookFields(), el("h2", {}, "Your reading")] : null,
        book.reads.map((r, i) => i).reverse().map(i => el("section", {}, many ? el("h3", {}, `Read ${i + 1} of ${book.reads.length}`) : null,
          readFields(i, ["status", "dates", "format", "entries", "review"]),
          many ? button("Remove this read", () => { if (confirm(`Remove read ${i + 1}, with its journal entries and review?`)) { book.reads.splice(i, 1); draft.auto = {}; redraw(); } }, "plain") : null)),
        book.reads.length ? null : el("div", { className: "acts" }, button("Add a read", () => { book.reads.push(newRead("reading")); redraw(); })),
        draft.isNew ? null : [el("h2", {}, "About the book"), bookFields()]];
    const loose = troubles.filter(([w]) => w === "all").map(([, m]) => m);
    show(button("← Back", back, "plain"), heading,
      message ? el("p", { className: "notice", role: "status" }, message) : null,
      el("div", { id: "conflict" }), body,
      mode === "edit" ? null : el("p", { className: "field" }, button("Show everything about this book", () => { draft.mode = "edit"; editor(); scrollTo(0, 0); }, "plain")),
      el("div", { className: "acts end" }, el("button", { type: "button", className: "main", id: "publish", onclick: () => publish() }, "Publish"),
        el("span", { id: "saved", role: "status" }, draft.saved ? "Draft saved on this device." : "")),
      el("p", { id: "trouble", className: "problem", role: "alert" }, troubles.length ? loose.join(" ") || "Something above needs fixing first." : ""));
  }

  // ---------------------------------------------------------------- publishing

  function refuse(list) {
    troubles = list;
    // A mistake in a part this short form doesn't show: show the whole book
    const shown = w => w === "all" || (draft.mode === "journal" ? w.startsWith(`read.${draft.read}.entry.`) : w.startsWith(`read.${draft.read}.`) && !w.includes(".entry.") && !w.endsWith(".status"));
    if (draft.mode !== "edit" && list.some(([w]) => !shown(w))) draft.mode = "edit";
    editor();
    const first = root.querySelector(".problem:not(#trouble)");
    if (first) { first.closest(".field").scrollIntoView({ block: "center" }); const input = first.closest(".field").querySelector("input, textarea"); if (input) input.focus({ preventScroll: true }); }
  }

  async function publish() {
    if (busy) return;
    const d = draft, { book } = d;
    for (const r of book.reads) {      // the site shows entries in file order, so keep them in date order
      const entries = r.blocks.filter(b => b.type === "entry");
      if (entries.some((b, i) => i && b.date < entries[i - 1].date))
        r.blocks = [...entries.sort((a, b) => a.date.localeCompare(b.date)), ...r.blocks.filter(b => b.type !== "entry")];
    }
    const wrong = BookFile.problems(book, today());
    const slug = d.isNew ? d.slug || suggestSlug() : d.slug;
    if (d.isNew && !wrong.length) {
      if (!slug) wrong.push(["slug", "Type a page address, in plain letters and numbers."]);
      else if (library[slug]) wrong.push(["slug", "You already have a book at this address. If it's the same book, go back and open that one. If it's a different book, change the address."]);
    }
    if (wrong.length) return refuse(wrong);
    if (!BookFile.readsBack(book)) return refuse([["all", "This page couldn't save the book without changing what you wrote, so it stopped. Your draft is safe. Look for a line starting with == or --."]]);
    const text = BookFile.serialize(book);
    if (!d.isNew && text === BookFile.serialize(BookFile.parse(d.was))) return refuse([["all", "Nothing has changed yet, so there's nothing to publish."]]);

    troubles = [];
    busy = true;
    changed();
    const go = document.getElementById("publish"), says = document.getElementById("trouble");
    go.disabled = true; go.textContent = "Publishing…"; says.textContent = "";
    const what = d.isNew ? "Add" : { journal: "Journal entry:", finish: "Finished:" }[d.mode] || "Update";
    try {
      let saved;
      try {
        saved = await github(`/repos/${OWNER}/${REPO}/contents/${FOLDER}/${slug}.txt`, { method: "PUT", body: JSON.stringify({
          message: `${what} ${title(book)}`, content: base64(text), branch: BRANCH, author: AUTHOR, committer: AUTHOR, ...(d.isNew ? {} : { sha: d.sha }) }) });
      } catch (err) {
        if (err.status !== 409 && err.status !== 422) throw err;
        // GitHub has a different version. It may be this very one, if an earlier try got through but its answer didn't.
        await loadLibrary();
        const live = library[slug];
        if (!live || live.text !== text) { if (draft === d) conflict(slug, live, err); return; }
        saved = { content: { sha: live.sha }, commit: {} };
      }
      library[slug] = { text, sha: saved.content.sha, book: BookFile.parse(text) };
      store.drop(DRAFT + d.id);
      watch(title(book), `books/titles/${slug}.html`, saved.commit.sha);
      if (draft === d) back(); else if (!draft) home();
    } catch (err) {
      if (draft === d) says.textContent = `${err.message} Your draft is safe on this device.`;
      if (err.status === 401 && draft === d) says.after(el("div", { className: "acts field" }, button("Put in a new key", () => setup(err.message))));
    } finally {
      busy = false;
      if (go.isConnected) { go.disabled = false; go.textContent = "Publish"; }
    }
  }

  function conflict(slug, live, err) {
    const box = document.getElementById("conflict");
    if (!live) {
      box.replaceChildren(el("div", { className: "notice", role: "alert" }, draft.isNew ? err.message : "This book's file is gone from GitHub, so nothing was saved. Your draft is safe.",
        draft.isNew ? null : el("div", { className: "acts" }, button("Put it back with my version", () => { draft.isNew = true; draft.slug = slug; publish(); }))));
    } else {
      box.replaceChildren(el("div", { className: "notice", role: "alert" },
        "This book was changed somewhere else after you opened it, so nothing was replaced. Your draft is safe.",
        el("details", {}, el("summary", {}, "See the other version"), el("pre", {}, live.text)),
        el("div", { className: "acts" },
          button("Replace it with mine", () => { Object.assign(draft, { sha: live.sha, was: live.text, isNew: false, slug }); changed(); publish(); }),
          button("Drop mine, open the other", () => { if (confirm("Throw away your draft and open the other version?")) { store.drop(DRAFT + draft.id); draft = null; history.replaceState({}, ""); open(slug, "edit"); } }))));
    }
    box.scrollIntoView({ block: "center" });
  }

  // ---------------------------------------------------------------- is it live yet?

  function noticeBox() {
    if (!notice) return null;
    return el("div", { className: "notice", id: "notice", role: "status" }, notice.text, " ", notice.href ? link(notice.label, notice.href) : null);
  }

  function tell(n) {
    notice = n;
    const old = document.getElementById("notice");
    if (old) old.replaceWith(noticeBox());
  }

  /* GitHub's public list of builds says when the site has caught up. No key is sent for this. */
  async function watch(name, address, commit, is = "is") {
    const mine = { text: `${name} ${is} saved. The site is updating, which usually takes a minute or two.` };
    const page = `../${address}?v=${(commit || "").slice(0, 7)}`;
    tell(mine);
    const late = { text: `${name} ${is} saved. The site should have it in a few minutes.`, label: "See the page", href: page };
    if (!commit) return tell(late);
    for (let i = 0; i < 24; i++) {
      await new Promise(done => setTimeout(done, 15000));
      if (notice !== mine) return;     // something newer was published
      let run;
      try {
        const r = await fetch(`${API}/repos/${OWNER}/${REPO}/actions/runs?head_sha=${commit}`, { cache: "no-store" });
        if (r.status === 403 || r.status === 429) break;
        run = ((await r.json()).workflow_runs || [])[0];
      } catch { continue; }
      if (!run || run.status !== "completed") continue;
      if (run.conclusion === "success") return tell({ text: `${name} ${is} live.`, label: "See the page", href: page });
      if (run.conclusion === "cancelled") break;      // a newer update took its place, and includes this one
      return tell({ text: `${name} ${is} saved, but the site couldn't be rebuilt with it. Visitors still see the version from before.`, label: "See what GitHub says", href: run.html_url });
    }
    tell(late);
  }

  const shared = { OWNER, REPO, BRANCH, Problem, el, button, link, show, github, commit, look, setup, watch, home, store, saved, today, fold, field, stars, writing, tell,
    notice: () => notice, trouble: list => { troubles = list; } };
  const games = BoardGames(shared), movies = Movies(shared);

  // ---------------------------------------------------------------- start

  (async () => {
    const was = history.state && history.state.draft;
    if (was) history.replaceState({}, "");
    if (!store.get(KEY)) return setup();
    show(el("h1", { className: "l" }, "Write"), el("p", {}, "Getting your books…"));
    const start = async () => {
      try { await loadLibrary(); } catch (err) {
        if (err.status === 401 || err.status === 403) return setup(err.message);
        return show(el("h1", { className: "l" }, "Write"), el("p", { role: "alert" }, err.message), el("div", { className: "acts field" }, button("Try again", start, "main")));
      }
      home();
      const kept = was && store.draft(was);
      if (kept) resume(kept);
    };
    start();
  })();
})();
