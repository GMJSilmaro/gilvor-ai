/**
 * GILVOR shell — graph chrome + text ask → spoken line + tool cards.
 */
(function () {
  "use strict";

  const EXAMPLE_PROMPTS = [
    "Brief me on ISMS Finden for today",
    "What’s in my inbox?",
    "Find notes linking ClickUp to BIR EIS",
    "Plan my day across the three clients",
    "Remember: pricing still developing — never invent rates",
    "Research ISMS controls",
    "Hello GILVOR",
  ];

  const state = {
    graph: null,
    payload: null,
    muted: false,
    rotatorIndex: 0,
    session: "gilvor-" + Math.random().toString(36).slice(2, 10),
    asking: false,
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
      ? "<dt>path nodes</dt><dd>" + meta.path.length + "</dd>"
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

  function setModelBadge(show, status) {
    const badge = $("modelBadge");
    if (!show) {
      badge.classList.add("hidden");
      return;
    }
    badge.classList.remove("hidden");
    badge.textContent = status === "error" ? "model error" : "model missing";
  }

  function collectItems(card) {
    const items = [];
    if (!card) return items;
    (card.items || []).forEach(function (it) {
      items.push(it);
    });
    (card.sections || []).forEach(function (sec) {
      items.push({ label: sec.heading, detail: "" });
      (sec.items || []).forEach(function (it) {
        items.push(it);
      });
    });
    (card.suggestions || []).forEach(function (s, i) {
      items.push({ label: "Suggestion " + (i + 1), detail: s });
    });
    (card.open_high_priority || []).forEach(function (it) {
      items.push({ label: "High · " + (it.label || ""), detail: it.detail || "" });
    });
    return items;
  }

  function renderReply(payload) {
    $("spokenLine").textContent = payload.spoken || "";
    setModelBadge(!!payload.model_badge, payload.model_status);

    const stack = $("cardStack");
    stack.innerHTML = "";
    const card = payload.card || {};
    const el = document.createElement("article");
    el.className = "tool-card";
    const items = collectItems(card);
    const note = card.note || card.disclaimer || card.guardrail || "";
    el.innerHTML =
      '<div class="card-head">'
      + '<h3 class="card-title"></h3>'
      + '<span class="card-tool"></span>'
      + "</div>"
      + '<p class="card-sub"></p>'
      + "<ul></ul>"
      + (note ? '<p class="card-note"></p>' : "");
    el.querySelector(".card-title").textContent = card.title || "Card";
    el.querySelector(".card-tool").textContent = payload.tool || card.kind || "";
    el.querySelector(".card-sub").textContent = card.subtitle || "";
    const ul = el.querySelector("ul");
    items.slice(0, 12).forEach(function (it) {
      const li = document.createElement("li");
      li.innerHTML = '<span class="label"></span><span class="detail"></span>';
      li.querySelector(".label").textContent = it.label || "";
      li.querySelector(".detail").textContent = it.detail || "";
      if (it.id && state.graph) {
        li.style.cursor = "pointer";
        li.addEventListener("click", function () {
          state.graph.focusNode(it.id, true);
        });
      }
      ul.appendChild(li);
    });
    if (note) el.querySelector(".card-note").textContent = note;
    stack.appendChild(el);
  }

  async function ask(text) {
    const cleaned = (text || "").trim();
    if (!cleaned || state.asking) return;
    state.asking = true;
    setReactor("thinking");
    setStatus("Thinking…");
    try {
      const res = await fetch("/api/ask", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-GILVOR-Session": state.session,
        },
        body: JSON.stringify({ text: cleaned, session: state.session }),
      });
      const payload = await res.json();
      if (!res.ok) throw new Error(payload.error || ("HTTP " + res.status));
      renderReply(payload);
      setStatus(
        (payload.tool || "converse")
        + " · turns "
        + Math.ceil((payload.turns || []).length / 2)
        + (payload.model_badge ? " · model missing" : "")
      );
      setReactor("idle");
    } catch (err) {
      setReactor("idle");
      setStatus("Ask failed: " + err.message);
      renderReply({
        spoken: "Request failed.",
        tool: "error",
        model_badge: true,
        model_status: "error",
        card: {
          title: "Error",
          subtitle: err.message,
          items: [],
        },
      });
    } finally {
      state.asking = false;
    }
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
      const value = input.value;
      input.value = "";
      ask(value);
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
      ask(input.value);
      input.value = "";
    });
    $("btnPlan").addEventListener("click", function () {
      input.value = "Plan my day across ISMS Finden, BIR EIS, FSM SAS&ME";
      ask(input.value);
      input.value = "";
    });
    $("btnMemory").addEventListener("click", function () {
      input.value = "Show memory";
      ask(input.value);
      input.value = "";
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

      const health = await fetch("/api/health").then(function (r) {
        return r.json();
      }).catch(function () {
        return {};
      });
      setModelBadge(!health.llm_configured, "missing");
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
