"""Biome generation by region growing.

1. Scatter seed points across the hexes to fill, roughly evenly spaced.
2. Grow every seed outward at once (Dijkstra with random step costs), so each
   hex joins whichever region reaches it first. Random step costs give
   organic borders; a per-region "strength" makes some regions bigger.
3. Give each region a biome, favouring biomes with high affinity to the
   biomes of regions it borders.
4. Sprinkle small out-of-place patches ("speckle") for variety.
"""

from __future__ import annotations

import heapq
import math
import random
from collections.abc import Iterable

from .biomes import BiomeSet
from .hexmath import Hex, axial_to_offset, hexes_within, offset_to_axial, rectangle
from .model import HexCell, World
from .params import GenParams


def new_seed() -> int:
    return random.SystemRandom().randrange(2**31)


def _components(hexes: set[Hex]) -> list[list[Hex]]:
    """Connected groups of hexes."""
    seen: set[Hex] = set()
    groups = []
    for start in sorted(hexes):
        if start in seen:
            continue
        seen.add(start)
        group, stack = [], [start]
        while stack:
            h = stack.pop()
            group.append(h)
            for n in h.neighbors():
                if n in hexes and n not in seen:
                    seen.add(n)
                    stack.append(n)
        groups.append(sorted(group))
    return groups


def grow_regions(free: set[Hex], params: GenParams, rng: random.Random) -> dict[Hex, int]:
    """Partition `free` into contiguous regions. Returns hex -> region id."""
    if not free:
        return {}
    ordered = sorted(free)
    target = max(1, round(len(free) / params.region_size))
    min_sep = max(1, int(math.sqrt(params.region_size) * 0.8))

    seeds: list[Hex] = []
    blocked: set[Hex] = set()  # hexes closer than min_sep to an existing seed
    attempts = 0
    while len(seeds) < target and attempts < target * 30:
        attempts += 1
        h = rng.choice(ordered)
        if h not in blocked:
            seeds.append(h)
            blocked.update(hexes_within(h, min_sep - 1))

    # Every disconnected area (e.g. cut off by the rift) needs its own seed.
    for group in _components(free):
        members = set(group)
        if not any(s in members for s in seeds):
            seeds.append(rng.choice(group))

    strengths = [math.exp(rng.gauss(0.0, params.size_variance)) for _ in seeds]
    rag = min(max(params.raggedness, 0.0), 1.0)

    owner: dict[Hex, int] = {}
    counter = 0
    heap: list[tuple[float, int, Hex, int]] = []
    for rid, s in enumerate(seeds):
        heap.append((0.0, counter, s, rid))
        counter += 1
    heapq.heapify(heap)
    while heap:
        cost, _, h, rid = heapq.heappop(heap)
        if h in owner:
            continue
        owner[h] = rid
        for n in h.neighbors():
            if n in free and n not in owner:
                step = ((1 - rag) + rag * rng.expovariate(1.0)) / strengths[rid]
                heapq.heappush(heap, (cost + step, counter, n, rid))
                counter += 1
    return owner


def _weights(biomes: BiomeSet, params: GenParams) -> dict[str, float]:
    weights = {b: biomes[b].weight for b in biomes.generated()}
    for b, w in params.weight_overrides.items():
        if b in biomes.biomes and b != biomes.rift:
            weights[b] = float(w)
    return {b: w for b, w in weights.items() if w > 0}


def _pick(
    candidates: dict[str, float],
    neighbours: list[str],
    biomes: BiomeSet,
    strength: float,
    rng: random.Random,
) -> str:
    names = list(candidates)
    scores = []
    for b in names:
        score = candidates[b]
        if neighbours and strength > 0:
            logs = [math.log(max(biomes.affinity(b, nb), 1e-3)) for nb in neighbours]
            score *= math.exp(sum(logs) / len(logs)) ** strength
        scores.append(score)
    if sum(scores) <= 0:
        scores = [candidates[b] for b in names]
    return rng.choices(names, weights=scores)[0]


def assign_region_biomes(
    owner: dict[Hex, int], biomes: BiomeSet, params: GenParams, rng: random.Random
) -> dict[int, str]:
    weights = _weights(biomes, params)
    if not weights:
        raise ValueError("no biomes available to generate (all weights are 0)")

    adjacency: dict[int, set[int]] = {rid: set() for rid in set(owner.values())}
    for h, rid in owner.items():
        for n in h.neighbors():
            other = owner.get(n)
            if other is not None and other != rid:
                adjacency[rid].add(other)

    result: dict[int, str] = {}
    # Walk regions breadth-first so each one has assigned neighbours to follow.
    for start in sorted(adjacency):
        if start in result:
            continue
        queue = [start]
        queued = {start}
        while queue:
            rid = queue.pop(0)
            known = [result[n] for n in adjacency[rid] if n in result]
            result[rid] = _pick(weights, known, biomes, params.affinity_strength, rng)
            for n in sorted(adjacency[rid]):
                if n not in queued:
                    queued.add(n)
                    queue.append(n)
    return result


def apply_speckle(
    tiles: dict[Hex, str], biomes: BiomeSet, params: GenParams, rng: random.Random
) -> None:
    if params.speckle <= 0:
        return
    weights = _weights(biomes, params)
    for h in sorted(tiles):
        if rng.random() >= params.speckle:
            continue
        base = tiles[h]
        options = {b: w for b, w in weights.items() if b != base}
        if not options:
            continue
        new = _pick(options, [base], biomes, params.affinity_strength, rng)
        tiles[h] = new
        for n in h.neighbors():
            if n in tiles and rng.random() < 0.35:
                tiles[n] = new


def generate_biomes(
    hexes: Iterable[Hex], biomes: BiomeSet, params: GenParams, rng: random.Random
) -> dict[Hex, str]:
    """Fill the given hexes with biomes. Hexes not listed are left alone."""
    free = set(hexes)
    owner = grow_regions(free, params, rng)
    region_biome = assign_region_biomes(owner, biomes, params, rng)
    tiles = {h: region_biome[rid] for h, rid in owner.items()}
    apply_speckle(tiles, biomes, params, rng)
    return tiles


def generate_rift(
    width: int, height: int, rng: random.Random, wobble: float = 0.4, thickness: float = 0.3
) -> set[Hex]:
    """A meandering line of hexes from the west edge to the east edge."""
    in_map = set(rectangle(width, height))
    target = height / 2 + rng.uniform(-0.15, 0.15) * height
    h = offset_to_axial(0, min(max(round(target), 0), height - 1))
    path = {h}
    east, north_east, south_east = Hex(1, 0), Hex(1, -1), Hex(0, 1)
    while axial_to_offset(h)[0] < width - 1:
        row = axial_to_offset(h)[1]
        pull = max(-1.0, min(1.0, (target - row) / max(height * 0.2, 1)))
        w_east = max(1 - wobble, 0.05)
        w_ne = max(wobble / 2 * (1 - pull), 0.01)
        w_se = max(wobble / 2 * (1 + pull), 0.01)
        step = rng.choices([east, north_east, south_east], weights=[w_east, w_ne, w_se])[0]
        if (h + step) not in in_map:
            step = east
        h = h + step
        path.add(h)
        if rng.random() < thickness:
            path.add(rng.choice(h.neighbors()))
    return path & in_map


def create_world(
    width: int,
    height: int,
    biomes: BiomeSet,
    params: GenParams | None = None,
    seed: int | None = None,
    cluster_radius: int = 3,
    rift: bool = True,
) -> World:
    """Generate a brand new world."""
    params = params or GenParams()
    seed = new_seed() if seed is None else seed
    rng = random.Random(seed)
    hexes = rectangle(width, height)
    rift_hexes = generate_rift(width, height, rng) if rift else set()
    tiles = generate_biomes((h for h in hexes if h not in rift_hexes), biomes, params, rng)
    cells = {h: HexCell(biome=biomes.rift if h in rift_hexes else tiles[h]) for h in hexes}
    return World(
        width=width,
        height=height,
        biomes=biomes,
        cells=cells,
        rift=rift_hexes,
        gen_params=params,
        cluster_radius=cluster_radius,
        epoch_seed=seed,
    )
