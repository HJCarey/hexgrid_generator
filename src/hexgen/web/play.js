// Player page: a read-only map showing only what the GM has revealed.
import { HexMap, KIND_COLORS } from './hexmap.js';
import { SheetView } from './sheet.js';
import { initChat } from './chat.js';
import { accountMenu, api, bindViewControls, connectUpdates, el, fill, multiline, renderLegend } from './ui.js';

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
    el('p', { class: 'sub' }, 'Places your party has found or heard of. Portal storms can carry unprotected places away.'),
    pois.length ? pois.map((p) => el('button', {
      class: 'listrow',
      onclick: () => { map.select(p.q, p.r); map.centerOnHex(p.q, p.r, Math.max(map.cam.s, 18)); setPane('details'); showHex(p.q, p.r); },
    },
    el('span', { class: 'dot', style: `background:${KIND_COLORS[p.kind] ?? KIND_COLORS.other}` }),
    el('span', { class: 'grow' },
      el('div', { class: 'name' }, p.protected ? `🛡 ${p.name}` : p.name),
      el('div', { class: 'sub' }, p.location_only ? `${p.kind} · 📍 location known, not yet visited` : `${p.kind} · ${p.biome}`)))) : el('p', { class: 'empty' }, 'Nothing yet. Go explore!'),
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
    data?.parties?.length > 0 && [el('h3', {}, 'Where you are'), data.parties.map(partyRow)],
  );
}

function partyRow(p) {
  return el('button', {
    class: 'listrow',
    onclick: () => { map.select(...p.hex); map.centerOnHex(...p.hex, Math.max(map.cam.s, 18)); showHex(...p.hex); },
  }, el('span', { class: 'dot', style: `background:${p.color}` }),
  el('span', { class: 'grow' }, el('div', { class: 'name' }, p.name), el('div', { class: 'sub' }, `Hex ${p.hex.join(',')}`)));
}

function partiesAt(q, r) {
  return (data?.parties || []).filter((p) => p.hex[0] === q && p.hex[1] === r);
}

function featureCard(f) {
  const tags = [f.kind];
  if (f.bubble) tags.push('🛡 protected by a bubble');
  if (f.location_only) tags.push('📍 location known');
  return el('div', { class: f.bubble ? 'card warded' : 'card' },
    el('div', { class: 'kind' }, tags.join(' · ')),
    el('div', { class: 'name' }, f.name),
    f.location_only ? el('p', { class: 'sub' }, 'You know roughly where it is, but nobody has been here yet.')
      : f.public_text && multiline(f.public_text),
    f.events?.map((e) => el('div', { class: 'card event' },
      el('div', { class: 'name' }, e.name), e.public_text && multiline(e.public_text))));
}

async function showHex(q, r) {
  selected = [q, r];
  const h = await api('GET', `/api/play/hex/${q}/${r}`);
  if (pane !== 'details') return;
  const known = h.features?.length ? [el('h3', {}, 'Known places'), h.features.map(featureCard)] : [];
  if (h.hidden) {
    fill(panel,
      el('h2', {}, 'Unexplored'),
      el('div', { class: 'sub' }, `Hex ${h.q},${h.r}`),
      el('p', { class: 'empty' }, 'Nobody in the party has seen this land.'),
      known,
    );
    return;
  }
  const parts = [
    el('h2', {}, h.biome_name),
    el('div', { class: 'sub' }, `Hex ${h.q},${h.r}`),
    el('div', { class: 'badges' },
      h.rift && el('span', { class: 'badge rift' }, 'Void Rift'),
      h.bubbles.map((b) => el('span', { class: 'badge bubble' }, `🛡 ${b}`)),
      partiesAt(q, r).map((p) => el('span', { class: 'badge', style: `border-color:${p.color}` }, `⚑ ${p.name}`))),
  ];
  if (h.reveal === 'biome') {
    parts.push(el('p', { class: 'empty' }, 'Seen from afar — not yet scouted.'), known);
  } else {
    if (h.public_notes) parts.push(el('h3', {}, 'Notes'), multiline(h.public_notes));
    parts.push(el('h3', {}, 'Points of interest'));
    parts.push(h.features.length ? h.features.map(featureCard) : el('p', { class: 'empty' }, 'Nothing notable found.'));
  }
  fill(panel, ...parts);
}

// --- Character tab: the player's own sheets ----------------------------------------

const sheetRoot = document.getElementById('my-sheet');
const sheetView = new SheetView(sheetRoot, { gm: false });
let mySheets = [];
let openSheet = localStorage.getItem('hexgen.sheet');  // which of my sheets I looked at last

for (const btn of document.querySelectorAll('#tabs button')) {
  btn.addEventListener('click', () => {
    const tab = btn.dataset.tab;
    document.querySelectorAll('#tabs button').forEach((b) => b.classList.toggle('active', b === btn));
    document.getElementById('map-view').hidden = tab !== 'map';
    document.getElementById('character-view').hidden = tab !== 'character';
    if (tab === 'character') loadSheets();
  });
}

async function loadSheets() {
  mySheets = await api('GET', '/api/play/sheets');
  if (!mySheets.some((s) => s.id === openSheet)) openSheet = mySheets[0]?.id ?? null;
  const doc = mySheets.find((s) => s.id === openSheet);
  if (!doc) {
    renderSheetPicker();
    sheetView.clear("Your GM hasn't given you a character yet.");
    return;
  }
  if (sheetView.doc?.id === doc.id) sheetView.update(doc);
  else sheetView.show(doc);
  renderSheetPicker();
}

/** With more than one character, chips at the top switch between them. */
function renderSheetPicker() {
  const picker = document.getElementById('sheet-picker');
  picker.hidden = mySheets.length < 2;
  fill(picker, mySheets.map((s) => el('button', {
    class: s.id === openSheet ? 'chip on' : 'chip',
    onclick: () => { openSheet = s.id; localStorage.setItem('hexgen.sheet', s.id); sheetView.show(s); renderSheetPicker(); },
  }, s.data.name || 'Unnamed')));
}

function onUpdate(msg) {
  chat.onMessage(msg);
  if (msg.type === 'sheet') {
    const i = mySheets.findIndex((s) => s.id === msg.sheet.id);
    if (i >= 0) {
      const renamed = mySheets[i].data.name !== msg.sheet.data.name;
      mySheets[i] = msg.sheet;
      if (renamed) renderSheetPicker();
    }
    sheetView.update(msg.sheet);
    return;
  }
  if (msg.type === 'sheets_changed') {
    if (!document.getElementById('character-view').hidden) loadSheets();
    else mySheets = [];
    return;
  }
  if (msg.type === 'cells' && data) {
    map.applyCells(msg.cells);
    renderLegend(document.getElementById('legend'), data);
    if (pane === 'discovered') showDiscovered();
    else if (selected && msg.cells.some(([i]) => i === map.indexOf(...selected))) showHex(...selected);
  } else if (msg.type === 'bubbles') {
    data.bubbles = msg.bubbles;
    map.setBubbles(msg.bubbles);
  } else if (msg.type === 'parties' && data) {
    map.setParties(msg.parties);
    if (pane === 'details' && !selected) showIntro();
  } else if (msg.type === 'reload') {
    loadWorld();
    if (!document.getElementById('character-view').hidden) loadSheets();
  }
}

accountMenu(document.getElementById('account'));
const chat = initChat({ sheet: () => openSheet });

connectUpdates('/ws/play', onUpdate, (on) => document.getElementById('live').classList.toggle('on', on));
loadWorld();
