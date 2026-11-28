"""Tunable settings for biome generation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any


@dataclass
class GenParams:
    # Average number of hexes in one biome region.
    region_size: float = 40.0
    # How much region sizes differ. 0 = all about the same size.
    size_variance: float = 0.5
    # Border shape. 0 = round, compact regions; 1 = ragged, fingery borders.
    raggedness: float = 0.5
    # How strongly neighbouring regions follow the biome affinity table.
    # 0 = ignore affinities entirely (pure chaos); higher = more "realistic".
    affinity_strength: float = 2.0
    # Chance per hex of a small out-of-place patch inside a region.
    speckle: float = 0.02
    # Per-biome weight overrides, e.g. {"ocean": 0} to disable oceans.
    weight_overrides: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GenParams:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class RiftParams:
    """Shape of the astral rift. It runs from the top (north) edge of the map to
    the bottom (south) edge, splitting the world into east and west."""

    enabled: bool = True
    # Lean from straight down, in degrees. Positive slants south-east (the
    # bottom end is further east than the top); negative slants south-west.
    angle: float = 20.0
    # Where it crosses the middle of the map, as a fraction of the width (0-1).
    position: float = 0.5
    # Width in hexes; it swells and narrows between these along its length.
    width_min: float = 7.0
    width_max: float = 10.0
    # How much the centre line meanders, in hexes.
    wobble: float = 3.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RiftParams:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})
