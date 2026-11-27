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
from collections.abc import Callable, Iterable

from .biomes import BiomeSet
from .hexmath import SQRT3, Grid, Hex, from_pixel, hex_line, hexes_within
from .model import HexCell, World
from .params import GenParams


def new_seed() -> int:
    return random.SystemRandom().randrange(2**31)


Neighbours = Callable[[Hex], list[Hex]]


def _neighbours(grid: Grid | None) -> Neighbours:
    return grid.neighbors if grid is not None else Hex.neighbors


def _components(hexes: set[Hex], nb: Neighbours = Hex.neighbors) -> list[list[Hex]]:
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
            for n in nb(h):
                if n in hexes and n not in seen:
                    seen.add(n)
                    stack.append(n)
        groups.append(sorted(group))
    return groups


def grow_regions(
    free: set[Hex], params: GenParams, rng: random.Random, grid: Grid | None = None
) -> dict[Hex, int]:
    """Partition `free` into contiguous regions. Returns hex -> region id."""
    nb = _neighbours(grid)
    within = grid.within if grid is not None else hexes_within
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
            blocked.update(within(h, min_sep - 1))

    # Every disconnected area (e.g. cut off by the rift) needs its own seed.
    for group in _components(free, nb):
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
        for n in nb(h):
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
    owner: dict[Hex, int], biomes: BiomeSet, params: GenParams, rng: random.Random,
    nb: Neighbours = Hex.neighbors,
) -> dict[int, str]:
    weights = _weights(biomes, params)
    if not weights:
        raise ValueError("no biomes available to generate (all weights are 0)")

    adjacency: dict[int, set[int]] = {rid: set() for rid in set(owner.values())}
    for h, rid in owner.items():
        for n in nb(h):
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
    tiles: dict[Hex, str], biomes: BiomeSet, params: GenParams, rng: random.Random,
    nb: Neighbours = Hex.neighbors,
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
        for n in nb(h):
            if n in tiles and rng.random() < 0.35:
                tiles[n] = new


def generate_biomes(
    hexes: Iterable[Hex], biomes: BiomeSet, params: GenParams, rng: random.Random,
    grid: Grid | None = None,
) -> dict[Hex, str]:
    """Fill the given hexes with biomes. Hexes not listed are left alone.

    Pass the world's grid so regions can grow across the east-west seam of a
    wrapping map.
    """
    free = set(hexes)
    nb = _neighbours(grid)
    owner = grow_regions(free, params, rng, grid)
    region_biome = assign_region_biomes(owner, biomes, params, rng, nb)
    tiles = {h: region_biome[rid] for h, rid in owner.items()}
    apply_speckle(tiles, biomes, params, rng, nb)
    return tiles


def generate_rift(
    grid: Grid,
    rng: random.Random,
    inclination: float | None = None,
    width: tuple[float, float] = (7, 10),
    wobble: float = 3.0,
) -> set[Hex]:
    """The astral rift: a wide tear around the planet along a steeply tilted great circle.

    The map is treated as a globe in equirectangular projection: columns are
    longitude (0-360 degrees) and rows are latitude (north pole at the top).
    A great circle tilted `inclination` degrees from the equator passes close
    to both poles. On the flat map it shows up as a steep S-curve: it skims
    past the north pole, slants down to the south-east, rounds the south pole
    and climbs back up on the far side of the world.

    width: (min, max) width of the tear in hexes; it swells and narrows along its length.
    wobble: random meander of the centre line, in degrees of latitude.
    """
    inc = math.radians(inclination if inclination is not None else rng.uniform(74, 84))
    lon0 = rng.uniform(0, 2 * math.pi)
    # Integer frequencies keep the meander seamless across the east-west wrap.
    waves = [(math.radians(rng.uniform(0.5, 1.0) * wobble), rng.randint(2, 6), rng.uniform(0, 2 * math.pi))
             for _ in range(3)]
    samples = grid.width * 12
    path: list[Hex] = []
    prev: Hex | None = None
    for i in range(samples + 1):
        lon = 2 * math.pi * i / samples
        lat = math.atan(math.tan(inc) * math.sin(lon - lon0))
        lat += sum(a * math.sin(f * lon + p) for a, f, p in waves)
        lat = max(-math.pi / 2, min(math.pi / 2, lat))
        col = lon / (2 * math.pi) * grid.width
        row = (math.pi / 2 - lat) / math.pi * (grid.height - 1)
        h = from_pixel(SQRT3 * col, 1.5 * row, 1.0)
        path.extend(hex_line(prev, h)[1:] if prev is not None else [h])
        prev = h

    # Widen the centre line. The width swells and narrows smoothly along the
    # path (whole number of cycles, so it joins up seamlessly), with ragged edges.
    lo, hi = sorted(width)
    n = max(len(path), 1)
    swell = [(rng.randint(2, 7), rng.uniform(0, 2 * math.pi)), (rng.randint(8, 19), rng.uniform(0, 2 * math.pi))]
    rift: set[Hex] = set()
    for i, h in enumerate(path):
        c = grid.canon(h)
        if c is None:
            continue
        t = i / n * 2 * math.pi
        mix = 0.5 + 0.35 * math.sin(swell[0][0] * t + swell[0][1]) + 0.15 * math.sin(swell[1][0] * t + swell[1][1])
        radius = (lo + (hi - lo) * mix - 1) / 2  # a hexagon of radius r is 2r + 1 hexes across
        r = max(0, int(radius))
        rift |= grid.within(c, r)
        # Fractional part (and some noise) nibbles into the next ring for ragged, in-between widths.
        edge_chance = 0.15 + 0.7 * (radius - r)
        for e in grid.within(c, r + 1):
            if e not in rift and rng.random() < edge_chance:
                rift.add(e)
    return rift


def create_world(
    width: int,
    height: int,
    biomes: BiomeSet,
    params: GenParams | None = None,
    seed: int | None = None,
    layer_radii: list[int] | None = None,
    rift: bool = True,
    wrap: bool = True,
    rift_tilt: float | None = None,
    rift_width: tuple[float, float] = (7, 10),
) -> World:
    """Generate a brand new world."""
    params = params or GenParams()
    seed = new_seed() if seed is None else seed
    rng = random.Random(seed)
    grid = Grid(width, height, wrap)
    hexes = grid.hexes()
    rift_hexes = generate_rift(grid, rng, inclination=rift_tilt, width=rift_width) if rift else set()
    tiles = generate_biomes((h for h in hexes if h not in rift_hexes), biomes, params, rng, grid)
    cells = {h: HexCell(biome=biomes.rift if h in rift_hexes else tiles[h]) for h in hexes}
    return World(
        width=width,
        height=height,
        biomes=biomes,
        cells=cells,
        rift=rift_hexes,
        gen_params=params,
        layer_radii=list(layer_radii or [3, 2]),
        wrap=wrap,
        epoch_seed=seed,
    )
