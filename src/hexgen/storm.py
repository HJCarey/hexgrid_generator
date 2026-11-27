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


def run_storm(world: World, seed: int | None = None) -> StormReport:
    """Run a storm over the whole play layer, in place.

    - The current biomes are saved to history.
    - Unprotected hexes are regenerated from scratch. Their features leave
      with them and land in the displaced pool; notes are cleared and the
      players lose sight of them.
    - Protected hexes and the rift are untouched.
    """
    seed = new_seed() if seed is None else seed
    rng = random.Random(seed)
    protected = world.protected_hexes()
    fixed = protected | world.rift

    world.history.append(EpochRecord(world.epoch, world.epoch_seed, world.biome_map()))

    free = [h for h in world.cells if h not in fixed]
    displaced = 0
    for h in free:
        for feature in world.cells[h].features:
            feature.revealed = False
            world.displaced.append(DisplacedFeature(feature, from_hex=h, epoch=world.epoch))
            displaced += 1

    tiles = generate_biomes(free, world.biomes, world.gen_params, rng)
    for h in free:
        world.cells[h] = HexCell(biome=tiles[h], reveal=Reveal.HIDDEN)

    world.epoch += 1
    world.epoch_seed = seed
    return StormReport(world.epoch, seed, len(free), len(protected), displaced)
