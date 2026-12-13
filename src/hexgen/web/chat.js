// The session chat: a panel docked at the bottom right of every tab, for the GM
// and the players. "/roll 3d6" style rolls are done by the server (see chat.py);
// "/gmroll" rolls are seen only by the GM and the person who rolled.
import { api, el, fill, toast } from './ui.js';

const OPEN_KEY = 'hexgen.chat.open';

function timeOf(msg) {
  const d = new Date(msg.time * 1000);
  const sameDay = d.toDateString() === new Date().toDateString();
  return sameDay ? d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
    : d.toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

function dieClass(r, value) {
  if (r.sides !== 20 || r.count !== 1) return 'die';
  return value === 20 ? 'die crit' : value === 1 ? 'die fumble' : 'die';
}

function rollBody(r) {
  const mod = r.modifier ? ` ${r.modifier > 0 ? '+' : '−'} ${Math.abs(r.modifier)}` : '';
  return el('div', { class: 'roll' },
    el('span', { class: 'dice' }, '[', r.dice.map((v, i) => [i ? ', ' : '', el('span', { class: dieClass(r, v) }, v)]), ']'),
    mod, ' = ', el('strong', { class: 'total' }, r.total));
}

/**
 * Build the chat panel and add it to the page.
 * `gm`: show the GM's "Clear chat" button. `sheet`: a function giving the id of the
 * character sheet a player has open, so they speak as that character.
 * Returns { onMessage } for live updates.
 */
export function initChat({ gm = false, sheet = () => null } = {}) {
  let open = localStorage.getItem(OPEN_KEY) === '1';
  let unread = 0;
  let me = null;
  const sent = [];  // this browser's recent messages, for the up arrow
  let sentPos = 0;

  const list = el('div', { class: 'chat-log', 'aria-live': 'polite' });
  const input = el('input', {
    type: 'text', maxlength: 1000, placeholder: 'Message, /roll 1d20+3 or /gmroll 1d20',
    'aria-label': 'Chat message',
  });
  const badge = el('span', { class: 'chat-unread', hidden: true });
  const toggle = el('button', { class: 'chat-toggle', title: 'Chat and dice', onclick: () => setOpen(!open) },
    '💬 Chat ', badge);
  const clearBtn = gm && el('button', {
    class: 'link', title: 'Start a fresh chat for everyone (the old log is kept as a file)',
    onclick: clearChat,
  }, 'Clear chat');
  const box = el('section', { class: 'chat-box' },
    el('div', { class: 'chat-head' },
      el('strong', {}, 'Chat'),
      el('span', { class: 'sub', title: '/roll 3d6, /roll 3d4+4, /roll 1d20-1 stealth. /gmroll rolls where only the GM sees it.' },
        '/roll 1d20+5 stealth · /gmroll'),
      el('span', { class: 'grow' }),
      clearBtn,
      el('button', { class: 'link', title: 'Fold the chat away', onclick: () => setOpen(false) }, '▾')),
    list,
    el('form', { class: 'chat-form', onsubmit: (e) => { e.preventDefault(); send(); } },
      input, el('button', { type: 'submit', class: 'primary' }, 'Send')));
  const root = el('div', { class: 'chat' }, box, toggle);
  document.body.append(root);

  input.addEventListener('keydown', (e) => {
    // Up/down arrows bring back earlier messages, so re-rolling is quick.
    if (e.key === 'ArrowUp' && sent.length && sentPos > 0) {
      sentPos -= 1; input.value = sent[sentPos]; e.preventDefault();
    } else if (e.key === 'ArrowDown' && sentPos < sent.length) {
      sentPos += 1; input.value = sent[sentPos] ?? ''; e.preventDefault();
    } else if (e.key === 'Escape') {
      setOpen(false);
    }
  });

  function setOpen(value) {
    open = value;
    localStorage.setItem(OPEN_KEY, open ? '1' : '0');
    root.classList.toggle('open', open);
    if (open) {
      unread = 0;
      showUnread();
      scrollToEnd();
      input.focus();
    }
  }

  function showUnread() {
    badge.hidden = unread === 0;
    badge.textContent = unread > 99 ? '99+' : String(unread);
  }

  function nearBottom() {
    return list.scrollHeight - list.scrollTop - list.clientHeight < 60;
  }

  function scrollToEnd() {
    list.scrollTop = list.scrollHeight;
  }

  function row(msg) {
    const mine = me && msg.author_id === me.id;
    const who = el('span', { class: msg.role === 'gm' ? 'who gm' : 'who' },
      msg.character ? [msg.character, el('span', { class: 'player' }, ` (${msg.author})`)] : msg.author);
    const when = el('time', { title: new Date(msg.time * 1000).toLocaleString() }, timeOf(msg));
    if (msg.kind === 'roll') {
      const r = msg.roll;
      const cls = ['chat-msg', 'is-roll', mine && 'mine', msg.secret && 'secret'].filter(Boolean).join(' ');
      return el('div', { class: cls, 'data-id': msg.id },
        el('div', { class: 'line' }, msg.secret && el('span', { title: 'Only the GM and the roller see this' }, '🔒 '),
          who, msg.secret ? ' rolled secretly ' : ' rolled ', el('span', { class: 'expr' }, r.expr),
          r.label && el('span', { class: 'label' }, ` (${r.label})`), when),
        rollBody(r));
    }
    return el('div', { class: mine ? 'chat-msg mine' : 'chat-msg', 'data-id': msg.id },
      el('div', { class: 'line' }, who, when),
      el('div', { class: 'text' }, msg.text));
  }

  function empty() {
    return el('p', { class: 'empty' }, 'No messages yet. Try /roll 1d20.');
  }

  async function load() {
    if (!me) me = await api('GET', '/api/auth/me');
    const { messages } = await api('GET', '/api/play/chat');
    fill(list, messages.length ? messages.map(row) : empty());
    scrollToEnd();
  }

  function add(msg) {
    if (list.querySelector(`[data-id="${msg.id}"]`)) return;
    const stick = nearBottom();
    list.querySelector('.empty')?.remove();
    list.append(row(msg));
    if (stick || (me && msg.author_id === me.id)) scrollToEnd();
    if (!open) { unread += 1; showUnread(); }
  }

  async function send() {
    const text = input.value.trim();
    if (!text) return;
    try {
      const msg = await api('POST', '/api/play/chat', { text, sheet: sheet() });
      sent.push(text);
      if (sent.length > 50) sent.shift();
      sentPos = sent.length;
      input.value = '';
      add(msg);
    } catch (err) {
      toast(err.message.replace(/^\d+: /, ''));
    }
  }

  async function clearChat() {
    if (!confirm('Clear the chat for everyone? The old log is kept as a file in the campaign folder.')) return;
    try {
      const res = await api('DELETE', '/api/gm/chat');
      toast(res.archived_as ? `Chat cleared. Old log saved as ${res.archived_as}.` : 'Chat cleared.');
    } catch (err) {
      toast(err.message);
    }
  }

  root.classList.toggle('open', open);
  load();

  return {
    onMessage(msg) {
      if (msg.type === 'chat') add(msg.message);
      else if (msg.type === 'chat_cleared') { fill(list, empty()); unread = 0; showUnread(); }
      else if (msg.type === 'reload') load();  // reconnected: we may have missed messages
    },
  };
}
