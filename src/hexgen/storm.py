"""Portal storms: reshuffle every hex that isn't protected (or part of the rift)."""

from __future__ import annotations

import random
from dataclasses import dataclass

from .generate import generate_biomes, new_seed
from .model import DisplacedFeature, EpochRecord, HexCell, Reveal, World


@dataclass
class StormReport:
    epoch: int
    seed: int
    reshuffled: int
    protected: int
    displaced: int
    anchored: int  # bubbled features that stayed put


def run_storm(world: World, seed: int | None = None) -> StormReport:
    """Run a storm over the whole play layer, in place.

    - The current biomes are saved to history.
    - Unprotected hexes are regenerated from scratch. Their features leave
      with them and land in the displaced pool; notes are cleared and the
      players lose sight of them.
    - Features with their own bubble stay in their hex. The hex gets new
      terrain, but keeps its notes and what the players could see.
    - Protected hexes (inside a bubble area) and the rift are untouched.
    """
    seed = new_seed() if seed is None else seed
    rng = random.Random(seed)
    protected = world.protected_hexes()
    fixed = protected | world.rift

    world.history.append(EpochRecord(world.epoch, world.epoch_seed, world.biome_map()))

    free = [h for h in world.cells if h not in fixed]
    displaced = anchored = 0
    tiles = generate_biomes(free, world.biomes, world.gen_params, rng, world.grid)
    for h in free:
        old = world.cells[h]
        kept = [f for f in old.features if f.bubble]
        for feature in old.features:
            if feature.bubble:
                continue
            feature.revealed = False
            world.displaced.append(DisplacedFeature(feature, from_hex=h, epoch=world.epoch))
            displaced += 1
        anchored += len(kept)
        if kept:
            world.cells[h] = HexCell(biome=tiles[h], features=kept, public_notes=old.public_notes,
                                     private_notes=old.private_notes, reveal=old.reveal)
        else:
            world.cells[h] = HexCell(biome=tiles[h], reveal=Reveal.HIDDEN)

    world.epoch += 1
    world.epoch_seed = seed
    return StormReport(world.epoch, seed, len(free), len(protected), displaced, anchored)
