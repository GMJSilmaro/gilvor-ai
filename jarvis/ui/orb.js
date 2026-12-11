/**
 * Center-stage particle orb. Cyan comes from --cyan.
 * The canvas loop runs only while the orb is started, and stops if the tab is hidden.
 */
(function (global) {
  "use strict";

  function readCyan() {
    var raw = "";
    try {
      raw = getComputedStyle(document.documentElement).getPropertyValue("--cyan").trim();
    } catch (_err) {
      raw = "";
    }
    return raw || "#5eead4";
  }

  function hexToRgb(hex) {
    var h = String(hex || "").replace("#", "").trim();
    if (h.length === 3) {
      h = h.charAt(0) + h.charAt(0) + h.charAt(1) + h.charAt(1) + h.charAt(2) + h.charAt(2);
    }
    if (!/^[0-9a-fA-F]{6}$/.test(h)) return { r: 94, g: 234, b: 212 };
    return {
      r: parseInt(h.slice(0, 2), 16),
      g: parseInt(h.slice(2, 4), 16),
      b: parseInt(h.slice(4, 6), 16),
    };
  }

  function Orb(canvas) {
    this.canvas = canvas;
    this.mode = "idle";
    this.level = 0;
    this.running = false;
    this.raf = 0;
    this.dpr = 1;
    this.startedAt = 0;
    this.cyan = readCyan();
    this.rgb = hexToRgb(this.cyan);
    this.particles = this._build();
    this._onResize = this.resize.bind(this);
  }

  Orb.prototype._build = function _build() {
    var list = [];
    var count = 84;
    var i;
    for (i = 0; i < count; i += 1) {
      var ring = i % 3;
      list.push({
        orbit: 0.28 + ring * 0.12 + (i % 5) * 0.008,
        speed: (0.22 + (i % 6) * 0.05) * (i % 2 === 0 ? 1 : -1),
        phase: (i / count) * Math.PI * 2,
        size: 1 + (i % 3) * 0.55,
      });
    }
    return list;
  };

  Orb.prototype.setMode = function setMode(mode) {
    this.mode = mode || "idle";
  };

  Orb.prototype.setLevel = function setLevel(level) {
    var n = Number(level);
    if (!isFinite(n) || n < 0) n = 0;
    if (n > 1) n = 1;
    this.level = n;
  };

  Orb.prototype.resize = function resize() {
    var canvas = this.canvas;
    if (!canvas) return;
    var rect = canvas.getBoundingClientRect();
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = Math.max(1, Math.round(rect.width * dpr));
    var h = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    this.dpr = dpr;
  };

  Orb.prototype.start = function start() {
    if (this.running || document.hidden) return;
    this.running = true;
    this.startedAt = performance.now();
    this.cyan = readCyan();
    this.rgb = hexToRgb(this.cyan);
    this.resize();
    window.addEventListener("resize", this._onResize);
    this._frame();
  };

  Orb.prototype.stop = function stop() {
    this.running = false;
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
    window.removeEventListener("resize", this._onResize);
  };

  Orb.prototype._energy = function _energy(t) {
    var driven = this.level * 7;
    var energy;
    if (this.mode === "speaking") {
      energy = Math.max(driven, 0.18 + 0.06 * Math.sin(t * 3.2));
    } else if (this.mode === "listening") {
      energy = Math.max(driven, 0.12);
    } else {
      energy = 0.16;
    }
    if (energy > 1) energy = 1;
    return energy;
  };

  Orb.prototype._speed = function _speed() {
    if (this.mode === "thinking") return 0.35;
    if (this.mode === "listening") return 0.75;
    return 1.15;
  };

  Orb.prototype._frame = function _frame() {
    var self = this;
    if (!this.running) return;
    this.raf = requestAnimationFrame(function () {
      if (!self.running) return;
      self._draw();
      if (self.running) self._frame();
    });
  };

  Orb.prototype._draw = function _draw() {
    if (document.hidden) {
      this.stop();
      return;
    }
    var canvas = this.canvas;
    var ctx = canvas.getContext("2d");
    if (!ctx) return;
    var dpr = this.dpr || 1;
    var w = canvas.width / dpr;
    var h = canvas.height / dpr;
    var cx = w / 2;
    var cy = h / 2;
    var radius = Math.min(w, h) * 0.34;
    var t = (performance.now() - this.startedAt) / 1000;
    var energy = this._energy(t);
    var spin = this._speed();
    var rgb = this.rgb;
    var color = "rgba(" + rgb.r + ", " + rgb.g + ", " + rgb.b + ",";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.save();
    ctx.translate(cx, cy);

    var rings = [1.15, 0.86, 0.58];
    var i;
    for (i = 0; i < rings.length; i += 1) {
      ctx.beginPath();
      ctx.arc(0, 0, radius * rings[i], 0, Math.PI * 2);
      ctx.strokeStyle = color + " " + (0.28 + i * 0.14) + ")";
      ctx.lineWidth = i === 0 ? 1.5 : 1;
      ctx.setLineDash(i === 0 ? [6, 10] : []);
      ctx.lineDashOffset = -t * (18 + i * 10) * spin;
      ctx.stroke();
    }
    ctx.setLineDash([]);

    var coreR = radius * (0.16 + energy * 0.1);
    var glow = ctx.createRadialGradient(0, 0, coreR * 0.15, 0, 0, coreR * 2.6);
    glow.addColorStop(0, color + " 1)");
    glow.addColorStop(0.42, color + " 0.82)");
    glow.addColorStop(1, color + " 0)");
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(0, 0, coreR * 2.6, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = color + " 1)";
    ctx.beginPath();
    ctx.arc(0, 0, Math.max(4, coreR * 0.55), 0, Math.PI * 2);
    ctx.fill();

    for (i = 0; i < this.particles.length; i += 1) {
      var p = this.particles[i];
      var ang = p.phase + t * p.speed * spin;
      var wobble = 1 + energy * 0.14 * Math.sin(t * 2 + p.phase);
      var r = radius * p.orbit * wobble;
      ctx.fillStyle = color + " 1)";
      ctx.globalAlpha = 0.32 + energy * 0.68;
      ctx.beginPath();
      ctx.arc(Math.cos(ang) * r, Math.sin(ang) * r * 0.92, p.size + energy * 1.6, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
    ctx.restore();
  };

  global.GilvorOrb = { Orb: Orb };
})(window);
