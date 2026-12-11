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
    staff: [],
    view: "graph",
    selectedStaff: null,
    meeting: null,
    meetingStepping: false,
    meetingTimer: null,
    greeted: false,
    reactorMode: "idle",
    assistantStatus: null,
    expectsReply: false,
    idleStopped: false,
    idleLines: [],
    idleIndex: 0,
    idleSteps: [15, 15, 20, 30],
    idleTimer: null,
    idleLoading: false,
    statusTimer: null,
    coords: null,
    locationAsked: false,
    micLevel: 0,
    playLevel: 0,
    voiceStarting: false,
    pendingCaption: "",
    orb: null,
    weatherMap: null,
    satLayer: null,
    satWatch: null,
    coastGeo: null,
    coastLayer: null,
    placesGeo: null,
    placesLayer: null,
    placesRedraw: null,
    weatherMarker: null,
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
    state.reactorMode = mode;
    const reactorChip = $("chipReactor");
    if (reactorChip) reactorChip.textContent = "reactor · " + mode;
    paintMicChip();
    if (mode === "listening" || mode === "speaking" || mode === "thinking") {
      clearIdleTimers();
    }
    syncOrb(mode);
  }

  function orbMode(mode) {
    return mode === "speaking" || mode === "listening" || mode === "thinking";
  }

  function setOrbCaption(text) {
    state.pendingCaption = text || "";
    const el = $("orbCaption");
    if (el) el.textContent = state.pendingCaption;
    const rail = $("liveCaption");
    if (rail) {
      rail.textContent = "";
      rail.classList.remove("active");
    }
  }

  function syncOrb(mode) {
    const overlay = $("orbOverlay");
    const stage = $("stage");
    const spoken = $("spokenLine");
    if (!overlay) return;
    if (document.hidden && orbMode(mode)) {
      if (state.orb) state.orb.stop();
      return;
    }
    if (!orbMode(mode)) {
      overlay.classList.add("hidden");
      overlay.setAttribute("aria-hidden", "true");
      if (stage) stage.classList.remove("orb-live");
      if (state.orb) state.orb.stop();
      setOrbCaption("");
      if (spoken) spoken.removeAttribute("aria-hidden");
      return;
    }
    overlay.classList.remove("hidden");
    overlay.setAttribute("aria-hidden", "false");
    if (stage) stage.classList.add("orb-live");
    if (!state.orb && window.GilvorOrb && $("orbCanvas")) {
      state.orb = new window.GilvorOrb.Orb($("orbCanvas"));
    }
    if (state.orb) {
      state.orb.setMode(mode);
      const level = mode === "listening"
        ? state.micLevel
        : mode === "speaking"
          ? state.playLevel
          : 0;
      state.orb.setLevel(level || 0);
      state.orb.start();
    }
    if (state.pendingCaption) setOrbCaption(state.pendingCaption);
    if (spoken) spoken.setAttribute("aria-hidden", "true");
  }

  function showVoiceAlert(message, kind) {
    const el = $("voiceAlert");
    el.textContent = message;
    el.classList.toggle("waiting", kind === "waiting");
    el.classList.remove("hidden");
  }

  function clearVoiceAlert() {
    const el = $("voiceAlert");
    el.textContent = "";
    el.classList.remove("waiting");
    el.classList.add("hidden");
  }

  function voiceDetail(health) {
    if (!health || !health.voice || !health.voice.detail) return "";
    return String(health.voice.detail);
  }

  function isVoiceStarting(health) {
    return /pytorch|still loading|loading ml/i.test(voiceDetail(health));
  }

  function applyVoiceHealth(health) {
    state.health = health || {};
    state.voiceConfigured = !!state.health.voice_configured;
    state.voiceStarting = !state.voiceConfigured && isVoiceStarting(state.health);
    paintMicChip();
  }

  function delay(ms) {
    return new Promise(function (resolve) {
      setTimeout(resolve, ms);
    });
  }

  async function fetchHealth() {
    try {
      const res = await fetch("/api/health");
      if (!res.ok) return {};
      return await res.json();
    } catch (_err) {
      return {};
    }
  }

  const VOICE_DOWN_MESSAGE = "VOICE UNAVAILABLE — VoiceStudio is not reachable on 127.0.0.1:3900. "
    + "Install KittenTTS and sherpa-whisper-tiny in VoiceStudio’s catalogue. "
    + "Do not point GILVOR at cloud ElevenLabs. Text ask still works.";

  async function waitForVoice() {
    applyVoiceHealth(state.health);
    const started = Date.now();
    while (!state.voiceConfigured && state.voiceStarting && (Date.now() - started) < 30000) {
      const detail = voiceDetail(state.health) || "VoiceStudio is still loading PyTorch.";
      showVoiceAlert(detail, "waiting");
      setStatus(detail);
      await delay(3000);
      applyVoiceHealth(await fetchHealth());
    }
  }

  async function settleVoiceGreeting(readyLine) {
    const wasStarting = !state.voiceConfigured && state.voiceStarting;
    await waitForVoice();
    if (state.voiceConfigured) {
      clearVoiceAlert();
      if (wasStarting && readyLine) setStatus(readyLine);
      if (state.health.voice && state.health.voice.warning) {
        showVoiceAlert("VOICE WARNING — " + state.health.voice.warning);
      }
    } else if (state.voiceStarting) {
      const detail = voiceDetail(state.health) || "VoiceStudio is still loading PyTorch.";
      showVoiceAlert(detail, "waiting");
      setStatus(detail);
    } else {
      showVoiceAlert(VOICE_DOWN_MESSAGE);
      if (wasStarting) setStatus("VoiceStudio is not reachable");
    }
    await greetOnce();
  }

  function voiceBlockedAlert() {
    if (state.voiceStarting) {
      showVoiceAlert(
        voiceDetail(state.health) || "VoiceStudio is still loading PyTorch.",
        "waiting"
      );
      return;
    }
    showVoiceAlert(VOICE_DOWN_MESSAGE);
  }

  function renderStaffInspector(row) {
    const box = $("inspector");
    if (!row) {
      box.className = "inspector empty";
      box.innerHTML = '<p class="muted">Select an AI card. These are roles, not people.</p>';
      return;
    }
    state.selectedStaff = row;
    const renameable = !!row.renameable;
    box.className = "inspector inspector-staff";
    box.innerHTML =
      '<p class="title"></p>'
      + '<p class="muted">'
      + (row.id === "you"
        ? "Signed-in operator. Not an AI clone. Not renameable here."
        : "AI employee — fictional role, not a real person.")
      + "</p>"
      + "<dl>"
      + "<dt>id</dt><dd></dd>"
      + "<dt>status</dt><dd></dd>"
      + "<dt>dept</dt><dd></dd>"
      + "<dt>focus</dt><dd></dd>"
      + "</dl>"
      + (renameable
        ? '<label class="staff-field">Display name<input id="staffName" type="text" maxlength="40" /></label>'
          + '<label class="staff-field">Role<input id="staffRole" type="text" maxlength="80" /></label>'
          + '<p class="staff-actions"><button type="button" class="icon-btn" id="btnStaffSave">Save</button>'
          + '<button type="button" class="icon-btn" id="btnStaffReset">Reset</button></p>'
        : '<p class="muted">The manager card is not renameable here.</p>');
    box.querySelector(".title").textContent = row.callsign;
    const dds = box.querySelectorAll("dd");
    dds[0].textContent = row.id;
    dds[1].textContent = row.status || "idle";
    dds[2].textContent = row.department || "";
    dds[3].textContent = row.focus || "";
    if (!renameable) return;
    $("staffName").value = row.callsign;
    $("staffRole").value = row.role;
    $("btnStaffSave").addEventListener("click", function () {
      patchStaff(row.id, {
        callsign: $("staffName").value,
        role: $("staffRole").value,
      });
    });
    $("btnStaffReset").addEventListener("click", function () {
      patchStaff(row.id, { reset: true });
    });
  }

  async function patchStaff(id, body) {
    try {
      const res = await fetch("/api/staff/" + encodeURIComponent(id), {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const payload = await res.json();
      if (!res.ok) throw new Error(payload.error || ("HTTP " + res.status));
      await loadStaff();
      const next = state.staff.filter(function (row) {
        return row.id === id;
      })[0];
      renderStaffInspector(next);
      setStatus("Renamed · " + (next && next.callsign ? next.callsign : id));
    } catch (err) {
      setStatus("Rename failed: " + err.message);
    }
  }

  function renderOrg() {
    const host = $("orgStage");
    if (!host || !window.GilvorOrg) return;
    window.GilvorOrg.renderTree(host, state.staff, {
      interactive: true,
      onSelect: function (row) {
        renderStaffInspector(row);
        setStatus("Staff · " + row.callsign + " · " + (row.status || "idle"));
      },
    });
  }

  async function loadStaff() {
    const res = await fetch("/api/staff");
    const payload = await res.json();
    state.staff = payload.staff || [];
    renderOrg();
    return state.staff;
  }

  function showGraph() {
    state.view = "graph";
    const weather = $("weatherStage");
    const canvas = $("graphCanvas");
    if (weather) weather.classList.add("hidden");
    if (canvas) canvas.classList.remove("hidden");
    const hint = $("stageHint");
    if (hint) {
      hint.classList.remove("hidden");
      hint.textContent = "Drag · scroll zoom · click focus · shift-click path";
    }
    if (state.graph && typeof state.graph._resize === "function") {
      window.requestAnimationFrame(function () {
        if (state.graph && typeof state.graph._resize === "function") {
          state.graph._resize();
        }
      });
    }
  }

  const GIBS_HIMAWARI_TILE = "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/"
    + "Himawari_AHI_Band3_Red_Visible_1km/default/"
    + "GoogleMapsCompatible_Level7/{z}/{y}/{x}.png";

  function reportPoint(report) {
    if (!report) return null;
    const lat = Number(report.lat);
    const lon = Number(report.lon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
    if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
    return { lat: lat, lon: lon };
  }

  function formatCoord(lat, lon) {
    const ns = lat >= 0 ? "N" : "S";
    const ew = lon >= 0 ? "E" : "W";
    return Math.abs(lat).toFixed(3) + "°" + ns + "  " + Math.abs(lon).toFixed(3) + "°" + ew;
  }

  function tempText(value) {
    if (value === undefined || value === null || value === "") return "";
    const n = Number(value);
    if (!Number.isFinite(n)) return "";
    return n + "°C";
  }

  function setMapNote(text) {
    const el = $("weatherMapNote");
    if (!el) return;
    el.textContent = text || "";
    el.classList.toggle("hidden", !text);
  }

  function clearSatWatch() {
    if (state.satWatch) {
      clearTimeout(state.satWatch);
      state.satWatch = null;
    }
  }

  function destroyWeatherMap() {
    clearSatWatch();
    if (state.weatherMap) {
      state.weatherMap.remove();
      state.weatherMap = null;
    }
    state.satLayer = null;
    state.coastLayer = null;
    state.placesLayer = null;
    state.placesRedraw = null;
    state.weatherMarker = null;
  }

  function weatherCrosshairIcon() {
    return window.L.divIcon({
      className: "weather-crosshair",
      html: '<span class="weather-crosshair-mark"></span>',
      iconSize: [28, 28],
      iconAnchor: [14, 14],
    });
  }

  function failSatellite(map) {
    clearSatWatch();
    if (state.satLayer && map && state.weatherMap === map) {
      try {
        map.removeLayer(state.satLayer);
      } catch (_err) {
        /* Map already torn down. */
      }
    }
    state.satLayer = null;
    if (state.weatherMap === map) setMapNote("Satellite layer failed.");
  }

  function addSatelliteLayer(map) {
    clearSatWatch();
    if (state.satLayer) {
      map.removeLayer(state.satLayer);
      state.satLayer = null;
    }
    let loads = 0;
    let errors = 0;
    let failed = false;
    const layer = window.L.tileLayer(GIBS_HIMAWARI_TILE, {
      maxNativeZoom: 6,
      maxZoom: 8,
      tileSize: 256,
      opacity: 1,
    });
    function giveUp() {
      if (failed || loads > 0) return;
      failed = true;
      failSatellite(map);
    }
    layer.on("tileload", function () {
      loads += 1;
      if (loads === 1) setMapNote("");
    });
    layer.on("tileerror", function () {
      errors += 1;
      if (errors >= 6 && loads === 0) giveUp();
    });
    layer.addTo(map);
    state.satLayer = layer;
    state.satWatch = setTimeout(function () {
      if (state.weatherMap !== map) return;
      if (loads === 0) giveUp();
    }, 8000);
  }

  function placeName(props) {
    if (!props) return "";
    return String(props.name || props.NAME || props.nameascii || props.NAMEASCII || "").trim();
  }

  function mountPlaces(map, geojson) {
    if (state.placesLayer) map.removeLayer(state.placesLayer);
    const group = window.L.layerGroup().addTo(map);
    state.placesLayer = group;
    function redraw() {
      group.clearLayers();
      if (map.getZoom() < 5) return;
      const bounds = map.getBounds();
      const features = (geojson && geojson.features) || [];
      features.forEach(function (feature) {
        const geom = feature.geometry;
        if (!geom || geom.type !== "Point" || !geom.coordinates) return;
        const lat = Number(geom.coordinates[1]);
        const lon = Number(geom.coordinates[0]);
        if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
        if (!bounds.contains([lat, lon])) return;
        const name = placeName(feature.properties);
        if (!name) return;
        window.L.circleMarker([lat, lon], {
          radius: 2,
          color: "#ffffff",
          weight: 1,
          opacity: 0.9,
          fillColor: "#ffffff",
          fillOpacity: 0.85,
          interactive: false,
        }).addTo(group);
        window.L.marker([lat, lon], {
          interactive: false,
          keyboard: false,
          icon: window.L.divIcon({
            className: "weather-place",
            html: escapeHtml(name),
            iconSize: [140, 16],
            iconAnchor: [-6, 8],
          }),
        }).addTo(group);
      });
    }
    if (state.placesRedraw) map.off("moveend", state.placesRedraw);
    state.placesRedraw = redraw;
    map.on("moveend", redraw);
    redraw();
  }

  async function loadMapOverlays(map) {
    try {
      if (!state.coastGeo) {
        const res = await fetch("/vendor/natural-earth/ne_50m_coastline.geojson");
        if (!res.ok) throw new Error("coastline");
        state.coastGeo = await res.json();
      }
      if (state.weatherMap !== map) return;
      if (state.coastLayer) map.removeLayer(state.coastLayer);
      state.coastLayer = window.L.geoJSON(state.coastGeo, {
        interactive: false,
        style: function () {
          return { color: "#ffffff", weight: 1, opacity: 0.82, fill: false };
        },
      }).addTo(map);
      if (state.weatherMarker) state.weatherMarker.bringToFront();
    } catch (_err) {
      /* Coastline file missing. Tiles and the HUD still stand. */
    }
    try {
      if (!state.placesGeo) {
        const res = await fetch("/vendor/natural-earth/ne_50m_populated_places.geojson");
        if (!res.ok) throw new Error("places");
        state.placesGeo = await res.json();
      }
      if (state.weatherMap !== map) return;
      mountPlaces(map, state.placesGeo);
      if (state.weatherMarker) state.weatherMarker.bringToFront();
    } catch (_err) {
      /* Place names stay absent if the file cannot be read. */
    }
  }

  function ensureWeatherMap(point) {
    const host = $("weatherMap");
    const credit = $("weatherCredit");
    if (credit) credit.classList.remove("hidden");
    if (!host || !window.L) {
      setMapNote("Satellite layer failed.");
      return;
    }
    if (!state.weatherMap) {
      state.weatherMap = window.L.map(host, {
        zoomControl: false,
        attributionControl: false,
        minZoom: 3,
        maxZoom: 8,
        scrollWheelZoom: true,
      });
      window.L.control.zoom({ position: "bottomleft" }).addTo(state.weatherMap);
      state.weatherMap.setView([point.lat, point.lon], 6);
      addSatelliteLayer(state.weatherMap);
      loadMapOverlays(state.weatherMap);
    } else {
      if (!state.satLayer) addSatelliteLayer(state.weatherMap);
      state.weatherMap.setView([point.lat, point.lon], 6);
    }
    if (state.weatherMarker) state.weatherMap.removeLayer(state.weatherMarker);
    state.weatherMarker = window.L.marker([point.lat, point.lon], {
      icon: weatherCrosshairIcon(),
      interactive: false,
      keyboard: false,
    }).addTo(state.weatherMap);
    window.requestAnimationFrame(function () {
      if (state.weatherMap) state.weatherMap.invalidateSize();
    });
  }

  function paintHourly(report) {
    const list = $("weatherHours");
    if (!list) return;
    list.innerHTML = "";
    (report.hourly || []).forEach(function (slot) {
      const li = document.createElement("li");
      li.innerHTML =
        '<span class="weather-time"></span>'
        + '<span class="weather-cond"></span>'
        + '<span class="weather-temp"></span>';
      li.querySelector(".weather-time").textContent = slot.time || "";
      li.querySelector(".weather-cond").textContent = slot.condition || "";
      li.querySelector(".weather-temp").textContent = tempText(slot.temperature_c);
      list.appendChild(li);
    });
  }

  function showWeather(report) {
    const data = report || {};
    state.view = "weather";
    const canvas = $("graphCanvas");
    const stage = $("weatherStage");
    if (canvas) canvas.classList.add("hidden");
    if (stage) stage.classList.remove("hidden");
    const hint = $("stageHint");
    if (hint) hint.classList.add("hidden");
    const condition = data.condition || "Weather";
    const temp = tempText(data.temperature_c);
    const title = $("weatherTitle");
    const now = $("weatherNow");
    if (title) title.textContent = temp ? (condition + " · " + temp) : condition;
    if (now) now.textContent = temp ? (condition + " · " + temp) : condition;
    const point = reportPoint(data);
    const coords = $("weatherCoords");
    if (coords) {
      if (point) {
        const zone = data.timezone ? String(data.timezone) : "";
        coords.textContent = formatCoord(point.lat, point.lon) + (zone ? "  ·  " + zone : "");
      } else {
        coords.textContent = "";
      }
    }
    paintHourly(data);
    if (!point) {
      destroyWeatherMap();
      const credit = $("weatherCredit");
      if (credit) credit.classList.add("hidden");
      setMapNote("Map has no point.");
      return;
    }
    setMapNote("");
    ensureWeatherMap(point);
  }

  function isWeatherAsk(text) {
    return /\b(check the weather|weather today|how['’]s the weather|hows the weather)\b/i.test(text || "");
  }

  function requestLocationOnce() {
    if (state.coords) return Promise.resolve(state.coords);
    if (state.locationAsked) return Promise.resolve(null);
    state.locationAsked = true;
    return new Promise(function (resolve) {
      if (!navigator.geolocation || !navigator.geolocation.getCurrentPosition) {
        resolve(null);
        return;
      }
      navigator.geolocation.getCurrentPosition(
        function (pos) {
          const coords = {
            lat: pos.coords.latitude,
            lon: pos.coords.longitude,
          };
          state.coords = coords;
          resolve(coords);
        },
        function () {
          resolve(null);
        },
        { enableHighAccuracy: false, timeout: 8000, maximumAge: 300000 }
      );
    });
  }

  function bucketForHour(hour) {
    const h = Number(hour);
    if (h >= 5 && h <= 11) return "morning";
    if (h >= 12 && h <= 17) return "afternoon";
    if (h >= 18 && h <= 21) return "evening";
    return "late_night";
  }

  function readStoredGreeting() {
    try {
      const raw = sessionStorage.getItem("gilvor-greeting");
      if (!raw) return null;
      const data = JSON.parse(raw);
      if (!data || !data.text || !data.bucket) return null;
      return data;
    } catch (_err) {
      return null;
    }
  }

  function storeGreeting(greeting, bucket) {
    try {
      sessionStorage.setItem("gilvor-greeting", JSON.stringify({
        id: greeting.id || "",
        text: greeting.text,
        bucket: greeting.bucket || bucket,
        kind: greeting.kind || "",
      }));
    } catch (_err) {
      /* private mode */
    }
  }

  function conversationActive() {
    try {
      return sessionStorage.getItem("gilvor-conversation-active") === "1";
    } catch (_err) {
      return false;
    }
  }

  function markConversationActive() {
    try {
      sessionStorage.setItem("gilvor-conversation-active", "1");
    } catch (_err) {
      /* private mode */
    }
  }

  function parseIdleSteps(value) {
    const parts = Array.isArray(value) ? value : String(value || "").split(",");
    const steps = [];
    parts.forEach(function (part) {
      const n = Number(String(part).trim());
      if (Number.isFinite(n) && n > 0) steps.push(n);
    });
    return steps.length ? steps : [15, 15, 20, 30];
  }

  function readIdleSteps() {
    const el = $("consoleStatus");
    const raw = el ? el.getAttribute("data-idle-steps") : "";
    return parseIdleSteps(raw || "15,15,20,30");
  }

  function stepLabel(value) {
    if (value == null || value === false) return "";
    if (typeof value === "string") return value.trim();
    if (typeof value === "object") {
      return String(value.label || value.step || value.summary || value.status || "").trim();
    }
    return "";
  }

  function isActiveStep(value) {
    if (value && typeof value === "object") {
      const status = String(value.status || "").toLowerCase();
      if (status === "done" || status === "cancelled" || status === "canceled" || status === "idle") {
        return false;
      }
      if (status === "running" || status === "pending" || value.step) return true;
    }
    const text = stepLabel(value).toLowerCase();
    if (!text) return false;
    return text !== "idle" && text !== "none" && text !== "off" && text !== "ready"
      && text !== "done" && text !== "cancelled" && text !== "canceled";
  }

  function isGilvorStop(text) {
    return /^\s*gilvor\s*,?\s*stop\s*\.?\s*$/i.test(text || "");
  }

  function paintMicChip() {
    const chip = $("chipMic");
    if (!chip) return;
    let text = "idle";
    if (state.muted) text = "muted";
    else if (state.reactorMode === "listening") text = "listening";
    else if (state.voiceConfigured) text = "ready";
    else text = "down";
    chip.textContent = "mic · " + text;
  }

  function paintStatusChips(status) {
    const row = status || {};
    const modeChip = $("chipMode");
    if (modeChip) modeChip.textContent = "mode · " + (row.mode || "normal");
    const researchChip = $("chipResearch");
    if (researchChip) {
      const research = isActiveStep(row.research) ? stepLabel(row.research) : "idle";
      researchChip.textContent = "research · " + research;
    }
    const operationChip = $("chipOperation");
    if (operationChip) {
      let operation = "idle";
      if (isActiveStep(row.operation)) operation = stepLabel(row.operation);
      else if (row.computer_available === false) operation = "unavailable";
      operationChip.textContent = "computer · " + operation;
    }
    const knowledgeChip = $("chipKnowledge");
    if (knowledgeChip) {
      const count = Number(row.knowledge_count);
      knowledgeChip.textContent = "knowledge · " + (Number.isFinite(count) ? count : 0);
    }
    paintMicChip();
  }

  function renderResearch(rows) {
    const list = $("researchList");
    if (!list) return;
    list.innerHTML = "";
    const items = Array.isArray(rows) ? rows : [];
    if (!items.length) {
      const empty = document.createElement("li");
      empty.className = "muted";
      empty.textContent = "No reports yet.";
      list.appendChild(empty);
      return;
    }
    items.forEach(function (row) {
      const li = document.createElement("li");
      const title = document.createElement("span");
      title.className = "research-title";
      title.textContent = (row && row.title) || "Report";
      const date = document.createElement("span");
      date.className = "research-date";
      date.textContent = (row && row.date) || "";
      li.appendChild(title);
      li.appendChild(date);
      list.appendChild(li);
    });
  }

  function confirmSummary(pending) {
    if (!pending) return "";
    if (typeof pending === "string") return pending;
    return pending.summary || pending.action || "This action needs authorize.";
  }

  function showConfirm(pending) {
    const dialog = $("confirmDialog");
    if (!dialog) return;
    if (!pending) {
      dialog.classList.add("hidden");
      return;
    }
    const body = $("confirmBody");
    if (body) body.textContent = confirmSummary(pending);
    dialog.classList.remove("hidden");
  }

  function clearIdleTimers() {
    if (state.idleTimer) {
      clearTimeout(state.idleTimer);
      state.idleTimer = null;
    }
  }

  function idleBlocked() {
    const mode = state.reactorMode || "";
    if (mode === "speaking" || mode === "listening" || mode === "thinking") return true;
    if (state.asking) return true;
    if (state.voice && (state.voice.speaking || state.voice.listening)) return true;
    if (state.meeting && state.meeting.active) return true;
    const status = state.assistantStatus || {};
    if (isActiveStep(status.research)) return true;
    if (isActiveStep(status.operation)) return true;
    return false;
  }

  function scheduleIdle() {
    clearIdleTimers();
    if (state.idleStopped || !state.expectsReply) return;
    if (state.idleIndex >= state.idleLines.length) return;
    if (state.idleIndex >= state.idleSteps.length) return;
    const delayMs = state.idleSteps[state.idleIndex] * 1000;
    state.idleTimer = setTimeout(onIdleTick, delayMs);
  }

  async function onIdleTick() {
    state.idleTimer = null;
    if (!state.expectsReply || state.idleStopped) return;
    if (idleBlocked()) {
      state.idleTimer = setTimeout(onIdleTick, 1000);
      return;
    }
    if (state.idleIndex >= state.idleLines.length || state.idleIndex >= state.idleSteps.length) {
      return;
    }
    const line = state.idleLines[state.idleIndex];
    state.idleIndex += 1;
    if (!line) return;
    const spoken = $("spokenLine");
    if (spoken) spoken.textContent = line;
    if (state.voice && !state.muted && state.voiceConfigured) {
      try {
        await state.voice.speakText(line);
      } catch (_err) {
        /* The dock already shows the line. */
      }
    }
    scheduleIdle();
  }

  async function ensureIdleLines() {
    if (state.idleLoading) return;
    if (state.idleLines.length) {
      scheduleIdle();
      return;
    }
    state.idleLoading = true;
    const mode = (state.assistantStatus && state.assistantStatus.mode) || "normal";
    try {
      const res = await fetch("/api/idle-lines?mode=" + encodeURIComponent(mode));
      if (!res.ok) {
        state.idleLines = [];
        return;
      }
      const payload = await res.json();
      const lines = Array.isArray(payload.lines) ? payload.lines : [];
      state.idleLines = lines.map(function (line) {
        return String(line || "").trim();
      }).filter(Boolean);
    } catch (_err) {
      state.idleLines = [];
      return;
    } finally {
      state.idleLoading = false;
    }
    if (!state.expectsReply || state.idleStopped) return;
    scheduleIdle();
  }

  function armIdleFromReply(payload, text) {
    clearIdleTimers();
    state.idleLines = [];
    state.idleIndex = 0;
    if (isGilvorStop(text) || (payload && payload.ended)) {
      state.expectsReply = false;
      state.idleStopped = true;
      return;
    }
    state.idleStopped = false;
    const waiting = payload && (payload.expects_reply === true || payload.pending_confirm);
    state.expectsReply = !!waiting;
    if (!state.expectsReply) return;
    ensureIdleLines();
  }

  function syncIdleFromStatus(status) {
    if (state.idleStopped || state.asking) {
      clearIdleTimers();
      return;
    }
    const waiting = !!(status && status.pending_confirm);
    if (waiting && !state.expectsReply) {
      state.expectsReply = true;
      ensureIdleLines();
      return;
    }
    if (idleBlocked()) {
      clearIdleTimers();
      return;
    }
    if (
      state.expectsReply
      && !state.idleTimer
      && state.idleIndex < state.idleLines.length
      && state.idleIndex < state.idleSteps.length
    ) {
      scheduleIdle();
    }
  }

  function applyAssistantStatus(status) {
    state.assistantStatus = status || {};
    if (status && status.idle_steps != null) {
      state.idleSteps = parseIdleSteps(status.idle_steps);
      const host = $("consoleStatus");
      if (host) {
        const raw = Array.isArray(status.idle_steps)
          ? status.idle_steps.join(",")
          : String(status.idle_steps);
        host.setAttribute("data-idle-steps", raw);
      }
    }
    paintStatusChips(state.assistantStatus);
    renderResearch(state.assistantStatus.recent_research);
    showConfirm(state.assistantStatus.pending_confirm);
    syncIdleFromStatus(state.assistantStatus);
  }

  async function fetchStatus() {
    try {
      const params = new URLSearchParams();
      if (state.session) params.set("session", state.session);
      const res = await fetch("/api/status?" + params.toString());
      if (!res.ok) return null;
      return await res.json();
    } catch (_err) {
      return null;
    }
  }

  async function refreshStatus() {
    const status = await fetchStatus();
    if (!status) return;
    applyAssistantStatus(status);
  }

  function startStatusPoll() {
    if (state.statusTimer) return;
    refreshStatus();
    state.statusTimer = setInterval(refreshStatus, 5000);
  }

  async function presentGreeting(text) {
    const line = $("spokenLine");
    if (line) line.textContent = text;
    if (!state.voice || state.muted || !state.voiceConfigured) return;
    try {
      await state.voice.speakText(text);
    } catch (_err) {
      /* Text stays in the dock if playback fails. */
    }
  }

  async function greetOnce() {
    if (state.greeted) return;
    state.greeted = true;
    if (conversationActive()) return;

    let meeting = null;
    try {
      const meetingRes = await fetch("/api/meeting");
      if (meetingRes.ok) meeting = await meetingRes.json();
    } catch (_err) {
      meeting = null;
    }
    if (meeting && meeting.active) {
      markConversationActive();
      renderMeeting(meeting);
      return;
    }

    const status = await fetchStatus();
    if (status) applyAssistantStatus(status);
    if (status && status.greet_on_load === false) return;
    if (
      status
      && (status.pending_confirm || isActiveStep(status.operation) || isActiveStep(status.research))
    ) {
      return;
    }

    const hour = new Date().getHours();
    const bucket = bucketForHour(hour);
    const stored = readStoredGreeting();
    if (stored && stored.bucket === bucket && stored.text) {
      await presentGreeting(stored.text);
      return;
    }

    const params = new URLSearchParams();
    params.set("hour", String(hour));
    params.set("first_visit", stored ? "0" : "1");
    params.set("has_turns", "0");
    params.set("busy", "0");
    params.set("mode", (status && status.mode) || "normal");
    params.set("resume", "0");
    let greeting = null;
    try {
      const res = await fetch("/api/greeting?" + params.toString());
      if (res.ok) {
        const payload = await res.json();
        greeting = payload.greeting || null;
      }
    } catch (_err) {
      greeting = null;
    }
    if (!greeting || !greeting.text) return;
    storeGreeting(greeting, bucket);
    await presentGreeting(greeting.text);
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
    if (orbMode($("reactor").dataset.state)) setOrbCaption(payload.spoken || "");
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

  async function postAsk(text, location) {
    const body = { text: text, session: state.session };
    if (location && typeof location.lat === "number" && typeof location.lon === "number") {
      body.location = { lat: location.lat, lon: location.lon };
    }
    const res = await fetch("/api/ask", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-GILVOR-Session": state.session,
      },
      body: JSON.stringify(body),
    });
    const payload = await res.json();
    if (!res.ok) throw new Error(payload.error || ("HTTP " + res.status));
    return payload;
  }

  async function ask(text, opts) {
    const options = opts || {};
    const cleaned = (text || "").trim();
    if (!cleaned || state.asking) return;
    markConversationActive();
    clearIdleTimers();
    state.expectsReply = false;
    if (isGilvorStop(cleaned)) state.idleStopped = true;
    state.asking = true;
    setReactor("thinking");
    setStatus("Thinking…");
    try {
      let location = options.location || null;
      if (!location && state.coords && isWeatherAsk(cleaned)) {
        location = state.coords;
      }
      if (!location && isWeatherAsk(cleaned) && !state.locationAsked) {
        setStatus("Requesting location…");
        location = await requestLocationOnce();
      }
      let payload = await postAsk(cleaned, location);
      if (payload.card && payload.card.needs_location && !location && !options._retried) {
        setStatus("Requesting location…");
        location = await requestLocationOnce();
        if (location) payload = await postAsk(cleaned, location);
      }
      if (payload.card && payload.card.weather) {
        showWeather(payload.card.weather);
      }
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
      if (options.speak !== false && state.voice && !state.muted && state.voiceConfigured) {
        await state.voice.speakText(payload.spoken || "");
      } else {
        setReactor("idle");
      }
      armIdleFromReply(payload, cleaned);
      refreshStatus();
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
        const mode = payload.state || "idle";
        setReactor(mode);
        micBtn.classList.toggle("listening", mode === "listening");
        if (mode === "listening") clearIdleTimers();
      },
      level: function (payload) {
        state.micLevel = payload.level || 0;
        paintMicBars(state.micLevel);
        if ($("reactor").dataset.state === "listening" && state.orb) {
          state.orb.setLevel(state.micLevel);
        }
      },
      playback: function (payload) {
        state.playLevel = payload.level || 0;
        if ($("reactor").dataset.state === "speaking" && state.orb) {
          state.orb.setLevel(state.playLevel);
        }
      },
      caption: function (payload) {
        const text = payload.text || "";
        const mode = $("reactor").dataset.state;
        caption.textContent = "";
        caption.classList.remove("active");
        if (orbMode(mode)) setOrbCaption(text);
        else state.pendingCaption = text;
      },
      transcript: function (payload) {
        clearVoiceAlert();
        clearIdleTimers();
        $("askInput").value = payload.text || "";
        ask(payload.text, { speak: true });
      },
      cache: function (payload) {
        const host = $("consoleStatus");
        if (host && payload && payload.status) {
          host.setAttribute("data-tts-cache", payload.status);
        }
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
      clearIdleTimers();
      if (!state.voiceConfigured) {
        voiceBlockedAlert();
        setReactor("idle");
        return;
      }
      state.voice.toggleListening();
    });

    $("btnMute").addEventListener("click", function () {
      state.muted = !state.muted;
      $("btnMute").classList.toggle("active", state.muted);
      if (state.voice) state.voice.setMuted(state.muted);
      paintMicChip();
      setStatus(state.muted ? "Muted (TTS off)" : "Unmuted");
    });

    window.addEventListener("keydown", function (ev) {
      const tag = (ev.target && ev.target.tagName) || "";
      const typing = tag === "INPUT" || tag === "TEXTAREA";
      if (ev.code === "Escape") {
        ev.preventDefault();
        clearIdleTimers();
        if (state.voice && state.voice.speaking) {
          state.voice.stopSpeaking(true);
          return;
        }
        if (!state.voiceConfigured) {
          voiceBlockedAlert();
          return;
        }
        if (state.voice) state.voice.bargeIn();
        return;
      }
      if (ev.code === "Space" && !typing) {
        ev.preventDefault();
        clearIdleTimers();
        if (!state.voiceConfigured) {
          voiceBlockedAlert();
          return;
        }
        if (state.voice) state.voice.bargeIn();
      }
    });

    document.addEventListener("visibilitychange", function () {
      syncOrb($("reactor").dataset.state || "idle");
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
    $("btnMeet").addEventListener("click", function () {
      openMeetDialog();
    });
    $("btnMemory").addEventListener("click", function () {
      ask("Show memory", { speak: true });
    });
  }

  function openMeetDialog() {
    const dialog = $("meetDialog");
    const list = $("meetAttendeeList");
    list.innerHTML = "";
    state.staff.forEach(function (row) {
      if (row.id === "you") return;
      const label = document.createElement("label");
      label.className = "filter-row";
      label.innerHTML =
        '<input type="checkbox" checked data-id="' + escapeHtml(row.id) + '" />'
        + "<span></span>";
      label.querySelector("span").textContent = row.callsign + " · " + row.role;
      list.appendChild(label);
    });
    dialog.classList.remove("hidden");
    $("meetTopic").focus();
  }

  function closeMeetDialog() {
    $("meetDialog").classList.add("hidden");
  }

  function selectedAttendees() {
    const ids = ["you"];
    $("meetAttendeeList").querySelectorAll("input[data-id]").forEach(function (input) {
      if (input.checked) ids.push(input.getAttribute("data-id"));
    });
    return ids;
  }

  function renderMeeting(meeting) {
    state.meeting = meeting;
    const dock = $("meetingDock");
    if (!meeting || (!meeting.active && meeting.phase !== "done" && !(meeting.transcript || []).length)) {
      dock.classList.add("hidden");
      return;
    }
    dock.classList.remove("hidden");
    $("meetingTitle").textContent = meeting.topic
      ? "Meeting · " + meeting.topic
      : "In-app meeting";
    const ol = $("meetingTranscript");
    ol.innerHTML = "";
    (meeting.transcript || []).forEach(function (turn) {
      const li = document.createElement("li");
      li.innerHTML = "<strong></strong> <span></span>";
      li.querySelector("strong").textContent = turn.callsign || turn.id;
      li.querySelector("span").textContent = turn.text || "";
      ol.appendChild(li);
    });
    ol.scrollTop = ol.scrollHeight;
    if (meeting.staff) {
      state.staff = meeting.staff;
      renderOrg();
    }
  }

  async function stepMeetingLoop() {
    if (state.meetingStepping) return;
    state.meetingStepping = true;
    try {
      const res = await fetch("/api/meeting/step", { method: "POST" });
      const payload = await res.json();
      renderMeeting(payload.meeting);
      if (payload.spoken) $("spokenLine").textContent = payload.spoken;
      if (payload.done || !payload.ok) {
        stopMeetingLoop();
        await loadStaff();
        setStatus(payload.spoken || "Meeting closed");
        if (payload.model_status === "missing" || /model missing/i.test(payload.spoken || "")) {
          setModelBadge(true, "missing");
        }
      } else {
        setStatus("Meeting · " + (payload.meeting && payload.meeting.speaking ? "speaking" : "round"));
      }
    } catch (err) {
      stopMeetingLoop();
      setStatus("Meeting failed: " + err.message);
    } finally {
      state.meetingStepping = false;
    }
  }

  function stopMeetingLoop() {
    if (state.meetingTimer) {
      clearInterval(state.meetingTimer);
      state.meetingTimer = null;
    }
  }

  function startMeetingLoop() {
    stopMeetingLoop();
    state.meetingTimer = setInterval(stepMeetingLoop, 600);
    stepMeetingLoop();
  }

  function wireMeeting() {
    $("btnMeetCancel").addEventListener("click", closeMeetDialog);
    $("btnMeetStart").addEventListener("click", async function () {
      const topic = $("meetTopic").value;
      markConversationActive();
      clearIdleTimers();
      closeMeetDialog();
      setStatus("Opening in-app meeting…");
      try {
        const res = await fetch("/api/meeting/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ topic: topic, attendees: selectedAttendees() }),
        });
        const payload = await res.json();
        renderMeeting(payload.meeting);
        $("spokenLine").textContent = payload.spoken || "";
        setStatus(payload.spoken || "Meeting");
        if (!payload.ok) {
          setModelBadge(true, "missing");
          return;
        }
        startMeetingLoop();
      } catch (err) {
        setStatus("Meet failed: " + err.message);
      }
    });
    $("btnEndMeet").addEventListener("click", async function () {
      stopMeetingLoop();
      const res = await fetch("/api/meeting/close", { method: "POST" });
      const payload = await res.json();
      renderMeeting(payload.meeting);
      await loadStaff();
      setStatus(payload.spoken || "Meeting closed");
    });
    $("btnInterject").addEventListener("click", async function () {
      const input = $("meetingInput");
      const text = input.value;
      input.value = "";
      if (!text.trim()) return;
      markConversationActive();
      clearIdleTimers();
      const res = await fetch("/api/meeting/interject", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: text }),
      });
      const payload = await res.json();
      renderMeeting(payload.meeting);
    });
    $("meetingInput").addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") {
        ev.preventDefault();
        $("btnInterject").click();
      }
    });
    const backToGraph = $("btnWeatherGraph");
    if (backToGraph) {
      backToGraph.addEventListener("click", function () {
        showGraph();
      });
    }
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

  function wireConfirm() {
    const yes = $("btnAuthorize");
    const no = $("btnConfirmNo");
    if (yes) {
      yes.addEventListener("click", function () {
        ask("authorize", { speak: true });
      });
    }
    if (no) {
      no.addEventListener("click", function () {
        ask("no", { speak: true });
      });
    }
  }

  async function boot() {
    state.idleSteps = readIdleSteps();
    wireAskBar();
    wireVoice();
    wireMeeting();
    wireConfirm();
    setReactor("idle");
    showGraph();
    startStatusPoll();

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
      applyVoiceHealth(health);
      setModelBadge(!health.llm_configured, "missing");
      try {
        await loadStaff();
        renderStaffInspector(null);
      } catch (staffErr) {
        setStatus("Staff roster failed: " + staffErr.message);
      }

      const demo = payload.demo ? "demo" : "live";
      const outlookBit = health.outlook_signin === "token_present"
        ? "outlook read-only"
        : (health.outlook_detail ? "outlook: sign-in needed" : "outlook unset");
      const readyLine = "Vault ready · " + payload.total + " nodes · "
        + (payload.edges || []).length + " edges · " + demo
        + " · " + outlookBit
        + (state.voiceConfigured ? " · voice local" : " · voice studio down");
      setStatus(readyLine);

      await settleVoiceGreeting(
        readyLine.replace(" · voice studio down", " · voice local")
      );
    } catch (err) {
      setStatus("Failed to load graph: " + err.message);
      renderInspector(null);
      applyVoiceHealth(await fetchHealth());
      await settleVoiceGreeting();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
