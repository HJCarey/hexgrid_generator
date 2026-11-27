// Interactive hex map: pan, zoom, layers, picking, and painting.
// Plain JavaScript (no build step). Geometry matches src/hexgen/hexmath.py:
// pointy-top hexes, axial (q, r) coordinates, "odd-r" offset rectangles.
// All drawing happens in "world units" where a hex's corner radius is 1.

export const SQRT3 = Math.sqrt(3);
const DIRS = [[1, 0], [1, -1], [0, -1], [-1, 0], [-1, 1], [0, 1]];
const CORNERS = Array.from({ length: 6 }, (_, i) => {
  const a = (Math.PI / 180) * (60 * i - 30);
  return [Math.cos(a), Math.sin(a)];
});

const BG = '#16161a';
const FOG = ['#262932', '#2a2d37', '#2e313b'];
const WORLD_ZOOM = 4.5;   // GM "auto" mode shows the world layer below this zoom (or when zoomed out to fit)
const CACHE_ZOOM = 4;     // below this the play layer is drawn from a pre-rendered bitmap
const OUTLINE_ZOOM = 10;  // hex outlines appear above this
const GLYPH_ZOOM = 20;    // terrain glyphs appear above this

// --- hex math ---------------------------------------------------------------

export const offsetToAxial = (col, row) => [col - ((row - (row & 1)) >> 1), row];
export const axialToOffset = (q, r) => [q + ((r - (r & 1)) >> 1), r];
export const hexToPixel = (q, r) => [SQRT3 * (q + r / 2), 1.5 * r];
const hexDistance = (dq, dr) => Math.max(Math.abs(dq), Math.abs(dr), Math.abs(dq + dr));

export function pixelToHex(x, y) {
  const q = (SQRT3 / 3) * x - y / 3;
  const r = (2 / 3) * y;
  const s = -q - r;
  let rq = Math.round(q), rr = Math.round(r);
  const rs = Math.round(s);
  const dq = Math.abs(rq - q), dr = Math.abs(rr - r), ds = Math.abs(rs - s);
  if (dq > dr && dq > ds) rq = -rr - rs;
  else if (dr > ds) rr = -rq - rs;
  return [rq, rr];
}

export function hexesWithin(q, r, radius) {
  const out = [];
  for (let dq = -radius; dq <= radius; dq++) {
    for (let dr = Math.max(-radius, -dq - radius); dr <= Math.min(radius, -dq + radius); dr++) {
      out.push([q + dq, r + dr]);
    }
  }
  return out;
}

// World-layer clusters (see layers.py).
export function clusterCenter(pq, pr, k) {
  return [(2 * k + 1) * pq + k * pr, -k * pq + (k + 1) * pr];
}

export function parentOf(q, r, k) {
  if (k <= 0) return [q, r];
  const det = 3 * k * k + 3 * k + 1;
  const u = (q * (k + 1) - r * k) / det;
  const v = ((2 * k + 1) * r + k * q) / det;
  const u0 = Math.floor(u), v0 = Math.floor(v);
  for (const du of [0, 1, -1, 2]) {
    for (const dv of [0, 1, -1, 2]) {
      const [cq, cr] = clusterCenter(u0 + du, v0 + dv, k);
      if (hexDistance(q - cq, r - cr) <= k) return [u0 + du, v0 + dv];
    }
  }
  return [u0, v0];
}

// --- drawing helpers ----------------------------------------------------------

function shade(hex, f) {
  const n = parseInt(hex.slice(1), 16);
  const c = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => Math.max(0, Math.min(255, Math.round(v * f))));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}

function hash2(a, b) {
  let h = (Math.imul(a, 374761393) + Math.imul(b, 668265263)) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return (h ^ (h >>> 16)) >>> 0;
}

function addHex(p, x, y, size = 1) {
  p.moveTo(x + CORNERS[0][0] * size, y + CORNERS[0][1] * size);
  for (let i = 1; i < 6; i++) p.lineTo(x + CORNERS[i][0] * size, y + CORNERS[i][1] * size);
  p.closePath();
}

function addPoly(p, x, y, pts) {
  p.moveTo(x + pts[0][0], y + pts[0][1]);
  for (let i = 1; i < pts.length; i++) p.lineTo(x + pts[i][0], y + pts[i][1]);
  p.closePath();
}

function edge(q, r, d) {
  const [x, y] = hexToPixel(q, r);
  const a = CORNERS[(6 - d) % 6], b = CORNERS[(7 - d) % 6];
  return [x + a[0], y + a[1], x + b[0], y + b[1]];
}

// Little terrain pictures, drawn when zoomed in. Keyed by biome id; biomes
// without an entry just get their colour. `t` is a per-hex random in [0, 1).
function tree(p, x, y, w, h) {
  p.moveTo(x, y - h / 2); p.lineTo(x + w / 2, y + h / 2); p.lineTo(x - w / 2, y + h / 2); p.closePath();
}
function dot(p, x, y, rad) { p.moveTo(x + rad, y); p.arc(x, y, rad, 0, Math.PI * 2); }
function arcAt(p, x, y, rad, a0, a1) { p.moveTo(x + rad * Math.cos(a0), y + rad * Math.sin(a0)); p.arc(x, y, rad, a0, a1); }

const GLYPHS = {
  forest: { fill: true, draw(p, x, y, t) {
    const j = (t - 0.5) * 0.2;
    tree(p, x - 0.36 + j, y + 0.12, 0.3, 0.38); tree(p, x + 0.3, y + 0.18 - j, 0.3, 0.38); tree(p, x + j, y - 0.3, 0.3, 0.38);
  } },
  taiga: { fill: true, draw(p, x, y, t) {
    const j = (t - 0.5) * 0.2;
    tree(p, x - 0.35, y + 0.1 + j, 0.18, 0.5); tree(p, x, y - 0.22, 0.18, 0.5); tree(p, x + 0.35, y + 0.12 - j, 0.18, 0.5);
  } },
  jungle: { fill: true, draw(p, x, y, t) {
    const j = (t - 0.5) * 0.15;
    dot(p, x - 0.3, y + 0.1 + j, 0.2); dot(p, x + 0.28, y + 0.15, 0.22); dot(p, x - 0.02, y - 0.28 - j, 0.21); dot(p, x + 0.05, y + 0.4, 0.14);
  } },
  mountains: { draw(p, x, y, t) {
    const j = (t - 0.5) * 0.2;
    p.moveTo(x - 0.6, y + 0.35); p.lineTo(x - 0.12 + j, y - 0.45); p.lineTo(x + 0.18, y + 0.02);
    p.lineTo(x + 0.35, y - 0.2); p.lineTo(x + 0.6, y + 0.35);
    p.moveTo(x - 0.12 + j, y - 0.45); p.lineTo(x - 0.02 + j, y - 0.12);
  } },
  hills: { draw(p, x, y, t) {
    const j = (t - 0.5) * 0.2;
    arcAt(p, x - 0.22 + j, y + 0.25, 0.3, Math.PI * 1.1, Math.PI * 1.9);
    arcAt(p, x + 0.28, y + 0.05 - j, 0.24, Math.PI * 1.1, Math.PI * 1.9);
  } },
  desert: { draw(p, x, y, t) {
    const j = (t - 0.5) * 0.2;
    p.moveTo(x - 0.5, y + j); p.quadraticCurveTo(x - 0.1, y - 0.25 + j, x + 0.3, y + j);
    p.moveTo(x - 0.15, y + 0.35); p.quadraticCurveTo(x + 0.2, y + 0.12, x + 0.5, y + 0.3);
  } },
  ocean: { draw(p, x, y, t) {
    const j = (t - 0.5) * 0.25;
    for (const [ox, oy, w] of [[j, -0.15, 0.45], [-j, 0.22, 0.32]]) {
      p.moveTo(x + ox - w, y + oy);
      p.quadraticCurveTo(x + ox - w / 2, y + oy - 0.16, x + ox, y + oy);
      p.quadraticCurveTo(x + ox + w / 2, y + oy + 0.16, x + ox + w, y + oy);
    }
  } },
  swamp: { draw(p, x, y, t) {
    const j = (t - 0.5) * 0.2;
    p.moveTo(x - 0.45, y + 0.3); p.lineTo(x + 0.45, y + 0.3);
    for (const ox of [-0.25 + j, 0.2]) {
      p.moveTo(x + ox, y + 0.2); p.lineTo(x + ox, y - 0.2);
      p.moveTo(x + ox, y + 0.2); p.lineTo(x + ox - 0.14, y - 0.1);
      p.moveTo(x + ox, y + 0.2); p.lineTo(x + ox + 0.14, y - 0.1);
    }
  } },
  tundra: { draw(p, x, y, t) {
    const j = (t - 0.5) * 0.3;
    for (const [ox, oy] of [[-0.35, -0.1], [0.1 + j, -0.3], [0.3, 0.1], [-0.1, 0.3 - j]]) {
      p.moveTo(x + ox - 0.12, y + oy); p.lineTo(x + ox + 0.12, y + oy);
    }
  } },
  grassland: { draw(p, x, y, t) {
    const j = (t - 0.5) * 0.3;
    for (const [ox, oy] of [[-0.3 + j, 0.05], [0.25, -0.2 - j], [0.15 - j, 0.32]]) {
      p.moveTo(x + ox - 0.08, y + oy - 0.1); p.lineTo(x + ox, y + oy + 0.05); p.lineTo(x + ox + 0.08, y + oy - 0.1);
    }
  } },
  rift: { draw(p, x, y, t) {
    const a = t * Math.PI;
    for (let i = 0; i < 4; i++) {
      const ang = a + (i * Math.PI) / 4, len = i % 2 ? 0.2 : 0.42;
      p.moveTo(x - Math.cos(ang) * len, y - Math.sin(ang) * len); p.lineTo(x + Math.cos(ang) * len, y + Math.sin(ang) * len);
    }
  } },
};

// --- the map view -------------------------------------------------------------

export class HexMap {
  /**
   * opts: onHexClick(q, r), onRegionClick(pq, pr), onPaint([[q, r], ...]),
   *       onHover(info | null), onView()
   */
  constructor(canvas, opts = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.opts = opts;
    this.data = null;
    this.cam = { x: 0, y: 0, s: 10 };
    this.fitScale = 1;
    this.tool = 'inspect';      // 'inspect' | 'paint'
    this.paintLevel = 0;        // reveal code applied by the paint tool
    this.brush = 0;
    this.layerMode = 'auto';    // 'auto' | 'play' | 'world'
    this.showFog = false;
    this.showClusters = true;
    this.hover = null;          // [q, r]
    this.selected = null;       // [q, r]
    this.selectedRegion = null; // [pq, pr]
    this.pointers = new Map();
    this.drag = null;
    this.pinch = null;
    this._raf = 0;
    this._cache = null;
    this._anim = 0;
    new ResizeObserver(() => this._resize()).observe(canvas);
    this._bindEvents();
  }

  // --- public API -------------------------------------------------------------

  setData(data, { keepView = false } = {}) {
    const resized = !this.data || this.data.width !== data.width || this.data.height !== data.height;
    this.data = data;
    this._prepare();
    if (resized || !keepView) this.fit();
    this.render();
  }

  setTool(tool) { this.tool = tool; this.render(); }
  setLayerMode(mode) { this.layerMode = mode; this.render(); }
  setFog(on) { this.showFog = on; this._cache = null; this.render(); }
  setClusters(on) { this.showClusters = on; this.render(); }
  setBrush(radius) { this.brush = radius; this.render(); }
  select(q, r) { this.selected = q == null ? null : [q, r]; this.selectedRegion = null; this.render(); }
  selectRegion(pq, pr) { this.selectedRegion = pq == null ? null : [pq, pr]; this.selected = null; this.render(); }

  currentLayer() {
    if (!this.data || !this.data.regions) return 'play';
    if (this.layerMode !== 'auto') return this.layerMode;
    return this.cam.s < this._worldZoom() ? 'world' : 'play';
  }

  _worldZoom() { return Math.max(WORLD_ZOOM, this.fitScale * 1.5); }

  fit() {
    const { width, height } = this._viewSize();
    if (!this.data || !width) return;
    const b = this._bounds();
    const s = Math.min(width / (b.x1 - b.x0), height / (b.y1 - b.y0)) * 0.96;
    this.fitScale = s;
    this.cam = { x: (b.x0 + b.x1) / 2, y: (b.y0 + b.y1) / 2, s };
    this.render();
  }

  zoomBy(factor) {
    const { width, height } = this._viewSize();
    this.zoomAt(width / 2, height / 2, factor);
  }

  zoomAt(sx, sy, factor) {
    const [wx, wy] = this.screenToWorld(sx, sy);
    const s = Math.max(this.fitScale * 0.5, Math.min(120, this.cam.s * factor));
    const { width, height } = this._viewSize();
    this.cam = { x: wx - (sx - width / 2) / s, y: wy - (sy - height / 2) / s, s };
    this.render();
  }

  /** Smoothly move the camera to world point (x, y) at scale s. */
  flyTo(x, y, s = this.cam.s) {
    const from = { ...this.cam };
    const start = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - start) / 350);
      const e = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
      this.cam = {
        x: from.x + (x - from.x) * e,
        y: from.y + (y - from.y) * e,
        s: Math.exp(Math.log(from.s) + (Math.log(s) - Math.log(from.s)) * e),
      };
      this.render();
      if (t < 1) this._anim = requestAnimationFrame(step);
    };
    cancelAnimationFrame(this._anim);
    this._anim = requestAnimationFrame(step);
  }

  centerOnHex(q, r, s) {
    const [x, y] = hexToPixel(q, r);
    this.flyTo(x, y, s ?? Math.max(this.cam.s, 16));
  }

  zoomToRegion(pq, pr) {
    const [cq, cr] = clusterCenter(pq, pr, this.data.cluster_radius);
    const [x, y] = hexToPixel(cq, cr);
    const { width, height } = this._viewSize();
    const span = (2 * this.data.cluster_radius + 3) * SQRT3;
    this.flyTo(x, y, Math.max(this._worldZoom() * 1.3, Math.min(width, height) / span));
  }

  screenToWorld(sx, sy) {
    const { width, height } = this._viewSize();
    return [(sx - width / 2) / this.cam.s + this.cam.x, (sy - height / 2) / this.cam.s + this.cam.y];
  }

  hexAt(sx, sy) {
    return pixelToHex(...this.screenToWorld(sx, sy));
  }

  inMap(q, r) {
    const [col, row] = axialToOffset(q, r);
    return col >= 0 && row >= 0 && col < this.data.width && row < this.data.height;
  }

  /** Locally apply a reveal level (instant feedback while painting). */
  previewReveal(hexes, level) {
    const w = this.data.width;
    for (const [q, r] of hexes) {
      const [col, row] = axialToOffset(q, r);
      this.data.reveal[row * w + col] = level;
    }
    if (this.showFog) this._cache = null;
    this.render();
  }

  render() {
    if (!this._raf) this._raf = requestAnimationFrame(() => { this._raf = 0; this._draw(); });
  }

  // --- setup ------------------------------------------------------------------

  _viewSize() { return { width: this.canvas.clientWidth, height: this.canvas.clientHeight }; }

  _resize() {
    const dpr = window.devicePixelRatio || 1;
    const { width, height } = this._viewSize();
    this.canvas.width = Math.round(width * dpr);
    this.canvas.height = Math.round(height * dpr);
    if (this.data && this.fitScale === 1) this.fit();
    this.render();
  }

  _bounds() {
    const { width, height } = this.data;
    return { x0: -SQRT3 / 2, y0: -1, x1: SQRT3 * width, y1: 1.5 * (height - 1) + 1 };
  }

  _prepare() {
    const d = this.data;
    const n = d.width * d.height;
    this.colors = d.biomes.map((b) => [0.93, 1, 1.06].map((f) => shade(b.color, f)));
    this.glyphColors = d.biomes.map((b) => (b.id === 'ocean' ? shade(b.color, 1.5)
      : b.id === d.biomes[d.rift_index].id ? '#f3e8ff' : shade(b.color, 0.62)));
    this.variant = new Uint8Array(n);
    this.rand = new Float32Array(n);
    for (let row = 0; row < d.height; row++) {
      for (let col = 0; col < d.width; col++) {
        const h = hash2(col, row);
        this.variant[row * d.width + col] = h % 3;
        this.rand[row * d.width + col] = (h >>> 8) / 16777216;
      }
    }
    this.markers = d.markers.map(([q, r, count]) => ({ q, r, count, xy: hexToPixel(q, r) }));

    this.bubbleSegs = [];
    for (const b of d.bubbles) {
      const set = new Set(b.hexes.map(([q, r]) => `${q},${r}`));
      for (const [q, r] of b.hexes) {
        for (let k = 0; k < 6; k++) {
          if (!set.has(`${q + DIRS[k][0]},${r + DIRS[k][1]}`)) this.bubbleSegs.push(edge(q, r, k));
        }
      }
    }

    this.riftCells = [];
    for (let i = 0; i < n; i++) {
      if (d.tiles[i] === d.rift_index) {
        const row = Math.floor(i / d.width), col = i % d.width;
        this.riftCells.push([SQRT3 * (col + (row & 1) / 2), 1.5 * row, this.rand[i]]);
      }
    }

    this.clusterSegs = null;
    this.regionGeom = null;
    if (d.regions) {
      const k = d.cluster_radius;
      const parent = new Float64Array(n);
      for (let row = 0; row < d.height; row++) {
        for (let col = 0; col < d.width; col++) {
          const [pq, pr] = parentOf(...offsetToAxial(col, row), k);
          parent[row * d.width + col] = pq * 100003 + pr;
        }
      }
      this.clusterSegs = Array.from({ length: d.height }, () => []);
      for (let row = 0; row < d.height; row++) {
        for (let col = 0; col < d.width; col++) {
          const [q, r] = offsetToAxial(col, row);
          for (let dir = 0; dir < 3; dir++) {
            const nq = q + DIRS[dir][0], nr = r + DIRS[dir][1];
            const [nc, nrow] = axialToOffset(nq, nr);
            if (nc < 0 || nrow < 0 || nc >= d.width || nrow >= d.height) continue;
            if (parent[row * d.width + col] !== parent[nrow * d.width + nc]) this.clusterSegs[row].push(edge(q, r, dir));
          }
        }
      }
      const ax = SQRT3 * ((2 * k + 1) - k / 2), ay = -1.5 * k;
      const R = Math.hypot(ax, ay) / SQRT3, rot = Math.atan2(ay, ax);
      const pts = (scale) => Array.from({ length: 6 }, (_, i) => {
        const a = (Math.PI / 180) * (60 * i - 30) + rot;
        return [Math.cos(a) * R * scale, Math.sin(a) * R * scale];
      });
      this.regionGeom = {
        R, outer: pts(1), inner: pts(0.42),
        regions: d.regions.map((g) => ({ ...g, xy: hexToPixel(...g.center), v: hash2(...g.parent) % 3 })),
      };
    }
    this._cache = null;
    this._worldCache = null;
  }

  // --- drawing ----------------------------------------------------------------

  _draw() {
    const ctx = this.ctx;
    const dpr = window.devicePixelRatio || 1;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = BG;
    ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);
    if (!this.data) return;
    const { width, height } = this._viewSize();
    const s = this.cam.s;
    ctx.setTransform(dpr * s, 0, 0, dpr * s, dpr * (width / 2 - this.cam.x * s), dpr * (height / 2 - this.cam.y * s));
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    const layer = this.currentLayer();
    if (layer === 'world') this._drawWorld();
    else this._drawPlay();
    this._drawOverlays(layer);
    this.opts.onView?.({ layer, scale: s });
  }

  _visibleRange() {
    const { width, height } = this._viewSize();
    const [x0, y0] = this.screenToWorld(0, 0);
    const [x1, y1] = this.screenToWorld(width, height);
    const d = this.data;
    return {
      r0: Math.max(0, Math.floor((y0 - 1) / 1.5)),
      r1: Math.min(d.height - 1, Math.ceil((y1 + 1) / 1.5)),
      c0: Math.max(0, Math.floor(x0 / SQRT3) - 1),
      c1: Math.min(d.width - 1, Math.ceil(x1 / SQRT3) + 1),
      x0, y0, x1, y1,
    };
  }

  _fillCells(ctx, rows, cols, grow, fogOverlay) {
    const d = this.data, w = d.width;
    const paths = new Map();
    const fog = [new Path2D(), new Path2D()];
    let fogUsed = false;
    for (let row = rows[0]; row <= rows[1]; row++) {
      const y = 1.5 * row, xo = (row & 1) / 2;
      for (let col = cols[0]; col <= cols[1]; col++) {
        const i = row * w + col, t = d.tiles[i], x = SQRT3 * (col + xo);
        const key = t < 0 ? -1 - this.variant[i] : t * 3 + this.variant[i];
        let p = paths.get(key);
        if (!p) paths.set(key, (p = new Path2D()));
        addHex(p, x, y, grow);
        if (fogOverlay && d.reveal[i] < 2) { addHex(fog[d.reveal[i]], x, y, grow); fogUsed = true; }
      }
    }
    for (const [key, p] of paths) {
      ctx.fillStyle = key < 0 ? FOG[-1 - key] : this.colors[Math.floor(key / 3)][key % 3];
      ctx.fill(p);
    }
    if (fogUsed) {
      ctx.fillStyle = 'rgba(8,8,16,0.6)'; ctx.fill(fog[0]);
      ctx.fillStyle = 'rgba(8,8,16,0.28)'; ctx.fill(fog[1]);
    }
  }

  _drawPlay() {
    const ctx = this.ctx, d = this.data, s = this.cam.s;
    if (s < CACHE_ZOOM) { this._drawCache(); return; }
    const v = this._visibleRange();
    const fogOverlay = this.showFog && d.view === 'gm';
    this._fillCells(ctx, [v.r0, v.r1], [v.c0, v.c1], 1 + 0.7 / s, fogOverlay);

    // Rift glow.
    const rift = new Path2D();
    let anyRift = false;
    for (const [x, y] of this.riftCells) {
      if (x < v.x0 - 2 || x > v.x1 + 2 || y < v.y0 - 2 || y > v.y1 + 2) continue;
      addHex(rift, x, y, 1); anyRift = true;
    }
    if (anyRift) {
      ctx.save();
      ctx.shadowColor = 'rgba(200,130,255,0.95)';
      ctx.shadowBlur = 12 * (window.devicePixelRatio || 1);
      ctx.fillStyle = this.colors[d.rift_index][2];
      ctx.fill(rift);
      ctx.restore();
    }

    if (s >= GLYPH_ZOOM) {
      const fills = new Map(), strokes = new Map();
      for (let row = v.r0; row <= v.r1; row++) {
        for (let col = v.c0; col <= v.c1; col++) {
          const i = row * d.width + col, t = d.tiles[i];
          if (t < 0) continue;
          const g = GLYPHS[d.biomes[t].id];
          if (!g) continue;
          const bucket = g.fill ? fills : strokes;
          let p = bucket.get(t);
          if (!p) bucket.set(t, (p = new Path2D()));
          g.draw(p, SQRT3 * (col + (row & 1) / 2), 1.5 * row, this.rand[i]);
        }
      }
      ctx.globalAlpha = Math.min(1, (s - GLYPH_ZOOM) / 8 + 0.35);
      for (const [t, p] of fills) { ctx.fillStyle = this.glyphColors[t]; ctx.fill(p); }
      ctx.lineWidth = Math.max(1.3, s * 0.045) / s;
      for (const [t, p] of strokes) { ctx.strokeStyle = this.glyphColors[t]; ctx.stroke(p); }
      ctx.globalAlpha = 1;
    }

    if (s >= OUTLINE_ZOOM) {
      const p = new Path2D();
      for (let row = v.r0; row <= v.r1; row++) {
        for (let col = v.c0; col <= v.c1; col++) addHex(p, SQRT3 * (col + (row & 1) / 2), 1.5 * row, 1);
      }
      ctx.strokeStyle = `rgba(0,0,0,${Math.min(0.25, (s - OUTLINE_ZOOM) / 30 + 0.08)})`;
      ctx.lineWidth = 1 / s;
      ctx.stroke(p);
    }
  }

  _drawCache() {
    const d = this.data;
    if (!this._cache) {
      const b = this._bounds();
      const bw = b.x1 - b.x0, bh = b.y1 - b.y0;
      const cs = Math.min(6, 4096 / bw, 4096 / bh);
      const c = document.createElement('canvas');
      c.width = Math.ceil(bw * cs); c.height = Math.ceil(bh * cs);
      const cctx = c.getContext('2d');
      cctx.setTransform(cs, 0, 0, cs, -b.x0 * cs, -b.y0 * cs);
      this._fillCells(cctx, [0, d.height - 1], [0, d.width - 1], 1.04, this.showFog && d.view === 'gm');
      this._cache = { canvas: c, cs, x0: b.x0, y0: b.y0 };
    }
    const c = this._cache;
    this.ctx.imageSmoothingEnabled = true;
    this.ctx.drawImage(c.canvas, c.x0, c.y0, c.canvas.width / c.cs, c.canvas.height / c.cs);
  }

  _drawWorld() {
    const ctx = this.ctx, g = this.regionGeom, s = this.cam.s;
    if (!this._worldCache) {
      // The world layer only shows when zoomed out, so draw it once to a bitmap.
      const b = this._bounds();
      const pad = g.R;
      const bw = b.x1 - b.x0 + 2 * pad, bh = b.y1 - b.y0 + 2 * pad;
      const cs = Math.min(16, 4096 / bw, 4096 / bh);
      const c = document.createElement('canvas');
      c.width = Math.ceil(bw * cs); c.height = Math.ceil(bh * cs);
      const cctx = c.getContext('2d');
      cctx.setTransform(cs, 0, 0, cs, (pad - b.x0) * cs, (pad - b.y0) * cs);
      cctx.lineJoin = 'round';
      this._paintWorld(cctx, cs);
      this._worldCache = { canvas: c, cs, x0: b.x0 - pad, y0: b.y0 - pad };
    }
    const c = this._worldCache;
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(c.canvas, c.x0, c.y0, c.canvas.width / c.cs, c.canvas.height / c.cs);

    if (g.R * s > 26) {
      ctx.font = `600 ${13 / s}px system-ui, sans-serif`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineWidth = 3 / s;
      ctx.strokeStyle = 'rgba(0,0,0,0.75)';
      ctx.fillStyle = '#fff';
      for (const reg of g.regions) {
        if (!reg.name) continue;
        ctx.strokeText(reg.name, reg.xy[0], reg.xy[1]);
        ctx.fillText(reg.name, reg.xy[0], reg.xy[1]);
      }
    }
  }

  _paintWorld(ctx, s) {
    const d = this.data, g = this.regionGeom;
    const fills = new Map(), inner = new Map(), outline = new Path2D();
    for (const reg of g.regions) {
      const [x, y] = reg.xy;
      const key = reg.dominant * 3 + reg.v;
      if (!fills.has(key)) fills.set(key, new Path2D());
      addPoly(fills.get(key), x, y, g.outer);
      addPoly(outline, x, y, g.outer);
      if (reg.second != null && reg.second_frac >= 0.25) {
        if (!inner.has(reg.second)) inner.set(reg.second, new Path2D());
        addPoly(inner.get(reg.second), x, y, g.inner);
      }
    }
    for (const [key, p] of fills) { ctx.fillStyle = this.colors[Math.floor(key / 3)][key % 3]; ctx.fill(p); }
    for (const [t, p] of inner) { ctx.fillStyle = this.colors[t][0]; ctx.fill(p); }
    ctx.strokeStyle = 'rgba(0,0,0,0.55)';
    ctx.lineWidth = 1.5 / s;
    ctx.stroke(outline);

    const rift = new Path2D();
    for (const [x, y] of this.riftCells) addHex(rift, x, y, 1.1);
    ctx.save();
    ctx.shadowColor = 'rgba(200,130,255,0.95)';
    ctx.shadowBlur = 8;
    ctx.fillStyle = this.colors[d.rift_index][2];
    ctx.fill(rift);
    ctx.restore();
  }

  _drawOverlays(layer) {
    const ctx = this.ctx, s = this.cam.s, d = this.data;

    if (layer === 'play' && this.showClusters && this.clusterSegs && s >= 2.5) {
      const v = this._visibleRange();
      const p = new Path2D();
      for (let row = v.r0; row <= v.r1; row++) {
        for (const [x1, y1, x2, y2] of this.clusterSegs[row]) { p.moveTo(x1, y1); p.lineTo(x2, y2); }
      }
      ctx.strokeStyle = 'rgba(10,10,16,0.6)';
      ctx.lineWidth = Math.max(1, s * 0.07) / s;
      ctx.stroke(p);
    }

    if (this.bubbleSegs.length) {
      const p = new Path2D();
      for (const [x1, y1, x2, y2] of this.bubbleSegs) { p.moveTo(x1, y1); p.lineTo(x2, y2); }
      ctx.save();
      ctx.shadowColor = 'rgba(255,214,90,0.8)';
      ctx.shadowBlur = 6 * (window.devicePixelRatio || 1);
      ctx.strokeStyle = '#ffd65a';
      ctx.lineWidth = Math.max(2, s * 0.12) / s;
      ctx.stroke(p);
      ctx.restore();
    }

    if (layer === 'play' && s >= 5 && this.markers.length) {
      const p = new Path2D();
      const rad = Math.max(0.22, 4 / s);
      for (const m of this.markers) dot(p, m.xy[0], m.xy[1], rad);
      ctx.fillStyle = '#121216';
      ctx.fill(p);
      ctx.strokeStyle = '#f5f5f5';
      ctx.lineWidth = 1.5 / s;
      ctx.stroke(p);
      if (s >= 22) {
        ctx.font = `700 ${10 / s}px system-ui, sans-serif`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillStyle = '#fff';
        for (const m of this.markers) if (m.count > 1) ctx.fillText(String(m.count), m.xy[0], m.xy[1] + 0.02);
      }
    }

    // Hover and selection.
    if (layer === 'world') {
      const g = this.regionGeom;
      const ring = (pq, pr, color, w) => {
        const [x, y] = hexToPixel(...clusterCenter(pq, pr, d.cluster_radius));
        const p = new Path2D();
        addPoly(p, x, y, g.outer);
        ctx.strokeStyle = color; ctx.lineWidth = w / s; ctx.stroke(p);
      };
      if (this.hover) ring(...parentOf(...this.hover, d.cluster_radius), 'rgba(255,255,255,0.8)', 2);
      if (this.selectedRegion) ring(...this.selectedRegion, '#6ee7ff', 3);
    } else {
      if (this.hover) {
        const p = new Path2D();
        const radius = this.tool === 'paint' ? this.brush : 0;
        for (const [q, r] of hexesWithin(...this.hover, radius)) {
          if (this.inMap(q, r)) addHex(p, ...hexToPixel(q, r), 1);
        }
        ctx.strokeStyle = 'rgba(255,255,255,0.85)';
        ctx.lineWidth = 2 / s;
        ctx.stroke(p);
      }
      if (this.selected) {
        const p = new Path2D();
        addHex(p, ...hexToPixel(...this.selected), 1);
        ctx.strokeStyle = '#6ee7ff';
        ctx.lineWidth = Math.max(3, s * 0.1) / s;
        ctx.stroke(p);
      }
    }
  }

  // --- input --------------------------------------------------------------------

  _bindEvents() {
    const c = this.canvas;
    c.style.touchAction = 'none';
    c.addEventListener('contextmenu', (e) => e.preventDefault());

    c.addEventListener('wheel', (e) => {
      e.preventDefault();
      const scale = e.deltaMode === 1 ? 0.05 : 0.0018;
      this.zoomAt(e.offsetX, e.offsetY, Math.exp(-e.deltaY * scale));
    }, { passive: false });

    c.addEventListener('pointerdown', (e) => {
      c.setPointerCapture(e.pointerId);
      this.pointers.set(e.pointerId, [e.offsetX, e.offsetY]);
      cancelAnimationFrame(this._anim);
      if (this.pointers.size === 2) {
        const [[ax, ay], [bx, by]] = [...this.pointers.values()];
        this.pinch = { dist: Math.hypot(ax - bx, ay - by), mid: [(ax + bx) / 2, (ay + by) / 2] };
        this.drag = null;
        return;
      }
      if (!this.data || this.pointers.size > 2) return;
      const paint = e.button === 0 && this.tool === 'paint' && this.currentLayer() === 'play';
      this.drag = { mode: paint ? 'paint' : 'pan', sx: e.offsetX, sy: e.offsetY, cam: { ...this.cam }, moved: false, painted: new Map() };
      if (paint) this._paintAt(e.offsetX, e.offsetY);
    });

    c.addEventListener('pointermove', (e) => {
      if (this.pointers.has(e.pointerId)) this.pointers.set(e.pointerId, [e.offsetX, e.offsetY]);
      if (this.pinch && this.pointers.size === 2) {
        const [[ax, ay], [bx, by]] = [...this.pointers.values()];
        const dist = Math.hypot(ax - bx, ay - by), mid = [(ax + bx) / 2, (ay + by) / 2];
        this.cam.x -= (mid[0] - this.pinch.mid[0]) / this.cam.s;
        this.cam.y -= (mid[1] - this.pinch.mid[1]) / this.cam.s;
        this.zoomAt(mid[0], mid[1], dist / this.pinch.dist);
        this.pinch = { dist, mid };
        return;
      }
      if (this.drag?.mode === 'pan') {
        const dx = e.offsetX - this.drag.sx, dy = e.offsetY - this.drag.sy;
        if (Math.abs(dx) + Math.abs(dy) > 4) this.drag.moved = true;
        if (this.drag.moved) {
          this.cam = { ...this.cam, x: this.drag.cam.x - dx / this.cam.s, y: this.drag.cam.y - dy / this.cam.s };
          this.render();
        }
      } else if (this.drag?.mode === 'paint') {
        this._paintAt(e.offsetX, e.offsetY);
      }
      this._updateHover(e.offsetX, e.offsetY);
    });

    const end = (e) => {
      this.pointers.delete(e.pointerId);
      if (this.pinch) {
        if (this.pointers.size < 2) this.pinch = null;
        this.drag = null;
        return;
      }
      const drag = this.drag;
      this.drag = null;
      if (!drag || e.type === 'pointercancel') return;
      if (drag.mode === 'paint') {
        if (drag.painted.size) this.opts.onPaint?.([...drag.painted.values()]);
      } else if (!drag.moved) {
        this._click(e.offsetX, e.offsetY);
      }
    };
    c.addEventListener('pointerup', end);
    c.addEventListener('pointercancel', end);
    c.addEventListener('pointerleave', () => { this.hover = null; this.opts.onHover?.(null); this.render(); });

    c.addEventListener('dblclick', (e) => {
      if (!this.data) return;
      if (this.currentLayer() === 'world') {
        this.zoomToRegion(...parentOf(...this.hexAt(e.offsetX, e.offsetY), this.data.cluster_radius));
      } else if (this.tool !== 'paint') {
        const [x, y] = this.screenToWorld(e.offsetX, e.offsetY);
        this.flyTo(x, y, Math.min(120, this.cam.s * 2));
      }
    });
  }

  _updateHover(sx, sy) {
    if (!this.data) return;
    const [q, r] = this.hexAt(sx, sy);
    const inside = this.inMap(q, r);
    const next = inside ? [q, r] : null;
    if (String(next) !== String(this.hover)) {
      this.hover = next;
      if (next) {
        const [col, row] = axialToOffset(q, r);
        const info = { q, r, col, row, layer: this.currentLayer() };
        if (this.data.regions) info.region = parentOf(q, r, this.data.cluster_radius);
        this.opts.onHover?.(info);
      } else {
        this.opts.onHover?.(null);
      }
      this.render();
    }
  }

  _click(sx, sy) {
    const [q, r] = this.hexAt(sx, sy);
    if (!this.inMap(q, r)) return;
    if (this.currentLayer() === 'world') {
      const [pq, pr] = parentOf(q, r, this.data.cluster_radius);
      this.selectRegion(pq, pr);
      this.opts.onRegionClick?.(pq, pr);
    } else {
      this.select(q, r);
      this.opts.onHexClick?.(q, r);
    }
  }

  _paintAt(sx, sy) {
    const [q, r] = this.hexAt(sx, sy);
    const fresh = [];
    for (const [hq, hr] of hexesWithin(q, r, this.brush)) {
      const key = `${hq},${hr}`;
      if (!this.inMap(hq, hr) || this.drag.painted.has(key)) continue;
      this.drag.painted.set(key, [hq, hr]);
      fresh.push([hq, hr]);
    }
    if (fresh.length) this.previewReveal(fresh, this.paintLevel);
  }
}
