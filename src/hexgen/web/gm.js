// GM page: the full map, reveal painting, hex/region/continent editing, and storms.
import { HexMap } from './hexmap.js';
import { initBuilder } from './builder.js';
import { api, bindViewControls, connectUpdates, el, fill, renderLegend, toast } from './ui.js';

const panel = document.getElementById('panel');
const status = document.getElementById('status');
const layerSelect = document.getElementById('layer');
const FEATURE_KINDS = ['settlement', 'ruin', 'lair', 'wanderers', 'event', 'landmark', 'other'];
const REVEAL_LABELS = { hidden: 'Hidden', biome: 'Biome only', full: 'Scouted' };
const title = (s) => s.charAt(0).toUpperCase() + s.slice(1);

let data = null;
let selection = null;  // {type: 'hex', q, r} | {type: 'cell', level, q, r}
let dirty = false;     // unsaved text in the panel; don't clobber it on refresh

const map = new HexMap(document.getElementById('map'), {
  onHexClick: (q, r) => showHex(q, r),
  onCellClick: (level, q, r) => showCell(level, q, r),
  onPaint: async (hexes) => {
    await api('POST', '/api/gm/reveal', { hexes, level: ['hidden', 'biome', 'full'][map.paintLevel] });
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
  btn.addEventListener('click', () => {
    document.querySelectorAll('#tools button').forEach((b) => b.classList.toggle('active', b === btn));
    const tool = btn.dataset.tool;
    if (tool === 'inspect') {
      map.setTool('inspect');
      document.body.classList.remove('painting');
    } else {
      map.paintLevel = Number(tool);
      map.setTool('paint');
      document.body.classList.add('painting');
      if (!fogBox.checked) { fogBox.checked = true; map.setFog(true); }
      if (map.currentLevel() > 0) {
        layerSelect.value = '0';
        map.setLayerMode('0');
      }
      toast('Paint on the map to change what players see. Right-drag to pan.');
    }
  });
}

document.getElementById('storm').addEventListener('click', async () => {
  if (!confirm('Unleash a portal storm? Every hex outside a bubble will be reshuffled.')) return;
  toast('The storm is raging…');
  const r = await api('POST', '/api/gm/storm', {});
  toast(`Storm! ${r.reshuffled} hexes reshuffled, ${r.protected} protected, `
    + `${r.anchored} features held by their bubbles, ${r.displaced} displaced.`);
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
  if (dirty) return;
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
  fill(panel,
    el('h2', {}, 'World overview'),
    el('p', { class: 'sub' }, 'Zoom out to see regions and continents; zoom in (or double-click) to reach '
      + `the play layer. ${clusterSizes()}. Click anything to inspect it.`),
    data.wrap && el('p', { class: 'sub' }, 'This world wraps east–west: keep panning sideways to circle the globe.'),
    displacedSection(null),
  );
}

function markDirty() { dirty = true; }

// --- hex panel -------------------------------------------------------------------

async function showHex(q, r) {
  selection = { type: 'hex', q, r };
  dirty = false;
  const h = await api('GET', `/api/gm/hex/${q}/${r}`);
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

  fill(panel,
    el('h2', {}, h.biome_name),
    el('div', { class: 'sub' }, `Hex ${h.q},${h.r} · col ${h.col}, row ${h.row}`),
    el('div', { class: 'badges' },
      h.rift && el('span', { class: 'badge rift' }, 'Astral rift'),
      h.bubbles.map((b) => el('span', { class: 'badge bubble' }, `🛡 ${b}`)),
      [...h.parents].reverse().map((p) => el('button', {
        class: 'link',
        onclick: () => { map.selectCell(p.level, p.q, p.r); showCell(p.level, p.q, p.r); },
      }, `${title(p.kind)}: ${p.name || `${p.q},${p.r}`}`))),

    el('h3', {}, 'Players see'),
    el('div', { class: 'seg' }, revealBtn('hidden'), revealBtn('biome'), revealBtn('full')),
    el('div', { class: 'row' }, revealBtn('full', true)),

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
    h.features.length ? h.features.map(featureCard) : el('p', { class: 'empty' }, 'Nothing here yet.'),
    newFeatureForm(q, r),
    displacedSection([q, r]),
  );
}

function featureCard(f) {
  return el('details', { class: 'card' + (f.bubble ? ' warded' : '') },
    el('summary', {},
      el('div', { class: 'kind' }, f.kind,
        el('span', { class: f.revealed ? 'pill on' : 'pill' }, f.revealed ? '👁 players can see' : 'hidden from players')),
      el('div', { class: 'name' }, f.bubble ? `🛡 ${f.name}` : f.name)),
    f.bubble && el('p', { class: 'sub' }, 'Has its own bubble: stays in this hex through storms.'),
    f.public_text && el('p', { class: 'notes' }, f.public_text),
    f.private_text && el('p', { class: 'notes private' }, f.private_text),
    el('div', { class: 'row' },
      el('button', { onclick: () => api('PATCH', `/api/gm/features/${f.id}`, { revealed: !f.revealed }) },
        f.revealed ? 'Hide from players' : 'Reveal to players'),
      el('button', { onclick: () => api('PATCH', `/api/gm/features/${f.id}`, { bubble: !f.bubble }) },
        f.bubble ? 'Remove bubble' : '🛡 Add bubble'),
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
  // Settlements usually have a ward; default the box on for them.
  kind.addEventListener('change', () => { bubble.checked = kind.value === 'settlement'; });
  bubble.checked = kind.value === 'settlement';
  return el('details', { class: 'card' },
    el('summary', {}, el('div', { class: 'name' }, '＋ Add feature')),
    el('label', {}, 'Kind'), kind,
    el('label', {}, 'Name'), name,
    el('label', {}, 'Public'), pub,
    el('label', {}, 'Private'), priv,
    el('label', { class: 'check' }, bubble, ' 🛡 Has a bubble (stays put through storms)'),
    el('div', { class: 'row' }, el('button', {
      onclick: async () => {
        if (!name.value.trim()) { toast('Give the feature a name'); return; }
        dirty = false;
        await api('POST', `/api/gm/hex/${q}/${r}/features`, {
          kind: kind.value, name: name.value.trim(), public_text: pub.value, private_text: priv.value,
          bubble: bubble.checked,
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

// --- region / continent panel ---------------------------------------------------------

async function showCell(level, q, r) {
  selection = { type: 'cell', level, q, r };
  dirty = false;
  const g = await api('GET', `/api/gm/layer/${level}/${q}/${r}`);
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

function onUpdate(msg) {
  if (!data) return;
  if (msg.type === 'cells') {
    map.applyCells(msg.cells);
    renderLegend(document.getElementById('legend'), data);
    if (!dirty && selection?.type === 'hex' && msg.cells.some(([i]) => i === map.indexOf(selection.q, selection.r))) {
      showHex(selection.q, selection.r);
    }
  } else if (msg.type === 'layer_name') {
    map.setLayerName(msg.level, msg.hex[0], msg.hex[1], msg.name);
  } else if (msg.type === 'displaced') {
    data.displaced = msg.displaced;
    if (!dirty && selection?.type === 'hex') showHex(selection.q, selection.r);
    else if (!dirty && !selection) showIntro();
  } else if (msg.type === 'reload') {
    loadWorld();
  }
}

connectUpdates('/ws/gm', onUpdate, (on) => document.getElementById('live').classList.toggle('on', on));
loadWorld();
