/**
 * AI org tree — layout-only cards (roles, not people).
 */
(function (global) {
  "use strict";

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function byId(rows) {
    const map = {};
    (rows || []).forEach(function (row) {
      map[row.id] = row;
    });
    return map;
  }

  function childrenOf(rows, parentId) {
    return (rows || []).filter(function (row) {
      return row.reports_to === parentId;
    });
  }

  function cardEl(row, opts) {
    const interactive = !!(opts && opts.interactive);
    const el = document.createElement(interactive ? "button" : "article");
    if (interactive) el.type = "button";
    el.className = "org-card status-" + (row.status || "idle").replace(/\s+/g, "-");
    if (row.id === "you") el.classList.add("org-you");
    el.dataset.id = row.id;
    el.innerHTML =
      '<span class="org-blob">' + escapeHtml(row.initials || "?") + "</span>"
      + '<span class="org-meta">'
      + '<span class="org-name"></span>'
      + '<span class="org-role"></span>'
      + '<span class="org-dept"></span>'
      + "</span>"
      + '<span class="org-chip">' + escapeHtml(row.status || "idle") + "</span>";
    el.querySelector(".org-name").textContent = row.callsign || row.id;
    el.querySelector(".org-role").textContent = row.role || "";
    el.querySelector(".org-dept").textContent = row.department || "";
    if (interactive && opts.onSelect) {
      el.addEventListener("click", function () {
        const root = el.closest(".org-rail, .org-stage, .org-stack");
        if (root) {
          root.querySelectorAll(".org-card").forEach(function (card) {
            card.classList.toggle("selected", card === el);
          });
        }
        opts.onSelect(row);
      });
    }
    return el;
  }

  function renderTree(host, rows, opts) {
    if (!host) return;
    host.innerHTML = "";
    const options = opts || {};
    const you = (rows || []).filter(function (row) {
      return row.id === "you";
    })[0];
    const gilvor = (rows || []).filter(function (row) {
      return row.id === "gilvor";
    })[0];
    const reports = childrenOf(rows, "gilvor");

    const stack = document.createElement("div");
    stack.className = "org-stack";
    if (you) stack.appendChild(cardEl(you, options));
    if (you && gilvor) {
      const line = document.createElement("div");
      line.className = "org-line";
      stack.appendChild(line);
    }
    if (gilvor) stack.appendChild(cardEl(gilvor, options));
    if (reports.length) {
      const line = document.createElement("div");
      line.className = "org-line";
      stack.appendChild(line);
      const row = document.createElement("div");
      row.className = "org-row";
      reports.forEach(function (item) {
        row.appendChild(cardEl(item, options));
      });
      stack.appendChild(row);
    }
    host.appendChild(stack);
    return byId(rows);
  }

  global.GilvorOrg = {
    renderTree: renderTree,
    byId: byId,
  };
})(window);
