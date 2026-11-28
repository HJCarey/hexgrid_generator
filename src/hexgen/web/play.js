// Player page: a read-only map showing only what the GM has revealed.
import { HexMap } from './hexmap.js';
import { api, bindViewControls, connectUpdates, el, fill, multiline, renderLegend } from './ui.js';

const panel = document.getElementById('panel');
const status = document.getElementById('status');
let selected = null;
let data = null;

const map = new HexMap(document.getElementById('map'), {
  onHexClick: (q, r) => showHex(q, r),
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
  if (selected) showHex(...selected);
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
    if (selected && msg.cells.some(([i]) => i === map.indexOf(...selected))) showHex(...selected);
  } else if (msg.type === 'reload') {
    loadWorld();
  }
}

connectUpdates('/ws/play', onUpdate, (on) => document.getElementById('live').classList.toggle('on', on));
loadWorld();
