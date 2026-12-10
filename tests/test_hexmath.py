import pytest

from hexgen.hexmath import (
    Hex,
    axial_to_offset,
    from_pixel,
    hexes_within,
    offset_to_axial,
    rectangle,
    ring,
    to_pixel,
)


def test_neighbors_are_distance_one():
    h = Hex(3, -2)
    assert len(set(h.neighbors())) == 6
    assert all(h.distance(n) == 1 for n in h.neighbors())


def test_distance():
    assert Hex(0, 0).distance(Hex(3, -1)) == 3
    assert Hex(-2, 4).distance(Hex(1, 1)) == 3


@pytest.mark.parametrize("radius", [0, 1, 2, 5])
def test_hexes_within_count(radius):
    hexes = list(hexes_within(Hex(2, 2), radius))
    assert len(hexes) == 3 * radius * radius + 3 * radius + 1
    assert all(Hex(2, 2).distance(h) <= radius for h in hexes)


def test_ring():
    assert list(ring(Hex(0, 0), 0)) == [Hex(0, 0)]
    r3 = list(ring(Hex(1, 1), 3))
    assert len(r3) == 18
    assert all(Hex(1, 1).distance(h) == 3 for h in r3)


def test_offset_round_trip():
    for col in range(-5, 6):
        for row in range(-5, 6):
            assert axial_to_offset(offset_to_axial(col, row)) == (col, row)


def test_rectangle_size():
    assert len(set(rectangle(10, 7))) == 70


def test_pixel_round_trip():
    for h in hexes_within(Hex(0, 0), 4):
        x, y = to_pixel(h, 12.0)
        assert from_pixel(x, y, 12.0) == h
        assert from_pixel(x + 4, y - 3, 12.0) == h


def test_parse_and_key():
    assert Hex.parse("4,-7") == Hex(4, -7)
    assert Hex(4, -7).key() == "4,-7"
