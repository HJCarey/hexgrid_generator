"""Carry hand-made content (features, notes, bubble areas, names) between worlds.

`export_content` turns a world's content into a plain JSON-able dict that can be
saved as its own file. `import_content` puts it into another world:

- Things land on the same hex coordinates. Features whose hex isn't on the new
  map (e.g. it's smaller) go to the displaced pool, so nothing is lost.
- Importing the same content twice doesn't duplicate anything (items keep IDs).
- Terrain is never copied: content is placed onto the new world's terrain.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .hexmath import Hex, axial_to_offset, offset_to_axial
from .model import Bubble, DisplacedFeature, Feature, Party, RegionInfo, Reveal, World

CONTENT_FORMAT = "hexgen-content"
CONTENT_VERSION = 1


@dataclass
class CarryOptions:
    features: bool = True  # features, plus the notes of hexes that have them
    bubbles: bool = True  # bubble areas
    displaced: bool = True  # the displaced pool
    names: bool = True  # region/continent names and notes (only if layer sizes match)
    player_knowledge: bool = True  # what players have revealed/know; off = everything starts hidden

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CarryOptions:
        data = data or {}
        return cls(**{k: bool(v) for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ImportReport:
    features: int = 0  # placed on the map
    to_displaced: int = 0  # their hex wasn't on this map, so they went to the displaced pool
    displaced: int = 0  # displaced-pool entries brought over
    bubbles: int = 0
    names: int = 0
    skipped: int = 0  # already present (same ID)
    notes: list[str] = field(default_factory=list)


def _feature_out(f: Feature) -> dict[str, Any]:
    return f.to_dict()


def _feature_in(d: dict[str, Any], knowledge: bool) -> Feature:
    f = Feature.from_dict(d)
    if not knowledge:
        for x in f.walk():
            x.revealed = False
            x.known = False
    return f


def export_content(world: World) -> dict[str, Any]:
    """Everything hand-made in a world, without its terrain."""
    hexes = []
    for h, cell in sorted(world.cells.items()):
        if cell.features or cell.public_notes or cell.private_notes:
            hexes.append({
                "hex": h.key(),
                "reveal": cell.reveal.value,
                "public_notes": cell.public_notes,
                "private_notes": cell.private_notes,
                "features": [_feature_out(f) for f in cell.features],
            })
    return {
        "format": CONTENT_FORMAT,
        "version": CONTENT_VERSION,
        "source": {"width": world.width, "height": world.height, "wrap": world.wrap,
                   "layer_radii": list(world.layer_radii), "epoch": world.epoch},
        "hexes": hexes,
        "bubbles": [{"id": b.id, "name": b.name, "freeze_terrain": b.freeze_terrain,
                     "hexes": sorted(h.key() for h in b.hexes)} for b in world.bubbles.values()],
        "displaced": [{"feature": _feature_out(d.feature), "from_hex": d.from_hex.key(), "epoch": d.epoch}
                      for d in world.displaced],
        "names": [{"level": level, "hex": h.key(), "name": r.name, "public_notes": r.public_notes,
                   "private_notes": r.private_notes} for (level, h), r in sorted(world.regions.items())],
        "parties": [{"id": p.id, "name": p.name, "color": p.color, "hex": p.hex.key()}
                    for p in world.parties.values()],
    }


def _join(old: str, new: str) -> str:
    if not new or new == old:
        return old
    return f"{old}\n\n{new}" if old else new


def import_content(world: World, content: dict[str, Any], options: CarryOptions | None = None) -> ImportReport:
    """Add exported content to `world`, in place."""
    if content.get("format") != CONTENT_FORMAT:
        raise ValueError("not a hexgen content file")
    opts = options or CarryOptions()
    report = ImportReport()
    grid = world.grid
    existing = {f.id for c in world.cells.values() for f in c.features}
    if opts.features:
        # Party tokens come along with features. Off-map ones land on the nearest edge hex.
        for p in content.get("parties", []):
            if p["id"] in world.parties:
                continue
            col, row = axial_to_offset(Hex.parse(p["hex"]))
            col = col % world.width if world.wrap else max(0, min(col, world.width - 1))
            target = offset_to_axial(col, max(0, min(row, world.height - 1)))
            world.parties[p["id"]] = Party(p["name"], target, p.get("color", "#e8463c"), p["id"])
    existing |= {d.feature.id for d in world.displaced}

    if opts.features:
        for entry in content.get("hexes", []):
            old = Hex.parse(entry["hex"])
            target = grid.canon(old)
            features = []
            for fd in entry.get("features", []):
                if fd.get("id") in existing:
                    report.skipped += 1
                    continue
                features.append(_feature_in(fd, opts.player_knowledge))
                existing.add(features[-1].id)
            if target is None:
                for f in features:
                    for x in f.walk():
                        x.revealed = x.known = False
                    world.displaced.append(DisplacedFeature(f, from_hex=old, epoch=world.epoch))
                report.to_displaced += len(features)
                continue
            cell = world.cells[target]
            cell.features.extend(features)
            report.features += len(features)
            cell.public_notes = _join(cell.public_notes, entry.get("public_notes", ""))
            cell.private_notes = _join(cell.private_notes, entry.get("private_notes", ""))
            if opts.player_knowledge:
                level = Reveal(entry.get("reveal", "hidden"))
                order = [Reveal.HIDDEN, Reveal.BIOME, Reveal.FULL]
                if order.index(level) > order.index(cell.reveal):
                    cell.reveal = level

    if opts.displaced:
        for d in content.get("displaced", []):
            if d["feature"].get("id") in existing:
                report.skipped += 1
                continue
            f = _feature_in(d["feature"], False)
            world.displaced.append(DisplacedFeature(f, Hex.parse(d["from_hex"]), d.get("epoch", 0)))
            existing.add(f.id)
            report.displaced += 1

    if opts.bubbles:
        for b in content.get("bubbles", []):
            hexes = {c for k in b["hexes"] if (c := grid.canon(Hex.parse(k))) is not None}
            if b["id"] in world.bubbles:
                world.bubbles[b["id"]].hexes |= hexes
                report.skipped += 1
                continue
            world.bubbles[b["id"]] = Bubble(name=b["name"], hexes=hexes,
                                            freeze_terrain=b.get("freeze_terrain", True), id=b["id"])
            report.bubbles += 1

    if opts.names:
        if list(content.get("source", {}).get("layer_radii", [])) != list(world.layer_radii):
            if content.get("names"):
                report.notes.append("Region/continent names weren't carried over: the layer sizes differ.")
        else:
            for n in content.get("names", []):
                key = (n["level"], Hex.parse(n["hex"]))
                if key in world.regions and world.regions[key].name:
                    report.skipped += 1
                    continue
                world.regions[key] = RegionInfo(n.get("name", ""), n.get("public_notes", ""),
                                                n.get("private_notes", ""))
                report.names += 1
    return report
