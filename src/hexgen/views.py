"""What the GM sees vs. what players see.

Everything the web frontend receives is built here. Player payloads are
filtered on the server, so hidden information never reaches a player's
browser. If you're checking "can players see X?", this is the file to read.
"""

from __future__ import annotations

from typing import Any

from .hexmath import Hex, axial_to_offset, offset_to_axial
from .layers import ancestor, layer_center, layer_members, level_name, summarize_layer
from .model import Feature, Reveal, World

REVEAL_CODES = {Reveal.HIDDEN: 0, Reveal.BIOME: 1, Reveal.FULL: 2}

# Layer summaries are slow-ish on huge maps and only change when terrain does,
# so remember the last one per world (keyed by epoch).
_summary_cache: dict[int, tuple[tuple, list[dict[str, Any]]]] = {}


def _terrain_key(world: World) -> tuple:
    return (world.epoch, world.epoch_seed, world.width, world.height, tuple(world.layer_radii))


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
            markers.append([h.q, h.r, len(shown), int(any(f.bubble for f in shown))])

    bubbles = []
    for b in world.bubbles.values():
        hexes = [h for h in b.hexes if not player or world.cells[h].reveal != Reveal.HIDDEN]
        if hexes:
            bubbles.append({"id": b.id, "name": b.name, "hexes": [[h.q, h.r] for h in sorted(hexes)]})

    payload: dict[str, Any] = {
        "view": "player" if player else "gm",
        "width": world.width,
        "height": world.height,
        "wrap": world.wrap,
        "epoch": world.epoch,
        "layer_radii": list(world.layer_radii),
        "biomes": [
            {"id": b.id, "name": b.name, "color": b.color} for b in world.biomes.biomes.values()
        ],
        "rift_index": index[world.biomes.rift],
        "tiles": tiles,
        "reveal": reveal,
        "markers": markers,
        "bubbles": bubbles,
        "layers": None,
        "displaced": None,
    }
    if not player:
        payload["layers"] = _layers(world, index)
        payload["displaced"] = [
            {"index": i, "kind": d.feature.kind, "name": d.feature.name,
             "from": [d.from_hex.q, d.from_hex.r], "epoch": d.epoch}
            for i, d in enumerate(world.displaced)
        ]
    return payload


def _layers(world: World, index: dict[str, int]) -> list[dict[str, Any]]:
    """Summaries of every layer above play (regions, continents, ...)."""
    cached = _summary_cache.get(id(world))
    if cached is None or cached[0] != _terrain_key(world):
        cached = (_terrain_key(world), _build_layers(world, index))
        _summary_cache.clear()
        _summary_cache[id(world)] = cached
    layers = cached[1]
    # Names change without the terrain changing, so attach them fresh.
    for layer in layers:
        for cell in layer["cells"]:
            info = world.regions.get((layer["level"], Hex(*cell["hex"])))
            cell["name"] = info.name if info else ""
    return layers


def _build_layers(world: World, index: dict[str, int]) -> list[dict[str, Any]]:
    radii = world.layer_radii
    biome_map = world.biome_map()
    out = []
    for level in range(1, len(radii) + 1):
        cells = []
        for p, summary in summarize_layer(biome_map, radii, level, skip=[world.biomes.rift]).items():
            fractions = summary.fractions()
            second = fractions[1] if len(fractions) > 1 else None
            center = layer_center(p, radii, level)
            cells.append({
                "hex": [p.q, p.r],
                "center": [center.q, center.r],
                "dominant": index[summary.dominant],
                "second": index[second[0]] if second else None,
                "second_frac": round(second[1], 3) if second else 0,
                "name": "",
            })
        out.append({"level": level, "name": level_name(level), "radius": radii[level - 1], "cells": cells})
    return out


def _feature_dict(f: Feature, player: bool) -> dict[str, Any]:
    d = {"id": f.id, "kind": f.kind, "name": f.name, "public_text": f.public_text, "bubble": f.bubble}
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

    parents = []
    for level in range(1, len(world.layer_radii) + 1):
        p = ancestor(h, world.layer_radii, level)
        info = world.regions.get((level, p))
        parents.append({"level": level, "kind": level_name(level), "q": p.q, "r": p.r,
                        "name": info.name if info else ""})
    return base | {
        "public_notes": cell.public_notes,
        "private_notes": cell.private_notes,
        "features": [_feature_dict(f, False) for f in cell.features],
        "parents": parents,
    }


def layer_cell_payload(world: World, level: int, p: Hex) -> dict[str, Any]:
    """GM-only details for a region / continent."""
    radii = world.layer_radii
    counts: dict[str, int] = {}
    for h in layer_members(p, radii, level):
        cell = world.cells.get(h)
        if cell is not None and cell.biome != world.biomes.rift:
            counts[cell.biome] = counts.get(cell.biome, 0) + 1
    total = sum(counts.values()) or 1
    info = world.regions.get((level, p))
    center = layer_center(p, radii, level)
    parent = None
    if level < len(radii):
        pp = ancestor(center, radii, level + 1)
        pinfo = world.regions.get((level + 1, pp))
        parent = {"level": level + 1, "kind": level_name(level + 1), "q": pp.q, "r": pp.r,
                  "name": pinfo.name if pinfo else ""}
    return {
        "level": level,
        "kind": level_name(level),
        "q": p.q,
        "r": p.r,
        "center": [center.q, center.r],
        "parent": parent,
        "name": info.name if info else "",
        "public_notes": info.public_notes if info else "",
        "private_notes": info.private_notes if info else "",
        "composition": [
            {"biome": b, "name": world.biomes[b].name, "fraction": round(n / total, 3)}
            for b, n in sorted(counts.items(), key=lambda kv: -kv[1])
        ],
    }
