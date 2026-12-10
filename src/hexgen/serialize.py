"""Save and load worlds as JSON."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .biomes import BiomeSet
from .hexmath import Hex
from .model import (
    Bubble,
    DisplacedFeature,
    EpochRecord,
    Feature,
    HexCell,
    Party,
    RegionInfo,
    Reveal,
    World,
)
from .params import GenParams, RiftParams

FORMAT_VERSION = 3

# The ten-biome default set used before format 3, and where each old biome went
# when the default was cut to six (forest, plains, mountains, desert, water, snow).
LEGACY_BIOMES = {
    "grassland": "plains",
    "hills": "plains",
    "forest": "forest",
    "jungle": "forest",
    "taiga": "forest",
    "swamp": "forest",
    "mountains": "mountains",
    "desert": "desert",
    "tundra": "snow",
    "ocean": "water",
    "rift": "rift",
}


def _migrate_biomes(biomes: dict[str, Any]) -> dict[str, Any]:
    """Upgrade biome sets from older saves. The rift was renamed "Astral Rift" -> "Void Rift"."""
    rift = biomes.get("biomes", {}).get(biomes.get("rift", "rift"))
    if rift and rift.get("name") == "Astral Rift":
        rift["name"] = "Void Rift"
    return biomes

def _feature_to_dict(f: Feature) -> dict[str, Any]:
    return f.to_dict()


def _feature_from_dict(d: dict[str, Any]) -> Feature:
    return Feature.from_dict(d)


def world_to_dict(world: World) -> dict[str, Any]:
    return {
        "format_version": FORMAT_VERSION,
        "width": world.width,
        "height": world.height,
        "layer_radii": list(world.layer_radii),
        "wrap": world.wrap,
        "play_scale_miles": world.play_scale_miles,
        "epoch": world.epoch,
        "epoch_seed": world.epoch_seed,
        "gen_params": world.gen_params.to_dict(),
        "rift_params": world.rift_params.to_dict(),
        "biomes": world.biomes.to_dict(),
        "rift": sorted(h.key() for h in world.rift),
        "cells": {
            h.key(): {
                "biome": c.biome,
                "reveal": c.reveal.value,
                "public_notes": c.public_notes,
                "private_notes": c.private_notes,
                "features": [_feature_to_dict(f) for f in c.features],
            }
            for h, c in sorted(world.cells.items())
        },
        "bubbles": [
            {"id": b.id, "name": b.name, "freeze_terrain": b.freeze_terrain,
             "hexes": sorted(h.key() for h in b.hexes)}
            for b in world.bubbles.values()
        ],
        "regions": [
            {"level": level, "hex": h.key(), "name": r.name, "public_notes": r.public_notes,
             "private_notes": r.private_notes}
            for (level, h), r in sorted(world.regions.items())
        ],
        "displaced": [
            {"feature": _feature_to_dict(d.feature), "from_hex": d.from_hex.key(), "epoch": d.epoch}
            for d in world.displaced
        ],
        "history": [
            {"epoch": e.epoch, "seed": e.seed, "biomes": {h.key(): b for h, b in sorted(e.biomes.items())}}
            for e in world.history
        ],
        "parties": [
            {"id": p.id, "name": p.name, "color": p.color, "hex": p.hex.key()}
            for p in world.parties.values()
        ],
    }


def _upgrade(data: dict[str, Any]) -> dict[str, Any]:
    """Bring older save files up to the current format."""
    if data.get("format_version") == 1:
        data = dict(data)
        data["layer_radii"] = [data.pop("cluster_radius", 3), 2]
        data["wrap"] = False
        data["regions"] = [{"level": 1, "hex": k, **r} for k, r in data.get("regions", {}).items()]
        data["format_version"] = 2
    if data.get("format_version") == 2:
        data = _upgrade_legacy_biomes(dict(data))
        data["format_version"] = 3
    return data


def _upgrade_legacy_biomes(data: dict[str, Any]) -> dict[str, Any]:
    """Worlds made with the old ten-biome default set switch to the six-biome one.

    Each old biome becomes its nearest new one (see LEGACY_BIOMES), in the map,
    the storm history and the per-biome weight overrides. Worlds that use a
    custom biome set (--biomes) are left alone.
    """
    if set(data["biomes"].get("biomes", {})) != set(LEGACY_BIOMES):
        return data
    new = lambda b: LEGACY_BIOMES.get(b, b)  # noqa: E731
    data["biomes"] = BiomeSet.load().to_dict()
    data["cells"] = {k: {**c, "biome": new(c["biome"])} for k, c in data["cells"].items()}
    data["history"] = [{**e, "biomes": {k: new(b) for k, b in e["biomes"].items()}}
                       for e in data.get("history", [])]
    gen = dict(data.get("gen_params", {}))
    if gen.get("weight_overrides"):
        merged: dict[str, float] = {}
        for b, w in gen["weight_overrides"].items():
            if b in LEGACY_BIOMES:  # several old biomes can share a new one: keep the largest
                merged[new(b)] = max(w, merged.get(new(b), w))
        gen["weight_overrides"] = merged
        data["gen_params"] = gen
    return data


def world_from_dict(data: dict[str, Any]) -> World:
    data = _upgrade(data)
    version = data.get("format_version")
    if version != FORMAT_VERSION:
        raise ValueError(f"unsupported world format version: {version}")
    cells = {
        Hex.parse(k): HexCell(
            biome=c["biome"],
            reveal=Reveal(c.get("reveal", "hidden")),
            public_notes=c.get("public_notes", ""),
            private_notes=c.get("private_notes", ""),
            features=[_feature_from_dict(f) for f in c.get("features", [])],
        )
        for k, c in data["cells"].items()
    }
    bubbles = {
        b["id"]: Bubble(name=b["name"], hexes={Hex.parse(h) for h in b["hexes"]},
                        freeze_terrain=b.get("freeze_terrain", True), id=b["id"])
        for b in data.get("bubbles", [])
    }
    return World(
        width=data["width"],
        height=data["height"],
        biomes=BiomeSet.from_dict(_migrate_biomes(data["biomes"])),
        cells=cells,
        rift={Hex.parse(h) for h in data.get("rift", [])},
        gen_params=GenParams.from_dict(data.get("gen_params", {})),
        rift_params=RiftParams.from_dict(data.get("rift_params", {})),
        layer_radii=list(data.get("layer_radii", [3, 2])),
        wrap=data.get("wrap", False),
        play_scale_miles=data.get("play_scale_miles", 6.0),
        epoch=data.get("epoch", 0),
        epoch_seed=data.get("epoch_seed", 0),
        bubbles=bubbles,
        regions={
            (r["level"], Hex.parse(r["hex"])): RegionInfo(r.get("name", ""), r.get("public_notes", ""),
                                                          r.get("private_notes", ""))
            for r in data.get("regions", [])
        },
        displaced=[
            DisplacedFeature(_feature_from_dict(d["feature"]), Hex.parse(d["from_hex"]), d["epoch"])
            for d in data.get("displaced", [])
        ],
        history=[
            EpochRecord(e["epoch"], e["seed"], {Hex.parse(k): b for k, b in e["biomes"].items()})
            for e in data.get("history", [])
        ],
        parties={
            p["id"]: Party(name=p["name"], hex=Hex.parse(p["hex"]), color=p.get("color", "#e8463c"), id=p["id"])
            for p in data.get("parties", [])
        },
    )


def save_world(world: World, path: str | Path) -> None:
    Path(path).write_text(json.dumps(world_to_dict(world), separators=(",", ":")), encoding="utf-8")


def load_world(path: str | Path) -> World:
    return world_from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
