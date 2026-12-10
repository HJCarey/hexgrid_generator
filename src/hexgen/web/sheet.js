// A character sheet (5e 2014 SRD basics), shared by the GM and player pages.
//
// Tracking only: the sheet stores what people type. The only math is shown, never
// stored: ability modifiers, proficiency bonus from level, save and skill totals,
// and passive Perception.
//
// Every input carries a data-key; edits are sent to the server as small changes
// ({op: 'set', path, value} or row changes), a moment after typing stops. When
// the server pushes a newer version of the sheet, inputs are updated in place,
// except the one being typed in.
import { api, el, toast } from './ui.js';

export const ABILITIES = [
  ['str', 'Strength'], ['dex', 'Dexterity'], ['con', 'Constitution'],
  ['int', 'Intelligence'], ['wis', 'Wisdom'], ['cha', 'Charisma'],
];
export const SKILLS = [
  ['acrobatics', 'Acrobatics', 'dex'], ['animal_handling', 'Animal Handling', 'wis'],
  ['arcana', 'Arcana', 'int'], ['athletics', 'Athletics', 'str'], ['deception', 'Deception', 'cha'],
  ['history', 'History', 'int'], ['insight', 'Insight', 'wis'], ['intimidation', 'Intimidation', 'cha'],
  ['investigation', 'Investigation', 'int'], ['medicine', 'Medicine', 'wis'], ['nature', 'Nature', 'int'],
  ['perception', 'Perception', 'wis'], ['performance', 'Performance', 'cha'],
  ['persuasion', 'Persuasion', 'cha'], ['religion', 'Religion', 'int'],
  ['sleight_of_hand', 'Sleight of Hand', 'dex'], ['stealth', 'Stealth', 'dex'], ['survival', 'Survival', 'wis'],
];
const CONDITIONS = ['blinded', 'charmed', 'deafened', 'frightened', 'grappled', 'incapacitated',
  'invisible', 'paralyzed', 'petrified', 'poisoned', 'prone', 'restrained', 'stunned', 'unconscious'];
const CLASSES = ['Barbarian', 'Bard', 'Cleric', 'Druid', 'Fighter', 'Monk', 'Paladin', 'Ranger',
  'Rogue', 'Sorcerer', 'Warlock', 'Wizard'];
const RACES = ['Dragonborn', 'Dwarf', 'Elf', 'Gnome', 'Half-Elf', 'Half-Orc', 'Halfling', 'Human', 'Tiefling'];
const ALIGNMENTS = ['LG', 'NG', 'CG', 'LN', 'N', 'CN', 'LE', 'NE', 'CE'];
const PROF_MARKS = ['○', '●', '◉'];
const PROF_TITLES = ['Not proficient', 'Proficient', 'Expertise (double proficiency)'];
const SAVE_DELAY = 700;  // ms after typing stops

const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
export const signed = (n) => (n == null || Number.isNaN(n) ? '—' : n >= 0 ? `+${n}` : `${n}`);
const get = (obj, path) => path.split('.').reduce((o, k) => (o == null ? undefined : o[k]), obj);
function put(obj, path, value) {
  const keys = path.split('.');
  const last = keys.pop();
  keys.reduce((o, k) => (o[k] ??= {}), obj)[last] = value;
}

// --- the only math on the sheet ----------------------------------------------------

export function abilityMod(score) {
  return score == null ? null : Math.floor((score - 10) / 2);
}
export function totalLevel(d) {
  return d.classes.reduce((n, c) => n + (c.level || 0), 0);
}
export function autoProf(d) {
  const level = Math.max(1, totalLevel(d));
  return 2 + Math.floor((Math.min(level, 20) - 1) / 4);
}
export function profBonus(d) {
  return d.prof_bonus ?? autoProf(d);
}
export function saveTotal(d, ab) {
  const m = abilityMod(d.abilities[ab]);
  if (m == null) return null;
  return m + (d.saves[ab].prof ? profBonus(d) : 0) + (d.saves[ab].misc || 0);
}
export function skillTotal(d, skill, ab) {
  const m = abilityMod(d.abilities[ab]);
  if (m == null) return null;
  return m + profBonus(d) * (d.skills[skill].prof || 0) + (d.skills[skill].misc || 0);
}
export function passivePerception(d) {
  const p = skillTotal(d, 'perception', 'wis');
  return p == null ? null : 10 + p + (d.passive_perception_misc || 0);
}

export function classLine(d) {
  const cls = d.classes.map((c) => `${c.name || '?'} ${c.level ?? ''}`.trim()).join(' / ');
  return [d.race, cls].filter(Boolean).join(' · ');
}

// --- the sheet view -------------------------------------------------------------

export class SheetView {
  /**
   * @param {HTMLElement} root   where the sheet is drawn
   * @param {{gm: boolean, players?: () => Array, onOwner?: Function, onDelete?: Function}} opts
   */
  constructor(root, opts) {
    this.root = root;
    this.gm = opts.gm;
    this.opts = opts;
    this.doc = null;
    this.pending = new Map();  // key -> timer for edits not sent yet
    this.queue = Promise.resolve();
  }

  get base() {
    return this.gm ? '/api/gm/sheets/' : '/api/play/sheets/';
  }

  /** Draw a (different) sheet from scratch. */
  show(doc) {
    this.flushPending();
    this.doc = structuredClone(doc);
    this.render();
  }

  clear(message) {
    this.flushPending();
    this.doc = null;
    this.root.replaceChildren(el('p', { class: 'empty sheet-empty' }, message));
  }

  /** The server sent a newer version of the sheet on screen. */
  update(doc) {
    if (!this.doc || doc.id !== this.doc.id || doc.version < this.doc.version) return;
    const sameRows = ['classes', 'attacks', 'spells', 'items'].every(
      (l) => doc.data[l].map((r) => r.id).join() === this.doc.data[l].map((r) => r.id).join());
    // Keep what's being typed but not yet sent.
    const typing = [...this.pending.keys()].map((k) => [k, this.valueOf(k)]);
    this.doc = structuredClone(doc);
    for (const [k, v] of typing) this.setLocal(k, v);
    if (!sameRows || doc.owner !== this.renderedOwner) this.render();
    else this.refresh();
  }

  // --- reading and writing values by key --------------------------------------------
  // A key is either a dotted path ("combat.hp.current") or "list:rowId:field".

  valueOf(key) {
    if (key.includes(':')) {
      const [list, id, field] = key.split(':');
      return this.doc.data[list].find((r) => r.id === id)?.[field];
    }
    return get(this.doc.data, key);
  }

  setLocal(key, value) {
    if (key.includes(':')) {
      const [list, id, field] = key.split(':');
      const row = this.doc.data[list].find((r) => r.id === id);
      if (row) row[field] = value;
    } else {
      put(this.doc.data, key, value);
    }
  }

  opFor(key, value) {
    if (key.includes(':')) {
      const [list, id, field] = key.split(':');
      return { op: 'set_row', list, id, field, value };
    }
    return { op: 'set', path: key, value };
  }

  /** Change a value now: update the screen, then save. */
  change(key, value, { delay = 0 } = {}) {
    this.setLocal(key, value);
    this.refreshComputed();
    clearTimeout(this.pending.get(key));
    const send = () => { this.pending.delete(key); this.send([this.opFor(key, this.valueOf(key))]); };
    if (delay) this.pending.set(key, setTimeout(send, delay));
    else { this.pending.delete(key); send(); }
  }

  flushPending() {
    if (!this.doc) return;
    for (const [key, timer] of this.pending) {
      clearTimeout(timer);
      this.send([this.opFor(key, this.valueOf(key))]);
    }
    this.pending.clear();
  }

  /** Send changes in order, one request at a time. */
  send(ops) {
    const id = this.doc.id;
    this.queue = this.queue.then(async () => {
      try {
        const doc = await api('PATCH', this.base + id, { ops });
        if (this.doc?.id === id && doc.version > this.doc.version) this.update(doc);
      } catch (err) {
        toast(`Couldn't save: ${err.message.replace(/^\d+: /, '')}`);
      }
    });
    return this.queue;
  }

  async rowOp(op) {
    await this.send([op]);
  }

  // --- drawing ---------------------------------------------------------------------

  /** Re-draw everything, keeping focus on the field being typed in. */
  render() {
    const active = document.activeElement?.closest?.('.sheet') === this.root.firstElementChild
      ? document.activeElement.dataset.key : null;
    const scroll = this.root.scrollTop;
    this.renderedOwner = this.doc.owner;
    this.root.replaceChildren(this.build());
    this.refresh();
    this.root.scrollTop = scroll;
    if (active) this.root.querySelector(`[data-key="${CSS.escape(active)}"]`)?.focus();
  }

  /** Put current values into every input, except the one being typed in. */
  refresh() {
    for (const input of this.root.querySelectorAll('[data-key]')) {
      if (input === document.activeElement && this.pending.has(input.dataset.key)) continue;
      const v = this.valueOf(input.dataset.key);
      if (input.type === 'checkbox') input.checked = !!v;
      else if (input.tagName === 'BUTTON') continue;
      else if (input !== document.activeElement || !this.pending.has(input.dataset.key)) input.value = v ?? '';
    }
    this.refreshComputed();
  }

  /** Update everything that's worked out from other fields. */
  refreshComputed() {
    if (!this.doc) return;
    const d = this.doc.data;
    for (const node of this.root.querySelectorAll('[data-calc]')) {
      node.textContent = this.calc(node.dataset.calc, d);
    }
    for (const b of this.root.querySelectorAll('[data-prof]')) {
      const v = this.valueOf(b.dataset.prof);
      const level = typeof v === 'boolean' ? Number(v) : v || 0;
      b.textContent = PROF_MARKS[level];
      b.title = PROF_TITLES[level];
      b.classList.toggle('on', level > 0);
    }
    for (const wrap of this.root.querySelectorAll('[data-pips]')) {
      const [key, maxKey] = wrap.dataset.pips.split('|');
      const n = this.valueOf(key) || 0;
      const max = maxKey ? Math.max(0, Math.min(this.valueOf(maxKey) || 0, 20)) : 3;
      if (wrap.children.length !== max) this.buildPips(wrap, key, max);
      [...wrap.children].forEach((p, i) => p.classList.toggle('on', i < n));
    }
    for (const chip of this.root.querySelectorAll('[data-chip]')) {
      chip.classList.toggle('on', !!this.valueOf(chip.dataset.chip));
    }
    const active = CONDITIONS.filter((c) => d.conditions[c]);
    const badges = this.root.querySelector('.sheet-conditions');
    if (badges) {
      badges.replaceChildren(...[
        ...active.map((c) => el('span', { class: 'badge cond' }, cap(c))),
        d.exhaustion ? el('span', { class: 'badge cond' }, `Exhaustion ${d.exhaustion}`) : null,
        d.inspiration ? el('span', { class: 'badge insp' }, '★ Inspired') : null,
      ].filter(Boolean));
    }
    const title = this.root.querySelector('.sheet-title');
    if (title) title.textContent = d.name || 'Unnamed';
    const sub = this.root.querySelector('.sheet-sub');
    if (sub) sub.textContent = classLine(d) || 'No class yet';
  }

  calc(what, d) {
    const [kind, a, b] = what.split(':');
    if (kind === 'mod') return signed(abilityMod(d.abilities[a]));
    if (kind === 'save') return signed(saveTotal(d, a));
    if (kind === 'skill') return signed(skillTotal(d, a, b));
    if (kind === 'prof') return signed(profBonus(d));
    if (kind === 'autoprof') return `auto ${signed(autoProf(d))}`;
    if (kind === 'passive') return passivePerception(d) ?? '—';
    if (kind === 'level') return totalLevel(d);
    return '';
  }

  // --- input builders ------------------------------------------------------------

  text(key, attrs = {}) {
    return el('input', {
      type: 'text', 'data-key': key, ...attrs,
      oninput: (e) => this.change(key, e.target.value, { delay: SAVE_DELAY }),
      onchange: (e) => this.change(key, e.target.value),
    });
  }

  area(key, attrs = {}) {
    return el('textarea', {
      'data-key': key, rows: 3, ...attrs,
      oninput: (e) => this.change(key, e.target.value, { delay: SAVE_DELAY }),
      onchange: (e) => this.change(key, e.target.value),
    });
  }

  num(key, attrs = {}) {
    const parse = (v) => (v.trim() === '' ? null : Math.trunc(Number(v)));
    return el('input', {
      type: 'number', inputmode: 'numeric', 'data-key': key, class: 'num', ...attrs,
      oninput: (e) => { const v = parse(e.target.value); if (!Number.isNaN(v)) this.change(key, v, { delay: SAVE_DELAY }); },
      onchange: (e) => { const v = parse(e.target.value); if (!Number.isNaN(v)) this.change(key, v); },
    });
  }

  check(key, label) {
    return el('label', { class: 'check' },
      el('input', { type: 'checkbox', 'data-key': key, onchange: (e) => this.change(key, e.target.checked) }),
      label);
  }

  field(label, input, cls = '') {
    return el('label', { class: `field ${cls}` }, el('span', {}, label), input);
  }

  /** A proficiency dot: click to cycle none → proficient (→ expertise). */
  profDot(key, levels) {
    return el('button', {
      type: 'button', class: 'prof', 'data-prof': key,
      onclick: () => {
        const v = this.valueOf(key);
        if (levels === 2) this.change(key, !v);
        else this.change(key, ((v || 0) + 1) % 3);
      },
    });
  }

  buildPips(wrap, key, max) {
    wrap.replaceChildren(...Array.from({ length: max }, (_, i) => el('button', {
      type: 'button', class: 'pip', title: `${i + 1}`,
      onclick: () => this.change(key, (this.valueOf(key) || 0) === i + 1 ? i : i + 1),
    })));
  }

  pips(key, maxKey = '') {
    return el('span', { class: 'pips', 'data-pips': maxKey ? `${key}|${maxKey}` : key });
  }

  card(title, ...children) {
    return el('section', { class: 'sheet-card' }, title && el('h3', {}, title), children);
  }

  /** An editable list (attacks, spells, items, classes): one row per entry. */
  rows(list, columns, addLabel, defaults = {}) {
    const rows = this.doc.data[list];
    return el('div', { class: `rows rows-${list}` },
      rows.length ? el('div', { class: 'row head' }, columns.map((c) => el('span', { class: c.cls || '' }, c.label)), el('span')) : null,
      rows.map((row, i) => el('div', { class: 'row' },
        columns.map((c) => {
          const key = `${list}:${row.id}:${c.field}`;
          const attrs = { class: c.cls || '', placeholder: c.placeholder || '', 'aria-label': c.label, list: c.datalist };
          if (c.type === 'num') return this.num(key, { ...attrs, class: `num ${c.cls || ''}` });
          if (c.type === 'check') return el('input', { type: 'checkbox', 'data-key': key, class: c.cls, title: c.label, onchange: (e) => this.change(key, e.target.checked) });
          return this.text(key, attrs);
        }),
        el('span', { class: 'rowbtns' },
          i > 0 && el('button', { type: 'button', class: 'mini', title: 'Move up', onclick: () => this.rowOp({ op: 'move', list, id: row.id, to: i - 1 }) }, '↑'),
          el('button', { type: 'button', class: 'mini', title: 'Remove', onclick: () => this.rowOp({ op: 'remove', list, id: row.id }) }, '✕')))),
      el('button', { type: 'button', class: 'add', onclick: () => this.rowOp({ op: 'add', list, value: defaults }) }, `+ ${addLabel}`));
  }

  build() {
    const d = this.doc.data;
    const datalists = el('div', { hidden: true },
      el('datalist', { id: 'dl-classes' }, CLASSES.map((c) => el('option', { value: c }))),
      el('datalist', { id: 'dl-races' }, RACES.map((c) => el('option', { value: c }))),
      el('datalist', { id: 'dl-align' }, ALIGNMENTS.map((c) => el('option', { value: c }))),
      el('datalist', { id: 'dl-abilities' }, ABILITIES.map(([, n]) => el('option', { value: n }))));

    const header = el('section', { class: 'sheet-card sheet-header' },
      el('div', { class: 'sheet-headline' },
        el('div', {},
          el('h2', { class: 'sheet-title' }),
          el('div', { class: 'sub sheet-sub' })),
        this.gm && this.gmControls()),
      el('div', { class: 'sheet-conditions badges' }),
      el('div', { class: 'grid g4' },
        this.field('Character name', this.text('name'), 'span2'),
        this.field('Race', this.text('race', { list: 'dl-races' })),
        this.field('Background', this.text('background')),
        this.field('Alignment', this.text('alignment', { list: 'dl-align' })),
        this.field('Experience points', this.num('xp')),
        el('label', { class: 'field' }, el('span', {}, 'Level'), el('b', { class: 'calc', 'data-calc': 'level' })),
        el('div', { class: 'field' }, el('span', {}, ' '), this.check('inspiration', '★ Inspiration'))),
      el('h4', {}, 'Classes'),
      this.rows('classes', [
        { field: 'name', label: 'Class', datalist: 'dl-classes', placeholder: 'e.g. Fighter' },
        { field: 'level', label: 'Level', type: 'num', cls: 'w-num' },
      ], 'Add class', { level: 1 }));

    const abilities = this.card('Abilities',
      el('div', { class: 'abilities' }, ABILITIES.map(([ab, name]) => el('div', { class: 'ability' },
        el('div', { class: 'ab-name' }, name),
        el('div', { class: 'ab-mod', 'data-calc': `mod:${ab}` }),
        this.num(`abilities.${ab}`, { class: 'num ab-score', 'aria-label': `${name} score` })))),
      el('div', { class: 'grid g2' },
        el('label', { class: 'field' }, el('span', {}, 'Proficiency bonus'),
          el('div', { class: 'inline' }, el('b', { class: 'calc', 'data-calc': 'prof' }),
            this.num('prof_bonus', { placeholder: 'auto', title: 'Leave empty to work it out from level' }),
            el('small', { class: 'sub', 'data-calc': 'autoprof' }))),
        el('label', { class: 'field' }, el('span', {}, 'Passive Perception'),
          el('div', { class: 'inline' }, el('b', { class: 'calc', 'data-calc': 'passive' }),
            this.num('passive_perception_misc', { placeholder: 'misc', title: 'Extra bonus (e.g. Observant)' })))));

    const misc = (key) => this.num(key, { class: 'num misc', title: 'Extra bonus (magic items, Jack of All Trades…)', placeholder: '±' });
    const saves = this.card('Saving throws',
      el('div', { class: 'skilllist' }, ABILITIES.map(([ab, name]) => el('div', { class: 'skill' },
        this.profDot(`saves.${ab}.prof`, 2),
        el('span', { class: 'skname' }, name),
        el('b', { class: 'sktotal', 'data-calc': `save:${ab}` }),
        misc(`saves.${ab}.misc`)))));

    const skills = this.card('Skills',
      el('p', { class: 'help' }, 'Click a dot: ○ none → ● proficient → ◉ expertise. The small box is for extra bonuses.'),
      el('div', { class: 'skilllist' }, SKILLS.map(([sk, name, ab]) => el('div', { class: 'skill' },
        this.profDot(`skills.${sk}.prof`, 3),
        el('span', { class: 'skname' }, name, el('small', {}, ` ${cap(ab)}`)),
        el('b', { class: 'sktotal', 'data-calc': `skill:${sk}:${ab}` }),
        misc(`skills.${sk}.misc`)))));

    const hpStep = (delta) => () => this.change('combat.hp.current', (this.valueOf('combat.hp.current') || 0) + delta);
    const combat = this.card('Combat',
      el('div', { class: 'grid g3' },
        this.field('Armor class', this.num('combat.ac')),
        this.field('Initiative', this.num('combat.initiative')),
        this.field('Speed', this.num('combat.speed'))),
      el('div', { class: 'hp' },
        el('span', { class: 'hp-label' }, 'Hit points'),
        el('button', { type: 'button', class: 'hpbtn', onclick: hpStep(-1), title: 'Lose 1 HP' }, '−'),
        this.num('combat.hp.current', { class: 'num hp-current', 'aria-label': 'Current HP' }),
        el('button', { type: 'button', class: 'hpbtn', onclick: hpStep(1), title: 'Gain 1 HP' }, '+'),
        el('span', { class: 'sub' }, '/'),
        this.num('combat.hp.max', { 'aria-label': 'Max HP', title: 'Maximum HP' }),
        el('span', { class: 'sub' }, 'max')),
      el('div', { class: 'grid g3' },
        this.field('Temporary HP', this.num('combat.hp.temp')),
        this.field('Hit dice', this.text('combat.hit_dice.total', { placeholder: 'e.g. 3d10' })),
        this.field('Hit dice left', this.num('combat.hit_dice.remaining'))),
      el('div', { class: 'grid g2' },
        el('div', { class: 'field' }, el('span', {}, 'Death saves: successes'), this.pips('combat.death_saves.success')),
        el('div', { class: 'field' }, el('span', {}, 'Death saves: failures'), this.pips('combat.death_saves.fail'))));

    const conditions = this.card('Conditions',
      el('div', { class: 'chips' }, CONDITIONS.map((c) => el('button', {
        type: 'button', class: 'chip', 'data-chip': `conditions.${c}`,
        onclick: () => this.change(`conditions.${c}`, !this.valueOf(`conditions.${c}`)),
      }, cap(c)))),
      this.field('Exhaustion level (0–6)', this.num('exhaustion', { min: 0, max: 6 })));

    const attacks = this.card('Attacks',
      this.rows('attacks', [
        { field: 'name', label: 'Name', placeholder: 'Longsword' },
        { field: 'bonus', label: 'Bonus', cls: 'w-num', placeholder: '+5' },
        { field: 'damage', label: 'Damage / type', placeholder: '1d8+3 slashing' },
        { field: 'notes', label: 'Notes' },
      ], 'Add attack'));

    const sc = d.spellcasting;
    const usesSpells = d.spells.length || sc.class || Object.values(sc.slots).some((s) => s.total);
    const spells = el('details', { class: 'sheet-card', open: usesSpells || null },
      el('summary', {}, el('h3', {}, 'Spellcasting')),
      el('div', { class: 'grid g4' },
        this.field('Spellcasting class', this.text('spellcasting.class', { list: 'dl-classes' })),
        this.field('Ability', this.text('spellcasting.ability', { list: 'dl-abilities' })),
        this.field('Spell save DC', this.num('spellcasting.save_dc')),
        this.field('Spell attack', this.text('spellcasting.attack_bonus', { placeholder: '+5' }))),
      el('h4', {}, 'Spell slots'),
      el('div', { class: 'slots' }, Array.from({ length: 9 }, (_, i) => i + 1).map((lvl) => el('div', { class: 'slot' },
        el('span', { class: 'slot-lvl' }, `${lvl}`),
        this.num(`spellcasting.slots.${lvl}.total`, { title: `Level ${lvl} slots`, 'aria-label': `Level ${lvl} slots`, min: 0 }),
        this.pips(`spellcasting.slots.${lvl}.used`, `spellcasting.slots.${lvl}.total`)))),
      el('p', { class: 'help' }, 'Set how many slots each level has; tick a slot when it is used.'),
      el('h4', {}, 'Spells'),
      this.rows('spells', [
        { field: 'level', label: 'Lvl', type: 'num', cls: 'w-num' },
        { field: 'name', label: 'Spell', placeholder: 'Magic Missile' },
        { field: 'prepared', label: 'Prepared', type: 'check' },
        { field: 'notes', label: 'Notes' },
      ], 'Add spell'));

    const gear = this.card('Equipment',
      el('div', { class: 'grid g5' }, ['cp', 'sp', 'ep', 'gp', 'pp'].map((c) => this.field(c.toUpperCase(), this.num(`coins.${c}`)))),
      this.rows('items', [
        { field: 'qty', label: 'Qty', type: 'num', cls: 'w-num' },
        { field: 'name', label: 'Item', placeholder: 'Rope, 50 ft' },
        { field: 'weight', label: 'Lb', type: 'num', cls: 'w-num' },
        { field: 'notes', label: 'Notes' },
      ], 'Add item', { qty: 1 }));

    const traits = this.card('Proficiencies, features and traits',
      this.field('Other proficiencies and languages', this.area('proficiencies')),
      this.field('Features and traits', this.area('features', { rows: 5 })));

    const persona = this.card('Personality',
      el('div', { class: 'grid g2' },
        this.field('Personality traits', this.area('personality.traits')),
        this.field('Ideals', this.area('personality.ideals')),
        this.field('Bonds', this.area('personality.bonds')),
        this.field('Flaws', this.area('personality.flaws'))),
      this.field('Appearance', this.area('personality.appearance')),
      this.field('Backstory', this.area('personality.backstory', { rows: 5 })));

    const notes = this.card('Notes',
      this.field('Player notes', this.area('player_notes', { rows: 5 })),
      this.gm && this.field('GM notes (players never see these)', this.area('gm_notes', { rows: 4, class: 'private' })));

    return el('div', { class: 'sheet' }, datalists, header,
      el('div', { class: 'sheet-cols' },
        el('div', { class: 'col' }, abilities, saves, skills),
        el('div', { class: 'col' }, combat, conditions, attacks, spells, gear),
        el('div', { class: 'col' }, traits, persona, notes)));
  }

  gmControls() {
    const players = this.opts.players?.() || [];
    return el('div', { class: 'sheet-gm' },
      el('label', { class: 'field' }, el('span', {}, 'Played by'),
        el('select', {
          onchange: (e) => this.opts.onOwner?.(this.doc.id, e.target.value || null),
        },
        el('option', { value: '', selected: !this.doc.owner }, '— nobody (NPC / unassigned) —'),
        players.map((p) => el('option', { value: p.id, selected: p.id === this.doc.owner }, p.name)))),
      el('button', { type: 'button', class: 'danger', onclick: () => this.opts.onDelete?.(this.doc) }, 'Delete sheet'));
  }
}
