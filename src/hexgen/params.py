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
