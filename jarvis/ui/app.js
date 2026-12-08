/**
 * GILVOR shell — graph + text ask + voice reactor wiring.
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
    voice: null,
    voiceConfigured: false,
    health: null,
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

  function showVoiceAlert(message) {
    const el = $("voiceAlert");
    el.textContent = message;
    el.classList.remove("hidden");
  }

  function clearVoiceAlert() {
    const el = $("voiceAlert");
    el.textContent = "";
    el.classList.add("hidden");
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

  async function ask(text, opts) {
    const options = opts || {};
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
      let modelNote = "";
      if (payload.model_badge) {
        if (payload.model_status === "error") {
          modelNote = " · model error";
          if (payload.model_detail) modelNote += " (" + payload.model_detail + ")";
        } else {
          modelNote = " · model missing";
        }
      }
      setStatus(
        (payload.tool || "converse")
        + " · turns "
        + Math.ceil((payload.turns || []).length / 2)
        + modelNote
      );
      if (options.speak !== false && state.voice && !state.muted) {
        await state.voice.speakText(payload.spoken || "");
      } else {
        setReactor("idle");
      }
    } catch (err) {
      setReactor("idle");
      setStatus("Ask failed: " + err.message);
      if (err.message && /model/i.test(err.message)) {
        showVoiceAlert("MODEL UNAVAILABLE — " + err.message);
      }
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

  function initMicBars() {
    const host = $("micBars");
    host.innerHTML = "";
    for (let i = 0; i < 12; i += 1) {
      host.appendChild(document.createElement("span"));
    }
  }

  function paintMicBars(level) {
    const bars = $("micBars").querySelectorAll("span");
    const n = bars.length;
    const lit = Math.max(0, Math.min(n, Math.round(level * n * 8)));
    for (let i = 0; i < n; i += 1) {
      const h = 12 + ((i + 1) / n) * 88 * Math.min(1, level * 6);
      bars[i].style.height = (i < lit ? h : 12) + "%";
      bars[i].classList.toggle("on", i < lit);
    }
  }

  function wireVoice() {
    initMicBars();
    const caption = $("liveCaption");
    const micBtn = $("btnMic");

    state.voice = new window.GilvorVoice.VoiceController({
      state: function (payload) {
        setReactor(payload.state || "idle");
        micBtn.classList.toggle("listening", payload.state === "listening");
      },
      level: function (payload) {
        paintMicBars(payload.level || 0);
      },
      caption: function (payload) {
        caption.textContent = payload.text || "";
        caption.classList.toggle("active", !!payload.text);
      },
      transcript: function (payload) {
        clearVoiceAlert();
        $("askInput").value = payload.text || "";
        ask(payload.text, { speak: true });
      },
      error: function (payload) {
        showVoiceAlert(payload.message || "VOICE ERROR");
        setStatus(payload.message || "Voice error");
        setReactor("idle");
        micBtn.classList.remove("listening");
      },
    });

    micBtn.addEventListener("click", function () {
      clearVoiceAlert();
      if (!state.voiceConfigured) {
        showVoiceAlert(
          "VOICE UNAVAILABLE — ELEVENLABS_API_KEY missing. "
          + "Copy jarvis/.env.example → jarvis/.env, set the key, keep the file private to your user, restart."
        );
        setReactor("idle");
        return;
      }
      state.voice.toggleListening();
    });

    $("btnMute").addEventListener("click", function () {
      state.muted = !state.muted;
      $("btnMute").classList.toggle("active", state.muted);
      if (state.voice) state.voice.setMuted(state.muted);
      setStatus(state.muted ? "Muted (TTS off)" : "Unmuted");
    });

    window.addEventListener("keydown", function (ev) {
      const tag = (ev.target && ev.target.tagName) || "";
      const typing = tag === "INPUT" || tag === "TEXTAREA";
      if (ev.code === "Escape") {
        ev.preventDefault();
        if (state.voice && state.voice.speaking) {
          state.voice.stopSpeaking(true);
          return;
        }
        if (!state.voiceConfigured) {
          showVoiceAlert(
            "VOICE UNAVAILABLE — ELEVENLABS_API_KEY missing. See jarvis/.env.example."
          );
          return;
        }
        if (state.voice) state.voice.bargeIn();
        return;
      }
      if (ev.code === "Space" && !typing) {
        ev.preventDefault();
        if (!state.voiceConfigured) {
          showVoiceAlert(
            "VOICE UNAVAILABLE — ELEVENLABS_API_KEY missing. See jarvis/.env.example."
          );
          return;
        }
        if (state.voice) state.voice.bargeIn();
      }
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
      const value = input.value;
      input.value = "";
      ask(value, { speak: true });
    });

    $("btnBrief").addEventListener("click", function () {
      ask("Brief me on today’s client work", { speak: true });
    });
    $("btnPlan").addEventListener("click", function () {
      ask("Plan my day across ISMS Finden, BIR EIS, FSM SAS&ME", { speak: true });
    });
    $("btnMemory").addEventListener("click", function () {
      ask("Show memory", { speak: true });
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
    wireAskBar();
    wireVoice();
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

      const health = await fetch("/api/health").then(function (r) {
        return r.json();
      }).catch(function () {
        return {};
      });
      state.health = health;
      state.voiceConfigured = !!health.voice_configured;
      setModelBadge(!health.llm_configured, "missing");

      const demo = payload.demo ? "demo" : "live";
      setStatus(
        "Vault ready · " + payload.total + " nodes · "
        + (payload.edges || []).length + " edges · " + demo
        + (state.voiceConfigured ? " · voice ready" : " · voice key missing")
      );

      if (!state.voiceConfigured) {
        showVoiceAlert(
          "VOICE UNAVAILABLE — ELEVENLABS_API_KEY not configured. "
          + "Copy jarvis/.env.example to jarvis/.env, set the key, keep the file private to your user, restart the server. "
          + "Text ask still works; Mic/Space will keep shouting until a key is present."
        );
      } else if (health.voice && health.voice.warning) {
        showVoiceAlert("VOICE WARNING — " + health.voice.warning);
      }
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
