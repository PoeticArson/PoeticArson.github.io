/* The movies part of the Write page: start the Letterboxd sync, and fix viewings that it no longer updates.
   write.js hands over its own helpers as `w`. */
"use strict";
const Movies = w => {
  const { el, button, link, show, store } = w, DRAFT = "write.film.", VIEWINGS = "data/viewings.csv", FILMS = "data/films.csv";
  let live = null;         // what's on GitHub: { head, tree, ids, viewings, films, synced }
  let draft = null;        // the viewing being edited: { raw, row, now, saved }
  let busy = false, syncing = false;

  const niceDate = d => new Date(d + "T12:00:00").toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });
  const name = row => `${row.title} (${row.year})`;
  const id = row => row.letterboxd_id || row.letterboxd_entry || [row.date, row.title, row.year].join("|");
  const rating = row => row.score || (row.stars ? "★".repeat(Math.floor(row.stars)) + (row.stars % 1 ? "½" : "") : "not rated");

  function leave() { live = draft = null; }

  async function load() {
    const file = path => `object(expression: "${w.BRANCH}:${path}") { ... on Blob { oid text isTruncated } }`;
    const query = `{ repository(owner: "${w.OWNER}", name: "${w.REPO}") { ref(qualifiedName: "refs/heads/${w.BRANCH}") { target { oid ... on Commit { tree { oid } } } }
      viewings: ${file(VIEWINGS)} films: ${file(FILMS)} } }`;
    const reply = await w.github("/graphql", { method: "POST", body: JSON.stringify({ query }) }), r = reply.data && reply.data.repository;
    if (!r || !r.ref || [r.viewings, r.films].some(f => !f || f.isTruncated || !f.text)) throw new w.Problem("GitHub didn't send the whole movie log. Try again in a few minutes.");
    const viewings = Csv.table(r.viewings.text);
    live = { head: r.ref.target.oid, tree: r.ref.target.tree.oid, ids: r.viewings.oid + r.films.oid, viewings, films: Csv.table(r.films.text), synced: FilmLog.synced(viewings.rows) };
  }

  // ---------------------------------------------------------------- on the first screen

  const drafts = () => store.list(DRAFT).filter(d => d.now);

  function section() {
    return el("section", {}, el("h2", {}, "Movies"),
      el("p", {}, "Log and review on Letterboxd. Your site picks it up each night, or right away if you press Sync now."),
      drafts().length ? el("ul", { className: "changes" }, drafts().map(d => el("li", {}, el("b", {}, name(d.row)), "Not published yet",
        el("div", { className: "acts" }, button("Continue", () => enter(d)), button("Throw away", () => {
          if (confirm(`Throw away your unpublished changes to ${name(d.row)}? This can't be undone.`)) { store.drop(DRAFT + id(d.row)); w.home(); } }))))) : null,
      el("div", { className: "acts field" }, button(syncing ? "Syncing…" : "Sync now", sync, "", { disabled: syncing, id: "sync" }), button("Fix an older review", () => { history.pushState({ movies: true }, ""); find(); scrollTo(0, 0); })));
  }

  /* Starts the workflow in .github/workflows/deploy.yml, then follows it in GitHub's public list of runs. */
  async function sync() {
    if (syncing) return;
    syncing = true;
    const runs = `/actions/runs?event=repository_dispatch&per_page=1`, say = n => { w.tell(n); return n; };
    let mine = say({ text: "Asking GitHub to read your Letterboxd…" });
    w.home();
    scrollTo(0, 0);
    const end = n => {
      syncing = false;
      if (w.notice() === mine) w.tell(n);       // unless something published since has its own news
      const again = document.getElementById("sync");
      if (again) { again.disabled = false; again.textContent = "Sync now"; }
    };
    const started = { text: "The sync has started. Your site should have anything new in a few minutes." };
    try {
      const before = await w.look(runs).catch(() => null), last = before && (before.workflow_runs || [])[0];
      await w.github(`/repos/${w.OWNER}/${w.REPO}/dispatches`, { method: "POST", body: JSON.stringify({ event_type: "sync-letterboxd" }) });
      if (!before) return end(started);
      if (w.notice() === mine) mine = say({ text: "Reading your Letterboxd. This usually takes a minute or two, and you can carry on in the meantime." });
      for (let i = 0; i < 24; i++) {
        await new Promise(done => setTimeout(done, 15000));
        let run;
        try { run = ((await w.look(runs)).workflow_runs || [])[0]; } catch (err) { if (err.status) break; continue; }
        if (!run || (last && run.id === last.id) || run.status !== "completed") continue;
        if (run.conclusion !== "success") return end({ text: "The sync didn't finish. Your site is unchanged.", label: "See what GitHub says", href: run.html_url });
        const jobs = (await w.look(`/actions/runs/${run.id}/jobs`)).jobs || [], built = jobs.find(j => j.name === "build");
        return end(built && built.conclusion === "skipped" ? { text: "Nothing new on Letterboxd. If you only just logged something, give Letterboxd a few minutes and try again." }
          : { text: "Your movies are up to date.", label: "See the page", href: `../movies/index.html?v=${run.id}` });
      }
      end(started);
    } catch (err) {
      end({ text: err.message });
    }
  }

  // ---------------------------------------------------------------- finding a viewing

  async function find(problem) {
    draft = null;
    const wait = el("p", { role: "status" }, problem ? "" : "Getting your movie log…");
    const top = [button("← Back", () => history.back(), "plain"), el("h1", { className: "m" }, "Fix a review")];
    show(top, problem ? el("p", { className: "problem", role: "alert" }, problem) : null, wait);
    try { await load(); } catch (err) {
      if (!wait.isConnected) return;
      if (err.status === 401) return w.setup(err.message);
      return show(top, el("p", { role: "alert" }, err.message), el("div", { className: "acts field" }, button("Try again", () => find(), "main")));
    }
    if (!wait.isConnected) return;
    const directors = new Map(live.films.rows.map(f => [name(f.row), f.row.director]));
    const hay = new Map(live.viewings.rows.map(r => [r, " " + w.fold([r.row.title, r.row.year, directors.get(name(r.row)) || ""].join(" ")).replace(/[^\p{L}\p{N}]+/gu, " ")]));
    const results = el("div", { "aria-live": "polite" }), box = el("input", { type: "search", autocomplete: "off" });
    const list = () => {
      const words = w.fold(box.value).split(/[^\p{L}\p{N}]+/u).filter(Boolean);
      const hits = words.length ? FilmLog.newestFirst(live.viewings.rows).filter(r => words.every(x => hay.get(r).includes(" " + x))) : [];
      results.replaceChildren(...(hits.length ? [el("ul", { className: "changes" }, hits.slice(0, 20).map(row)), hits.length > 20 ? el("p", {}, `And ${hits.length - 20} more. Type a little more to narrow it down.`) : ""]
        : [words.length ? el("p", { className: "field" }, "No film you've logged matches that.") : ""]));
    };
    box.addEventListener("input", list);
    show(top, problem ? el("p", { className: "problem", role: "alert" }, problem) : null,
      el("label", { className: "field" }, el("span", { className: "name" }, "Film or director"), box), results);
  }

  function row(r) {
    const { row } = r, text = FilmLog.open(row).review.replace(/<[^>]+>/g, "").replace(/\s+/g, " ").trim();
    const there = row.letterboxd_entry || (live.films.rows.find(f => name(f.row) === name(row)) || { row: {} }).row.letterboxd;
    const edit = label => button(label, () => start(r), label === "Edit" ? "" : "plain");
    return el("li", {}, el("b", {}, name(row)), `${niceDate(row.date)}, ${rating(row)}`,
      text ? el("p", { className: "said" }, text.length > 110 ? text.slice(0, 110).replace(/\s\S*$/, "") + "…" : text) : null,
      live.synced.has(r.raw) ? [el("span", { className: "hint" }, "One of your newest 10, so Letterboxd still updates it. Change it there, then press Sync now."),
        el("div", { className: "acts" }, /^https:\/\/(boxd\.it|letterboxd\.com)\//.test(there || "") ? link("Open Letterboxd", there, "button") : null)]
        : el("div", { className: "acts" }, edit("Edit")));
  }

  function start(r) {
    const kept = store.list(DRAFT).find(d => d.now && id(d.row) === id(r.row));
    enter(kept || { raw: r.raw, row: r.row, now: FilmLog.open(r.row), saved: 0 });
  }

  function enter(d) {
    draft = d;
    w.trouble([]);
    if (!(history.state && history.state.movies)) history.pushState({ movies: true }, "");
    editor(d.saved ? "Picked up where you left off. This isn't published yet." : "");
    scrollTo(0, 0);
  }

  // ---------------------------------------------------------------- the editor

  function changed() {
    draft.saved = Date.now();
    w.saved(store.set(DRAFT + id(draft.row), JSON.stringify(draft)));
  }

  function editor(message) {
    const { row, now } = draft, put = (k, v) => { now[k] = v; changed(); };
    const text = (k, more = {}) => { const input = el("input", { type: "text", value: now[k], ...more, oninput: () => put(k, input.value) }); return input; };
    const check = (k, label) => { const box = el("input", { type: "checkbox", checked: now[k], onchange: () => put(k, box.checked) }); return el("label", { className: "check" }, box, label); };
    const date = el("input", { type: "date", value: now.date, max: w.today(), oninput: () => put("date", date.value) });
    const title = el("h1", { className: row.title.length > 30 ? "s" : "m" }, row.title);
    title.style.setProperty("--w", Math.max(...row.title.split(/\s+/).map(x => x.length), 6));
    show(button("← Back", () => history.back(), "plain"), title, el("p", {}, `${row.year}, watched ${niceDate(row.date)}`),
      message ? el("p", { className: "notice", role: "status" }, message) : null, el("div", { id: "conflict" }),
      el("p", {}, "This changes your site only. Your Letterboxd entry stays as it is."),
      el("div", { className: "pairs" }, w.field("score", "Score out of 100", text("score", { className: "short", inputMode: "numeric" }), "Blank if you only gave it stars."),
        w.field("note", "Note beside the score (optional)", text("note", { placeholder: "like down from 90" }))),
      w.stars("stars", now.stars, v => put("stars", v)),
      w.writing("review", "Review", now.review, v => put("review", v), "", { html: FilmLog.html, tools: [["Italic", "<i>", "</i>"], ["Bold", "<b>", "</b>"], ["Quote", "<blockquote>", "</blockquote>"]] }),
      check("spoilers", "The review contains spoilers"), check("rewatch", "This was a rewatch"),
      w.field("date", "Watched on", date),
      el("div", { className: "acts end" }, button("Publish", publish, "main", { id: "publish" }), el("span", { id: "saved", role: "status" }, draft.saved ? "Draft saved on this device." : "")),
      el("p", { id: "trouble", className: "problem", role: "alert" }));
  }

  // ---------------------------------------------------------------- publishing

  async function publish() {
    if (busy) return;
    const d = draft, wrong = FilmLog.problems(d.now, w.today());
    w.trouble(wrong);
    if (wrong.length) {
      editor();
      document.getElementById("trouble").textContent = "Something above needs fixing first.";
      const first = document.querySelector("#write .problem:not(#trouble)");
      if (first) first.closest(".field").scrollIntoView({ block: "center" });
      return;
    }
    const says = () => document.getElementById("trouble"), row = FilmLog.apply(d.row, d.now);
    if (Object.keys(row).every(k => row[k] === d.row[k])) { says().textContent = "Nothing has changed yet, so there's nothing to publish."; return; }
    editor();       // clears any earlier mistakes from the screen
    const go = document.getElementById("publish");
    busy = true;
    go.disabled = true; go.textContent = "Publishing…";
    const done = sha => {
      store.drop(DRAFT + id(d.row));
      w.watch(name(row), `movies/films/${BookFile.slugify(`${row.title} ${row.year}`)}.html`, sha);
      if (draft === d && go.isConnected) { leave(); history.back(); }
    };
    try {
      const entry = () => live.viewings.rows.find(r => r.raw === d.raw);
      let files, sha = null;
      const make = () => {
        const at = entry();
        if (!at) return null;
        const text = FilmLog.save(live.viewings, live.films, at, row);
        files = [[VIEWINGS, new Blob([text.viewings])], ...(text.films ? [[FILMS, new Blob([text.films])]] : [])];
        return files;
      };
      await load();
      // The sync may save something else at the same moment. Put this change into the newest log, never an old copy of it.
      for (let tries = 0; tries < 4 && !sha && make(); tries++) {
        const ids = live.ids;
        sha = await w.commit(live, async () => { await load(); return live.ids === ids ? live : null; }, files, `Update ${name(row)}`);
      }
      if (sha) return done(sha);
      const mine = Csv.line(live.viewings.fields, row);
      if (live.viewings.rows.some(r => Csv.line(live.viewings.fields, r.row) === mine)) return done("");    // an earlier try got through without its answer
      if (go.isConnected) conflict(d);
    } catch (err) {
      if (!go.isConnected) return;
      says().textContent = `${err.message} Your draft is safe on this device.`;
      if (err.status === 401) says().after(el("div", { className: "acts field" }, button("Put in a new key", () => w.setup(err.message))));
    } finally {
      busy = false;
      if (go.isConnected) { go.disabled = false; go.textContent = "Publish"; }
    }
  }

  function conflict(d) {
    const other = live.viewings.rows.find(r => id(r.row) === id(d.row)), box = document.getElementById("conflict");
    box.replaceChildren(el("div", { className: "notice", role: "alert" }, other ? "This entry was changed somewhere else after you opened it, so nothing was replaced. Your draft is safe."
      : "This entry isn't in your movie log any more, so nothing was saved. Your draft is safe.",
      other ? [el("details", {}, el("summary", {}, "See the other version"), el("pre", {}, other.row.review || "No review")),
        el("div", { className: "acts" }, button("Replace it with mine", () => { Object.assign(d, { raw: other.raw, row: other.row }); changed(); publish(); }),
          button("Drop mine, open the other", () => { if (confirm("Throw away your draft and open the other version?")) { store.drop(DRAFT + id(d.row)); draft = { raw: other.raw, row: other.row, now: FilmLog.open(other.row), saved: 0 }; editor(); } }))] : null));
    box.scrollIntoView({ block: "center" });
  }

  return { section, leave };
};
