// Small shared helpers for the GM and player pages.

/** Build a DOM element. Text children are always inserted as text (never HTML). */
export function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'class') e.className = v;
    else if (k === 'value') e.value = v;
    else if (k === 'checked') e.checked = v;
    else if (k === 'style') e.style.cssText = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    e.append(c instanceof Node ? c : String(c));
  }
  return e;
}

/** Replace a container's contents; accepts nested arrays and skips null/false. */
export function fill(container, ...children) {
  container.replaceChildren(...children.flat(Infinity).filter((c) => c != null && c !== false));
}

export async function api(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw new Error(`${res.status}: ${await res.text()}`);
  return res.json();
}

/**
 * Listen for live updates from the server (path: '/ws/gm' or '/ws/play').
 * Reconnects automatically; after a reconnect it sends a {type: 'reload'}
 * message, since updates may have been missed while disconnected.
 */
export function connectUpdates(path, onMessage, onStatus) {
  let delay = 500;
  let connectedBefore = false;
  const open = () => {
    const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${path}`);
    ws.onopen = () => {
      delay = 500;
      onStatus?.(true);
      if (connectedBefore) onMessage({ type: 'reload' });
      connectedBefore = true;
    };
    ws.onmessage = (e) => onMessage(JSON.parse(e.data));
    ws.onclose = () => {
      onStatus?.(false);
      setTimeout(open, delay);
      delay = Math.min(delay * 2, 10000);
    };
  };
  open();
}

export function renderLegend(container, data) {
  const present = new Set();
  for (const t of data.tiles) if (t >= 0) present.add(t);
  container.replaceChildren(
    ...data.biomes
      .map((b, i) => [b, i])
      .filter(([, i]) => present.has(i))
      .map(([b]) => el('div', { class: 'legend-item' },
        el('span', { class: 'swatch', style: `background:${b.color}` }), b.name)),
  );
}

let toastTimer = 0;
export function toast(message) {
  let box = document.getElementById('toast');
  if (!box) document.body.append((box = el('div', { id: 'toast' })));
  box.textContent = message;
  box.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.remove('show'), 3500);
}

export function multiline(text) {
  return el('p', { class: 'notes' }, text);
}

/** Wire zoom buttons (inside `root`) and keyboard shortcuts to a map. */
export function bindViewControls(map, root = document) {
  root.querySelector('.zoom-in')?.addEventListener('click', () => map.zoomBy(1.5));
  root.querySelector('.zoom-out')?.addEventListener('click', () => map.zoomBy(1 / 1.5));
  root.querySelector('.zoom-fit')?.addEventListener('click', () => map.fit());
  window.addEventListener('keydown', (e) => {
    if (e.target.closest('input, textarea, select')) return;
    if (!map.canvas.offsetParent) return;  // this map's tab isn't showing
    if (e.key === '+' || e.key === '=') map.zoomBy(1.5);
    else if (e.key === '-') map.zoomBy(1 / 1.5);
    else if (e.key === 'f') map.fit();
  });
}
