// Click a column header in any <table class="sortable"> to sort by it; click again to reverse.
// A cell's data-sort attribute, if present, is what gets sorted (e.g. a surname, or a number).
// Header attributes: data-type="number" for numeric columns, data-first="desc" to start descending.
// Empty cells always go to the bottom.
(function () {
  document.querySelectorAll("table.sortable").forEach(function (table) {
    var headers = table.tHead.rows[0].cells;
    var tbody = table.tBodies[0];
    Array.prototype.forEach.call(headers, function (th, col) {
      var label = th.textContent;
      th.textContent = "";
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sort";
      btn.textContent = label;
      th.appendChild(btn);
      btn.addEventListener("click", function () {
        var current = th.getAttribute("aria-sort");
        var dir = current ? (current === "ascending" ? "descending" : "ascending")
                          : (th.dataset.first === "desc" ? "descending" : "ascending");
        Array.prototype.forEach.call(headers, function (h) { h.removeAttribute("aria-sort"); });
        th.setAttribute("aria-sort", dir);
        var numeric = th.dataset.type === "number";
        var sign = dir === "ascending" ? 1 : -1;
        var rows = Array.prototype.slice.call(tbody.rows).map(function (row, i) {
          var cell = row.cells[col];
          var raw = cell.dataset.sort !== undefined ? cell.dataset.sort : cell.textContent.trim();
          return { row: row, i: i, empty: raw === "", v: numeric ? parseFloat(raw) : raw.toLowerCase() };
        });
        rows.sort(function (a, b) {
          if (a.empty !== b.empty) return a.empty ? 1 : -1;
          if (a.v < b.v) return -sign;
          if (a.v > b.v) return sign;
          // ties: the row's data-order (its original position) if given, else the current order
          return (+a.row.dataset.order || a.i) - (+b.row.dataset.order || b.i);
        });
        rows.forEach(function (r) { tbody.appendChild(r.row); });
      });
    });
  });
})();
