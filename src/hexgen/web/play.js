// Player page: a read-only map showing only what the GM has revealed.
import { HexMap, KIND_COLORS } from './hexmap.js';
import { api, bindViewControls, connectUpdates, el, fill, multiline, renderLegend } from './ui.js';

const panel = document.getElementById('panel');
const status = document.getElementById('status');
let selected = null;
let data = null;
let pane = 'details';

for (const btn of document.querySelectorAll('#paneltabs button')) {
  btn.addEventListener('click', () => setPane(btn.dataset.pane));
}

function setPane(name) {
  pane = name;
  document.querySelectorAll('#paneltabs button').forEach((b) => b.classList.toggle('active', b.dataset.pane === name));
  if (name === 'discovered') showDiscovered();
  else if (selected) showHex(...selected);
  else showIntro();
}

/** Points of interest the party has found (until a storm carries them off). */
async function showDiscovered() {
  const pois = await api('GET', '/api/play/pois');
  if (pane !== 'discovered') return;
  fill(panel,
    el('h2', {}, `Discovered (${pois.length})`),
    el('p', { class: 'sub' }, 'Places your party has scouted. Portal storms can carry unprotected places away.'),
    pois.length ? pois.map((p) => el('button', {
      class: 'listrow',
      onclick: () => { map.select(p.q, p.r); map.centerOnHex(p.q, p.r, Math.max(map.cam.s, 18)); setPane('details'); showHex(p.q, p.r); },
    },
    el('span', { class: 'dot', style: `background:${KIND_COLORS[p.kind] ?? KIND_COLORS.other}` }),
    el('span', { class: 'grow' },
      el('div', { class: 'name' }, p.protected ? `🛡 ${p.name}` : p.name),
      el('div', { class: 'sub' }, `${p.kind} · ${p.biome}`)))) : el('p', { class: 'empty' }, 'Nothing yet. Go explore!'),
  );
}

const map = new HexMap(document.getElementById('map'), {
  onHexClick: (q, r) => { if (pane !== 'details') setPane('details'); showHex(q, r); },
  onHover: (info) => {
    status.textContent = info ? `Hex ${info.q},${info.r}` : 'Scroll or pinch to zoom · drag to pan';
  },
});
bindViewControls(map);
window.hexMap = map;  // handy for debugging from the browser console

async function loadWorld() {
  data = await api('GET', '/api/play/world');
  map.setData(data, { keepView: true });
  document.getElementById('epoch').textContent = `Age ${data.epoch + 1}`;
  renderLegend(document.getElementById('legend'), data);
  if (pane === 'discovered') showDiscovered();
  else if (selected) showHex(...selected);
  else showIntro();
}

function showIntro() {
  fill(panel, 
    el('h2', {}, 'The Known World'),
    el('p', { class: 'sub' }, 'Click a hex to see what your party knows about it.'),
  );
}

async function showHex(q, r) {
  selected = [q, r];
  const h = await api('GET', `/api/play/hex/${q}/${r}`);
  if (pane !== 'details') return;
  if (h.hidden) {
    fill(panel, 
      el('h2', {}, 'Unexplored'),
      el('div', { class: 'sub' }, `Hex ${h.q},${h.r}`),
      el('p', { class: 'empty' }, 'Nobody in the party has seen this land.'),
    );
    return;
  }
  const parts = [
    el('h2', {}, h.biome_name),
    el('div', { class: 'sub' }, `Hex ${h.q},${h.r}`),
    el('div', { class: 'badges' },
      h.rift && el('span', { class: 'badge rift' }, 'Astral rift'),
      h.bubbles.map((b) => el('span', { class: 'badge bubble' }, `🛡 ${b}`))),
  ];
  if (h.reveal === 'biome') {
    parts.push(el('p', { class: 'empty' }, 'Seen from afar — not yet scouted.'));
  } else {
    if (h.public_notes) parts.push(el('h3', {}, 'Notes'), multiline(h.public_notes));
    parts.push(el('h3', {}, 'Points of interest'));
    if (h.features.length) {
      for (const f of h.features) {
        parts.push(el('div', { class: f.bubble ? 'card warded' : 'card' },
          el('div', { class: 'kind' }, f.bubble ? `${f.kind} · 🛡 protected by a bubble` : f.kind),
          el('div', { class: 'name' }, f.name),
          f.public_text && multiline(f.public_text)));
      }
    } else {
      parts.push(el('p', { class: 'empty' }, 'Nothing notable found.'));
    }
  }
  fill(panel, ...parts);
}

function onUpdate(msg) {
  if (msg.type === 'cells' && data) {
    map.applyCells(msg.cells);
    renderLegend(document.getElementById('legend'), data);
    if (pane === 'discovered') showDiscovered();
    else if (selected && msg.cells.some(([i]) => i === map.indexOf(...selected))) showHex(...selected);
  } else if (msg.type === 'bubbles') {
    data.bubbles = msg.bubbles;
    map.setBubbles(msg.bubbles);
  } else if (msg.type === 'reload') {
    loadWorld();
  }
}

connectUpdates('/ws/play', onUpdate, (on) => document.getElementById('live').classList.toggle('on', on));
loadWorld();
