"""The world's data model: hexes, features, bubbles, and history."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from .biomes import BiomeSet
from .hexmath import Grid, Hex
from .params import GenParams, RiftParams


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
    # A personal protective bubble (e.g. a settlement's ward). Bubbled features
    # stay in their hex through storms, even though the terrain around them
    # (the hex's biome) is reshuffled.
    bubble: bool = False
    # Players know roughly where it is (someone pointed it out on a map), even
    # if they haven't scouted the hex. They see a marker and its name.
    known: bool = False
    # Events that happen at this place (a location can hold several). They
    # travel with it: through storms, into the displaced pool, between worlds.
    events: list[Feature] = field(default_factory=list)
    # The table entry it was rolled from (e.g. "drowned-chapel"), if any.
    source: str = ""
    id: str = field(default_factory=new_id)

    def to_dict(self) -> dict:
        d = {"id": self.id, "kind": self.kind, "name": self.name, "public_text": self.public_text,
             "private_text": self.private_text, "revealed": self.revealed, "bubble": self.bubble,
             "known": self.known}
        if self.source:
            d["source"] = self.source
        if self.events:
            d["events"] = [e.to_dict() for e in self.events]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Feature:
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__ and k != "events"}
        return cls(**known, events=[cls.from_dict(e) for e in d.get("events", [])])

    def walk(self):
        """This feature, then the events attached to it."""
        yield self
        yield from self.events


@dataclass
class Party:
    """A party token on the map. The GM moves it; players can see it.
    Storms leave it where it is."""

    name: str
    hex: Hex
    color: str = "#e8463c"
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
    """A protective bubble area: a GM-painted set of hexes (e.g. a big city's territory).

    Features inside always survive storms. With `freeze_terrain` on, the hexes'
    terrain (biome) is frozen too; with it off, the terrain still reshuffles
    around the protected features.
    """

    name: str
    hexes: set[Hex] = field(default_factory=set)
    freeze_terrain: bool = True
    id: str = field(default_factory=new_id)


@dataclass
class RegionInfo:
    """GM-authored info attached to a region or continent (a layer-above-play hex)."""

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
    # How the rift was generated (kept so the world builder can start from it).
    rift_params: RiftParams = field(default_factory=RiftParams)
    # Cluster radius of each layer above the play layer: [regions, continents].
    layer_radii: list[int] = field(default_factory=lambda: [3, 2])
    # Wrap east-west like a globe.
    wrap: bool = False
    play_scale_miles: float = 6.0
    epoch: int = 0
    epoch_seed: int = 0
    bubbles: dict[str, Bubble] = field(default_factory=dict)
    # Names/notes for layer cells, keyed by (level, hex). Level 1 = region, 2 = continent.
    regions: dict[tuple[int, Hex], RegionInfo] = field(default_factory=dict)
    displaced: list[DisplacedFeature] = field(default_factory=list)
    history: list[EpochRecord] = field(default_factory=list)
    parties: dict[str, Party] = field(default_factory=dict)
    # Bumped whenever terrain changes outside a storm (e.g. the GM paints a
    # biome), so cached layer summaries know to rebuild. Not saved.
    terrain_version: int = field(default=0, compare=False)

    @property
    def grid(self) -> Grid:
        return Grid(self.width, self.height, self.wrap)

    @property
    def cluster_radius(self) -> int:
        return self.layer_radii[0]

    def protected_hexes(self) -> set[Hex]:
        """Hexes inside any bubble area (their features survive storms)."""
        protected: set[Hex] = set()
        for bubble in self.bubbles.values():
            protected |= bubble.hexes
        return protected & self.cells.keys()

    def frozen_hexes(self) -> set[Hex]:
        """Hexes whose terrain storms must not change."""
        frozen: set[Hex] = set()
        for bubble in self.bubbles.values():
            if bubble.freeze_terrain:
                frozen |= bubble.hexes
        return frozen & self.cells.keys()

    def is_protected(self, h: Hex) -> bool:
        return any(h in b.hexes for b in self.bubbles.values())

    def add_bubble(self, name: str, hexes: set[Hex], freeze_terrain: bool = True) -> Bubble:
        grid = self.grid
        bubble = Bubble(name=name, hexes={c for h in hexes if (c := grid.canon(h)) is not None},
                        freeze_terrain=freeze_terrain)
        self.bubbles[bubble.id] = bubble
        return bubble

    def add_feature(self, h: Hex, feature: Feature) -> Feature:
        self.cells[h].features.append(feature)
        return feature

    def place_displaced(self, index: int, h: Hex) -> Feature:
        """Move a feature from the displaced pool onto the map."""
        entry = self.displaced.pop(index)
        return self.add_feature(h, entry.feature)

    def find_feature(self, fid: str) -> tuple[Hex, Feature, Feature | None] | None:
        """Find a feature or attached event by id: (hex, feature, the location it's attached to)."""
        for h, cell in self.cells.items():
            for f in cell.features:
                if f.id == fid:
                    return h, f, None
                for e in f.events:
                    if e.id == fid:
                        return h, e, f
        return None

    def used_sources(self) -> set[str]:
        """Table entries already on the map or in the displaced pool."""
        used = set()
        for f in [f for c in self.cells.values() for f in c.features] + [d.feature for d in self.displaced]:
            used.update(x.source for x in f.walk() if x.source)
        return used

    def biome_map(self) -> dict[Hex, str]:
        return {h: c.biome for h, c in self.cells.items()}
