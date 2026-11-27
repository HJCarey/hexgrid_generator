// GM page: the full map, reveal painting, hex/region editing, and storms.
import { HexMap } from './hexmap.js';
import { api, bindViewControls, connectUpdates, el, fill, renderLegend, toast } from './ui.js';

const panel = document.getElementById('panel');
const status = document.getElementById('status');
const FEATURE_KINDS = ['settlement', 'ruin', 'lair', 'wanderers', 'event', 'landmark', 'other'];
const REVEAL_LABELS = { hidden: 'Hidden', biome: 'Biome only', full: 'Scouted' };

let data = null;
let selection = null;  // {type: 'hex' | 'region', q, r}
let dirty = false;     // unsaved text in the panel; don't clobber it on refresh

const map = new HexMap(document.getElementById('map'), {
  onHexClick: (q, r) => showHex(q, r),
  onRegionClick: (q, r) => showRegion(q, r),
  onPaint: async (hexes) => {
    await api('POST', '/api/gm/reveal', { hexes, level: ['hidden', 'biome', 'full'][map.paintLevel] });
  },
  onHover: (info) => {
    if (!info) { status.textContent = 'Scroll to zoom · drag to pan'; return; }
    const region = info.region ? ` · region ${info.region.join(',')}` : '';
    status.textContent = `${info.layer} layer · hex ${info.q},${info.r} (col ${info.col}, row ${info.row})${region}`;
  },
});
bindViewControls(map);

// --- header controls -----------------------------------------------------------

document.getElementById('layer').addEventListener('change', (e) => map.setLayerMode(e.target.value));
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
      if (map.currentLayer() === 'world') {
        document.getElementById('layer').value = 'play';
        map.setLayerMode('play');
      }
      toast('Paint on the map to change what players see. Right-drag to pan.');
    }
  });
}

document.getElementById('storm').addEventListener('click', async () => {
  if (!confirm('Unleash a portal storm? Every hex outside a bubble will be reshuffled.')) return;
  const report = await api('POST', '/api/gm/storm', {});
  toast(`Storm! ${report.reshuffled} hexes reshuffled, ${report.protected} protected, ${report.displaced} features displaced.`);
});

// --- loading -------------------------------------------------------------------

async function loadWorld() {
  data = await api('GET', '/api/gm/world');
  map.setData(data, { keepView: true });
  document.getElementById('epoch').textContent = `Epoch ${data.epoch} · ${data.width}×${data.height}`;
  renderLegend(document.getElementById('legend'), data);
  if (dirty) return;
  if (selection?.type === 'hex') showHex(selection.q, selection.r);
  else if (selection?.type === 'region') showRegion(selection.q, selection.r);
  else showIntro();
}

function showIntro() {
  fill(panel, 
    el('h2', {}, 'World overview'),
    el('p', { class: 'sub' }, 'Zoomed out you see the world layer: each big hex is a region of '
      + `${3 * data.cluster_radius ** 2 + 3 * data.cluster_radius + 1} play hexes. `
      + 'Zoom in (or double-click a region) to reach the play layer. Click any hex to inspect it.'),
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

  const revealBtn = (level, withFeatures = false) => el('button', {
    class: h.reveal === level && !withFeatures ? 'active' : '',
    onclick: () => api('POST', '/api/gm/reveal', { hexes: [[q, r]], level, features: withFeatures }),
  }, withFeatures ? 'Scouted + features' : REVEAL_LABELS[level]);

  fill(panel, 
    el('h2', {}, h.biome_name),
    el('div', { class: 'sub' }, `Hex ${h.q},${h.r} · col ${h.col}, row ${h.row}`),
    el('div', { class: 'badges' },
      h.rift && el('span', { class: 'badge rift' }, 'Astral rift'),
      h.bubbles.map((b) => el('span', { class: 'badge bubble' }, `🛡 ${b}`)),
      el('button', { class: 'link', onclick: () => { map.selectRegion(h.region.q, h.region.r); showRegion(h.region.q, h.region.r); } },
        `Region ${h.region.name || `${h.region.q},${h.region.r}`}`)),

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
  return el('details', { class: 'card' },
    el('summary', {},
      el('div', { class: 'kind' }, `${f.kind} · ${f.revealed ? 'revealed' : 'hidden from players'}`),
      el('div', { class: 'name' }, f.name)),
    f.public_text && el('p', { class: 'notes' }, f.public_text),
    f.private_text && el('p', { class: 'notes private' }, f.private_text),
    el('div', { class: 'row' },
      el('button', { onclick: () => api('PATCH', `/api/gm/features/${f.id}`, { revealed: !f.revealed }) },
        f.revealed ? 'Hide from players' : 'Reveal to players'),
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
  return el('details', { class: 'card' },
    el('summary', {}, el('div', { class: 'name' }, '＋ Add feature')),
    el('label', {}, 'Kind'), kind,
    el('label', {}, 'Name'), name,
    el('label', {}, 'Public'), pub,
    el('label', {}, 'Private'), priv,
    el('div', { class: 'row' }, el('button', {
      onclick: async () => {
        if (!name.value.trim()) { toast('Give the feature a name'); return; }
        dirty = false;
        await api('POST', `/api/gm/hex/${q}/${r}/features`, {
          kind: kind.value, name: name.value.trim(), public_text: pub.value, private_text: priv.value,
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

// --- region panel ------------------------------------------------------------------

async function showRegion(q, r) {
  selection = { type: 'region', q, r };
  dirty = false;
  const g = await api('GET', `/api/gm/region/${q}/${r}`);
  const name = el('input', { type: 'text', value: g.name, placeholder: 'Region name', oninput: markDirty });
  const pub = el('textarea', { value: g.public_notes, oninput: markDirty });
  const priv = el('textarea', { value: g.private_notes, oninput: markDirty });
  const colors = Object.fromEntries(data.biomes.map((b) => [b.id, b.color]));
  fill(panel, 
    el('h2', {}, g.name || 'Unnamed region'),
    el('div', { class: 'sub' }, `World-layer hex ${g.q},${g.r} · centered on ${g.center.join(',')}`),
    el('div', { class: 'row' }, el('button', { onclick: () => map.zoomToRegion(q, r) }, '🔍 Zoom into region')),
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
        await api('PATCH', `/api/gm/region/${q}/${r}`, { name: name.value, public_notes: pub.value, private_notes: priv.value });
        dirty = false;
        toast('Region saved');
      },
    }, 'Save region')),
  );
}

connectUpdates(() => loadWorld(), (on) => document.getElementById('live').classList.toggle('on', on));
loadWorld();
