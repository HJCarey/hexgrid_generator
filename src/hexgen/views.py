"""What the GM sees vs. what players see.

Everything the web frontend receives is built here. Player payloads are
filtered on the server, so hidden information never reaches a player's
browser. If you're checking "can players see X?", this is the file to read.
"""

from __future__ import annotations

from typing import Any

from .hexmath import Hex, axial_to_offset, offset_to_axial
from .layers import children_of, cluster_center, parent_of, summarize
from .model import Feature, Reveal, World

REVEAL_CODES = {Reveal.HIDDEN: 0, Reveal.BIOME: 1, Reveal.FULL: 2}


def _shown_features(world: World, h: Hex, player: bool) -> list[Feature]:
    cell = world.cells[h]
    if not player:
        return cell.features
    if cell.reveal != Reveal.FULL:
        return []
    return [f for f in cell.features if f.revealed]


def world_payload(world: World, player: bool) -> dict[str, Any]:
    """The whole map in a compact form.

    `tiles` and `reveal` are flat lists in row-major offset order
    (index = row * width + col). A tile is an index into `biomes`, or -1
    when hidden from players.
    """
    biome_ids = list(world.biomes.biomes)
    index = {b: i for i, b in enumerate(biome_ids)}
    tiles: list[int] = []
    reveal: list[int] = []
    for row in range(world.height):
        for col in range(world.width):
            cell = world.cells[offset_to_axial(col, row)]
            hidden = player and cell.reveal == Reveal.HIDDEN
            tiles.append(-1 if hidden else index[cell.biome])
            reveal.append(REVEAL_CODES[cell.reveal])

    markers = []
    for h in world.cells:
        shown = _shown_features(world, h, player)
        if shown:
            markers.append([h.q, h.r, len(shown)])

    bubbles = []
    for b in world.bubbles.values():
        hexes = [h for h in b.hexes if not player or world.cells[h].reveal != Reveal.HIDDEN]
        if hexes:
            bubbles.append({"id": b.id, "name": b.name, "hexes": [[h.q, h.r] for h in sorted(hexes)]})

    payload: dict[str, Any] = {
        "view": "player" if player else "gm",
        "width": world.width,
        "height": world.height,
        "epoch": world.epoch,
        "cluster_radius": world.cluster_radius,
        "biomes": [
            {"id": b.id, "name": b.name, "color": b.color} for b in world.biomes.biomes.values()
        ],
        "rift_index": index[world.biomes.rift],
        "tiles": tiles,
        "reveal": reveal,
        "markers": markers,
        "bubbles": bubbles,
        "regions": None,
        "displaced": None,
    }
    if not player:
        payload["regions"] = _regions(world, index)
        payload["displaced"] = [
            {"index": i, "kind": d.feature.kind, "name": d.feature.name,
             "from": [d.from_hex.q, d.from_hex.r], "epoch": d.epoch}
            for i, d in enumerate(world.displaced)
        ]
    return payload


def _regions(world: World, index: dict[str, int]) -> list[dict[str, Any]]:
    k = world.cluster_radius
    out = []
    for parent, summary in summarize(world.biome_map(), k, skip=[world.biomes.rift]).items():
        fractions = summary.fractions()
        second = fractions[1] if len(fractions) > 1 else None
        center = cluster_center(parent, k)
        info = world.regions.get(parent)
        out.append({
            "parent": [parent.q, parent.r],
            "center": [center.q, center.r],
            "dominant": index[summary.dominant],
            "second": index[second[0]] if second else None,
            "second_frac": round(second[1], 3) if second else 0,
            "name": info.name if info else "",
        })
    return out


def _feature_dict(f: Feature, player: bool) -> dict[str, Any]:
    d = {"id": f.id, "kind": f.kind, "name": f.name, "public_text": f.public_text}
    if not player:
        d["private_text"] = f.private_text
        d["revealed"] = f.revealed
    return d


def hex_payload(world: World, h: Hex, player: bool) -> dict[str, Any]:
    """Details for one hex (the side panel)."""
    cell = world.cells[h]
    col, row = axial_to_offset(h)
    base: dict[str, Any] = {"q": h.q, "r": h.r, "col": col, "row": row,
                            "reveal": cell.reveal.value}
    if player and cell.reveal == Reveal.HIDDEN:
        return base | {"hidden": True}

    biome = world.biomes[cell.biome]
    base |= {
        "hidden": False,
        "biome": biome.id,
        "biome_name": biome.name,
        "rift": h in world.rift,
        "bubbles": [b.name for b in world.bubbles.values() if h in b.hexes],
    }
    if player:
        if cell.reveal == Reveal.FULL:
            base["public_notes"] = cell.public_notes
            base["features"] = [_feature_dict(f, True) for f in _shown_features(world, h, True)]
        return base

    parent = parent_of(h, world.cluster_radius)
    info = world.regions.get(parent)
    return base | {
        "public_notes": cell.public_notes,
        "private_notes": cell.private_notes,
        "features": [_feature_dict(f, False) for f in cell.features],
        "region": {"q": parent.q, "r": parent.r, "name": info.name if info else ""},
    }


def region_payload(world: World, parent: Hex) -> dict[str, Any]:
    """GM-only details for a world-layer hex."""
    k = world.cluster_radius
    counts: dict[str, int] = {}
    for h in children_of(parent, k):
        cell = world.cells.get(h)
        if cell is not None and cell.biome != world.biomes.rift:
            counts[cell.biome] = counts.get(cell.biome, 0) + 1
    total = sum(counts.values()) or 1
    info = world.regions.get(parent)
    return {
        "q": parent.q,
        "r": parent.r,
        "center": [cluster_center(parent, k).q, cluster_center(parent, k).r],
        "name": info.name if info else "",
        "public_notes": info.public_notes if info else "",
        "private_notes": info.private_notes if info else "",
        "composition": [
            {"biome": b, "name": world.biomes[b].name, "fraction": round(n / total, 3)}
            for b, n in sorted(counts.items(), key=lambda kv: -kv[1])
        ],
    }

