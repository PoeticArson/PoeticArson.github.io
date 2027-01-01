/* The board games part of the Write page: choose a BG Stats export, look over what would change, publish it.
   The export is read here and dropped. Only what bgstats.js lets through is shown for publishing or sent.
   write.js hands over its own helpers as `w`. */
"use strict";
const BoardGames = w => {
  const { el, button, link, show } = w, FOLDER = "data/boardgames";
  const SIZE = 450;            // covers fit in a square this big, as in tools/covers_from_bgg.py
  let live = null;             // what's on GitHub: { head, tree, plays, games, extras, ids, covers, skip }
  let data = null;             // the export, in memory only, and only while this screen is open
  let result = null;           // what the files would become, and how that differs
  let pictures = new Map();    // game id -> { blob, url } for covers chosen here
  let sure = false, busy = false;

  const plural = (n, one, many = one + "s") => `${n.toLocaleString()} ${n === 1 ? one : many}`;
  const niceDate = d => new Date(d + "T12:00:00").toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });

  function leave() {
    for (const p of pictures.values()) URL.revokeObjectURL(p.url);
    live = data = result = null;
    pictures = new Map();
    sure = false;
  }

  // ---------------------------------------------------------------- GitHub

  async function load() {
    const file = name => `object(expression: "${w.BRANCH}:${FOLDER}/${name}") { ... on Blob { oid text isTruncated } }`;
    const query = `{ repository(owner: "${w.OWNER}", name: "${w.REPO}") {
      ref(qualifiedName: "refs/heads/${w.BRANCH}") { target { oid ... on Commit { tree { oid } } } }
      plays: ${file("plays.csv")} games: ${file("games.csv")} extras: ${file("bgg_extras.csv")} skip: ${file("no_cover.txt")}
      covers: object(expression: "${w.BRANCH}:${FOLDER}/covers") { ... on Tree { entries { name } } } } }`;
    const reply = await w.github("/graphql", { method: "POST", body: JSON.stringify({ query }) }), r = reply.data && reply.data.repository;
    if (!r || !r.ref || !r.plays || !r.games || [r.plays, r.games, r.extras].some(f => f && (f.isTruncated || f.text === null)))
      throw new w.Problem("GitHub didn't send all of the board game data. Try again in a few minutes.");
    live = { head: r.ref.target.oid, tree: r.ref.target.tree.oid, plays: BGStats.readCsv(r.plays.text), games: BGStats.readCsv(r.games.text),
      extras: r.extras ? BGStats.readCsv(r.extras.text) : [], ids: [r.plays.oid, r.games.oid, r.extras && r.extras.oid].join(),
      covers: new Set(((r.covers || {}).entries || []).map(e => e.name.replace(/\.\w+$/, ""))), skip: new Set(r.skip ? r.skip.text.split(/\s+/) : []) };
  }

  function work() {
    const made = BGStats.convert(data, live.games, live.extras);
    result = { ...made, playDiff: BGStats.comparePlays(live.plays, made.plays), gameDiff: BGStats.compareGames(live.games, made.games),
      bare: made.games.filter(g => !live.covers.has(g.id) && !live.skip.has(g.id)) };
    result.changed = [result.playDiff, result.gameDiff].some(d => d.added.length || d.changed.length || d.gone.length);
  }

  // ---------------------------------------------------------------- choosing the file

  const section = () => el("section", {}, el("h2", {}, "Board games"),
    el("p", {}, "Bring in your latest plays, ratings and reviews from BG Stats."),
    el("div", { className: "acts field" }, button("Update from BG Stats", () => { leave(); history.pushState({ games: true }, ""); choose(); scrollTo(0, 0); })));

  function choose(problem) {
    const says = el("p", { className: "problem", role: "alert" }, problem || "");
    const input = el("input", { type: "file", id: "export", onchange: async () => {
      const file = input.files[0];
      if (!file) return;
      says.textContent = "";
      input.disabled = true;
      wait.textContent = "Reading it…";
      try {
        data = BGStats.open(await file.text());
        await load();
        try { work(); } catch { throw new Error("Something in this export isn't as expected, so nothing was changed. Make a new export and try again."); }
        if (!input.isConnected) return leave();       // went back in the meantime
        // An export holds every play. One with far fewer is the wrong file, or not all of it.
        if (result.plays.length < live.plays.length / 2)
          throw new Error(`This export has ${plural(result.plays.length, "play")}, and your site has ${live.plays.length.toLocaleString()}. It doesn't look like all of them, so nothing was changed.`);
        review();
        scrollTo(0, 0);
      } catch (err) {
        if (err.status === 401) return w.setup(err.message);
        leave();
        if (input.isConnected) choose(err.message);
      }
    } });
    const wait = el("p", { role: "status" });
    show(button("← Back", () => history.back(), "plain"), el("h1", { className: "m" }, "Board games"),
      el("p", {}, "Export all your data from BG Stats to a file, then choose that file here."),
      el("label", { className: "field", htmlFor: "export" }, el("span", { className: "name" }, "BG Stats export"), input,
        el("span", { className: "hint" }, "It's read on this device and never uploaded. Your site only gets the date, game, number of players, whether you won, length and your notes, plus your ratings and reviews.")),
      wait, says);
  }

  // ---------------------------------------------------------------- looking it over

  const LABELS = { date: "date", game: "title", title: "title", players: "players", won: "win", new: "new to me", minutes: "length", note: "note",
    year: "year", designers: "designers", rating: "rating", owned: "owned", review: "review" };

  function playRow(p, was) {
    const facts = [niceDate(p.date), plural(+p.players, "player"), p.won ? "won" : "", p.new ? "new to me" : "", p.minutes ? `${p.minutes} minutes` : ""].filter(Boolean).join(", ");
    return el("li", {}, el("b", {}, p.game), facts, was ? el("span", { className: "hint" }, "Changed: " + BGStats.PLAY_FIELDS.filter(f => was[f] !== p[f]).map(f => LABELS[f]).join(", ")) : null,
      p.note ? el("p", { className: "said" }, p.note) : p.held ? el("span", { className: "hint" }, "Your note is left out: it has someone's last name or username in it.") : null);
  }

  function gameRow(g, was) {
    const fields = was ? BGStats.GAME_FIELDS.filter(f => was[f] !== g[f]) : [];
    const what = was ? fields.map(f => f === "rating" ? `rating ${was.rating || "none"} to ${g.rating || "none"}` : f === "owned" ? (g.owned ? "now owned" : "no longer owned") : LABELS[f]).join(", ")
      : [g.rating ? `rated ${g.rating}` : "", g.owned ? "owned" : ""].filter(Boolean).join(", ");
    return el("li", {}, el("b", {}, g.title), what, (!was || fields.includes("review")) && g.review ? el("p", { className: "said" }, g.review) : null);
  }

  /* A list that only shows its first few rows until it's opened */
  function list(heading, rows, few = 15) {
    if (!rows.length) return null;
    const ul = part => el("ul", { className: "changes" }, part);
    return el("section", {}, el("h2", {}, heading), ul(rows.slice(0, few)),
      rows.length > few ? el("details", {}, el("summary", {}, `Show ${rows.length - few} more`), ul(rows.slice(few))) : null);
  }

  async function shrink(file) {
    const whole = await createImageBitmap(file), k = Math.min(1, SIZE / Math.max(whole.width, whole.height));
    const canvas = el("canvas", { width: Math.round(whole.width * k), height: Math.round(whole.height * k) });
    const small = await createImageBitmap(whole, { resizeWidth: canvas.width, resizeHeight: canvas.height, resizeQuality: "high" }), pen = canvas.getContext("2d");
    pen.fillStyle = "#fff";
    pen.fillRect(0, 0, canvas.width, canvas.height);
    pen.drawImage(small, 0, 0);
    const blob = await new Promise(done => canvas.toBlob(done, "image/jpeg", .82));
    if (!blob) throw new Error("no picture");
    return blob;
  }

  function coverRow(g) {
    const row = el("li", {}), draw = problem => {
      const mine = pictures.get(g.id), bgg = result.pictures[g.id];
      const input = el("input", { type: "file", accept: "image/*", onchange: async () => {
        if (!input.files[0]) return;
        try {
          const blob = await shrink(input.files[0]);
          if (mine) URL.revokeObjectURL(mine.url);
          pictures.set(g.id, { blob, url: URL.createObjectURL(blob) });
          draw();
          ready();
        } catch { draw("This browser can't open that picture. Try a JPEG or PNG."); }
      } });
      row.replaceChildren(mine || bgg ? el("img", { src: mine ? mine.url : bgg, alt: "", loading: "lazy" }) : el("span", { className: "none" }),
        el("div", {}, el("b", {}, g.title), mine ? "This cover will be added." : bgg ? ["Save ", link("BoardGameGeek's picture", bgg), " to this device, then choose it."] : "Choose a picture of the box.",
          el("label", { className: "pickfile" }, el("span", { className: "name" }, mine ? "Use a different picture" : "Choose the picture"), input),
          problem ? el("span", { className: "problem" }, problem) : null));
    };
    draw();
    return row;
  }

  function ready() {
    const go = document.getElementById("publish");
    if (go) go.disabled = busy || !(result.changed || pictures.size) || (result.playDiff.gone.length > 0 && !sure);
  }

  function review(message) {
    const { playDiff: p, gameDiff: g, held, bare } = result, newest = [...p.added].reverse();
    const gone = p.gone.length ? el("div", { className: "notice" }, `${plural(p.gone.length, "play")} on your site ${p.gone.length === 1 ? "isn't" : "aren't"} in this export, and would be removed:`,
      el("ul", {}, p.gone.slice(-10).reverse().map(r => el("li", {}, `${r.game}, ${niceDate(r.date)}`))), p.gone.length > 10 ? `and ${p.gone.length - 10} more.` : null,
      el("label", { className: "check" }, el("input", { type: "checkbox", checked: sure, onchange: e => { sure = e.target.checked; ready(); } }), "Yes, remove them")) : null;
    const fresh = new Set(g.added.map(r => r.id)), covers = bare.filter(r => fresh.has(r.id)), older = bare.filter(r => !fresh.has(r.id));
    const sum = [p.added.length ? plural(p.added.length, "new play") : "", p.changed.length ? plural(p.changed.length, "changed play") : "",
      p.gone.length ? plural(p.gone.length, "play") + " to remove" : "",
      g.added.length ? plural(g.added.length, "new game") : "", g.changed.length ? plural(g.changed.length, "updated game") : "", g.gone.length ? plural(g.gone.length, "game") + " to remove" : ""].filter(Boolean);
    show(button("← Back", () => history.back(), "plain"), el("h1", { className: "m" }, "Board games"),
      message ? el("p", { className: "notice", role: "status" }, message) : null,
      el("p", {}, result.changed ? `${sum.join(", ")}. Nothing is published yet.` : "Your site already has everything in this export."),
      result.changed ? el("p", {}, "Read the notes below as a visitor would. Players' full names are cut to first names, and a note with a last name by itself is left out. Someone who isn't a player in BG Stats won't be caught.") : null,
      gone,
      held.length ? el("details", {}, el("summary", {}, `${plural(held.length, "note")} left out to protect someone's name`),
        el("p", {}, "These use a player's last name or BoardGameGeek username. The rest of the play is still published. To include one, reword it in BG Stats and export again."),
        el("ul", {}, held.map(h => el("li", {}, h)))) : null,
      list("New plays", newest.map(r => playRow(r))), list("Changed plays", p.changed.map(([was, r]) => playRow(r, was))),
      list("New games", g.added.map(r => gameRow(r))), list("Updated games", g.changed.map(([was, r]) => gameRow(r, was))), list("Games removed", g.gone.map(r => gameRow(r))),
      covers.length ? el("section", {}, el("h2", {}, "Covers for new games"), el("p", {}, "Optional. You can add these another time."), el("ul", { className: "found" }, covers.map(coverRow))) : null,
      older.length ? el("details", {}, el("summary", {}, `${plural(older.length, "older game")} without a cover`), el("ul", { className: "found" }, older.map(coverRow))) : null,
      el("div", { className: "acts end" }, button("Publish", publish, "main", { id: "publish" }), button("Choose another file", () => { leave(); choose(); }, "plain")),
      el("p", { id: "trouble", className: "problem", role: "alert" }));
    ready();
  }

  // ---------------------------------------------------------------- publishing

  const toBase64 = blob => new Promise((done, failed) => {
    const r = new FileReader();
    r.onload = () => done(r.result.slice(r.result.indexOf(",") + 1));
    r.onerror = failed;
    r.readAsDataURL(blob);
  });

  /* Everything goes in one commit, so the site never has plays without their games. */
  async function commit(files, message) {
    const at = `/repos/${w.OWNER}/${w.REPO}/git`, post = (path, body, method = "POST") => w.github(at + path, { method, body: JSON.stringify(body) });
    const tree = [];
    for (const [path, blob] of files) {
      const { sha } = await post("/blobs", { content: await toBase64(blob), encoding: "base64" });
      tree.push({ path: `${FOLDER}/${path}`, mode: "100644", type: "blob", sha });
    }
    for (let tries = 0; ; tries++) {
      const made = await post("/trees", { base_tree: live.tree, tree });
      const c = await post("/commits", { message, tree: made.sha, parents: [live.head], author: w.AUTHOR, committer: w.AUTHOR });
      try { await post(`/refs/heads/${w.BRANCH}`, { sha: c.sha, force: false }, "PATCH"); return c.sha; } catch (err) {
        // Something else was saved in the meantime (the nightly sync, a book). Build on top of it, unless it was board games.
        if ((err.status !== 422 && err.status !== 409) || tries > 2) throw err;
        const ids = live.ids;
        await load();
        if (live.ids !== ids) return null;
      }
    }
  }

  async function publish() {
    if (busy) return;
    const go = document.getElementById("publish"), says = document.getElementById("trouble"), ids = live.ids;
    const done = sha => { w.watch("Your board games", "boardgames/index.html", sha, "are"); if (go.isConnected) { leave(); history.back(); } };
    busy = true;
    go.disabled = true; go.textContent = "Publishing…"; says.textContent = "";
    try {
      await load();
      if (live.ids === ids) {
        const files = [...pictures].map(([id, p]) => [`covers/${id}.jpg`, p.blob]);
        if (result.changed) files.push(["plays.csv", new Blob([BGStats.writeCsv(BGStats.PLAY_FIELDS, result.plays)])], ["games.csv", new Blob([BGStats.writeCsv(BGStats.GAME_FIELDS, result.games)])]);
        const n = result.playDiff.added.length;
        const sha = await commit(files, `Board games: ${n ? plural(n, "new play") : result.changed ? "update from BG Stats" : plural(pictures.size, "cover")}`);
        if (sha) return done(sha);
      }
      // The files changed since this was worked out. If they now match, an earlier try got through without its answer.
      if (!data) return;
      work();
      for (const id of [...pictures.keys()]) if (live.covers.has(id)) pictures.delete(id);
      if (!result.changed && !pictures.size) return done("");
      if (go.isConnected) { sure = false; busy = false; review("Your board games were changed somewhere else in the meantime, so this has been worked out again. Look it over, then publish."); scrollTo(0, 0); }
    } catch (err) {
      if (!go.isConnected) return;
      says.textContent = err.status ? `${err.message} Nothing was published.` : `${err.message} Publishing again is safe: it checks first whether anything got through.`;
      if (err.status === 401) says.after(el("div", { className: "acts field" }, button("Put in a new key", () => { leave(); w.setup(err.message); })));
    } finally {
      busy = false;
      if (go.isConnected) { go.textContent = "Publish"; ready(); }
    }
  }

  return { section, leave };
};
