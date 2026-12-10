"""What the GM sees vs. what players see.

Everything the web frontend receives is built here. Player payloads are
filtered on the server, so hidden information never reaches a player's
browser. If you're checking "can players see X?", this is the file to read.
"""

from __future__ import annotations

import weakref
from typing import Any

from .hexmath import Hex, axial_to_offset, offset_to_axial
from .layers import ancestor, layer_center, layer_members, level_name, parent_of
from .model import Feature, Reveal, World

REVEAL_CODES = {Reveal.HIDDEN: 0, Reveal.BIOME: 1, Reveal.FULL: 2}

# Feature kinds the map knows how to colour; anything else shows as "other".
FEATURE_KINDS = ["settlement", "ruin", "lair", "wanderers", "event", "landmark", "other"]


def _kind_index(kind: str) -> int:
    return FEATURE_KINDS.index(kind) if kind in FEATURE_KINDS else len(FEATURE_KINDS) - 1


def _primary(features: list[Feature]) -> Feature:
    """The feature a hex's map marker represents: settlements first, then bubbled ones."""
    return min(features, key=lambda f: (f.kind != "settlement", not f.bubble))

# Layer summaries are slow-ish on huge maps and only change when terrain does,
# so remember them per world object (the live world and a builder draft).
_summary_cache: dict[int, tuple[weakref.ref, tuple, list[dict[str, Any]]]] = {}


def _terrain_key(world: World) -> tuple:
    return (world.epoch, world.epoch_seed, world.terrain_version, world.width, world.height,
            tuple(world.layer_radii))


def _marker(world: World, h: Hex, player: bool) -> list | None:
    """[count, protected, visible to players, kind index, name, location only] for a
    hex's map marker, or None.

    "protected" means the feature will survive a storm (own bubble, or inside a
    bubble area). "location only" (players) means they know roughly where it is
    but haven't scouted it.
    """
    shown = _shown_features(world, h, player)
    if not shown:
        return None
    visible = len(shown) if player else len(_shown_features(world, h, True))
    in_area = any(h in b.hexes for b in world.bubbles.values())
    main = _primary(shown)
    location_only = player and not any(_fully_shown(world, h, f) for f in shown)
    return [len(shown), int(in_area or any(f.bubble for f in shown)), visible,
            _kind_index(main.kind), main.name, int(location_only)]


def cell_patch(world: World, hexes: list[Hex], player: bool) -> list[list[int]]:
    """Compact updates for a few hexes, so browsers don't reload the whole map.

    Each entry: [index, tile, reveal, feature count, protected, visible to
    players, kind index, name, location only]. index = row * width + col; tile
    is -1 when hidden from players.
    """
    biome_index = {b: i for i, b in enumerate(world.biomes.biomes)}
    out = []
    for h in hexes:
        cell = world.cells.get(h)
        if cell is None:
            continue
        col, row = axial_to_offset(h)
        hidden = player and cell.reveal == Reveal.HIDDEN
        marker = _marker(world, h, player) or [0, 0, 0, 0, "", 0]
        out.append([row * world.width + col, -1 if hidden else biome_index[cell.biome],
                    REVEAL_CODES[cell.reveal], *marker])
    return out


def _fully_shown(world: World, h: Hex, f: Feature) -> bool:
    """Players get full details: the feature is revealed and its hex is scouted."""
    return f.revealed and world.cells[h].reveal == Reveal.FULL


def _shown_features(world: World, h: Hex, player: bool) -> list[Feature]:
    """Features on a hex's marker: all for the GM; for players, fully revealed
    ones plus any whose location they know (even in unexplored hexes)."""
    cell = world.cells[h]
    if not player:
        return cell.features
    return [f for f in cell.features if f.known or _fully_shown(world, h, f)]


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
        m = _marker(world, h, player)
        if m:
            markers.append([h.q, h.r, *m])

    bubbles = bubbles_payload(world, player)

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
        "kinds": FEATURE_KINDS,
        "tiles": tiles,
        "reveal": reveal,
        "markers": markers,
        "bubbles": bubbles,
        "parties": parties_payload(world),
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


def bubbles_payload(world: World, player: bool) -> list[dict[str, Any]]:
    """Bubble areas. Players only get the parts of each area they can see."""
    out = []
    for b in world.bubbles.values():
        hexes = [h for h in b.hexes if not player or world.cells[h].reveal != Reveal.HIDDEN]
        if hexes or not player:
            out.append({"id": b.id, "name": b.name, "freeze_terrain": b.freeze_terrain,
                        "size": len(b.hexes), "hexes": [[h.q, h.r] for h in sorted(hexes)]})
    return out


def parties_payload(world: World) -> list[dict[str, Any]]:
    """Party tokens. Players see them too: they know where they are."""
    return [{"id": p.id, "name": p.name, "color": p.color, "hex": [p.hex.q, p.hex.r]}
            for p in world.parties.values()]


def layers_payload(world: World) -> list[dict[str, Any]]:
    """GM-only summaries of the region/continent layers."""
    return _layers(world, {b: i for i, b in enumerate(world.biomes.biomes)})


def poi_list(world: World, player: bool) -> list[dict[str, Any]]:
    """Every point of interest (feature) on the map; for players, only discovered ones."""
    out = []
    for h in sorted(world.cells):
        cell = world.cells[h]
        shown = _shown_features(world, h, player)
        if not shown:
            continue
        in_area = [b.name for b in world.bubbles.values() if h in b.hexes]
        for f in shown:
            full = _fully_shown(world, h, f)
            item = {"id": f.id, "kind": f.kind, "name": f.name, "q": h.q, "r": h.r,
                    "protected": f.bubble or bool(in_area)}
            if player:
                item["location_only"] = not full
                # Players only know the terrain if they can see the hex.
                item["biome"] = world.biomes[cell.biome].name if cell.reveal != Reveal.HIDDEN else None
            else:
                item["biome"] = world.biomes[cell.biome].name
                item["revealed"] = full
                item["known"] = f.known
                item["bubble"] = f.bubble
                item["areas"] = in_area
                item["events"] = len(f.events)
            out.append(item)
    return out


def _layers(world: World, index: dict[str, int]) -> list[dict[str, Any]]:
    """Summaries of every layer above play (regions, continents, ...)."""
    cached = _summary_cache.get(id(world))
    if cached is None or cached[0]() is not world or cached[1] != _terrain_key(world):
        cached = (weakref.ref(world), _terrain_key(world), _build_layers(world, index))
        _summary_cache[id(world)] = cached
        for key in [k for k, v in _summary_cache.items() if v[0]() is None]:
            del _summary_cache[key]
    layers = cached[2]
    # Names change without the terrain changing, so attach them fresh.
    for layer in layers:
        for cell in layer["cells"]:
            info = world.regions.get((layer["level"], Hex(*cell["hex"])))
            cell["name"] = info.name if info else ""
    return layers


def _build_layers(world: World, index: dict[str, int]) -> list[dict[str, Any]]:
    radii = world.layer_radii
    rift = world.biomes.rift
    # Count biomes per cell one level at a time: each level is built from the
    # level below, so only the play layer touches every hex.
    counts: dict[Hex, dict[str, int]] = {}
    for h, cell in world.cells.items():
        c = counts.setdefault(h, {})
        c[cell.biome] = 1
    out = []
    for level in range(1, len(radii) + 1):
        k = radii[level - 1]
        up: dict[Hex, dict[str, int]] = {}
        for h, c in counts.items():
            target = up.setdefault(parent_of(h, k), {})
            for b, n in c.items():
                target[b] = target.get(b, 0) + n
        counts = up
        cells = []
        for p, c in counts.items():
            land = {b: n for b, n in c.items() if b != rift} or c
            total = sum(land.values())
            ranked = sorted(land.items(), key=lambda kv: -kv[1])
            fractions = [(b, n / total) for b, n in ranked]
            second = fractions[1] if len(fractions) > 1 else None
            center = layer_center(p, radii, level)
            cells.append({
                "hex": [p.q, p.r],
                "center": [center.q, center.r],
                "dominant": index[fractions[0][0]],
                "second": index[second[0]] if second else None,
                "second_frac": round(second[1], 3) if second else 0,
                "name": "",
            })
        out.append({"level": level, "name": level_name(level), "radius": radii[level - 1], "cells": cells})
    return out


def _feature_dict(f: Feature, player: bool, full: bool = True) -> dict[str, Any]:
    d = {"id": f.id, "kind": f.kind, "name": f.name, "bubble": f.bubble}
    if not player:
        d |= {"public_text": f.public_text, "private_text": f.private_text,
              "revealed": f.revealed, "known": f.known, "source": f.source,
              "events": [_feature_dict(e, False) for e in f.events]}
    elif full:
        d["public_text"] = f.public_text
        # Events at a scouted place: only the ones the GM has revealed.
        d["events"] = [{"id": e.id, "kind": e.kind, "name": e.name, "public_text": e.public_text}
                       for e in f.events if e.revealed]
    else:
        d["location_only"] = True  # name and kind only, until they scout it
    return d


def _player_features(world: World, h: Hex) -> list[dict[str, Any]]:
    return [_feature_dict(f, True, _fully_shown(world, h, f)) for f in _shown_features(world, h, True)]


def hex_payload(world: World, h: Hex, player: bool) -> dict[str, Any]:
    """Details for one hex (the side panel)."""
    cell = world.cells[h]
    col, row = axial_to_offset(h)
    base: dict[str, Any] = {"q": h.q, "r": h.r, "col": col, "row": row,
                            "reveal": cell.reveal.value}
    if player and cell.reveal == Reveal.HIDDEN:
        # Unexplored, but they may know of something here.
        return base | {"hidden": True, "features": _player_features(world, h)}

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
        base["features"] = _player_features(world, h)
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
        "bubble_areas": [{"id": b.id, "name": b.name, "freeze_terrain": b.freeze_terrain}
                         for b in world.bubbles.values() if h in b.hexes],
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
