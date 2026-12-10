// GM "Characters" tab: every character sheet, who plays it, and the Players list
// (invite links, log out everywhere, remove).
import { SheetView } from './sheet.js';
import { api, el, fill, toast } from './ui.js';

export function initCharacters() {
  const listEl = document.getElementById('char-list');
  const sheetEl = document.getElementById('char-sheet');
  let players = [];
  let sheets = [];
  let current = null;  // id of the open sheet
  let lastInvite = null;  // {id, url} so the link stays visible after a refresh

  const view = new SheetView(sheetEl, {
    gm: true,
    players: () => players,
    onOwner: async (id, owner) => {
      try {
        view.update(await api('PUT', `/api/gm/sheets/${id}/owner`, { owner }));
      } catch (err) { toast(err.message); }
    },
    onDelete: async (doc) => {
      if (!confirm(`Delete ${doc.data.name || 'this sheet'}? A copy is kept in the campaign folder's sheets/deleted.`)) return;
      await api('DELETE', `/api/gm/sheets/${doc.id}`);
      current = null;
      view.clear('Sheet deleted.');
      await loadSheets();
    },
  });
  view.clear('Pick a character on the left, or make a new one.');

  async function loadPlayers() {
    players = await api('GET', '/api/gm/players');
    renderList();
  }

  async function loadSheets() {
    sheets = await api('GET', '/api/gm/sheets');
    renderList();
  }

  async function open(id) {
    current = id;
    renderList();
    view.show(await api('GET', `/api/gm/sheets/${id}`));
  }

  async function newSheet(owner = null) {
    const doc = await api('POST', '/api/gm/sheets', { name: 'New character', owner });
    await loadSheets();
    await open(doc.id);
    sheetEl.querySelector('[data-key="name"]')?.select();
  }

  const ago = (t) => {
    if (!t) return 'never';
    const s = Date.now() / 1000 - t;
    if (s < 600) return 'just now';
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    if (s < 86400) return `${Math.round(s / 3600)} h ago`;
    return `${Math.round(s / 86400)} days ago`;
  };

  async function copy(url) {
    try { await navigator.clipboard.writeText(url); toast('Invite link copied. Send it to them privately (e.g. a Discord DM).'); } catch { /* shown below anyway */ }
  }

  async function inviteAction(p) {
    if (p.has_passphrase && !confirm(`Make a new invite link for ${p.name}? Their current passphrase stops working and they're logged out everywhere.`)) return;
    const res = await api('POST', `/api/gm/players/${p.id}/invite`);
    lastInvite = { id: p.id, url: res.invite_url };
    await loadPlayers();
    copy(res.invite_url);
  }

  function playerRow(p) {
    const status = p.online ? '● online' : p.has_passphrase ? `last seen ${ago(p.last_seen)}` : p.invite_pending ? 'invited, not joined yet' : 'invite expired';
    const own = sheets.filter((s) => s.owner === p.id);
    return el('div', { class: 'card player' },
      el('div', { class: 'name' }, el('span', { class: p.online ? 'live on' : 'live' }), ' ', p.name),
      el('div', { class: 'sub' }, status, own.length ? ` · plays ${own.map((s) => s.name).join(', ')}` : ' · no character yet'),
      lastInvite?.id === p.id && el('div', { class: 'invite' },
        el('input', { type: 'text', readonly: true, value: lastInvite.url, onclick: (e) => e.target.select() }),
        el('button', { onclick: () => copy(lastInvite.url) }, 'Copy')),
      el('div', { class: 'row' },
        el('button', { onclick: () => inviteAction(p) }, p.has_passphrase ? 'New link' : 'New invite link'),
        el('button', { onclick: () => newSheet(p.id) }, '+ Sheet'),
        p.has_passphrase && el('button', {
          title: 'End all their sessions; they log in again with their passphrase',
          onclick: async () => { await api('POST', `/api/gm/players/${p.id}/logout`); toast(`${p.name} is logged out everywhere`); loadPlayers(); },
        }, 'Log out'),
        el('button', {
          class: 'danger',
          onclick: async () => {
            if (!confirm(`Remove ${p.name}? They can't log in any more; their sheets are kept, unassigned.`)) return;
            await api('DELETE', `/api/gm/players/${p.id}`);
            await Promise.all([loadPlayers(), loadSheets()]);
          },
        }, 'Remove')));
  }

  function renderList() {
    const nameOf = (id) => players.find((p) => p.id === id)?.name;
    const addName = el('input', { type: 'text', placeholder: 'Player name', maxlength: 40 });
    const addPlayer = async (e) => {
      e.preventDefault();
      if (!addName.value.trim()) return;
      try {
        const res = await api('POST', '/api/gm/players', { name: addName.value });
        lastInvite = { id: res.player.id, url: res.invite_url };
        await loadPlayers();
        copy(res.invite_url);
      } catch (err) { toast(err.message.replace(/^\d+: /, '')); }
    };
    fill(listEl,
      el('div', { class: 'row spread' }, el('h2', {}, 'Characters'), el('button', { class: 'primary', onclick: () => newSheet() }, '+ New sheet')),
      sheets.length ? sheets.map((s) => el('button', {
        class: s.id === current ? 'listrow active' : 'listrow',
        onclick: () => open(s.id),
      },
      el('span', { class: 'grow' },
        el('div', { class: 'name' }, s.name || 'Unnamed'),
        el('div', { class: 'sub' }, [s.classes || 'no class', s.owner ? `played by ${nameOf(s.owner) ?? '?'}` : 'unassigned'].join(' · '))),
      el('span', { class: 'sub hpmini', title: 'HP and AC' }, `${s.hp.current ?? '?'}/${s.hp.max ?? '?'} HP · AC ${s.ac ?? '?'}`)))
        : el('p', { class: 'empty' }, 'No characters yet.'),
      el('h3', {}, 'Players'),
      el('p', { class: 'help' }, 'Add a player to get a one-time invite link (valid 7 days). They open it, choose a passphrase, and stay logged in for 90 days.'),
      players.map(playerRow),
      el('form', { class: 'row', onsubmit: addPlayer }, addName, el('button', { type: 'submit' }, 'Add player')));
  }

  // Players' online status changes often; redraw at most every few seconds.
  let playersTimer = 0;
  return {
    async start() {
      await Promise.all([loadPlayers(), loadSheets()]);
    },
    onMessage(msg) {
      if (msg.type === 'sheet') {
        if (msg.sheet.id === current) view.update(msg.sheet);
        const s = sheets.find((x) => x.id === msg.sheet.id);
        if (s) {
          const d = msg.sheet.data;
          Object.assign(s, { name: d.name, owner: msg.sheet.owner, hp: d.combat.hp, ac: d.combat.ac,
            classes: d.classes.map((c) => `${c.name} ${c.level ?? ''}`.trim()).join(' / ') });
          renderListSoon();
        }
      } else if (msg.type === 'sheets_changed') {
        api('GET', '/api/gm/sheets').then((list) => { sheets = list; renderListSoon(); });
      } else if (msg.type === 'players_changed') {
        clearTimeout(playersTimer);
        playersTimer = setTimeout(async () => { players = await api('GET', '/api/gm/players'); renderListSoon(); }, 500);
      } else if (msg.type === 'reload' && current) {
        open(current);
      }
    },
  };

  function renderListSoon() {
    // Don't redraw the list while the GM is typing in its "add player" box.
    if (listEl.contains(document.activeElement)) return;
    renderList();
  }
}
