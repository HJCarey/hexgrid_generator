"""Coarser map layers built by grouping play-layer hexes into "super-hexes".

A super-hex of radius k is every hex within distance k of a center hex, which
is 3k^2 + 3k + 1 hexes (k=1: 7, k=2: 19, k=3: 37, k=4: 61). These clusters
tile the plane exactly. Their centers form a coarser hex lattice, so each
cluster can be addressed as a hex (the "parent") in its own axial
coordinates. The parent layer is rotated slightly relative to the play layer;
that only matters when drawing it.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from .hexmath import Hex, hexes_within, to_pixel


def cluster_size(k: int) -> int:
    return 3 * k * k + 3 * k + 1


def _basis(k: int) -> tuple[Hex, Hex]:
    # Centers of the clusters next to the one at the origin. They map to the
    # parent-layer directions (1, 0) and (0, 1).
    return Hex(2 * k + 1, -k), Hex(k, k + 1)


def cluster_center(parent: Hex, k: int) -> Hex:
    """The play-layer hex at the center of a parent hex's cluster."""
    a, b = _basis(k)
    return a * parent.q + b * parent.r


def parent_of(h: Hex, k: int) -> Hex:
    """The parent-layer hex whose cluster contains play-layer hex h."""
    if k <= 0:
        return h
    a, b = _basis(k)
    det = cluster_size(k)
    # Solve h = u*a + v*b for fractional (u, v), then check nearby lattice points.
    u = (h.q * b.r - h.r * b.q) / det
    v = (a.q * h.r - a.r * h.q) / det
    u0, v0 = math.floor(u), math.floor(v)
    for du in (0, 1, -1, 2):
        for dv in (0, 1, -1, 2):
            p = Hex(u0 + du, v0 + dv)
            if h.distance(cluster_center(p, k)) <= k:
                return p
    raise AssertionError(f"no cluster found for {h} at radius {k}")  # pragma: no cover


def children_of(parent: Hex, k: int) -> list[Hex]:
    return list(hexes_within(cluster_center(parent, k), k))


def parent_geometry(k: int, size: float) -> tuple[float, float]:
    """(corner radius, rotation in radians) for drawing parent hexes at play scale."""
    a, _ = _basis(k)
    ax, ay = to_pixel(a, size)
    spacing = math.hypot(ax, ay)
    return spacing / math.sqrt(3), math.atan2(ay, ax)


@dataclass
class RegionSummary:
    """What a world-layer hex contains."""

    parent: Hex
    counts: Counter[str]

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    @property
    def dominant(self) -> str:
        return self.counts.most_common(1)[0][0]

    def fractions(self) -> list[tuple[str, float]]:
        total = self.total
        return [(b, n / total) for b, n in self.counts.most_common()]


# --- multi-level stacks --------------------------------------------------------
# A world has a list of radii, one per layer above the play layer, e.g. [3, 2]:
# level 0 = play hexes, level 1 = regions (radius-3 clusters of play hexes),
# level 2 = continents (radius-2 clusters of regions).

LEVEL_NAMES = ["play", "region", "continent"]


def level_name(level: int) -> str:
    return LEVEL_NAMES[level] if level < len(LEVEL_NAMES) else f"layer {level}"


def ancestor(h: Hex, radii: Sequence[int], level: int) -> Hex:
    """The level-`level` hex containing play hex h."""
    for k in radii[:level]:
        h = parent_of(h, k)
    return h


def layer_center(p: Hex, radii: Sequence[int], level: int) -> Hex:
    """The play hex at the center of level-`level` hex p."""
    for k in reversed(radii[:level]):
        p = cluster_center(p, k)
    return p


def layer_members(p: Hex, radii: Sequence[int], level: int) -> list[Hex]:
    """All play hexes inside level-`level` hex p."""
    cells = [p]
    for k in reversed(radii[:level]):
        cells = [c for parent in cells for c in children_of(parent, k)]
    return cells


def layer_geometry(radii: Sequence[int], level: int, size: float) -> tuple[float, float]:
    """(corner radius, rotation) for drawing level-`level` hexes at play scale."""
    a = layer_center(Hex(1, 0), radii, level)
    o = layer_center(Hex(0, 0), radii, level)
    ax, ay = to_pixel(a - o, size)
    return math.hypot(ax, ay) / math.sqrt(3), math.atan2(ay, ax)


def summarize(biomes: Mapping[Hex, str], k: int, skip: Iterable[str] = ()) -> dict[Hex, RegionSummary]:
    """Group play-layer biomes into their radius-k parent hexes."""
    return summarize_layer(biomes, [k], 1, skip)


def summarize_layer(
    biomes: Mapping[Hex, str], radii: Sequence[int], level: int, skip: Iterable[str] = ()
) -> dict[Hex, RegionSummary]:
    """Group play-layer biomes into their level-`level` hexes.

    Biomes in `skip` (e.g. the rift) are left out of the counts, unless a
    cell contains nothing else.
    """
    skip = set(skip)
    groups: dict[Hex, Counter[str]] = {}
    skipped: dict[Hex, Counter[str]] = {}
    for h, biome in biomes.items():
        target = skipped if biome in skip else groups
        target.setdefault(ancestor(h, radii, level), Counter())[biome] += 1
    for parent, counts in skipped.items():
        groups.setdefault(parent, counts)
    return {p: RegionSummary(p, c) for p, c in groups.items()}
