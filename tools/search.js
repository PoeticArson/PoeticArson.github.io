// Site search. Runs entirely in the browser using search-index.js (made by build.py).
(function () {
  var idx = window.SEARCH_INDEX;
  var input = document.getElementById("q");
  var out = document.getElementById("results");

  // Lowercase and strip accents one character at a time, so positions still
  // line up with the original text when we cut out a snippet.
  function norm(s) {
    var r = "";
    for (var i = 0; i < s.length; i++) {
      var c = s[i].normalize("NFD")[0].toLowerCase();
      r += c === "’" || c === "‘" ? "'" : c;
    }
    return r;
  }
  function esc(s) {
    return s.replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  // Find q at the start of a word (so "up" doesn't match "cup").
  function findAll(hay, q) {
    var hits = [], from = 0, i;
    while ((i = hay.indexOf(q, from)) !== -1) {
      if (i === 0 || !/[0-9a-z]/.test(hay[i - 1])) hits.push(i);
      from = i + 1;
    }
    return hits;
  }
  function highlight(text, q) {
    var n = norm(text), hits = findAll(n, q), html = "", last = 0;
    hits.forEach(function (i) {
      html += esc(text.slice(last, i)) + "<mark>" + esc(text.slice(i, i + q.length)) + "</mark>";
      last = i + q.length;
    });
    return html + esc(text.slice(last));
  }
  function snippet(text, q, at) {
    var start = Math.max(0, at - 90), end = Math.min(text.length, at + q.length + 140);
    while (start > 0 && text[start - 1] !== " ") start--;
    while (end < text.length && text[end] !== " ") end++;
    return (start > 0 ? "… " : "") + highlight(text.slice(start, end), q) + (end < text.length ? " …" : "");
  }
  function niceDate(d) {
    var m = ["January", "February", "March", "April", "May", "June", "July",
             "August", "September", "October", "November", "December"];
    var p = d.split("-");
    return m[+p[1] - 1] + " " + (p[2] ? +p[2] + ", " : "") + p[0];
  }

  var films = idx.films.map(function (f) {
    return { title: f[0], year: f[1], director: f[2], slug: f[3], score: f[4], stars: f[5],
             nTitle: norm(f[0]), nDirector: norm(f[2]) };
  });
  var bySlug = {};
  films.forEach(function (f) { bySlug[f.slug] = f; });
  var directors = (idx.directors || []).map(function (d) {
    return { name: d[0], slug: d[1], count: d[2], nName: norm(d[0]) };
  });
  var dirSlug = {};
  directors.forEach(function (d) { dirSlug[d.name] = d.slug; });
  function directorLinks(names, q) {
    return names.split(",").map(function (n) {
      n = n.trim();
      var label = highlight(n, q);
      return dirSlug[n] ? "<a href=\"movies/directors/" + dirSlug[n] + ".html\">" + label + "</a>" : label;
    }).join(", ");
  }
  var entries = idx.entries.map(function (e) {
    return { slug: e[0], date: e[1], text: e[2], nText: norm(e[2]) };
  });

  // Books: [title, author(s), slug, stars out of 5 or "", year published, kind]
  var books = (idx.books || []).map(function (b) {
    return { title: b[0], author: b[1], slug: b[2], stars: b[3], year: b[4], kind: b[5],
             nTitle: norm(b[0]), nAuthor: norm(b[1]) };
  });
  var bookSlug = {};
  books.forEach(function (b) { bookSlug[b.slug] = b; });
  var authors = (idx.authors || []).map(function (a) {
    return { name: a[0], slug: a[1], count: a[2], nName: norm(a[0]) };
  });
  // Book reviews and journal entries: [book slug, anchor, date, text]
  entries = entries.concat((idx.bookEntries || []).map(function (e) {
    return { book: e[0], anchor: e[1], date: e[2], text: e[3], nText: norm(e[3]) };
  }));
  // Board games: [title, designer(s), slug, rating out of 10 or "", year published, plays]
  var games = (idx.games || []).map(function (g) {
    return { title: g[0], people: g[1], slug: g[2], rating: g[3], year: g[4], plays: g[5],
             nTitle: norm(g[0]), nPeople: norm(g[1]) };
  });
  var gameSlug = {};
  games.forEach(function (g) { gameSlug[g.slug] = g; });
  // Board game reviews and play notes: [game slug, anchor, date, text]
  entries = entries.concat((idx.gameEntries || []).map(function (e) {
    return { game: e[0], anchor: e[1], date: e[2], text: e[3], nText: norm(e[3]) };
  }));
  function starsHtml(n) {
    return "<span class=\"bstars\" role=\"img\" aria-label=\"" + n + " out of 5 stars\">" +
      "<span class=\"bstars-on\" style=\"width:" + (n / 5 * 100) + "%\" aria-hidden=\"true\">★★★★★</span>" +
      "<span aria-hidden=\"true\">★★★★★</span></span>";
  }

  function run() {
    var raw = input.value.trim(), q = norm(raw);
    var url = new URL(location.href);
    if (raw) url.searchParams.set("q", raw); else url.searchParams.delete("q");
    history.replaceState(null, "", url);
    if (q.length < 2) { out.innerHTML = ""; return; }

    var fm = films.filter(function (f) {
      return findAll(f.nTitle, q).length || findAll(f.nDirector, q).length || f.year === q;
    });
    fm.sort(function (a, b) {
      var ra = a.nTitle === q ? 0 : a.nTitle.indexOf(q) === 0 ? 1 : 2;
      var rb = b.nTitle === q ? 0 : b.nTitle.indexOf(q) === 0 ? 1 : 2;
      // scored films by score; star-only films after them, most stars first
      function key(f) { return f.score !== "" ? 1000 + f.score : f.stars ? f.stars.split("★").length - 1 + (f.stars.indexOf("½") >= 0 ? 0.5 : 0) : 0; }
      return ra - rb || key(b) - key(a);
    });

    var mentions = [];
    entries.forEach(function (e) {
      var hits = findAll(e.nText, q);
      if (hits.length) mentions.push({ e: e, at: hits[0], count: hits.length });
    });
    mentions.sort(function (a, b) { return (a.e.date || "0") < (b.e.date || "0") ? 1 : -1; });

    var bm = books.filter(function (b) {
      return findAll(b.nTitle, q).length || findAll(b.nAuthor, q).length || b.year === q;
    });
    bm.sort(function (a, b) {
      var ra = a.nTitle === q ? 0 : a.nTitle.indexOf(q) === 0 ? 1 : 2;
      var rb = b.nTitle === q ? 0 : b.nTitle.indexOf(q) === 0 ? 1 : 2;
      return ra - rb || (b.stars || 0) - (a.stars || 0) || (a.title < b.title ? -1 : 1);
    });
    var am = authors.filter(function (a) { return findAll(a.nName, q).length; });
    am.sort(function (a, b) { return b.count - a.count || (a.name < b.name ? -1 : 1); });

    var gm = games.filter(function (g) {
      return findAll(g.nTitle, q).length || findAll(g.nPeople, q).length || g.year === q;
    });
    gm.sort(function (a, b) {
      var ra = a.nTitle === q ? 0 : a.nTitle.indexOf(q) === 0 ? 1 : 2;
      var rb = b.nTitle === q ? 0 : b.nTitle.indexOf(q) === 0 ? 1 : 2;
      return ra - rb || b.plays - a.plays || (a.title < b.title ? -1 : 1);
    });

    var dm = directors.filter(function (d) { return findAll(d.nName, q).length; });
    dm.sort(function (a, b) { return b.count - a.count || (a.name < b.name ? -1 : 1); });

    var html = "";
    if (dm.length) {
      html += "<h2>Directors <span class=\"muted\">(" + dm.length + ")</span></h2><ul class=\"film-hits\">";
      dm.slice(0, 50).forEach(function (d) {
        html += "<li><a href=\"movies/directors/" + d.slug + ".html\">" + highlight(d.name, q) + "</a> " +
          "<span class=\"muted\">(" + d.count + " film" + (d.count === 1 ? "" : "s") + ")</span></li>";
      });
      html += "</ul>";
    }
    if (fm.length) {
      html += "<h2>Films <span class=\"muted\">(" + fm.length + ")</span></h2><ul class=\"film-hits\">";
      fm.slice(0, 100).forEach(function (f) {
        var score = f.score !== "" ? " · <span class=\"score\">" + f.score + "</span>"
          : f.stars ? " · <span class=\"stars\" title=\"Letterboxd stars only, not ranked\">" + f.stars + "</span>" : "";
        html += "<li><a href=\"movies/films/" + f.slug + ".html\">" + highlight(f.title, q) + "</a> " +
          "<span class=\"muted\">(" + f.year + ")" + (f.director ? " · " + directorLinks(f.director, q) : "") +
          "</span>" + score + "</li>";
      });
      html += "</ul>";
    }
    if (am.length) {
      html += "<h2>Authors <span class=\"muted\">(" + am.length + ")</span></h2><ul class=\"film-hits\">";
      am.slice(0, 50).forEach(function (a) {
        html += "<li><a href=\"books/authors/" + a.slug + ".html\">" + highlight(a.name, q) + "</a> " +
          "<span class=\"muted\">(" + a.count + " book" + (a.count === 1 ? "" : "s") + ")</span></li>";
      });
      html += "</ul>";
    }
    if (bm.length) {
      html += "<h2>Books <span class=\"muted\">(" + bm.length + ")</span></h2><ul class=\"film-hits\">";
      bm.slice(0, 100).forEach(function (b) {
        html += "<li><a href=\"books/titles/" + b.slug + ".html\">" + highlight(b.title, q) + "</a> " +
          "<span class=\"muted\">" + (b.year ? "(" + b.year + ")" : "") + (b.author ? " · " + highlight(b.author, q) : "") +
          "</span>" + (b.stars !== "" ? " · " + starsHtml(b.stars) : "") + "</li>";
      });
      html += "</ul>";
    }
    if (gm.length) {
      html += "<h2>Board games <span class=\"muted\">(" + gm.length + ")</span></h2><ul class=\"film-hits\">";
      gm.slice(0, 100).forEach(function (g) {
        html += "<li><a href=\"boardgames/games/" + g.slug + ".html\">" + highlight(g.title, q) + "</a> " +
          "<span class=\"muted\">" + (g.year > 1900 ? "(" + g.year + ")" : "") + (g.people ? " · " + highlight(g.people, q) : "") +
          (g.plays ? " · " + g.plays + (g.plays === 1 ? " play" : " plays") : "") + "</span>" +
          (g.rating !== "" ? " · <span class=\"score\">" + g.rating + "</span>" : "") + "</li>";
      });
      html += "</ul>";
    }
    if (mentions.length) {
      html += "<h2>Mentioned in my writing <span class=\"muted\">(" + mentions.length + ")</span></h2>";
      mentions.slice(0, 150).forEach(function (m) {
        var many = m.count > 1 ? " · " + m.count + " mentions" : "";
        if (m.e.book) {
          var b = bookSlug[m.e.book];
          html += "<article class=\"hit\"><h3><a href=\"books/titles/" + b.slug + ".html#" + m.e.anchor + "\">" +
            esc(b.title) + "</a> <span class=\"muted\">" + (b.author ? esc(b.author) : "book") +
            (m.e.date ? " · " + niceDate(m.e.date) : "") + many + "</span></h3><p>" +
            snippet(m.e.text, q, m.at) + "</p></article>";
          return;
        }
        if (m.e.game) {
          var g = gameSlug[m.e.game];
          html += "<article class=\"hit\"><h3><a href=\"boardgames/games/" + g.slug + ".html#" + m.e.anchor + "\">" +
            esc(g.title) + "</a> <span class=\"muted\">board game · " + niceDate(m.e.date) + many + "</span></h3><p>" +
            snippet(m.e.text, q, m.at) + "</p></article>";
          return;
        }
        var f = bySlug[m.e.slug];
        html += "<article class=\"hit\"><h3><a href=\"movies/films/" + f.slug + ".html#" + m.e.date + "\">" +
          esc(f.title) + "</a> <span class=\"muted\">(" + f.year + ") · " + niceDate(m.e.date) +
          (m.count > 1 ? " · " + m.count + " mentions" : "") + "</span></h3><p>" +
          snippet(m.e.text, q, m.at) + "</p></article>";
      });
    }
    out.innerHTML = html || "<p class=\"muted\">Nothing found for “" + esc(raw) + "”.</p>";
  }

  var timer;
  input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(run, 120); });
  input.value = new URLSearchParams(location.search).get("q") || "";
  run();
  input.focus();
})();
