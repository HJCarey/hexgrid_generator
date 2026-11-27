"""The world's data model: hexes, features, bubbles, and history."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from .biomes import BiomeSet
from .hexmath import Hex
from .params import GenParams


def new_id() -> str:
    return uuid.uuid4().hex[:10]


class Reveal(StrEnum):
    """How much of a hex the players can see."""

    HIDDEN = "hidden"  # nothing
    BIOME = "biome"  # terrain type only (seen from a distance)
    FULL = "full"  # scouted: public notes and revealed features too


@dataclass
class Feature:
    """Something inside a hex: a ruin, lair, settlement, wandering group, event..."""

    kind: str
    name: str
    public_text: str = ""
    private_text: str = ""
    revealed: bool = False
    id: str = field(default_factory=new_id)


@dataclass
class HexCell:
    biome: str
    features: list[Feature] = field(default_factory=list)
    public_notes: str = ""
    private_notes: str = ""
    reveal: Reveal = Reveal.HIDDEN


@dataclass
class Bubble:
    """A protective bubble: a GM-painted set of hexes that storms leave alone."""

    name: str
    hexes: set[Hex] = field(default_factory=set)
    id: str = field(default_factory=new_id)


@dataclass
class RegionInfo:
    """GM-authored info attached to a world-layer (super-hex) cell."""

    name: str = ""
    public_notes: str = ""
    private_notes: str = ""


@dataclass
class DisplacedFeature:
    """A feature carried away by a storm. The GM can place it back on the map."""

    feature: Feature
    from_hex: Hex
    epoch: int


@dataclass
class EpochRecord:
    """A snapshot of the play layer's biomes before a storm replaced it."""

    epoch: int
    seed: int
    biomes: dict[Hex, str]


@dataclass
class World:
    width: int
    height: int
    biomes: BiomeSet
    cells: dict[Hex, HexCell]
    rift: set[Hex] = field(default_factory=set)
    gen_params: GenParams = field(default_factory=GenParams)
    cluster_radius: int = 3
    play_scale_miles: float = 6.0
    epoch: int = 0
    epoch_seed: int = 0
    bubbles: dict[str, Bubble] = field(default_factory=dict)
    regions: dict[Hex, RegionInfo] = field(default_factory=dict)
    displaced: list[DisplacedFeature] = field(default_factory=list)
    history: list[EpochRecord] = field(default_factory=list)

    def protected_hexes(self) -> set[Hex]:
        protected: set[Hex] = set()
        for bubble in self.bubbles.values():
            protected |= bubble.hexes
        return protected & self.cells.keys()

    def is_protected(self, h: Hex) -> bool:
        return any(h in b.hexes for b in self.bubbles.values())

    def add_bubble(self, name: str, hexes: set[Hex]) -> Bubble:
        bubble = Bubble(name=name, hexes={h for h in hexes if h in self.cells})
        self.bubbles[bubble.id] = bubble
        return bubble

    def add_feature(self, h: Hex, feature: Feature) -> Feature:
        self.cells[h].features.append(feature)
        return feature

    def place_displaced(self, index: int, h: Hex) -> Feature:
        """Move a feature from the displaced pool onto the map."""
        entry = self.displaced.pop(index)
        return self.add_feature(h, entry.feature)

    def biome_map(self) -> dict[Hex, str]:
        return {h: c.biome for h, c in self.cells.items()}
