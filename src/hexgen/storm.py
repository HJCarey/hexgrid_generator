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
    reshuffled: int  # hexes that got new terrain
    protected: int  # hexes whose terrain was frozen by a bubble area
    displaced: int  # features carried off by the storm
    anchored: int  # features that stayed put (own bubble, or inside a bubble area)


def run_storm(world: World, seed: int | None = None) -> StormReport:
    """Run a storm over the whole play layer, in place.

    - The current biomes are saved to history.
    - Hexes in a bubble area with "freeze terrain" on, and the rift, are untouched.
    - Every other hex gets new terrain.
    - Features survive if they have their own bubble, or sit inside any bubble
      area. Their hex keeps its notes and what the players could see.
    - Other features leave with their hex and land in the displaced pool; those
      hexes lose their notes and go back to hidden for the players.
    """
    seed = new_seed() if seed is None else seed
    rng = random.Random(seed)
    frozen = world.frozen_hexes()
    sheltered = world.protected_hexes()
    fixed = frozen | world.rift

    world.history.append(EpochRecord(world.epoch, world.epoch_seed, world.biome_map()))

    free = [h for h in world.cells if h not in fixed]
    displaced = anchored = 0
    tiles = generate_biomes(free, world.biomes, world.gen_params, rng, world.grid)
    for h in free:
        old = world.cells[h]
        if h in sheltered:
            kept = list(old.features)
        else:
            kept = [f for f in old.features if f.bubble]
            for feature in old.features:
                if feature.bubble:
                    continue
                for x in feature.walk():
                    x.revealed = False
                    x.known = False  # it's somewhere else now; old directions are useless
                world.displaced.append(DisplacedFeature(feature, from_hex=h, epoch=world.epoch))
                displaced += 1
        anchored += len(kept)
        if kept or h in sheltered:
            world.cells[h] = HexCell(biome=tiles[h], features=kept, public_notes=old.public_notes,
                                     private_notes=old.private_notes, reveal=old.reveal)
        else:
            world.cells[h] = HexCell(biome=tiles[h], reveal=Reveal.HIDDEN)
    anchored += sum(len(world.cells[h].features) for h in fixed)

    world.epoch += 1
    world.epoch_seed = seed
    return StormReport(world.epoch, seed, len(free), len(frozen), displaced, anchored)
