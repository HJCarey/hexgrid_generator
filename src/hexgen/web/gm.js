// GM page: the full map, painting tools (reveal, terrain, bubbles), hex and
// region editing, points of interest, bubble areas, and storms.
import { HexMap, KIND_COLORS } from './hexmap.js';
import { initBuilder } from './builder.js';
import { api, bindViewControls, connectUpdates, el, fill, renderLegend, toast } from './ui.js';

const panel = document.getElementById('panel');
const status = document.getElementById('status');
const layerSelect = document.getElementById('layer');
const toolOpts = document.getElementById('toolopts');
const FEATURE_KINDS = ['settlement', 'ruin', 'lair', 'wanderers', 'event', 'landmark', 'other'];
const REVEAL_LABELS = { hidden: 'Hidden', biome: 'Biome only', full: 'Scouted' };
const title = (s) => s.charAt(0).toUpperCase() + s.slice(1);

let data = null;
let selection = null;  // {type: 'hex', q, r} | {type: 'cell', level, q, r}
let dirty = false;     // unsaved text in the panel; don't clobber it on refresh
let pane = 'details';  // which side-panel tab is showing

// Current paint tool: 'inspect' | 'reveal' | 'terrain' | 'bubble'
const tool = { kind: 'inspect', reveal: 0, biome: null, bubble: null, erase: false };

const map = new HexMap(document.getElementById('map'), {
  onHexClick: (q, r) => { setPane('details'); showHex(q, r); },
  onCellClick: (level, q, r) => { setPane('details'); showCell(level, q, r); },
  onPaintPreview: (hexes) => {
    if (tool.kind === 'reveal') map.previewReveal(hexes, tool.reveal);
    else if (tool.kind === 'terrain') map.previewTiles(hexes, data.biomes.findIndex((b) => b.id === tool.biome));
  },
  onPaint: async (hexes) => {
    if (tool.kind === 'reveal') {
      await api('POST', '/api/gm/reveal', { hexes, level: ['hidden', 'biome', 'full'][tool.reveal] });
    } else if (tool.kind === 'terrain') {
      await api('POST', '/api/gm/terrain', { hexes, biome: tool.biome });
    } else if (tool.kind === 'bubble') {
      if (!tool.bubble) { toast('Pick or create a bubble area first'); return; }
      await api('PATCH', `/api/gm/bubbles/${tool.bubble}`, tool.erase ? { remove: hexes } : { add: hexes });
    }
  },
  onHover: (info) => {
    if (!info) { status.textContent = 'Scroll to zoom · drag to pan'; return; }
    const parents = info.parents.map((p) => `${p.name} ${p.hex.join(',')}`).join(' · ');
    status.textContent = `${info.levelName} layer · hex ${info.q},${info.r} (col ${info.col}, row ${info.row})`
      + (parents ? ` · ${parents}` : '');
  },
});
bindViewControls(map, document.getElementById('map-view'));
window.hexMap = map;  // handy for debugging from the browser console

// --- header controls -----------------------------------------------------------

layerSelect.addEventListener('change', (e) => map.setLayerMode(e.target.value));
document.getElementById('clusters').addEventListener('change', (e) => map.setClusters(e.target.checked));
const fogBox = document.getElementById('fog');
fogBox.addEventListener('change', (e) => map.setFog(e.target.checked));

const brush = document.getElementById('brush');
brush.addEventListener('input', () => {
  map.setBrush(Number(brush.value));
  document.getElementById('brush-val').textContent = brush.value;
});

for (const btn of document.querySelectorAll('#tools button')) {
  btn.addEventListener('click', () => selectTool(btn.dataset.tool));
}

function selectTool(name) {
  document.querySelectorAll('#tools button').forEach((b) => b.classList.toggle('active', b.dataset.tool === name));
  if (name === 'inspect') {
    tool.kind = 'inspect';
    map.setTool('inspect');
    document.body.classList.remove('painting');
  } else {
    if (['0', '1', '2'].includes(name)) {
      tool.kind = 'reveal';
      tool.reveal = Number(name);
      map.paintLevel = tool.reveal;
      if (!fogBox.checked) { fogBox.checked = true; map.setFog(true); }
    } else {
      tool.kind = name;
    }
    map.setTool('paint');
    document.body.classList.add('painting');
    if (map.currentLevel() > 0) {
      layerSelect.value = '0';
      map.setLayerMode('0');
    }
  }
  renderToolOptions();
}

/** Extra options for the terrain and bubble brushes, shown over the map. */
function renderToolOptions() {
  if (tool.kind === 'terrain') {
    const biomes = data.biomes.filter((_, i) => i !== data.rift_index);
    tool.biome ??= biomes[0].id;
    const select = el('select', { onchange: (e) => { tool.biome = e.target.value; } },
      biomes.map((b) => el('option', { value: b.id }, b.name)));
    select.value = tool.biome;
    fill(toolOpts, el('span', { class: 'label' }, 'Paint terrain'), select,
      el('span', { class: 'help' }, 'Right-drag to pan'));
  } else if (tool.kind === 'bubble') {
    if (!data.bubbles.some((b) => b.id === tool.bubble)) tool.bubble = data.bubbles[0]?.id ?? null;
    const select = el('select', { onchange: (e) => { tool.bubble = e.target.value; } },
      data.bubbles.map((b) => el('option', { value: b.id }, b.name)));
    if (tool.bubble) select.value = tool.bubble;
    const mode = el('div', { class: 'seg' },
      el('button', { class: tool.erase ? '' : 'active', onclick: () => { tool.erase = false; renderToolOptions(); } }, 'Add'),
      el('button', { class: tool.erase ? 'active' : '', onclick: () => { tool.erase = true; renderToolOptions(); } }, 'Remove'));
    fill(toolOpts, el('span', { class: 'label' }, 'Bubble area'),
      data.bubbles.length ? select : el('span', { class: 'help' }, 'none yet'),
      el('button', { onclick: () => newBubble() }, '＋ New'), mode,
      el('span', { class: 'help' }, 'Right-drag to pan'));
  } else if (tool.kind === 'reveal') {
    fill(toolOpts, el('span', { class: 'label' }, `Paint: ${['hide from players', 'biome only', 'scouted'][tool.reveal]}`),
      el('span', { class: 'help' }, 'Right-drag to pan'));
  }
  toolOpts.hidden = tool.kind === 'inspect';
}

async function newBubble(hexes = []) {
  const name = prompt('Name for the new bubble area (e.g. the city it protects):', 'New bubble');
  if (!name) return null;
  const freeze = confirm('Freeze the terrain inside this bubble during storms?\n\n'
    + 'OK = terrain stays fixed (big city territory).\nCancel = features are protected but the terrain still reshuffles.');
  const b = await api('POST', '/api/gm/bubbles', { name, freeze_terrain: freeze, hexes });
  tool.bubble = b.id;
  return b;
}

document.getElementById('storm').addEventListener('click', async () => {
  if (!confirm('Unleash a portal storm? Every hex outside a frozen bubble area gets new terrain.')) return;
  toast('The storm is raging…');
  const r = await api('POST', '/api/gm/storm', {});
  toast(`Storm! ${r.reshuffled} hexes reshuffled, ${r.protected} frozen by bubbles, `
    + `${r.anchored} features stayed put, ${r.displaced} displaced.`);
});

// --- tabs ------------------------------------------------------------------------

let builder = null;
for (const btn of document.querySelectorAll('#tabs button')) {
  btn.addEventListener('click', () => {
    const tab = btn.dataset.tab;
    document.querySelectorAll('#tabs button').forEach((b) => b.classList.toggle('active', b === btn));
    document.getElementById('map-view').hidden = tab !== 'map';
    document.getElementById('builder-view').hidden = tab !== 'builder';
    document.body.classList.toggle('tab-builder', tab === 'builder');
    if (tab === 'builder' && !builder) {
      builder = initBuilder({
        onPublished: () => document.querySelector('#tabs button[data-tab="map"]').click(),
      });
    }
  });
}

for (const btn of document.querySelectorAll('#paneltabs button')) {
  btn.addEventListener('click', () => setPane(btn.dataset.pane, true));
}

function setPane(name, refresh = false) {
  const changed = pane !== name;
  pane = name;
  document.querySelectorAll('#paneltabs button').forEach((b) => b.classList.toggle('active', b.dataset.pane === name));
  if (!changed && !refresh) return;
  if (name === 'pois') showPois();
  else if (name === 'bubbles') showBubbles();
  else refreshDetails();
}

function buildLayerOptions() {
  const current = layerSelect.value || 'auto';
  const options = [el('option', { value: 'auto' }, 'Auto')];
  for (const layer of [...(data.layers || [])].reverse()) {
    options.push(el('option', { value: String(layer.level) }, title(layer.name)));
  }
  options.push(el('option', { value: '0' }, 'Play'));
  fill(layerSelect, options);
  layerSelect.value = [...layerSelect.options].some((o) => o.value === current) ? current : 'auto';
}

// --- loading -------------------------------------------------------------------

async function loadWorld() {
  data = await api('GET', '/api/gm/world');
  map.setData(data, { keepView: true });
  buildLayerOptions();
  document.getElementById('epoch').textContent =
    `Epoch ${data.epoch} · ${data.width}×${data.height}${data.wrap ? ' · wraps' : ''}`;
  renderLegend(document.getElementById('legend'), data);
  if (tool.kind !== 'inspect') renderToolOptions();
  if (!dirty) refreshPane();
}

function refreshPane() {
  if (pane === 'pois') showPois();
  else if (pane === 'bubbles') showBubbles();
  else refreshDetails();
}

function refreshDetails() {
  if (selection?.type === 'hex') showHex(selection.q, selection.r);
  else if (selection?.type === 'cell') showCell(selection.level, selection.q, selection.r);
  else showIntro();
}

function clusterSizes() {
  let n = 1;
  return data.layer_radii.map((k, i) => {
    n *= 3 * k * k + 3 * k + 1;
    return `${title(data.layers[i].name)}s hold ${n} play hexes`;
  }).join('; ');
}

function showIntro() {
  if (pane !== 'details') return;
  fill(panel,
    el('h2', {}, 'World overview'),
    el('p', { class: 'sub' }, 'Zoom out to see regions and continents; zoom in (or double-click) to reach '
      + `the play layer. ${clusterSizes()}. Click anything to inspect it.`),
    data.wrap && el('p', { class: 'sub' }, 'This world wraps east–west: keep panning sideways to circle the globe.'),
    el('h3', {}, 'Map key'),
    kindKey(),
    el('p', { class: 'sub' }, 'Gold ring = survives storms. Dark centre = players haven\'t seen it yet (players see places '
      + 'whose location they know as hollow rings). '
      + 'Solid gold border = bubble area with frozen terrain; dashed = terrain still shuffles.'),
    displacedSection(null),
  );
}

function kindKey() {
  return el('div', { class: 'badges' }, FEATURE_KINDS.map((k) =>
    el('span', { class: 'badge' }, el('span', { class: 'dot', style: `background:${KIND_COLORS[k]}` }), k)));
}

function markDirty() { dirty = true; }

function goTo(q, r) {
  map.select(q, r);
  map.setLayerMode('auto');
  layerSelect.value = 'auto';
  map.centerOnHex(q, r, Math.max(map.cam.s, 18));
}

// --- hex panel -------------------------------------------------------------------

async function showHex(q, r) {
  selection = { type: 'hex', q, r };
  dirty = false;
  const h = await api('GET', `/api/gm/hex/${q}/${r}`);
  if (pane !== 'details') return;
  const publicNotes = el('textarea', { value: h.public_notes, oninput: markDirty, placeholder: 'What players learn when they scout this hex' });
  const privateNotes = el('textarea', { value: h.private_notes, oninput: markDirty, placeholder: 'GM only' });

  const allShown = h.features.length > 0 && h.features.every((f) => f.revealed);
  const revealBtn = (level, withFeatures = false) => el('button', {
    class: (withFeatures ? h.reveal === 'full' && allShown : h.reveal === level) ? 'active' : '',
    disabled: withFeatures && !h.features.length,
    title: withFeatures && !h.features.length ? 'This hex has no features' : null,
    onclick: async () => {
      const res = await api('POST', '/api/gm/reveal', { hexes: [[q, r]], level, features: withFeatures });
      if (withFeatures) toast(`Scouted. ${res.features_revealed} feature(s) newly revealed to players.`);
    },
  }, withFeatures ? 'Scouted + reveal all features' : REVEAL_LABELS[level]);

  // Terrain: set this hex's biome by hand.
  const terrain = el('select', {
    disabled: h.rift,
    onchange: async (e) => {
      await api('POST', '/api/gm/terrain', { hexes: [[q, r]], biome: e.target.value });
      toast(`Terrain set to ${e.target.selectedOptions[0].textContent}`);
    },
  }, data.biomes.filter((_, i) => i !== data.rift_index || h.rift).map((b) => el('option', { value: b.id }, b.name)));
  terrain.value = h.biome;

  // Bubble areas this hex belongs to, and adding it to one.
  const others = data.bubbles.filter((b) => !h.bubble_areas.some((a) => a.id === b.id));
  const addTo = el('select', {}, el('option', { value: '' }, 'Add this hex to a bubble area…'),
    others.map((b) => el('option', { value: b.id }, b.name)), el('option', { value: '__new' }, '＋ New bubble area…'));
  addTo.addEventListener('change', async () => {
    if (addTo.value === '__new') await newBubble([[q, r]]);
    else if (addTo.value) await api('PATCH', `/api/gm/bubbles/${addTo.value}`, { add: [[q, r]] });
    showHex(q, r);
  });
  const frozen = h.bubble_areas.some((a) => a.freeze_terrain);

  fill(panel,
    el('h2', {}, h.biome_name),
    el('div', { class: 'sub' }, `Hex ${h.q},${h.r} · col ${h.col}, row ${h.row}`),
    el('div', { class: 'badges' },
      h.rift && el('span', { class: 'badge rift' }, 'Astral rift'),
      [...h.parents].reverse().map((p) => el('button', {
        class: 'link',
        onclick: () => { map.selectCell(p.level, p.q, p.r); showCell(p.level, p.q, p.r); },
      }, `${title(p.kind)}: ${p.name || `${p.q},${p.r}`}`))),

    el('h3', {}, 'Players see'),
    el('div', { class: 'seg' }, revealBtn('hidden'), revealBtn('biome'), revealBtn('full')),
    el('div', { class: 'row' }, revealBtn('full', true)),

    el('h3', {}, 'Terrain & storms'),
    el('div', { class: 'row' }, terrain),
    el('p', { class: 'sub' }, h.rift ? 'The rift never changes.'
      : frozen ? '🛡 Frozen: storms won\'t change this hex\'s terrain.'
        : 'Storms will give this hex new terrain.'),
    h.bubble_areas.map((a) => el('div', { class: 'card warded' },
      el('div', { class: 'kind' }, a.freeze_terrain ? 'bubble area · terrain frozen' : 'bubble area · protects features only'),
      el('div', { class: 'name' }, `🛡 ${a.name}`),
      el('div', { class: 'row' }, el('button', {
        onclick: () => api('PATCH', `/api/gm/bubbles/${a.id}`, { remove: [[q, r]] }).then(() => showHex(q, r)),
      }, 'Remove this hex from the area')))),
    el('div', { class: 'row' }, addTo),

    el('h3', {}, 'Notes'),
    el('label', {}, 'Public (shown when scouted)'), publicNotes,
    el('label', {}, 'Private'), privateNotes,
    el('div', { class: 'row' }, el('button', {
      onclick: async () => {
        await api('PATCH', `/api/gm/hex/${q}/${r}`, { public_notes: publicNotes.value, private_notes: privateNotes.value });
        dirty = false;
        toast('Notes saved');
      },
    }, 'Save notes')),

    el('h3', {}, `Features (${h.features.length})`),
    h.features.length ? h.features.map((f) => featureCard(f, h.bubble_areas.length > 0)) : el('p', { class: 'empty' }, 'Nothing here yet.'),
    newFeatureForm(q, r),
    displacedSection([q, r]),
  );
}

function featureCard(f, inArea) {
  const survives = f.bubble || inArea;
  return el('details', { class: 'card' + (survives ? ' warded' : '') },
    el('summary', {},
      el('div', { class: 'kind' }, el('span', { class: 'dot', style: `background:${KIND_COLORS[f.kind] ?? KIND_COLORS.other}` }), f.kind,
        el('span', { class: f.revealed ? 'pill on' : 'pill' }, f.revealed ? '👁 revealed' : 'hidden'),
        f.known && el('span', { class: 'pill on' }, '📍 location known')),
      el('div', { class: 'name' }, survives ? `🛡 ${f.name}` : f.name)),
    el('p', { class: 'sub' }, f.bubble ? 'Has its own bubble: stays in this hex through storms (the terrain still changes unless the hex is frozen).'
      : inArea ? 'Inside a bubble area: stays through storms.' : 'No bubble: a storm will carry it off to the displaced pool.'),
    el('p', { class: 'sub' }, f.revealed ? 'Players see full details once the hex is scouted.'
      : f.known ? 'Players see a marker and its name on their map, but no details.' : 'Players know nothing about it.'),
    f.public_text && el('p', { class: 'notes' }, f.public_text),
    f.private_text && el('p', { class: 'notes private' }, f.private_text),
    el('div', { class: 'row' },
      el('button', { onclick: () => api('PATCH', `/api/gm/features/${f.id}`, { revealed: !f.revealed }) },
        f.revealed ? 'Hide details' : 'Reveal to players'),
      el('button', { onclick: () => api('PATCH', `/api/gm/features/${f.id}`, { known: !f.known }),
        title: 'Players know roughly where it is (e.g. someone marked it on their map), even without scouting' },
      f.known ? 'Forget location' : '📍 Location known'),
      el('button', { onclick: () => api('PATCH', `/api/gm/features/${f.id}`, { bubble: !f.bubble }) },
        f.bubble ? 'Remove its bubble' : '🛡 Give it a bubble'),
      el('button', {
        class: 'danger',
        onclick: () => confirm(`Delete "${f.name}"?`) && api('DELETE', `/api/gm/features/${f.id}`),
      }, 'Delete')));
}

function newFeatureForm(q, r) {
  const kind = el('select', {}, FEATURE_KINDS.map((k) => el('option', { value: k }, k)));
  const name = el('input', { type: 'text', placeholder: 'Name', oninput: markDirty });
  const pub = el('textarea', { placeholder: 'Public description', oninput: markDirty });
  const priv = el('textarea', { placeholder: 'Private GM notes', oninput: markDirty });
  const bubble = el('input', { type: 'checkbox' });
  const known = el('input', { type: 'checkbox' });
  // Settlements usually have a ward; default the box on for them.
  kind.addEventListener('change', () => { bubble.checked = kind.value === 'settlement'; });
  bubble.checked = kind.value === 'settlement';
  return el('details', { class: 'card' },
    el('summary', {}, el('div', { class: 'name' }, '＋ Add feature')),
    el('label', {}, 'Kind'), kind,
    el('label', {}, 'Name'), name,
    el('label', {}, 'Public'), pub,
    el('label', {}, 'Private'), priv,
    el('label', { class: 'check' }, bubble, ' 🛡 Own bubble: the feature survives storms (terrain still shuffles)'),
    el('label', { class: 'check' }, known, ' 📍 Players know its location (marker + name on their map)'),
    el('div', { class: 'row' }, el('button', {
      onclick: async () => {
        if (!name.value.trim()) { toast('Give the feature a name'); return; }
        dirty = false;
        await api('POST', `/api/gm/hex/${q}/${r}/features`, {
          kind: kind.value, name: name.value.trim(), public_text: pub.value, private_text: priv.value,
          bubble: bubble.checked, known: known.checked,
        });
      },
    }, 'Add')));
}

function displacedSection(target) {
  if (!data.displaced?.length) return null;
  return [
    el('h3', {}, `Displaced by storms (${data.displaced.length})`),
    data.displaced.map((d) => el('div', { class: 'card' },
      el('div', { class: 'kind' }, `${d.kind} · from ${d.from.join(',')} · epoch ${d.epoch}`),
      el('div', { class: 'name' }, d.name),
      target && el('div', { class: 'row' }, el('button', {
        onclick: () => api('POST', `/api/gm/displaced/${d.index}/place`, { q: target[0], r: target[1] }),
      }, 'Place in this hex')))),
  ];
}

// --- points of interest ----------------------------------------------------------

const poiFilter = { text: '', kind: '', show: 'all' };

async function showPois() {
  const pois = await api('GET', '/api/gm/pois');
  if (pane !== 'pois') return;
  const search = el('input', { type: 'text', placeholder: 'Search names…', value: poiFilter.text });
  const kind = el('select', {}, el('option', { value: '' }, 'All kinds'), FEATURE_KINDS.map((k) => el('option', { value: k }, k)));
  kind.value = poiFilter.kind;
  const show = el('select', {},
    el('option', { value: 'all' }, 'All'), el('option', { value: 'known' }, 'Known to players (any way)'),
    el('option', { value: 'secret' }, 'Not yet discovered'), el('option', { value: 'safe' }, 'Survive storms'),
    el('option', { value: 'doomed' }, 'Lost in next storm'));
  show.value = poiFilter.show;
  const list = el('div', {});
  const draw = () => {
    const text = poiFilter.text.toLowerCase();
    const rows = pois.filter((p) => (!text || p.name.toLowerCase().includes(text))
      && (!poiFilter.kind || p.kind === poiFilter.kind)
      && ({ all: true, known: p.revealed || p.known, secret: !p.revealed && !p.known, safe: p.protected, doomed: !p.protected })[poiFilter.show]);
    fill(list, rows.length ? rows.slice(0, 400).map(poiRow) : el('p', { class: 'empty' }, 'Nothing matches.'),
      rows.length > 400 && el('p', { class: 'sub' }, `…and ${rows.length - 400} more. Narrow the search.`));
  };
  search.addEventListener('input', () => { poiFilter.text = search.value; draw(); });
  kind.addEventListener('change', () => { poiFilter.kind = kind.value; draw(); });
  show.addEventListener('change', () => { poiFilter.show = show.value; draw(); });
  fill(panel,
    el('h2', {}, `Points of interest (${pois.length})`),
    el('div', { class: 'row' }, search),
    el('div', { class: 'row' }, kind, show),
    list);
  draw();
}

function poiRow(p) {
  return el('button', { class: 'listrow', onclick: () => { goTo(p.q, p.r); setPane('details'); showHex(p.q, p.r); } },
    el('span', { class: 'dot', style: `background:${KIND_COLORS[p.kind] ?? KIND_COLORS.other}` }),
    el('span', { class: 'grow' },
      el('div', { class: 'name' }, p.protected ? `🛡 ${p.name}` : p.name),
      el('div', { class: 'sub' }, `${p.kind} · ${p.biome} · ${p.q},${p.r}${p.areas.length ? ` · in ${p.areas.join(', ')}` : ''}`)),
    el('span', { class: p.revealed || p.known ? 'pill on' : 'pill' }, p.revealed ? '👁' : p.known ? '📍' : 'hidden'));
}

// --- bubble areas ----------------------------------------------------------------

async function showBubbles() {
  if (pane !== 'bubbles') return;
  fill(panel,
    el('h2', {}, `Bubble areas (${data.bubbles.length})`),
    el('p', { class: 'sub' }, 'Named areas of protected territory, like a big city\'s lands. Features inside always '
      + 'survive storms; "freeze terrain" also keeps the terrain from changing. Paint areas with the 🛡 Bubble tool.'),
    el('div', { class: 'row' }, el('button', { onclick: async () => { if (await newBubble()) selectTool('bubble'); } }, '＋ New bubble area')),
    data.bubbles.map((b) => {
      const name = el('input', { type: 'text', value: b.name });
      const freeze = el('input', { type: 'checkbox', checked: b.freeze_terrain });
      return el('div', { class: 'card warded' },
        el('div', { class: 'kind' }, `${b.size} hex${b.size === 1 ? '' : 'es'}`),
        name,
        el('label', { class: 'check' }, freeze, ' Freeze terrain during storms'),
        el('div', { class: 'row' },
          el('button', { onclick: () => api('PATCH', `/api/gm/bubbles/${b.id}`, { name: name.value, freeze_terrain: freeze.checked }).then(() => toast('Saved')) }, 'Save'),
          el('button', { onclick: () => { tool.bubble = b.id; selectTool('bubble'); } }, '🖌 Paint'),
          b.hexes.length && el('button', { onclick: () => goTo(...b.hexes[Math.floor(b.hexes.length / 2)]) }, 'Show'),
          el('button', { class: 'danger', onclick: () => confirm(`Delete bubble area "${b.name}"? Its hexes lose their protection.`)
            && api('DELETE', `/api/gm/bubbles/${b.id}`) }, 'Delete')));
    }),
  );
}

// --- region / continent panel ---------------------------------------------------------

async function showCell(level, q, r) {
  selection = { type: 'cell', level, q, r };
  dirty = false;
  const g = await api('GET', `/api/gm/layer/${level}/${q}/${r}`);
  if (pane !== 'details') return;
  const name = el('input', { type: 'text', value: g.name, placeholder: `${title(g.kind)} name`, oninput: markDirty });
  const pub = el('textarea', { value: g.public_notes, oninput: markDirty });
  const priv = el('textarea', { value: g.private_notes, oninput: markDirty });
  const colors = Object.fromEntries(data.biomes.map((b) => [b.id, b.color]));
  fill(panel,
    el('h2', {}, g.name || `Unnamed ${g.kind}`),
    el('div', { class: 'sub' }, `${title(g.kind)} ${g.q},${g.r} · centered on hex ${g.center.join(',')}`),
    el('div', { class: 'badges' }, g.parent && el('button', {
      class: 'link',
      onclick: () => { map.selectCell(g.parent.level, g.parent.q, g.parent.r); showCell(g.parent.level, g.parent.q, g.parent.r); },
    }, `${title(g.parent.kind)}: ${g.parent.name || `${g.parent.q},${g.parent.r}`}`)),
    el('div', { class: 'row' }, el('button', { onclick: () => map.zoomToCell(level, q, r) }, `🔍 Zoom into ${g.kind}`)),
    el('h3', {}, 'Terrain'),
    g.composition.map((c) => [
      el('div', { class: 'sub' }, `${c.name} — ${Math.round(c.fraction * 100)}%`),
      el('div', { class: 'bar' }, el('span', { style: `width:${c.fraction * 100}%;background:${colors[c.biome]}` })),
    ]),
    el('h3', {}, 'Details'),
    el('label', {}, 'Name'), name,
    el('label', {}, 'Public notes'), pub,
    el('label', {}, 'Private notes'), priv,
    el('div', { class: 'row' }, el('button', {
      onclick: async () => {
        await api('PATCH', `/api/gm/layer/${level}/${q}/${r}`, { name: name.value, public_notes: pub.value, private_notes: priv.value });
        dirty = false;
        toast(`${title(g.kind)} saved`);
      },
    }, `Save ${g.kind}`)),
  );
}

// --- live updates ----------------------------------------------------------------

let layersTimer = 0;
let poiTimer = 0;

function onUpdate(msg) {
  if (!data) return;
  if (msg.type === 'cells') {
    map.applyCells(msg.cells);
    renderLegend(document.getElementById('legend'), data);
    if (dirty) return;
    if (pane === 'details' && selection?.type === 'hex' && msg.cells.some(([i]) => i === map.indexOf(selection.q, selection.r))) {
      showHex(selection.q, selection.r);
    } else if (pane === 'pois') {
      clearTimeout(poiTimer);
      poiTimer = setTimeout(showPois, 300);
    }
  } else if (msg.type === 'bubbles') {
    data.bubbles = msg.bubbles;
    map.setBubbles(msg.bubbles);
    if (tool.kind === 'bubble') renderToolOptions();
    if (!dirty && pane === 'bubbles') showBubbles();
  } else if (msg.type === 'layers_stale') {
    // Terrain was painted: refresh the region/continent summaries (batched).
    clearTimeout(layersTimer);
    layersTimer = setTimeout(async () => {
      data.layers = await api('GET', '/api/gm/layers');
      map.setLayers(data.layers);
    }, 600);
  } else if (msg.type === 'layer_name') {
    map.setLayerName(msg.level, msg.hex[0], msg.hex[1], msg.name);
  } else if (msg.type === 'displaced') {
    data.displaced = msg.displaced;
    if (!dirty && pane === 'details') refreshDetails();
  } else if (msg.type === 'reload') {
    loadWorld();
  }
}

connectUpdates('/ws/gm', onUpdate, (on) => document.getElementById('live').classList.toggle('on', on));
loadWorld();
