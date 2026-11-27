"""Biome definitions, loaded from TOML so they can change without code edits."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class BiomeDef:
    id: str
    name: str
    color: str  # "#rrggbb"
    weight: float

    @property
    def rgb(self) -> tuple[int, int, int]:
        c = self.color.lstrip("#")
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


@dataclass
class BiomeSet:
    biomes: dict[str, BiomeDef]
    affinities: dict[frozenset[str], float] = field(default_factory=dict)
    default_affinity: float = 0.3
    same_affinity: float = 0.4
    rift: str = "rift"

    def __post_init__(self) -> None:
        if self.rift not in self.biomes:
            raise ValueError(f"rift biome {self.rift!r} is not defined")
        for pair in self.affinities:
            for b in pair:
                if b not in self.biomes:
                    raise ValueError(f"affinity refers to unknown biome {b!r}")

    def affinity(self, a: str, b: str) -> float:
        if a == b:
            return self.same_affinity
        return self.affinities.get(frozenset((a, b)), self.default_affinity)

    def generated(self) -> list[str]:
        """Biomes that random generation can place, in a stable order."""
        return [b.id for b in self.biomes.values() if b.weight > 0 and b.id != self.rift]

    def __getitem__(self, biome_id: str) -> BiomeDef:
        return self.biomes[biome_id]

    # --- loading / saving ---------------------------------------------------

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BiomeSet:
        biomes = {
            bid: BiomeDef(
                id=bid,
                name=spec.get("name", bid.title()),
                color=spec["color"],
                weight=float(spec.get("weight", 1.0)),
            )
            for bid, spec in data["biomes"].items()
        }
        affinities = {}
        for pair, value in data.get("affinity", {}).items():
            a, b = (part.strip() for part in pair.split("/"))
            affinities[frozenset((a, b))] = float(value)
        return cls(
            biomes=biomes,
            affinities=affinities,
            default_affinity=float(data.get("default_affinity", 0.3)),
            same_affinity=float(data.get("same_affinity", 0.4)),
            rift=data.get("rift", "rift"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "default_affinity": self.default_affinity,
            "same_affinity": self.same_affinity,
            "rift": self.rift,
            "biomes": {
                b.id: {"name": b.name, "color": b.color, "weight": b.weight}
                for b in self.biomes.values()
            },
            "affinity": {"/".join(sorted(pair)): v for pair, v in self.affinities.items()},
        }

    @classmethod
    def load(cls, path: str | Path | None = None) -> BiomeSet:
        """Load a biome TOML file, or the built-in default set."""
        if path is None:
            text = resources.files("hexgen.data").joinpath("biomes.toml").read_text("utf-8")
        else:
            text = Path(path).read_text("utf-8")
        return cls.from_dict(tomllib.loads(text))
