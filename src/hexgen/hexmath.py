"""Hex grid math using axial coordinates (q, r) and pointy-top hexes.

Reference: https://www.redblobgames.com/grids/hexagons/
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass

SQRT3 = math.sqrt(3)


@dataclass(frozen=True, slots=True, order=True)
class Hex:
    """A hex in axial coordinates. The third cube coordinate is s = -q - r."""

    q: int
    r: int

    @property
    def s(self) -> int:
        return -self.q - self.r

    def __add__(self, other: Hex) -> Hex:
        return Hex(self.q + other.q, self.r + other.r)

    def __sub__(self, other: Hex) -> Hex:
        return Hex(self.q - other.q, self.r - other.r)

    def __mul__(self, k: int) -> Hex:
        return Hex(self.q * k, self.r * k)

    def length(self) -> int:
        """Distance from the origin, in hex steps."""
        return max(abs(self.q), abs(self.r), abs(self.s))

    def distance(self, other: Hex) -> int:
        return (self - other).length()

    def neighbor(self, direction: int) -> Hex:
        return self + DIRECTIONS[direction % 6]

    def neighbors(self) -> list[Hex]:
        return [self + d for d in DIRECTIONS]

    def key(self) -> str:
        """Stable string form, used as a JSON key: "q,r"."""
        return f"{self.q},{self.r}"

    @classmethod
    def parse(cls, text: str) -> Hex:
        q, r = (int(part) for part in text.split(","))
        return cls(q, r)


# Neighbour directions, counter-clockwise starting from east.
DIRECTIONS: tuple[Hex, ...] = (
    Hex(1, 0),
    Hex(1, -1),
    Hex(0, -1),
    Hex(-1, 0),
    Hex(-1, 1),
    Hex(0, 1),
)


def hexes_within(center: Hex, radius: int) -> Iterator[Hex]:
    """All hexes at distance <= radius from center (a filled hexagon)."""
    for dq in range(-radius, radius + 1):
        for dr in range(max(-radius, -dq - radius), min(radius, -dq + radius) + 1):
            yield Hex(center.q + dq, center.r + dr)


def ring(center: Hex, radius: int) -> Iterator[Hex]:
    """Hexes at exactly `radius` from center."""
    if radius == 0:
        yield center
        return
    h = center + DIRECTIONS[4] * radius
    for direction in range(6):
        for _ in range(radius):
            yield h
            h = h.neighbor(direction)


# --- Rectangular maps -------------------------------------------------------
# Rectangular maps use "odd-r" offset coordinates (odd rows shoved right).


def offset_to_axial(col: int, row: int) -> Hex:
    return Hex(col - (row - (row & 1)) // 2, row)


def axial_to_offset(h: Hex) -> tuple[int, int]:
    return h.q + (h.r - (h.r & 1)) // 2, h.r


def rectangle(width: int, height: int) -> list[Hex]:
    """All hexes of a width x height rectangular map, row by row."""
    return [offset_to_axial(col, row) for row in range(height) for col in range(width)]


# --- Pixel conversion (pointy-top) -----------------------------------------


def to_pixel(h: Hex, size: float) -> tuple[float, float]:
    """Center of a hex in pixels; `size` is the hex's corner radius."""
    x = size * (SQRT3 * h.q + SQRT3 / 2 * h.r)
    y = size * 1.5 * h.r
    return x, y


def from_pixel(x: float, y: float, size: float) -> Hex:
    """The hex containing pixel (x, y)."""
    q = (SQRT3 / 3 * x - y / 3) / size
    r = (2 / 3 * y) / size
    return hex_round(q, r)


def hex_round(q: float, r: float) -> Hex:
    s = -q - r
    rq, rr, rs = round(q), round(r), round(s)
    dq, dr, ds = abs(rq - q), abs(rr - r), abs(rs - s)
    if dq > dr and dq > ds:
        rq = -rr - rs
    elif dr > ds:
        rr = -rq - rs
    return Hex(int(rq), int(rr))


def corners(cx: float, cy: float, size: float, rotation: float = 0.0) -> list[tuple[float, float]]:
    """The six corners of a pointy-top hex, optionally rotated (radians)."""
    pts = []
    for i in range(6):
        angle = math.radians(60 * i - 30) + rotation
        pts.append((cx + size * math.cos(angle), cy + size * math.sin(angle)))
    return pts
