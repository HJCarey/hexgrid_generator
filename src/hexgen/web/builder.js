// World builder tab: tweak generation settings, preview a draft world, then
// publish it to the table. The draft lives only on the server until published;
// players never see it.
import { HexMap } from './hexmap.js';
import { api, bindViewControls, el, fill, renderLegend, toast } from './ui.js';

// Slider definitions: [key, label, min, max, step, help]
const MAP = [
  ['width', 'Width (hexes)', 32, 400, 8, 'East–west size. 300×200 is a big world; 400×300 is about the practical limit.'],
  ['height', 'Height (hexes)', 24, 300, 4, 'North–south size (pole to pole).'],
  ['region_radius', 'Region size (radius)', 1, 5, 1, 'Regions are hexagons of this radius: 1 = 7 hexes, 2 = 19, 3 = 37, 4 = 61, 5 = 91.'],
  ['continent_radius', 'Continent size (radius)', 1, 4, 1, 'Continents are hexagons of regions with this radius.'],
];
const TERRAIN = [
  ['region_size', 'Biome patch size', 10, 200, 1, 'Average hexes per patch of one biome. Bigger = larger, calmer areas.'],
  ['size_variance', 'Patch size variety', 0, 1.5, 0.05, '0 = patches all about the same size; higher mixes big and small.'],
  ['raggedness', 'Raggedness', 0, 1, 0.05, '0 = round blobs; 1 = ragged, fingery borders.'],
  ['affinity_strength', 'Realism', 0, 4, 0.1, 'How strongly neighbours follow the biome affinity table. 0 = pure chaos.'],
  ['speckle', 'Speckle', 0, 0.15, 0.005, 'Chance of small out-of-place patches inside a region.'],
];
const RIFT = [
  ['angle', 'Angle (°)', -60, 60, 1, 'Lean from straight north–south. Positive slants south-east, negative south-west.'],
  ['position', 'Position', 0, 1, 0.01, 'Where it crosses the middle of the map: 0 = west edge, 0.5 = centre, 1 = east edge.'],
  ['width_min', 'Narrowest (hexes)', 1, 25, 1, ''],
  ['width_max', 'Widest (hexes)', 1, 30, 1, ''],
  ['wobble', 'Meander (hexes)', 0, 12, 0.5, 'How much the rift wiggles along its length.'],
];

function slider(values, [key, label, min, max, step, help], onChange) {
  const range = el('input', { type: 'range', min, max, step, value: values[key] });
  const num = el('input', { type: 'number', min, max, step, value: values[key] });
  const set = (v) => {
    values[key] = Number(v);
    range.value = v;
    num.value = v;
    onChange?.();
  };
  range.addEventListener('input', () => set(range.value));
  num.addEventListener('change', () => set(num.value));
  return el('div', { class: 'slider' }, el('div', { class: 'name' }, label), range, num,
    help && el('div', { class: 'help', style: 'grid-column: 1 / -1' }, help));
}

function checkbox(values, key, label) {
  const box = el('input', { type: 'checkbox', checked: values[key] });
  box.addEventListener('change', () => { values[key] = box.checked; });
  return el('label', { class: 'check' }, box, ` ${label}`);
}

export function initBuilder({ onPublished }) {
  const panel = document.getElementById('builder-panel');
  const status = document.getElementById('builder-status');
  const view = document.getElementById('builder-view');
  const map = new HexMap(document.getElementById('builder-map'), {
    onHover: (info) => {
      if (!info || !map.data) return;
      const t = map.data.tiles[map.indexOf(info.q, info.r)];
      status.textContent = `${info.levelName} layer · hex ${info.q},${info.r} · ${map.data.biomes[t]?.name ?? ''}`;
    },
  });
  bindViewControls(map, view);

  let settings = null;
  let previewed = false;
  let busy = false;

  const mapValues = {};
  const gen = {};
  const rift = {};
  const weights = {};
  const seed = { value: '', keep: false };
  // What to bring over from the live world when publishing.
  const carry = { enabled: true, features: true, bubbles: true, displaced: true, names: true, player_knowledge: true };

  async function load() {
    settings = await api('GET', '/api/gm/builder/settings');
    Object.assign(mapValues, {
      width: settings.width, height: settings.height, wrap: settings.wrap,
      region_radius: settings.layers[0] ?? 3, continent_radius: settings.layers[1] ?? 2,
    });
    Object.assign(gen, settings.gen);
    Object.assign(rift, settings.rift);
    for (const b of settings.biomes) weights[b.id] = settings.gen.weight_overrides?.[b.id] ?? b.weight;
    seed.value = String(settings.seed);
    render();
  }

  function body() {
    const overrides = {};
    for (const b of settings.biomes) if (weights[b.id] !== b.weight) overrides[b.id] = weights[b.id];
    const width = Math.max(rift.width_min, rift.width_max);
    return {
      width: mapValues.width,
      height: mapValues.height,
      wrap: mapValues.wrap,
      layers: [mapValues.region_radius, mapValues.continent_radius],
      seed: seed.keep && seed.value !== '' ? Number(seed.value) : null,
      gen: { ...gen, weight_overrides: overrides },
      rift: { ...rift, width_min: Math.min(rift.width_min, rift.width_max), width_max: width },
      carry: carry.enabled ? { features: carry.features, bubbles: carry.bubbles, displaced: carry.displaced,
        names: carry.names, player_knowledge: carry.player_knowledge } : null,
    };
  }

  async function preview() {
    if (busy) return;
    busy = true;
    render();
    const b = body();
    status.textContent = `Generating ${b.width}×${b.height}…`;
    try {
      const res = await api('POST', '/api/gm/builder/preview', b);
      seed.value = String(res.seed);
      map.setData(res.world);
      renderLegend(document.getElementById('builder-legend'), res.world);
      const c = res.carried;
      status.textContent = `Preview: ${b.width}×${b.height}, seed ${res.seed}, generated in ${res.seconds}s. `
        + (c ? `Carried over ${c.features} features (${c.to_displaced} to the displaced pool), ${c.bubbles} bubble areas, `
          + `${c.names} names. ${c.notes.join(' ')}` : 'Starting fresh (nothing carried over).');
      previewed = true;
    } catch (e) {
      toast(`Preview failed: ${e.message}`);
    } finally {
      busy = false;
      render();
    }
  }

  async function publish() {
    const what = carry.enabled ? 'Your chosen content is carried over onto the new terrain.'
      : 'Nothing is carried over: the current notes, features and bubbles stay only in the backup.';
    if (!confirm(`Publish this world to the table?\n\nIt replaces the current world for you and your players. ${what} `
      + 'A backup copy of the current world file is kept.')) return;
    const res = await api('POST', '/api/gm/builder/publish');
    previewed = false;
    render();
    toast(`Published! The old world was backed up as ${res.backup}.`);
    onPublished?.();
  }

  async function importFile(file) {
    let content;
    try {
      content = JSON.parse(await file.text());
    } catch {
      toast('That file isn\'t valid JSON');
      return;
    }
    if (!confirm(`Add the content from "${file.name}" to the live world? Things already there are kept; `
      + 'duplicates are skipped.')) return;
    const r = await api('POST', '/api/gm/import', { content, options: { player_knowledge: carry.player_knowledge } });
    toast(`Imported ${r.features} features (${r.to_displaced} to the displaced pool), ${r.bubbles} bubble areas, `
      + `${r.names} names; ${r.skipped} already present.`);
  }

  async function useForStorms() {
    const { gen: g } = body();
    await api('POST', '/api/gm/builder/storm-settings', { gen: g });
    toast('Future storms on the live world will use these terrain settings.');
  }

  function carryBox(key) {
    const box = el('input', { type: 'checkbox', checked: carry[key] });
    box.addEventListener('change', () => { carry[key] = box.checked; if (key === 'enabled') render(); });
    return box;
  }

  function render() {
    const large = mapValues.width * mapValues.height > 60000;
    const seedInput = el('input', { type: 'number', value: seed.value, style: 'width: 120px' });
    seedInput.addEventListener('change', () => { seed.value = seedInput.value; seed.keep = true; render(); });
    const keep = el('input', { type: 'checkbox', checked: seed.keep });
    keep.addEventListener('change', () => { seed.keep = keep.checked; });

    fill(panel,
      el('div', { class: 'actions' },
        el('h2', {}, 'World builder'),
        el('div', { class: 'row' },
          el('button', { class: 'primary', onclick: preview, disabled: busy }, busy ? 'Generating…' : '🎲 Preview'),
          el('button', { class: 'danger', onclick: publish, disabled: !previewed || busy,
            title: previewed ? 'Replace the live world with this preview' : 'Preview a world first' }, '📢 Publish to table')),
        large && el('p', { class: 'warn' }, 'Large map: previews take several seconds.')),

      el('h3', {}, 'Seed'),
      el('div', { class: 'row' }, seedInput,
        el('label', { class: 'check' }, keep, ' Keep this seed')),
      el('p', { class: 'help' }, 'Leave "keep" off to roll a new world each preview. Keep it on to tweak settings on the same world.'),

      el('h3', {}, 'Carry over'),
      el('label', { class: 'check' }, carryBox('enabled'), ' Bring content from the current world'),
      carry.enabled && el('div', { style: 'margin-left: 18px' },
        el('label', { class: 'check' }, carryBox('features'), ' Features and their hex notes'),
        el('label', { class: 'check' }, carryBox('bubbles'), ' Bubble areas'),
        el('label', { class: 'check' }, carryBox('displaced'), ' Displaced pool'),
        el('label', { class: 'check' }, carryBox('names'), ' Region & continent names'),
        el('label', { class: 'check' }, carryBox('player_knowledge'), ' What players know (reveals, known locations)')),
      el('p', { class: 'help' }, 'Content lands on the same hex coordinates. Anything that falls off a smaller map goes to the displaced pool.'),

      el('h3', {}, 'Map'),
      MAP.map((d) => slider(mapValues, d)),
      checkbox(mapValues, 'wrap', 'Wrap east–west like a globe'),

      el('h3', {}, 'Rift'),
      checkbox(rift, 'enabled', 'Generate the astral rift'),
      RIFT.map((d) => slider(rift, d)),

      el('h3', {}, 'Terrain'),
      TERRAIN.map((d) => slider(gen, d)),
      el('div', { class: 'row' }, el('button', { onclick: useForStorms, title: 'Storms on the live world regenerate terrain with these settings' },
        '⚡ Use terrain settings for storms')),

      el('h3', {}, 'Content files'),
      el('p', { class: 'help' }, 'Save the live world\'s features, notes, bubble areas and names to a file, or add a saved file to the live world.'),
      el('div', { class: 'row' },
        el('a', { href: '/api/gm/export', download: '', class: 'button' }, '⬇ Export content'),
        el('label', { class: 'button' }, '⬆ Import content…',
          el('input', { type: 'file', accept: '.json,application/json', style: 'display:none',
            onchange: (e) => { if (e.target.files[0]) importFile(e.target.files[0]); e.target.value = ''; } }))),

      el('h3', {}, 'Biome weights'),
      el('p', { class: 'help' }, 'How common each biome is. 0 = never.'),
      settings.biomes.map((b) => slider(weights, [b.id, b.name, 0, 3, 0.1, ''])),
    );
    // Tint each biome slider label with its colour.
    for (const b of settings.biomes) {
      const name = [...panel.querySelectorAll('.slider .name')].find((n) => n.textContent === b.name);
      if (name) name.prepend(el('span', { class: 'swatch', style: `background:${b.color};margin-right:6px` }));
    }
  }

  load();
  return { map };
}
