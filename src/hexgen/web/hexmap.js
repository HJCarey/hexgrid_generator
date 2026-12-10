// Interactive hex map: pan, zoom, layers, picking, and painting.
// Plain JavaScript (no build step). Geometry matches src/hexgen/hexmath.py:
// pointy-top hexes, axial (q, r) coordinates, "odd-r" offset rectangles.
// All drawing happens in "world units" where a hex's corner radius is 1.
//
// Layers: level 0 = play hexes; level 1, 2, ... = clusters of the level below
// (regions, continents). Wrapping maps are drawn as repeated copies side by
// side, so panning east or west goes round the globe forever.

export const SQRT3 = Math.sqrt(3);
const DIRS = [[1, 0], [1, -1], [0, -1], [-1, 0], [-1, 1], [0, 1]];
const CORNERS = Array.from({ length: 6 }, (_, i) => {
  const a = (Math.PI / 180) * (60 * i - 30);
  return [Math.cos(a), Math.sin(a)];
});

const BG = '#16161a';
// Map marker colours by feature kind (see FEATURE_KINDS in views.py).
export const KIND_COLORS = {
  settlement: '#f8fafc', ruin: '#c4b5fd', lair: '#f87171', wanderers: '#fb923c',
  event: '#38bdf8', landmark: '#a3e635', other: '#d4d4d8',
};
const FOG = ['#262932', '#2a2d37', '#2e313b'];
const PLAY_MIN = 7;       // auto mode: play layer when a hex is at least this many px across (radius)
const LAYER_MIN_PX = 16;  // auto mode: use the finest layer whose cells are at least this big
const CACHE_ZOOM = 4;     // below this the play layer is drawn from a pre-rendered bitmap
const OUTLINE_ZOOM = 10;  // hex outlines appear above this
const GLYPH_ZOOM = 20;    // terrain glyphs appear above this

// --- hex math ---------------------------------------------------------------

export const offsetToAxial = (col, row) => [col - ((row - (row & 1)) >> 1), row];
export const axialToOffset = (q, r) => [q + ((r - (r & 1)) >> 1), r];
export const hexToPixel = (q, r) => [SQRT3 * (q + r / 2), 1.5 * r];
const hexDistance = (dq, dr) => Math.max(Math.abs(dq), Math.abs(dr), Math.abs(dq + dr));
const mod = (a, n) => ((a % n) + n) % n;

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

// Layer clusters (see layers.py).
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

export function ancestor(q, r, radii, level) {
  for (let i = 0; i < level; i++) [q, r] = parentOf(q, r, radii[i]);
  return [q, r];
}

export function layerCenter(q, r, radii, level) {
  for (let i = level - 1; i >= 0; i--) [q, r] = clusterCenter(q, r, radii[i]);
  return [q, r];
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
  // The default set is forest, plains, mountains, desert, water and snow. The
  // others (taiga, jungle, hills, swamp) are kept for custom biome sets.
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
  water: { draw(p, x, y, t) {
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
  snow: { draw(p, x, y, t) {
    // Little six-pointed flakes.
    const j = (t - 0.5) * 0.3;
    for (const [ox, oy, rad] of [[-0.3, -0.05 + j, 0.13], [0.22 + j, -0.28, 0.1], [0.18, 0.27, 0.12]]) {
      for (let i = 0; i < 3; i++) {
        const a = (i * Math.PI) / 3;
        p.moveTo(x + ox - Math.cos(a) * rad, y + oy - Math.sin(a) * rad);
        p.lineTo(x + ox + Math.cos(a) * rad, y + oy + Math.sin(a) * rad);
      }
    }
  } },
  plains: { draw(p, x, y, t) {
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
   * opts: onHexClick(q, r), onCellClick(level, q, r), onPaint([[q, r], ...]),
   *       onHover(info | null), onView({level, levelName, scale})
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
    this.layerMode = 'auto';    // 'auto' | 0 (play) | 1 (regions) | 2 (continents) ...
    this.showFog = false;
    this.showClusters = true;
    this.hover = null;          // [q, r] canonical play hex
    this.selected = null;       // [q, r]
    this.selectedCell = null;   // {level, q, r}
    this.pointers = new Map();
    this.drag = null;
    this.pinch = null;
    this._raf = 0;
    this._cache = null;
    this._levelCache = {};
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
  setLayerMode(mode) { this.layerMode = mode === 'auto' ? 'auto' : Number(mode); this.render(); }
  setFog(on) { this.showFog = on; this._cache = null; this.render(); }  // cache rebuilds lazily
  setClusters(on) { this.showClusters = on; this.render(); }
  setBrush(radius) { this.brush = radius; this.render(); }
  select(q, r) { this.selected = q == null ? null : [q, r]; this.selectedCell = null; this.render(); }
  selectCell(level, q, r) { this.selectedCell = level == null ? null : { level, q, r }; this.selected = null; this.render(); }

  levelCount() { return this.data?.layers ? this.data.layers.length : 0; }
  levelName(level) { return level === 0 ? 'play' : this.data.layers[level - 1].name; }

  currentLevel() {
    const n = this.levelCount();
    if (!n) return 0;
    if (this.layerMode !== 'auto') return Math.min(this.layerMode, n);
    const s = this.cam.s;
    if (s >= PLAY_MIN) return 0;
    for (let level = 1; level < n; level++) if (this.geom[level].R * s >= LAYER_MIN_PX) return level;
    return n;
  }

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
    const minS = this.fitScale * (this.data?.wrap ? 0.8 : 0.5);
    const s = Math.max(minS, Math.min(120, this.cam.s * factor));
    const { width, height } = this._viewSize();
    this.cam = { x: wx - (sx - width / 2) / s, y: wy - (sy - height / 2) / s, s };
    this.render();
  }

  /** Smoothly move the camera to world point (x, y) at scale s. */
  flyTo(x, y, s = this.cam.s) {
    const from = { ...this.cam };
    if (this.data?.wrap) {  // go the short way round the globe
      const P = this._period();
      x = from.x + mod(x - from.x + P / 2, P) - P / 2;
    }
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

  /** Zoom so a region/continent fills most of the view, showing the layer below it. */
  zoomToCell(level, q, r) {
    const [cq, cr] = layerCenter(q, r, this.data.layer_radii, level);
    const [x, y] = hexToPixel(cq, cr);
    const { width, height } = this._viewSize();
    let s = Math.min(width, height) / (2 * this.geom[level].R * 1.6);
    if (level === 1) s = Math.max(s, PLAY_MIN * 1.2);
    else s = Math.min(s, PLAY_MIN * 0.9);
    this.flyTo(x, y, s);
  }

  screenToWorld(sx, sy) {
    const { width, height } = this._viewSize();
    return [(sx - width / 2) / this.cam.s + this.cam.x, (sy - height / 2) / this.cam.s + this.cam.y];
  }

  /** The on-map hex at a screen point (wrapping handled), or null. */
  hexAt(sx, sy) {
    const [q, r] = pixelToHex(...this.screenToWorld(sx, sy));
    return this.canon(q, r);
  }

  /** Map any axial hex to the on-map hex it refers to, or null if off the map. */
  canon(q, r) {
    const [col, row] = axialToOffset(q, r);
    const d = this.data;
    if (row < 0 || row >= d.height) return null;
    if (col >= 0 && col < d.width) return [q, r];
    if (!d.wrap) return null;
    return offsetToAxial(mod(col, d.width), row);
  }

  /** Locally apply a reveal level (instant feedback while painting). */
  previewReveal(hexes, level) {
    const w = this.data.width;
    const changed = [];
    for (const [q, r] of hexes) {
      const [col, row] = axialToOffset(q, r);
      this.data.reveal[row * w + col] = level;
      changed.push(row * w + col);
    }
    if (this.showFog) this._patchCache(changed);
    this.render();
  }

  /**
   * Apply a small server update without reloading the map.
   * cells: [[index, tile, reveal, featureCount, protected, visibleToPlayers, kindIndex, name], ...]
   */
  applyCells(cells) {
    const d = this.data;
    const changed = [];
    for (const [i, tile, reveal, ...marker] of cells) {
      d.tiles[i] = tile;
      d.reveal[i] = reveal;
      const row = Math.floor(i / d.width), col = i % d.width;
      const [q, r] = offsetToAxial(col, row);
      if (marker[0]) this.markerMap.set(i, this._marker(q, r, marker));
      else this.markerMap.delete(i);
      changed.push(i);
    }
    this.markers = [...this.markerMap.values()];
    this._patchCache(changed);
    this.render();
  }

  /** Index of an on-map hex in the flat tiles/reveal arrays. */
  indexOf(q, r) {
    const [col, row] = axialToOffset(q, r);
    return row * this.data.width + col;
  }

  /** Locally change the terrain of some hexes (instant feedback while painting). */
  previewTiles(hexes, tile) {
    const changed = hexes.map(([q, r]) => this.indexOf(q, r)).filter((i) => this.data.tiles[i] !== this.data.rift_index);
    for (const i of changed) this.data.tiles[i] = tile;
    this._patchCache(changed);
    this.render();
  }

  /** Replace the bubble areas (from a server update). */
  setBubbles(bubbles) {
    this.data.bubbles = bubbles;
    this._prepareBubbles();
    this.render();
  }

  /** Replace the region/continent summaries (after terrain was painted). */
  setLayers(layers) {
    this.data.layers = layers;
    this._prepareGeom();
    this._levelCache = {};
    this.render();
  }

  setLayerName(level, q, r, name) {
    const cell = this.geom[level]?.cells.find((c) => c.hex[0] === q && c.hex[1] === r);
    if (cell) cell.name = name;
    this.render();
  }

  render() {
    if (!this._raf) this._raf = requestAnimationFrame(() => { this._raf = 0; this._draw(); });
  }

  // --- setup ------------------------------------------------------------------

  _viewSize() { return { width: this.canvas.clientWidth, height: this.canvas.clientHeight }; }
  _period() { return SQRT3 * this.data.width; }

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
    const radii = d.layer_radii || [];
    this.colors = d.biomes.map((b) => [0.93, 1, 1.06].map((f) => shade(b.color, f)));
    this.glyphColors = d.biomes.map((b, i) => (b.id === 'water' ? shade(b.color, 1.5)
      : i === d.rift_index ? '#f3e8ff' : shade(b.color, 0.62)));
    this.variant = new Uint8Array(n);
    this.rand = new Float32Array(n);
    for (let row = 0; row < d.height; row++) {
      for (let col = 0; col < d.width; col++) {
        const h = hash2(col, row);
        this.variant[row * d.width + col] = h % 3;
        this.rand[row * d.width + col] = (h >>> 8) / 16777216;
      }
    }
    this.markerMap = new Map();
    for (const [q, r, ...marker] of d.markers) {
      const [col, row] = axialToOffset(q, r);
      this.markerMap.set(row * d.width + col, this._marker(q, r, marker));
    }
    this.markers = [...this.markerMap.values()];
    this._rgba = new Map();
    this._prepareBubbles();

    this.riftCells = [];
    for (let i = 0; i < n; i++) {
      if (d.tiles[i] === d.rift_index) {
        const row = Math.floor(i / d.width), col = i % d.width;
        this.riftCells.push([SQRT3 * (col + (row & 1) / 2), 1.5 * row]);
      }
    }

    this._prepareGeom();

    // Region/continent borders on the play layer: for each hex edge, the
    // coarsest level at which the two sides belong to different cells.
    this.borderSegs = null;
    if (d.layers?.length) {
      const levels = d.layers.length;
      const keys = Array.from({ length: levels }, () => new Float64Array(n));
      for (let row = 0; row < d.height; row++) {
        for (let col = 0; col < d.width; col++) {
          let [q, r] = offsetToAxial(col, row);
          for (let L = 0; L < levels; L++) {
            [q, r] = parentOf(q, r, radii[L]);
            keys[L][row * d.width + col] = q * 100003 + r;
          }
        }
      }
      this.borderSegs = Array.from({ length: d.height }, () => []);
      for (let row = 0; row < d.height; row++) {
        for (let col = 0; col < d.width; col++) {
          const [q, r] = offsetToAxial(col, row);
          const i = row * d.width + col;
          for (let dir = 0; dir < 3; dir++) {
            const c = this.canon(q + DIRS[dir][0], r + DIRS[dir][1]);
            if (!c) continue;
            const [nc, nrow] = axialToOffset(...c);
            const j = nrow * d.width + nc;
            if (d.tiles[i] === d.rift_index && d.tiles[j] === d.rift_index) continue;  // no borders inside the rift
            let level = 0;
            for (let L = levels; L >= 1; L--) if (keys[L - 1][i] !== keys[L - 1][j]) { level = L; break; }
            if (level) this.borderSegs[row].push([...edge(q, r, dir), level]);
          }
        }
      }
    }
    this._cache = null;
    this._levelCache = {};
  }

  _marker(q, r, [count, prot, shown, kind, name, locOnly]) {
    const kindName = this.data.kinds?.[kind] ?? 'other';
    return { q, r, count, prot, shown, kind: kindName, name, locOnly: !!locOnly,
      color: KIND_COLORS[kindName] ?? KIND_COLORS.other, xy: hexToPixel(q, r) };
  }

  _prepareBubbles() {
    // Frozen-terrain areas get a solid gold border; feature-only areas a dashed one.
    this.bubbleSegs = { frozen: [], ward: [] };
    for (const b of this.data.bubbles) {
      const set = new Set(b.hexes.map(([q, r]) => `${q},${r}`));
      const out = b.freeze_terrain === false ? this.bubbleSegs.ward : this.bubbleSegs.frozen;
      for (const [q, r] of b.hexes) {
        for (let k = 0; k < 6; k++) {
          const c = this.canon(q + DIRS[k][0], r + DIRS[k][1]);
          if (!c || !set.has(`${c[0]},${c[1]}`)) out.push(edge(q, r, k));
        }
      }
    }
  }

  _prepareGeom() {
    const d = this.data, radii = d.layer_radii || [];
    // Geometry of each layer above play.
    this.geom = [null];
    for (const layer of d.layers || []) {
      const L = layer.level;
      const [aq, ar] = layerCenter(1, 0, radii, L), [oq, or] = layerCenter(0, 0, radii, L);
      const [ax, ay] = hexToPixel(aq - oq, ar - or);
      const R = Math.hypot(ax, ay) / SQRT3, rot = Math.atan2(ay, ax);
      const pts = (scale) => Array.from({ length: 6 }, (_, i) => {
        const a = (Math.PI / 180) * (60 * i - 30) + rot;
        return [Math.cos(a) * R * scale, Math.sin(a) * R * scale];
      });
      this.geom[L] = {
        R, rot, outer: pts(1), inner: pts(0.42),
        cells: layer.cells.map((c) => ({ ...c, xy: hexToPixel(...c.center), v: hash2(...c.hex) % 3 })),
      };
    }

  }

  // --- drawing ----------------------------------------------------------------

  _copies() {
    if (!this.data.wrap) return [0];
    const P = this._period(), b = this._bounds();
    const { width } = this._viewSize();
    const [x0] = this.screenToWorld(0, 0), [x1] = this.screenToWorld(width, 0);
    const out = [];
    for (let k = Math.ceil((x0 - b.x1) / P); k <= Math.floor((x1 - b.x0) / P); k++) out.push(k * P);
    return out;
  }

  _draw() {
    const ctx = this.ctx;
    const dpr = window.devicePixelRatio || 1;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = BG;
    ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);
    if (!this.data) return;
    if (this.data.wrap) {  // keep the camera near the "real" copy so numbers stay small
      const P = this._period();
      const wrapped = mod(this.cam.x, P);
      if (Math.abs(wrapped - this.cam.x) > P * 1.5) this.cam.x = wrapped;
    }
    const { width, height } = this._viewSize();
    const s = this.cam.s;
    ctx.setTransform(dpr * s, 0, 0, dpr * s, dpr * (width / 2 - this.cam.x * s), dpr * (height / 2 - this.cam.y * s));
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    const level = this.currentLevel();
    const copies = this._copies();
    for (const ox of copies) {
      ctx.save();
      ctx.translate(ox, 0);
      if (level > 0 && this.data.wrap) {
        // Big region hexes overhang the seam; clip each copy to its own strip.
        ctx.beginPath();
        ctx.rect(-SQRT3 / 2, -1e6, this._period(), 2e6);
        ctx.clip();
      }
      if (level === 0) this._drawPlay(ox);
      else this._drawLevel(level);
      ctx.restore();
    }
    for (const ox of copies) {
      ctx.save();
      ctx.translate(ox, 0);
      this._drawOverlays(level, ox);
      ctx.restore();
    }
    this.opts.onView?.({ level, levelName: this.levelName(level), scale: s });
  }

  _visibleRange(ox = 0) {
    const { width, height } = this._viewSize();
    const [x0, y0] = this.screenToWorld(0, 0);
    const [x1, y1] = this.screenToWorld(width, height);
    const d = this.data;
    return {
      r0: Math.max(0, Math.floor((y0 - 1) / 1.5)),
      r1: Math.min(d.height - 1, Math.ceil((y1 + 1) / 1.5)),
      c0: Math.max(0, Math.floor((x0 - ox) / SQRT3) - 1),
      c1: Math.min(d.width - 1, Math.ceil((x1 - ox) / SQRT3) + 1),
      x0: x0 - ox, y0, x1: x1 - ox, y1,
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

  _drawPlay(ox) {
    const ctx = this.ctx, d = this.data, s = this.cam.s;
    if (s < CACHE_ZOOM) { this._drawCache(); return; }
    const v = this._visibleRange(ox);
    if (v.c0 > v.c1) return;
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

  // The zoomed-out play layer is a bitmap, rasterised pixel by pixel (fast and
  // predictable even for 100k+ hexes) and patched in place when hexes change.
  _drawCache() {
    if (!this._cache) this._buildCache();
    const c = this._cache;
    this.ctx.imageSmoothingEnabled = true;
    this.ctx.drawImage(c.canvas, c.x0, c.y0, c.W / c.cs, c.H / c.cs);
  }

  _buildCache() {
    const b = this._bounds();
    const bw = b.x1 - b.x0, bh = b.y1 - b.y0;
    const cs = Math.min(6, 4096 / bw, 4096 / bh);
    const W = Math.ceil(bw * cs), H = Math.ceil(bh * cs);
    const canvas = document.createElement('canvas');
    canvas.width = W; canvas.height = H;
    const ctx = canvas.getContext('2d');
    const img = ctx.createImageData(W, H);
    this._cache = { canvas, ctx, img, buf: new Uint32Array(img.data.buffer), cs, x0: b.x0, y0: b.y0, W, H };
    this._raster(0, 0, W, H);
    ctx.putImageData(img, 0, 0);
  }

  _patchCache(indices) {
    const c = this._cache;
    if (!c || !indices.length) return;
    const d = this.data;
    let px0 = Infinity, py0 = Infinity, px1 = -Infinity, py1 = -Infinity;
    for (const i of indices) {
      const row = Math.floor(i / d.width), col = i % d.width;
      const x = SQRT3 * (col + (row & 1) / 2), y = 1.5 * row;
      const ax = Math.max(0, Math.floor((x - 1.1 - c.x0) * c.cs)), ay = Math.max(0, Math.floor((y - 1.1 - c.y0) * c.cs));
      const bx = Math.min(c.W, Math.ceil((x + 1.1 - c.x0) * c.cs)), by = Math.min(c.H, Math.ceil((y + 1.1 - c.y0) * c.cs));
      if (indices.length < 40) {  // a few scattered hexes: patch each box
        this._raster(ax, ay, bx, by);
        c.ctx.putImageData(c.img, 0, 0, ax, ay, bx - ax, by - ay);
      } else {
        px0 = Math.min(px0, ax); py0 = Math.min(py0, ay); px1 = Math.max(px1, bx); py1 = Math.max(py1, by);
      }
    }
    if (px1 > px0) {  // many hexes (e.g. a brush stroke): patch their bounding box once
      this._raster(px0, py0, px1, py1);
      c.ctx.putImageData(c.img, 0, 0, px0, py0, px1 - px0, py1 - py0);
    }
  }

  _cellRGBA(i) {
    // Packed little-endian RGBA for a cell, including the GM fog overlay.
    const d = this.data, t = d.tiles[i];
    const fog = this.showFog && d.view === 'gm' && d.reveal[i] < 2 ? d.reveal[i] + 1 : 0;
    const key = (t < 0 ? 1000 + this.variant[i] : t * 3 + this.variant[i]) * 4 + fog;
    let v = this._rgba.get(key);
    if (v === undefined) {
      const css = t < 0 ? FOG[this.variant[i]] : this.colors[t][this.variant[i]];
      let [r, g, b] = css.startsWith('#')
        ? [1, 3, 5].map((k) => parseInt(css.slice(k, k + 2), 16))
        : css.match(/\d+/g).map(Number);
      if (fog) {
        const a = fog === 1 ? 0.6 : 0.28;
        [r, g, b] = [r * (1 - a) + 8 * a, g * (1 - a) + 8 * a, b * (1 - a) + 16 * a].map(Math.round);
      }
      v = ((255 << 24) | (b << 16) | (g << 8) | r) >>> 0;
      this._rgba.set(key, v);
    }
    return v;
  }

  _raster(px0, py0, px1, py1) {
    const c = this._cache, d = this.data, buf = c.buf, W = c.W;
    const width = d.width, height = d.height, inv = 1 / c.cs;
    for (let py = py0; py < py1; py++) {
      const y = c.y0 + (py + 0.5) * inv;
      const rf = (2 / 3) * y;
      let lastI = -1, lastV = 0;
      for (let px = px0; px < px1; px++) {
        const x = c.x0 + (px + 0.5) * inv;
        const qf = (SQRT3 / 3) * x - y / 3;
        // Inline hex rounding (see pixelToHex).
        const sf = -qf - rf;
        let q = Math.round(qf), r = Math.round(rf);
        const s = Math.round(sf);
        const dq = Math.abs(q - qf), dr = Math.abs(r - rf), ds = Math.abs(s - sf);
        if (dq > dr && dq > ds) q = -r - s;
        else if (dr > ds) r = -q - s;
        const col = q + ((r - (r & 1)) >> 1);
        let v = 0;
        if (r >= 0 && r < height && col >= 0 && col < width) {
          const i = r * width + col;
          if (i === lastI) v = lastV;
          else { v = this._cellRGBA(i); lastI = i; lastV = v; }
        }
        buf[py * W + px] = v;
      }
    }
  }

  _drawLevel(level) {
    const ctx = this.ctx, g = this.geom[level], s = this.cam.s;
    if (!this._levelCache[level]) {
      // Layers above play only show when zoomed out, so draw each once to a bitmap.
      const b = this._bounds();
      const pad = g.R;
      const bw = b.x1 - b.x0 + 2 * pad, bh = b.y1 - b.y0 + 2 * pad;
      const cs = Math.min(16, 4096 / bw, 4096 / bh);
      const c = document.createElement('canvas');
      c.width = Math.ceil(bw * cs); c.height = Math.ceil(bh * cs);
      const cctx = c.getContext('2d');
      cctx.setTransform(cs, 0, 0, cs, (pad - b.x0) * cs, (pad - b.y0) * cs);
      cctx.lineJoin = 'round';
      this._paintLevel(cctx, cs, level);
      this._levelCache[level] = { canvas: c, cs, x0: b.x0 - pad, y0: b.y0 - pad };
    }
    const c = this._levelCache[level];
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(c.canvas, c.x0, c.y0, c.canvas.width / c.cs, c.canvas.height / c.cs);

    if (g.R * s > 26) {
      ctx.font = `600 ${(level >= 2 ? 15 : 13) / s}px system-ui, sans-serif`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineWidth = 3 / s;
      ctx.strokeStyle = 'rgba(0,0,0,0.75)';
      ctx.fillStyle = '#fff';
      for (const cell of g.cells) {
        if (!cell.name) continue;
        ctx.strokeText(cell.name, cell.xy[0], cell.xy[1]);
        ctx.fillText(cell.name, cell.xy[0], cell.xy[1]);
      }
    }
  }

  _paintLevel(ctx, s, level) {
    const d = this.data, g = this.geom[level];
    const fills = new Map(), inner = new Map(), outline = new Path2D();
    for (const cell of g.cells) {
      const [x, y] = cell.xy;
      const key = cell.dominant * 3 + cell.v;
      if (!fills.has(key)) fills.set(key, new Path2D());
      addPoly(fills.get(key), x, y, g.outer);
      addPoly(outline, x, y, g.outer);
      if (cell.second != null && cell.second_frac >= 0.25) {
        if (!inner.has(cell.second)) inner.set(cell.second, new Path2D());
        addPoly(inner.get(cell.second), x, y, g.inner);
      }
    }
    for (const [key, p] of fills) { ctx.fillStyle = this.colors[Math.floor(key / 3)][key % 3]; ctx.fill(p); }
    for (const [t, p] of inner) { ctx.fillStyle = this.colors[t][0]; ctx.fill(p); }
    if (level >= 2) {
      // Faint outlines of the layer below, to keep your bearings.
      const sub = this.geom[level - 1], p = new Path2D();
      for (const cell of sub.cells) addPoly(p, cell.xy[0], cell.xy[1], sub.outer);
      ctx.strokeStyle = 'rgba(0,0,0,0.18)';
      ctx.lineWidth = 1 / s;
      ctx.stroke(p);
    }
    ctx.strokeStyle = 'rgba(0,0,0,0.6)';
    ctx.lineWidth = (level >= 2 ? 2.5 : 1.5) / s;
    ctx.stroke(outline);

    const rift = new Path2D();
    for (const [x, y] of this.riftCells) addHex(rift, x, y, level >= 2 ? 1.4 : 1.1);
    ctx.save();
    ctx.shadowColor = 'rgba(200,130,255,0.95)';
    ctx.shadowBlur = 8;
    ctx.fillStyle = this.colors[d.rift_index][2];
    ctx.fill(rift);
    ctx.restore();
  }

  _drawOverlays(level, ox) {
    const ctx = this.ctx, s = this.cam.s, d = this.data;

    if (level === 0 && this.showClusters && this.borderSegs && s >= 2.5) {
      const v = this._visibleRange(ox);
      const minor = new Path2D(), major = new Path2D();
      for (let row = v.r0; row <= v.r1; row++) {
        for (const [x1, y1, x2, y2, L] of this.borderSegs[row]) {
          if (x2 < v.x0 - 1 || x1 > v.x1 + 1) continue;
          const p = L >= 2 ? major : minor;
          p.moveTo(x1, y1); p.lineTo(x2, y2);
        }
      }
      ctx.strokeStyle = 'rgba(10,10,16,0.55)';
      ctx.lineWidth = Math.max(1, s * 0.07) / s;
      ctx.stroke(minor);
      ctx.strokeStyle = 'rgba(10,10,16,0.85)';
      ctx.lineWidth = Math.max(2, s * 0.15) / s;
      ctx.stroke(major);
    }

    for (const [kind, segs] of Object.entries(this.bubbleSegs)) {
      if (!segs.length) continue;
      const p = new Path2D();
      for (const [x1, y1, x2, y2] of segs) { p.moveTo(x1, y1); p.lineTo(x2, y2); }
      ctx.save();
      ctx.shadowColor = 'rgba(255,214,90,0.8)';
      ctx.shadowBlur = 6 * (window.devicePixelRatio || 1);
      ctx.strokeStyle = '#ffd65a';
      ctx.lineWidth = Math.max(2, s * 0.12) / s;
      if (kind === 'ward') ctx.setLineDash([6 / s, 5 / s]);
      ctx.stroke(p);
      ctx.restore();
    }

    if (this.markers.length && this.showMarkers !== false) this._drawMarkers(level);
    if (this.data.parties?.length) this._drawParties(level);

    // Hover and selection.
    if (level > 0) {
      const g = this.geom[level];
      const ring = (q, r, color, w) => {
        const [x, y] = hexToPixel(...layerCenter(q, r, d.layer_radii, level));
        const p = new Path2D();
        addPoly(p, x, y, g.outer);
        ctx.strokeStyle = color; ctx.lineWidth = w / s; ctx.stroke(p);
      };
      if (this.hover) ring(...ancestor(...this.hover, d.layer_radii, level), 'rgba(255,255,255,0.8)', 2);
      if (this.selectedCell?.level === level) ring(this.selectedCell.q, this.selectedCell.r, '#6ee7ff', 3);
    } else {
      if (this.hover) {
        const p = new Path2D();
        for (const h of this._brushHexes(...this.hover)) addHex(p, ...hexToPixel(...h), 1);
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

  /** Points of interest: coloured by kind, on every layer, so they're findable zoomed out. */
  _drawMarkers(level) {
    const ctx = this.ctx, s = this.cam.s, gm = this.data.view === 'gm';
    const rad = (level === 0 ? Math.max(4, Math.min(9, s * 0.3)) : 4.5) / s;
    const byColor = new Map(), rings = new Path2D(), secret = new Path2D(), outline = new Path2D();
    const hollow = new Map();  // players: places they know the rough location of, but haven't scouted
    for (const m of this.markers) {
      const [x, y] = m.xy;
      if (m.locOnly) {
        if (!hollow.has(m.color)) hollow.set(m.color, new Path2D());
        dot(hollow.get(m.color), x, y, rad);
        if (m.prot) dot(rings, x, y, rad + 2.5 / s);
        continue;
      }
      if (!byColor.has(m.color)) byColor.set(m.color, new Path2D());
      dot(byColor.get(m.color), x, y, rad);
      dot(outline, x, y, rad);
      if (m.prot) dot(rings, x, y, rad + 2.5 / s);
      if (gm && !m.shown) dot(secret, x, y, rad * 0.45);  // GM: players can't see this yet
    }
    ctx.save();
    ctx.shadowColor = 'rgba(255,214,90,0.9)';
    ctx.shadowBlur = 6 * (window.devicePixelRatio || 1);
    ctx.strokeStyle = '#ffd65a';
    ctx.lineWidth = 2.2 / s;
    ctx.stroke(rings);
    ctx.restore();
    for (const [color, p] of byColor) { ctx.fillStyle = color; ctx.fill(p); }
    ctx.strokeStyle = 'rgba(10,10,14,0.9)';
    ctx.lineWidth = 1.5 / s;
    ctx.stroke(outline);
    ctx.fillStyle = 'rgba(20,20,26,0.85)';
    ctx.fill(secret);
    for (const [color, p] of hollow) {
      ctx.fillStyle = 'rgba(15,15,20,0.75)';
      ctx.fill(p);
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.5 / s;
      ctx.stroke(p);
    }

    // Names: protected places (settlements, cities) show from far out; the rest up close.
    ctx.font = `600 ${11 / s}px system-ui, sans-serif`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    ctx.lineWidth = 3 / s;
    ctx.strokeStyle = 'rgba(0,0,0,0.8)';
    ctx.fillStyle = '#fff';
    for (const m of this.markers) {
      if (!m.name) continue;
      const important = m.prot || m.kind === 'settlement' || m.locOnly;
      if (!(important ? s >= 1.2 : level === 0 && s >= 14)) continue;
      const label = m.count > 1 ? `${m.name} +${m.count - 1}` : m.name;
      const ty = m.xy[1] + rad + 4 / s;
      ctx.strokeText(label, m.xy[0], ty);
      ctx.fillText(label, m.xy[0], ty);
    }
  }

  /** Party tokens: a pennant on a pole, in the party's colour, on every layer. */
  _drawParties(level) {
    const ctx = this.ctx, s = this.cam.s;
    const size = (level === 0 ? Math.max(11, Math.min(30, s * 0.6)) : 12) / s;
    const perHex = new Map();
    ctx.font = `700 ${11 / s}px system-ui, sans-serif`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    for (const party of this.data.parties) {
      const key = party.hex.join(',');
      const n = perHex.get(key) ?? 0;
      perHex.set(key, n + 1);
      const [hx, hy] = hexToPixel(...party.hex);
      const x = hx + 0.25 + n * size * 0.7, y = hy + 0.35;  // beside the POI marker, not on it
      const flag = new Path2D();
      flag.moveTo(x, y - size); flag.lineTo(x + size * 0.75, y - size * 0.78); flag.lineTo(x, y - size * 0.55);
      flag.closePath();
      ctx.lineWidth = 2.5 / s;
      ctx.strokeStyle = 'rgba(10,10,14,0.95)';
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x, y - size); ctx.stroke();
      ctx.fillStyle = party.color;
      ctx.fill(flag);
      ctx.lineWidth = 1.2 / s;
      ctx.stroke(flag);
      ctx.fillStyle = '#fff';
      ctx.beginPath(); ctx.arc(x, y, 1.8 / s, 0, Math.PI * 2); ctx.fill();
      if (level === 0 && s >= 10 || level > 0 && s >= 1.2) {
        const tx = x + size * 0.85, ty = y - size * 0.78;
        ctx.lineWidth = 3 / s;
        ctx.strokeStyle = 'rgba(0,0,0,0.85)';
        ctx.strokeText(party.name, tx, ty);
        ctx.fillStyle = '#fff';
        ctx.fillText(party.name, tx, ty);
      }
    }
  }

  /** Replace the party tokens (from a server update). */
  setParties(parties) {
    this.data.parties = parties;
    this.render();
  }

  _brushHexes(q, r) {
    const radius = this.tool === 'paint' ? this.brush : 0;
    const seen = new Map();
    for (const [hq, hr] of hexesWithin(q, r, radius)) {
      const c = this.canon(hq, hr);
      if (c) seen.set(`${c[0]},${c[1]}`, c);
    }
    return [...seen.values()];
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
      const paint = e.button === 0 && this.tool === 'paint' && this.currentLevel() === 0;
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
      const level = this.currentLevel();
      const h = this.hexAt(e.offsetX, e.offsetY);
      if (level > 0 && h) {
        this.zoomToCell(level, ...ancestor(...h, this.data.layer_radii, level));
      } else if (level === 0 && this.tool !== 'paint') {
        const [x, y] = this.screenToWorld(e.offsetX, e.offsetY);
        this.flyTo(x, y, Math.min(120, this.cam.s * 2));
      }
    });
  }

  _updateHover(sx, sy) {
    if (!this.data) return;
    const next = this.hexAt(sx, sy);
    if (String(next) !== String(this.hover)) {
      this.hover = next;
      if (next) {
        const [q, r] = next;
        const [col, row] = axialToOffset(q, r);
        const level = this.currentLevel();
        const info = { q, r, col, row, level, levelName: this.levelName(level), parents: [] };
        for (let L = 1; L <= this.levelCount(); L++) {
          info.parents.push({ level: L, name: this.levelName(L), hex: ancestor(q, r, this.data.layer_radii, L) });
        }
        this.opts.onHover?.(info);
      } else {
        this.opts.onHover?.(null);
      }
      this.render();
    }
  }

  _click(sx, sy) {
    const h = this.hexAt(sx, sy);
    if (!h) return;
    const level = this.currentLevel();
    if (level > 0) {
      const [pq, pr] = ancestor(...h, this.data.layer_radii, level);
      this.selectCell(level, pq, pr);
      this.opts.onCellClick?.(level, pq, pr);
    } else {
      this.select(...h);
      this.opts.onHexClick?.(...h);
    }
  }

  _paintAt(sx, sy) {
    const h = this.hexAt(sx, sy);
    if (!h) return;
    const fresh = [];
    for (const [q, r] of this._brushHexes(...h)) {
      const key = `${q},${r}`;
      if (this.drag.painted.has(key)) continue;
      this.drag.painted.set(key, [q, r]);
      fresh.push([q, r]);
    }
    if (!fresh.length) return;
    if (this.opts.onPaintPreview) this.opts.onPaintPreview(fresh);
    else this.previewReveal(fresh, this.paintLevel);
  }
}
