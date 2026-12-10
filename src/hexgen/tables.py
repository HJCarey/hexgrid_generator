"""Random tables for the hex generator: Locations and Events.

Each table entry is one Markdown file with YAML front matter, the same shape
as a campaign repo's other notes (one entity per file, ID from the filename):

    ---
    type: location            # location | event
    name: The Drowned Chapel
    kind: ruin                # map marker: settlement, ruin, lair, wanderers, event, landmark, other
    biomes: [forest, water]   # or [any]
    weight: uncommon          # common (x4), uncommon (x2), rare (x1), or a number
    tier: 1                   # 5e tier (1 = levels 1-4); leave out for any tier
    tags: [undead, ruin]
    unique: false             # true = can only be on the map once
    lasts: until-storm        # until-storm | permanent | one-shot
    status: draft             # shelved entries are never rolled
    ---

    ## Hook
    A bell tolls somewhere beneath the black water.

    ## GM notes
    {1d4+1} drowned acolytes guard a sunken reliquary...

Text can hold variables that are filled in when rolled: dice like `{1d6+2}`
or `{d20}`, and choices like `{wolves|bandits|a lost child}`.

Where tables come from:
- With no content folder, the small generic sample set built into hexgen.
- With a content folder (e.g. a campaign repo), its `hexgen.toml` says where
  the tables are: `tables = "campaign/tables"`. A folder with no
  `hexgen.toml` is read as the tables folder itself.

Tables are read fresh on every roll, so edits to the files show up without
restarting the server.
"""

from __future__ import annotations

import random
import re
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from .views import FEATURE_KINDS  # the kinds the map can draw

TYPES = ("location", "event")
WEIGHTS = {"common": 4.0, "uncommon": 2.0, "rare": 1.0}
LASTS = ("until-storm", "permanent", "one-shot")
MANIFEST = "hexgen.toml"
SAMPLES_DIR = Path(str(resources.files("hexgen.data") / "tables"))


@dataclass
class Entry:
    id: str
    type: str
    name: str
    kind: str
    biomes: list[str]  # ["any"] matches every biome
    weight: float
    weight_label: str
    tier: int | None
    tags: list[str]
    unique: bool
    lasts: str
    status: str
    hook: str  # player-facing
    gm: str  # GM only
    path: str  # relative to the tables folder

    def fits(self, biome: str) -> bool:
        return "any" in self.biomes or biome in self.biomes


@dataclass
class ContentPack:
    name: str
    root: Path  # the tables folder
    builtin: bool
    entries: list[Entry] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # files that couldn't be read

    def summary(self) -> dict[str, Any]:
        counts: dict[str, dict[str, int]] = {t: {} for t in TYPES}
        for e in self.entries:
            for b in e.biomes:
                counts[e.type][b] = counts[e.type].get(b, 0) + 1
        return {
            "name": self.name,
            "root": str(self.root),
            "builtin": self.builtin,
            "entries": len(self.entries),
            "counts": counts,
            "tags": sorted({t for e in self.entries for t in e.tags}),
            "tiers": sorted({e.tier for e in self.entries if e.tier is not None}),
            "problems": self.problems,
        }


# --- reading ------------------------------------------------------------------


def _split_front_matter(text: str) -> tuple[dict[str, Any], str]:
    text = text.lstrip("﻿")
    if not text.startswith("---"):
        return {}, text
    end = re.search(r"^---\s*$", text[3:], re.MULTILINE)
    if end is None:
        return {}, text
    meta = yaml.safe_load(text[3:3 + end.start()]) or {}
    if not isinstance(meta, dict):
        raise ValueError("front matter is not a set of key: value lines")
    return meta, text[3 + end.end():]


def _sections(body: str) -> dict[str, str]:
    """`## Heading` sections of a Markdown body, keyed by lower-case heading."""
    out: dict[str, str] = {}
    current = ""
    lines: list[str] = []
    for line in body.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            out[current] = "\n".join(lines).strip()
            current, lines = m.group(1).lower(), []
        else:
            lines.append(line)
    out[current] = "\n".join(lines).strip()
    return out


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [v for v in re.split(r"[,\s]+", value) if v]
    return [str(v).strip().lower() for v in value if str(v).strip()]


def parse_entry(text: str, entry_id: str, path: str = "") -> Entry | None:
    """One table entry from a Markdown file, or None if the file isn't a table entry."""
    meta, body = _split_front_matter(text)
    etype = str(meta.get("type", "")).lower()
    if etype not in TYPES:
        return None
    sections = _sections(body)
    hook = sections.get("hook", "")
    gm = sections.get("gm notes", sections.get("gm", ""))
    if not hook and not gm:
        # No sections: everything after the title is GM notes.
        gm = re.sub(r"^#\s.*$", "", sections.get("", ""), count=1, flags=re.MULTILINE).strip()

    raw_weight = meta.get("weight", "common")
    if isinstance(raw_weight, int | float):
        weight, label = float(raw_weight), str(raw_weight)
    elif str(raw_weight).lower() in WEIGHTS:
        label = str(raw_weight).lower()
        weight = WEIGHTS[label]
    else:
        raise ValueError(f"weight must be common, uncommon, rare or a number, not {raw_weight!r}")
    if weight <= 0:
        raise ValueError("weight must be above 0")

    tier = meta.get("tier")
    kind = str(meta.get("kind", "landmark" if etype == "location" else "event")).lower()
    lasts = str(meta.get("lasts", "until-storm")).lower()
    return Entry(
        id=entry_id,
        type=etype,
        name=str(meta.get("name") or entry_id.replace("-", " ").title()),
        kind=kind if kind in FEATURE_KINDS else "other",
        biomes=_as_list(meta.get("biomes")) or ["any"],
        weight=weight,
        weight_label=label,
        tier=int(tier) if tier not in (None, "", "any") else None,
        tags=_as_list(meta.get("tags")),
        unique=bool(meta.get("unique", False)),
        lasts=lasts if lasts in LASTS else "until-storm",
        status=str(meta.get("status", "draft")).lower(),
        hook=hook,
        gm=gm,
        path=path,
    )


def read_tables(root: Path, name: str, builtin: bool = False) -> ContentPack:
    """Read every table entry (*.md) under a folder."""
    pack = ContentPack(name=name, root=root, builtin=builtin)
    if not root.is_dir():
        pack.problems.append(f"tables folder not found: {root}")
        return pack
    seen: dict[str, str] = {}
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root).as_posix()
        try:
            entry = parse_entry(path.read_text("utf-8"), path.stem, rel)
        except (ValueError, yaml.YAMLError, UnicodeDecodeError) as exc:
            pack.problems.append(f"{rel}: {exc}")
            continue
        if entry is None:
            continue  # READMEs and other notes
        if entry.id in seen:
            pack.problems.append(f"{rel}: same ID as {seen[entry.id]} (filenames must be unique)")
            continue
        seen[entry.id] = rel
        pack.entries.append(entry)
    return pack


def load_pack(content: str | Path | None = None) -> ContentPack:
    """The tables to roll on: a content folder's, or the built-in samples."""
    if content is None:
        return read_tables(SAMPLES_DIR, "Generic samples", builtin=True)
    folder = Path(content).expanduser()
    manifest = folder / MANIFEST
    if manifest.is_file():
        try:
            conf = tomllib.loads(manifest.read_text("utf-8"))
        except tomllib.TOMLDecodeError as exc:
            pack = ContentPack(name=folder.name, root=folder, builtin=False)
            pack.problems.append(f"{MANIFEST}: {exc}")
            return pack
        return read_tables(folder / conf.get("tables", "tables"), conf.get("name", folder.name))
    return read_tables(folder, folder.name)


# --- rolling ------------------------------------------------------------------

_DICE = re.compile(r"^\s*(\d*)\s*d\s*(\d+)\s*(?:([+-])\s*(\d+))?\s*$", re.IGNORECASE)
_VAR = re.compile(r"\{([^{}\n]+)\}")


def fill_variables(text: str, rng: random.Random) -> str:
    """Roll `{1d6+2}` dice and pick from `{a|b|c}` choices. Other braces are left alone."""
    def sub(m: re.Match) -> str:
        inner = m.group(1)
        dice = _DICE.match(inner)
        if dice:
            n, sides = int(dice.group(1) or 1), int(dice.group(2))
            if not (1 <= n <= 100 and 1 <= sides <= 1000):
                return m.group(0)
            total = sum(rng.randint(1, sides) for _ in range(n))
            if dice.group(3):
                total += int(dice.group(4)) * (1 if dice.group(3) == "+" else -1)
            return str(total)
        if "|" in inner:
            return rng.choice([c.strip() for c in inner.split("|")])
        return m.group(0)
    return _VAR.sub(sub, text)


def matching(pack: ContentPack, etype: str, biome: str, tier: int | None = None,
             tags: Iterable[str] = (), used: set[str] = frozenset()) -> list[Entry]:
    """Entries that could be rolled for this hex."""
    want = {t.lower() for t in tags}
    return [
        e for e in pack.entries
        if e.type == etype
        and e.fits(biome)
        and e.status != "shelved"
        and (tier is None or e.tier is None or e.tier == tier)
        and want <= set(e.tags)
        and not (e.unique and e.id in used)
    ]


def weighted_sample(entries: list[Entry], count: int, rng: random.Random) -> list[Entry]:
    """Pick up to `count` different entries, favouring higher weights."""
    pool = list(entries)
    picked = []
    while pool and len(picked) < count:
        total = sum(e.weight for e in pool)
        x = rng.uniform(0, total)
        for i, e in enumerate(pool):
            x -= e.weight
            if x <= 0 or i == len(pool) - 1:
                picked.append(pool.pop(i))
                break
    return picked


def roll_entry(entry: Entry, rng: random.Random, pack_name: str = "") -> dict[str, Any]:
    """One option card: the entry with its variables rolled."""
    return {
        "entry": entry.id,
        "type": entry.type,
        "name": fill_variables(entry.name, rng),
        "kind": entry.kind,
        "public_text": fill_variables(entry.hook, rng),
        "private_text": fill_variables(entry.gm, rng),
        "tags": entry.tags,
        "tier": entry.tier,
        "weight": entry.weight_label,
        "unique": entry.unique,
        "lasts": entry.lasts,
        "status": entry.status,
        "biomes": entry.biomes,
        "path": entry.path,
        "pack": pack_name,
    }


def roll_options(pack: ContentPack, etype: str, biome: str, count: int = 6, tier: int | None = None,
                 tags: Iterable[str] = (), used: set[str] = frozenset(), exclude: Iterable[str] = (),
                 rng: random.Random | None = None) -> tuple[list[dict[str, Any]], int]:
    """Roll `count` different options for a hex. Returns (options, size of the pool).

    `exclude` holds entries already on screen (for re-rolling one card); they're
    only used again if nothing else fits.
    """
    rng = rng or random.Random()
    pool = matching(pack, etype, biome, tier, tags, used)
    skip = set(exclude)
    fresh = [e for e in pool if e.id not in skip]
    picked = weighted_sample(fresh, count, rng)
    if len(picked) < count:
        picked += weighted_sample([e for e in pool if e.id in skip], count - len(picked), rng)
    return [roll_entry(e, rng, pack.name) for e in picked], len(pool)


# --- printing -----------------------------------------------------------------


def dice_table(entries: list[Entry]) -> tuple[int, list[tuple[int, int, Entry]]]:
    """Lay entries out as a d20 table (20 or fewer entries) or a d100 table.

    Each entry gets a share of the die in proportion to its weight, and at
    least one face. Returns (die size, [(low, high, entry), ...]).
    """
    if not entries:
        return 20, []
    die = 20 if len(entries) <= 20 else max(100, len(entries))
    entries = sorted(entries, key=lambda e: (-e.weight, e.name))
    total = sum(e.weight for e in entries)
    # Largest-remainder rounding, with a floor of one face each.
    raw = [e.weight / total * die for e in entries]
    faces = [max(1, int(r)) for r in raw]
    while sum(faces) < die:
        i = max(range(len(raw)), key=lambda j: raw[j] - faces[j])
        faces[i] += 1
    while sum(faces) > die:
        i = max((j for j in range(len(faces)) if faces[j] > 1), key=lambda j: faces[j] - raw[j])
        faces[i] -= 1
    rows, low = [], 1
    for e, n in zip(entries, faces):
        rows.append((low, low + n - 1, e))
        low += n
    return die, rows
