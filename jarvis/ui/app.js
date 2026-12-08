/**
 * GILVOR shell — inspector, hubs, filters, reactor, ask bar (UI only).
 */
(function () {
  "use strict";

  const EXAMPLE_PROMPTS = [
    "Brief me on ISMS Finden for today",
    "What’s on my calendar before lunch?",
    "Find notes linking ClickUp to BIR EIS",
    "Plan my day across the three clients",
    "Remember: pricing still developing — never invent rates",
    "Who are the hubs in my vault right now?",
  ];

  const state = {
    graph: null,
    payload: null,
    muted: false,
    rotatorIndex: 0,
  };

  function $(id) {
    return document.getElementById(id);
  }

  function setStatus(text) {
    $("statusLine").textContent = text;
  }

  function setReactor(mode) {
    const el = $("reactor");
    const label = $("reactorLabel");
    el.classList.remove("state-idle", "state-listening", "state-thinking", "state-speaking");
    el.classList.add("state-" + mode);
    el.dataset.state = mode;
    el.setAttribute("aria-label", "Reactor " + mode);
    label.textContent = mode;
    document.querySelectorAll(".reactor-states .chip").forEach(function (chip) {
      chip.classList.toggle("active", chip.dataset.reactor === mode);
    });
  }

  function renderInspector(node, meta) {
    const box = $("inspector");
    if (!node) {
      box.className = "inspector empty";
      box.innerHTML = '<p class="muted">Select a node to inspect.</p>';
      return;
    }
    const pathNote = meta && meta.path && meta.path.length
      ? "<dt>path</dt><dd>" + meta.path.length + " nodes</dd>"
      : "";
    box.className = "inspector";
    box.innerHTML =
      '<p class="title"></p>'
      + "<dl>"
      + "<dt>type</dt><dd></dd>"
      + "<dt>degree</dt><dd></dd>"
      + "<dt>size</dt><dd></dd>"
      + "<dt>path</dt><dd class=\"file-path\"></dd>"
      + pathNote
      + "</dl>";
    box.querySelector(".title").textContent = node.title;
    const dds = box.querySelectorAll("dd");
    dds[0].textContent = node.type;
    dds[1].textContent = String(node.degree);
    dds[2].textContent = formatBytes(node.size_bytes);
    dds[3].textContent = node.path;
  }

  function formatBytes(n) {
    if (!n) return "0 B";
    if (n < 1024) return n + " B";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
    return (n / (1024 * 1024)).toFixed(2) + " MB";
  }

  function renderHubs(hubs) {
    const list = $("hubList");
    list.innerHTML = "";
    (hubs || []).forEach(function (hub, i) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.innerHTML =
        "<span>" + (i + 1) + ". " + escapeHtml(hub.title) + "</span>"
        + '<span class="deg">' + hub.degree + "</span>";
      btn.addEventListener("click", function () {
        if (state.graph) state.graph.focusNode(hub.id, true);
        list.querySelectorAll("button").forEach(function (b) {
          b.classList.remove("active");
        });
        btn.classList.add("active");
      });
      li.appendChild(btn);
      list.appendChild(li);
    });
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderFilters(counts) {
    const panel = $("filterPanel");
    panel.innerHTML = "";
    ["md", "txt", "pdf"].forEach(function (type) {
      const count = (counts && counts[type]) || 0;
      const row = document.createElement("label");
      row.className = "filter-row";
      const color = window.GilvorGraph.TYPE_COLORS[type];
      row.innerHTML =
        '<input type="checkbox" checked data-type="' + type + '" />'
        + '<span class="swatch" style="color:' + color + ";background:" + color + '"></span>'
        + "<span>" + type + "</span>"
        + '<span class="count">' + count + "</span>";
      const input = row.querySelector("input");
      input.addEventListener("change", function () {
        row.classList.toggle("off", !input.checked);
        if (state.graph) {
          state.graph.setTypeFilter(type, input.checked);
        }
      });
      panel.appendChild(row);
    });
  }

  function wireReactorChips() {
    document.querySelectorAll(".reactor-states .chip").forEach(function (chip) {
      chip.addEventListener("click", function () {
        setReactor(chip.dataset.reactor);
      });
    });
  }

  function wireAskBar() {
    const input = $("askInput");
    const rotator = $("askRotator");

    function showPrompt() {
      const text = EXAMPLE_PROMPTS[state.rotatorIndex % EXAMPLE_PROMPTS.length];
      rotator.textContent = "Try: " + text;
      if (!input.value) input.placeholder = text;
      state.rotatorIndex += 1;
    }

    showPrompt();
    setInterval(showPrompt, 5000);

    input.addEventListener("keydown", function (ev) {
      if (ev.key !== "Enter") return;
      ev.preventDefault();
      // Step 3 wires tools — UI acknowledgement only for now
      setReactor("thinking");
      setStatus("Ask received (tools arrive in Step 3)");
      setTimeout(function () {
        setReactor("idle");
      }, 900);
    });

    $("btnMic").addEventListener("click", function () {
      setReactor("listening");
      setStatus("Mic UI only — voice arrives in Step 4");
    });
    $("btnMute").addEventListener("click", function () {
      state.muted = !state.muted;
      $("btnMute").classList.toggle("active", state.muted);
      setStatus(state.muted ? "Muted (UI)" : "Unmuted (UI)");
    });
    $("btnBrief").addEventListener("click", function () {
      input.value = "Brief me on today’s client work";
      input.focus();
    });
    $("btnPlan").addEventListener("click", function () {
      input.value = "Plan my day across ISMS Finden, BIR EIS, FSM SAS&ME";
      input.focus();
    });
    $("btnMemory").addEventListener("click", function () {
      input.value = "What should I remember from this week?";
      input.focus();
    });
  }

  function initGraph(payload) {
    const canvas = $("graphCanvas");
    state.graph = new window.GilvorGraph.GraphView(canvas, {
      onSelect: function (node, meta) {
        renderInspector(node, meta);
        if (node) {
          setStatus("Focused · " + node.title);
        }
      },
      onHover: function (node) {
        if (node) setStatus("Hover · " + node.title + " · degree " + node.degree);
      },
    });
    state.graph.setData(payload);
    state.graph.start();
  }

  async function boot() {
    wireReactorChips();
    wireAskBar();
    setReactor("idle");

    try {
      setStatus("Loading vault graph…");
      const res = await fetch("/api/graph");
      if (!res.ok) throw new Error("HTTP " + res.status);
      const payload = await res.json();
      state.payload = payload;
      renderFilters(payload.counts || {});
      renderHubs(payload.hubs || []);
      initGraph(payload);
      const demo = payload.demo ? "demo" : "live";
      setStatus(
        "Vault ready · " + payload.total + " nodes · " + (payload.edges || []).length
        + " edges · " + demo
      );
    } catch (err) {
      setStatus("Failed to load graph: " + err.message);
      renderInspector(null);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
