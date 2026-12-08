/**
 * GILVOR canvas force-directed graph.
 * Spatial grid + distance cutoff for repulsion. Labels reject overlaps.
 */
(function (global) {
  "use strict";

  const TYPE_COLORS = {
    md: "#5eead4",
    txt: "#67e8f9",
    pdf: "#94a3b8",
  };

  const CELL = 64;
  const REPEL_CUTOFF = 180;
  const LINK_DIST = 110;
  const LINK_STRENGTH = 0.04;
  const REPEL_STRENGTH = 680;
  const CENTER_PULL = 0.0025;
  const DAMPING = 0.86;
  const DIM_ALPHA = 0.1;

  function SpatialGrid(cellSize) {
    this.cellSize = cellSize;
    this.cells = new Map();
  }

  SpatialGrid.prototype.clear = function clear() {
    this.cells.clear();
  };

  SpatialGrid.prototype._key = function _key(cx, cy) {
    return cx + ":" + cy;
  };

  SpatialGrid.prototype.insert = function insert(node) {
    const cx = Math.floor(node.x / this.cellSize);
    const cy = Math.floor(node.y / this.cellSize);
    const key = this._key(cx, cy);
    let bucket = this.cells.get(key);
    if (!bucket) {
      bucket = [];
      this.cells.set(key, bucket);
    }
    bucket.push(node);
  };

  SpatialGrid.prototype.forNeighbors = function forNeighbors(node, cutoff, fn) {
    const range = Math.ceil(cutoff / this.cellSize);
    const cx = Math.floor(node.x / this.cellSize);
    const cy = Math.floor(node.y / this.cellSize);
    for (let dx = -range; dx <= range; dx += 1) {
      for (let dy = -range; dy <= range; dy += 1) {
        const bucket = this.cells.get(this._key(cx + dx, cy + dy));
        if (!bucket) continue;
        for (let i = 0; i < bucket.length; i += 1) {
          const other = bucket[i];
          if (other === node) continue;
          fn(other);
        }
      }
    }
  };

  function GraphView(canvas, options) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.options = options || {};
    this.nodes = [];
    this.links = [];
    this.nodeById = new Map();
    this.enabledTypes = { md: true, txt: true, pdf: true };
    this.camera = { x: 0, y: 0, scale: 1 };
    this.hoverId = null;
    this.focusId = null;
    this.pathIds = new Set();
    this.pathEdgeKeys = new Set();
    this.dragNode = null;
    this.panning = false;
    this.pointerMoved = 0;
    this.lastPointer = { x: 0, y: 0 };
    this.grid = new SpatialGrid(CELL);
    this.pulseEdge = null;
    this.pulseT = 0;
    this.pulseTimer = 0;
    this.running = false;
    this._onSelect = this.options.onSelect || function () {};
    this._onHover = this.options.onHover || function () {};
    this._bindEvents();
    this._resize();
  }

  GraphView.prototype.setData = function setData(payload) {
    const total = Math.max(payload.nodes.length, 1);
    const nodes = (payload.nodes || []).map(function (n, i) {
      const angle = (i / total) * Math.PI * 2;
      const ring = 120 + (i % 5) * 55 + (n.degree || 0) * 3;
      return {
        id: n.id,
        title: n.title,
        type: n.type,
        degree: n.degree || 0,
        path: n.path || "",
        size_bytes: n.size_bytes || 0,
        x: Math.cos(angle) * ring,
        y: Math.sin(angle) * ring,
        vx: 0,
        vy: 0,
        radius: 4 + Math.min(14, Math.sqrt((n.degree || 0) + 1) * 2.4),
      };
    });

    this.nodeById = new Map(nodes.map(function (n) {
      return [n.id, n];
    }));

    const links = [];
    const seen = new Set();
    (payload.edges || []).forEach(function (e) {
      const a = e.source;
      const b = e.target;
      if (!this.nodeById.has(a) || !this.nodeById.has(b)) return;
      const key = a < b ? a + "|" + b : b + "|" + a;
      if (seen.has(key)) return;
      seen.add(key);
      links.push({ source: a, target: b, key: key });
    }, this);

    this.nodes = nodes;
    this.links = links;
    this.focusId = null;
    this.pathIds = new Set();
    this.pathEdgeKeys = new Set();
    this._pickPulseEdge();
    this._fitCamera();
  };

  GraphView.prototype.setTypeFilter = function setTypeFilter(type, enabled) {
    this.enabledTypes[type] = !!enabled;
  };

  GraphView.prototype.focusNode = function focusNode(id, clearPath) {
    if (clearPath !== false) {
      this.pathIds = new Set();
      this.pathEdgeKeys = new Set();
    }
    this.focusId = id || null;
    const node = id ? this.nodeById.get(id) : null;
    this._onSelect(node || null, {
      path: Array.from(this.pathIds),
    });
  };

  GraphView.prototype.shortestPath = function shortestPath(fromId, toId) {
    const adj = new Map();
    this.nodes.forEach(function (n) {
      adj.set(n.id, []);
    });
    this.links.forEach(function (l) {
      if (!this._edgeVisible(l)) return;
      adj.get(l.source).push(l.target);
      adj.get(l.target).push(l.source);
    }, this);

    const queue = [fromId];
    const prev = new Map([[fromId, null]]);
    while (queue.length) {
      const cur = queue.shift();
      if (cur === toId) break;
      const neighbors = adj.get(cur) || [];
      for (let i = 0; i < neighbors.length; i += 1) {
        const nxt = neighbors[i];
        if (prev.has(nxt)) continue;
        if (!this._nodeVisible(this.nodeById.get(nxt))) continue;
        prev.set(nxt, cur);
        queue.push(nxt);
      }
    }

    this.pathIds = new Set();
    this.pathEdgeKeys = new Set();
    if (!prev.has(toId)) {
      this.focusId = toId;
      this._onSelect(this.nodeById.get(toId) || null, { path: [] });
      return;
    }

    let walk = toId;
    while (walk) {
      this.pathIds.add(walk);
      const p = prev.get(walk);
      if (p) {
        const key = walk < p ? walk + "|" + p : p + "|" + walk;
        this.pathEdgeKeys.add(key);
      }
      walk = p;
    }
    this.focusId = toId;
    this._onSelect(this.nodeById.get(toId) || null, {
      path: Array.from(this.pathIds),
    });
  };

  GraphView.prototype.start = function start() {
    if (this.running) return;
    this.running = true;
    const self = this;
    function frame(ts) {
      if (!self.running) return;
      self._tick(ts);
      self._draw();
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  };

  GraphView.prototype.stop = function stop() {
    this.running = false;
  };

  GraphView.prototype._nodeVisible = function _nodeVisible(node) {
    if (!node) return false;
    return !!this.enabledTypes[node.type];
  };

  GraphView.prototype._edgeVisible = function _edgeVisible(link) {
    const a = this.nodeById.get(link.source);
    const b = this.nodeById.get(link.target);
    return this._nodeVisible(a) && this._nodeVisible(b);
  };

  GraphView.prototype._visibleNodes = function _visibleNodes() {
    return this.nodes.filter(this._nodeVisible, this);
  };

  GraphView.prototype._pickPulseEdge = function _pickPulseEdge() {
    const visible = this.links.filter(this._edgeVisible, this);
    if (!visible.length) {
      this.pulseEdge = null;
      return;
    }
    this.pulseEdge = visible[Math.floor(Math.random() * visible.length)];
    this.pulseT = 0;
  };

  GraphView.prototype._fitCamera = function _fitCamera() {
    const vis = this._visibleNodes();
    if (!vis.length) return;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    vis.forEach(function (n) {
      minX = Math.min(minX, n.x);
      minY = Math.min(minY, n.y);
      maxX = Math.max(maxX, n.x);
      maxY = Math.max(maxY, n.y);
    });
    const w = this.canvas.width / (window.devicePixelRatio || 1);
    const h = this.canvas.height / (window.devicePixelRatio || 1);
    const bw = Math.max(80, maxX - minX);
    const bh = Math.max(80, maxY - minY);
    const scale = Math.min(1.4, Math.min((w - 80) / bw, (h - 80) / bh));
    this.camera.scale = scale;
    this.camera.x = (minX + maxX) / 2;
    this.camera.y = (minY + maxY) / 2;
  };

  GraphView.prototype._resize = function _resize() {
    const parent = this.canvas.parentElement;
    const dpr = window.devicePixelRatio || 1;
    const w = parent.clientWidth;
    const h = parent.clientHeight;
    this.canvas.width = Math.max(1, Math.floor(w * dpr));
    this.canvas.height = Math.max(1, Math.floor(h * dpr));
    this.canvas.style.width = w + "px";
    this.canvas.style.height = h + "px";
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  };

  GraphView.prototype._screenToWorld = function _screenToWorld(sx, sy) {
    const w = this.canvas.width / (window.devicePixelRatio || 1);
    const h = this.canvas.height / (window.devicePixelRatio || 1);
    return {
      x: (sx - w / 2) / this.camera.scale + this.camera.x,
      y: (sy - h / 2) / this.camera.scale + this.camera.y,
    };
  };

  GraphView.prototype._hitTest = function _hitTest(sx, sy) {
    const world = this._screenToWorld(sx, sy);
    let best = null;
    let bestDist = Infinity;
    const vis = this._visibleNodes();
    for (let i = 0; i < vis.length; i += 1) {
      const n = vis[i];
      const dx = n.x - world.x;
      const dy = n.y - world.y;
      const d = Math.sqrt(dx * dx + dy * dy);
      const hitR = n.radius + 4;
      if (d <= hitR && d < bestDist) {
        best = n;
        bestDist = d;
      }
    }
    return best;
  };

  GraphView.prototype._tick = function _tick(ts) {
    const vis = this._visibleNodes();
    const visibleIds = new Set(vis.map(function (n) {
      return n.id;
    }));

    // Springs
    for (let i = 0; i < this.links.length; i += 1) {
      const link = this.links[i];
      if (!visibleIds.has(link.source) || !visibleIds.has(link.target)) continue;
      const a = this.nodeById.get(link.source);
      const b = this.nodeById.get(link.target);
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.max(1, Math.sqrt(dx * dx + dy * dy));
      const force = (dist - LINK_DIST) * LINK_STRENGTH;
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      if (this.dragNode !== a) {
        a.vx += fx;
        a.vy += fy;
      }
      if (this.dragNode !== b) {
        b.vx -= fx;
        b.vy -= fy;
      }
    }

    // Spatial repulsion
    this.grid.clear();
    for (let i = 0; i < vis.length; i += 1) {
      this.grid.insert(vis[i]);
    }
    for (let i = 0; i < vis.length; i += 1) {
      const a = vis[i];
      this.grid.forNeighbors(a, REPEL_CUTOFF, function (b) {
        if (b.id <= a.id) return;
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const distSq = dx * dx + dy * dy;
        if (distSq === 0 || distSq > REPEL_CUTOFF * REPEL_CUTOFF) return;
        const dist = Math.sqrt(distSq);
        const force = REPEL_STRENGTH / distSq;
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        if (this.dragNode !== a) {
          a.vx -= fx;
          a.vy -= fy;
        }
        if (this.dragNode !== b) {
          b.vx += fx;
          b.vy += fy;
        }
      }.bind(this));
    }

    // Mild centering + integrate
    for (let i = 0; i < vis.length; i += 1) {
      const n = vis[i];
      if (this.dragNode === n) {
        n.vx = 0;
        n.vy = 0;
        continue;
      }
      n.vx -= n.x * CENTER_PULL;
      n.vy -= n.y * CENTER_PULL;
      n.vx *= DAMPING;
      n.vy *= DAMPING;
      n.x += n.vx;
      n.y += n.vy;
    }

    this.pulseT += 0.035;
    this.pulseTimer += 1;
    if (this.pulseTimer > 240) {
      this.pulseTimer = 0;
      this._pickPulseEdge();
    }
  };

  GraphView.prototype._connectedSet = function _connectedSet(id) {
    const set = new Set([id]);
    for (let i = 0; i < this.links.length; i += 1) {
      const l = this.links[i];
      if (!this._edgeVisible(l)) continue;
      if (l.source === id) set.add(l.target);
      if (l.target === id) set.add(l.source);
    }
    return set;
  };

  GraphView.prototype._draw = function _draw() {
    const ctx = this.ctx;
    const w = this.canvas.width / (window.devicePixelRatio || 1);
    const h = this.canvas.height / (window.devicePixelRatio || 1);
    ctx.clearRect(0, 0, w, h);

    ctx.save();
    ctx.translate(w / 2, h / 2);
    ctx.scale(this.camera.scale, this.camera.scale);
    ctx.translate(-this.camera.x, -this.camera.y);

    const highlightId = this.hoverId || this.focusId;
    const highlightSet = highlightId ? this._connectedSet(highlightId) : null;
    const hasPath = this.pathIds.size > 0;

    // Links
    for (let i = 0; i < this.links.length; i += 1) {
      const link = this.links[i];
      if (!this._edgeVisible(link)) continue;
      const a = this.nodeById.get(link.source);
      const b = this.nodeById.get(link.target);
      let alpha = DIM_ALPHA;
      let width = 1;
      let color = "rgba(94, 234, 212, 1)";

      if (hasPath && this.pathEdgeKeys.has(link.key)) {
        alpha = 0.95;
        width = 2.2;
        color = "rgba(103, 232, 249, 1)";
      } else if (highlightSet) {
        if (highlightSet.has(link.source) && highlightSet.has(link.target)
            && (link.source === highlightId || link.target === highlightId)) {
          alpha = 0.85;
          width = 1.6;
        }
      } else {
        alpha = 0.28;
      }

      if (this.pulseEdge && this.pulseEdge.key === link.key && !hasPath) {
        const pulse = 0.35 + 0.35 * Math.sin(this.pulseT);
        alpha = Math.max(alpha, pulse);
        width = Math.max(width, 1.8);
      }

      ctx.strokeStyle = color.replace("1)", alpha + ")");
      ctx.lineWidth = width / this.camera.scale;
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();
    }

    // Nodes
    const drawNodes = this._visibleNodes().slice().sort(function (a, b) {
      return a.degree - b.degree;
    });

    for (let i = 0; i < drawNodes.length; i += 1) {
      const n = drawNodes[i];
      let alpha = 1;
      if (highlightSet && !highlightSet.has(n.id) && !this.pathIds.has(n.id)) {
        alpha = 0.22;
      } else if (hasPath && !this.pathIds.has(n.id) && n.id !== this.focusId) {
        alpha = 0.25;
      }

      const lifted = n.id === this.hoverId || n.id === this.focusId;
      const r = n.radius * (lifted ? 1.35 : 1);
      const color = TYPE_COLORS[n.type] || TYPE_COLORS.md;

      ctx.shadowColor = lifted ? color : "transparent";
      ctx.shadowBlur = lifted ? 16 : 0;

      ctx.globalAlpha = alpha;
      ctx.beginPath();
      ctx.fillStyle = color;
      ctx.arc(n.x, n.y, r, 0, Math.PI * 2);
      ctx.fill();

      if (this.pathIds.has(n.id) || n.id === this.focusId) {
        ctx.lineWidth = 1.5 / this.camera.scale;
        ctx.strokeStyle = "#e8fffb";
        ctx.stroke();
      }
      ctx.shadowBlur = 0;
      ctx.globalAlpha = 1;
    }

    ctx.restore();

    // Labels in screen space — most connected first; skip collisions
    // (including reserved node discs so labels do not sit on circles)
    const labelCandidates = this._visibleNodes().slice().sort(function (a, b) {
      return b.degree - a.degree;
    });
    const placed = [];
    const visForReserve = this._visibleNodes();
    for (let i = 0; i < visForReserve.length; i += 1) {
      const rn = visForReserve[i];
      const rx = (rn.x - this.camera.x) * this.camera.scale + w / 2;
      const ry = (rn.y - this.camera.y) * this.camera.scale + h / 2;
      const rr = rn.radius * this.camera.scale + 3;
      placed.push({ x: rx - rr, y: ry - rr, w: rr * 2, h: rr * 2 });
    }

    function overlaps(a, b) {
      return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
    }

    ctx.font = "11px SF Mono, Consolas, monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "top";

    for (let i = 0; i < labelCandidates.length; i += 1) {
      const n = labelCandidates[i];
      if (highlightSet && !highlightSet.has(n.id) && !this.pathIds.has(n.id)) {
        continue;
      }
      const nx = (n.x - this.camera.x) * this.camera.scale + w / 2;
      const ny = (n.y - this.camera.y) * this.camera.scale + h / 2;
      const label = n.title.length > 28 ? n.title.slice(0, 26) + "…" : n.title;
      const metrics = ctx.measureText(label);
      const pad = 4;
      const lw = metrics.width;
      const lh = 13;
      const offsets = [
        n.radius * this.camera.scale + 8,
        n.radius * this.camera.scale + 22,
        -(n.radius * this.camera.scale + 18),
      ];
      let chosen = null;
      for (let o = 0; o < offsets.length; o += 1) {
        const sx = nx;
        const sy = ny + offsets[o];
        const box = {
          x: sx - lw / 2 - pad,
          y: sy - 1,
          w: lw + pad * 2,
          h: lh + 2,
        };
        let collides = false;
        for (let j = 0; j < placed.length; j += 1) {
          if (overlaps(box, placed[j])) {
            collides = true;
            break;
          }
        }
        if (!collides) {
          chosen = { box: box, sx: sx, sy: sy };
          break;
        }
      }
      if (!chosen) continue;
      placed.push(chosen.box);

      ctx.fillStyle = "rgba(7, 9, 12, 0.78)";
      ctx.fillRect(chosen.box.x, chosen.box.y, chosen.box.w, chosen.box.h);
      ctx.fillStyle = "rgba(215, 230, 234, 0.92)";
      ctx.fillText(label, chosen.sx, chosen.sy);
    }
  };

  GraphView.prototype._bindEvents = function _bindEvents() {
    const self = this;

    window.addEventListener("resize", function () {
      self._resize();
    });

    this.canvas.addEventListener("wheel", function (ev) {
      ev.preventDefault();
      const factor = ev.deltaY < 0 ? 1.08 : 0.92;
      self.camera.scale = Math.min(3.5, Math.max(0.25, self.camera.scale * factor));
    }, { passive: false });

    this.canvas.addEventListener("pointerdown", function (ev) {
      self.canvas.setPointerCapture(ev.pointerId);
      const rect = self.canvas.getBoundingClientRect();
      const sx = ev.clientX - rect.left;
      const sy = ev.clientY - rect.top;
      self.lastPointer = { x: sx, y: sy };
      self.pointerMoved = 0;
      const hit = self._hitTest(sx, sy);
      if (hit) {
        self.dragNode = hit;
      } else {
        self.panning = true;
      }
    });

    this.canvas.addEventListener("pointermove", function (ev) {
      const rect = self.canvas.getBoundingClientRect();
      const sx = ev.clientX - rect.left;
      const sy = ev.clientY - rect.top;
      const mdx = sx - self.lastPointer.x;
      const mdy = sy - self.lastPointer.y;
      self.pointerMoved += Math.abs(mdx) + Math.abs(mdy);

      if (self.dragNode) {
        const world = self._screenToWorld(sx, sy);
        self.dragNode.x = world.x;
        self.dragNode.y = world.y;
        self.dragNode.vx = 0;
        self.dragNode.vy = 0;
      } else if (self.panning) {
        self.camera.x -= mdx / self.camera.scale;
        self.camera.y -= mdy / self.camera.scale;
      } else {
        const hit = self._hitTest(sx, sy);
        const next = hit ? hit.id : null;
        if (next !== self.hoverId) {
          self.hoverId = next;
          self._onHover(hit || null);
        }
      }
      self.lastPointer = { x: sx, y: sy };
    });

    function endPointer(ev) {
      const wasNode = !!self.dragNode;
      const dragId = self.dragNode ? self.dragNode.id : null;
      const moved = self.pointerMoved;
      self.dragNode = null;
      self.panning = false;
      if (!wasNode || moved > 6) return;

      const rect = self.canvas.getBoundingClientRect();
      const sx = ev.clientX - rect.left;
      const sy = ev.clientY - rect.top;
      const hit = self._hitTest(sx, sy);
      if (hit && hit.id === dragId) {
        if (ev.shiftKey && self.focusId && self.focusId !== hit.id) {
          self.shortestPath(self.focusId, hit.id);
        } else {
          self.focusNode(hit.id, true);
        }
      }
    }

    this.canvas.addEventListener("pointerup", endPointer);
    this.canvas.addEventListener("pointercancel", function () {
      self.dragNode = null;
      self.panning = false;
    });

    this.canvas.addEventListener("click", function (ev) {
      // Click without prior drag movement is also handled via pointerup;
      // keep a direct path for shift-click when node wasn't dragged far.
      if (ev.detail === 0) return;
    });
  };

  global.GilvorGraph = { GraphView: GraphView, TYPE_COLORS: TYPE_COLORS };
})(window);
