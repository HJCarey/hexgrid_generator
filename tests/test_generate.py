import random

import pytest

from hexgen.biomes import BiomeSet
from hexgen.generate import create_world, generate_rift, grow_regions
from hexgen.hexmath import Grid, axial_to_offset, offset_to_axial, rectangle
from hexgen.params import GenParams, RiftParams


@pytest.fixture(scope="module")
def biomes():
    return BiomeSet.load()


def test_default_biomes_load(biomes):
    assert "forest" in biomes.generated()
    assert biomes.rift not in biomes.generated()
    assert biomes.affinity("forest", "grassland") == biomes.affinity("grassland", "forest")


def test_same_seed_same_world(biomes):
    a = create_world(30, 20, biomes, seed=123)
    b = create_world(30, 20, biomes, seed=123)
    c = create_world(30, 20, biomes, seed=124)
    assert a.biome_map() == b.biome_map()
    assert a.biome_map() != c.biome_map()


def test_every_hex_gets_a_valid_biome(biomes):
    world = create_world(40, 25, biomes, seed=5)
    assert len(world.cells) == 40 * 25
    assert all(c.biome in biomes.biomes for c in world.cells.values())
    assert all(world.cells[h].biome == biomes.rift for h in world.rift)


def test_regions_are_contiguous():
    free = set(rectangle(30, 20))
    owner = grow_regions(free, GenParams(region_size=30), random.Random(1))
    assert set(owner) == free
    for rid in set(owner.values()):
        members = {h for h, r in owner.items() if r == rid}
        start = next(iter(members))
        seen, stack = {start}, [start]
        while stack:
            for n in stack.pop().neighbors():
                if n in members and n not in seen:
                    seen.add(n)
                    stack.append(n)
        assert seen == members


def test_region_size_controls_region_count():
    free = set(rectangle(40, 30))
    small = grow_regions(free, GenParams(region_size=15), random.Random(2))
    big = grow_regions(free, GenParams(region_size=120), random.Random(2))
    assert len(set(small.values())) > len(set(big.values()))


def _rift_rows(rift):
    rows: dict[int, list[int]] = {}
    for h in rift:
        col, row = axial_to_offset(h)
        rows.setdefault(row, []).append(col)
    return rows


@pytest.mark.parametrize("wrap", [True, False])
def test_rift_runs_from_north_edge_to_south_edge(wrap):
    grid = Grid(80, 50, wrap)
    rift = generate_rift(grid, random.Random(3), RiftParams(angle=0, wobble=0))
    rows = _rift_rows(rift)
    assert set(rows) == set(range(50))  # touches every row, top to bottom
    # Straight down the middle, 7-10 wide (plus ragged edges).
    for cols in rows.values():
        assert 30 <= min(cols) and max(cols) <= 50
        assert 6 <= len(cols) <= 13
    # Contiguous band.
    start = next(iter(rift))
    seen, stack = {start}, [start]
    while stack:
        for n in grid.neighbors(stack.pop()):
            if n in rift and n not in seen:
                seen.add(n)
                stack.append(n)
    assert seen == rift


def test_rift_angle_and_position():
    grid = Grid(100, 60, wrap=False)
    rows = _rift_rows(generate_rift(grid, random.Random(1), RiftParams(angle=30, position=0.4, wobble=0)))
    top = sum(rows[0]) / len(rows[0])
    bottom = sum(rows[59]) / len(rows[59])
    middle = sum(rows[30]) / len(rows[30])
    assert bottom > top + 20  # slants south-east
    assert 35 <= middle <= 45  # crosses the middle near 40% of the width
    west = _rift_rows(generate_rift(grid, random.Random(1), RiftParams(angle=-30, wobble=0)))
    assert sum(west[59]) / len(west[59]) < sum(west[0]) / len(west[0])


def test_rift_splits_east_from_west(biomes):
    world = create_world(80, 50, biomes, seed=2, wrap=False)
    land = {h for h in world.cells if h not in world.rift}
    from hexgen.generate import _components

    assert len(_components(land)) >= 2


def test_rift_width_setting():
    grid = Grid(80, 50, wrap=True)
    wide = generate_rift(grid, random.Random(5), RiftParams(width_min=7, width_max=10))
    narrow = generate_rift(grid, random.Random(5), RiftParams(width_min=1, width_max=1))
    assert len(wide) > 5 * len(narrow)


def test_regions_grow_across_the_wrap_seam(biomes):
    grid = Grid(30, 20, wrap=True)
    owner = grow_regions(set(grid.hexes()), GenParams(region_size=30), random.Random(4), grid)
    west = {owner[offset_to_axial(0, row)] for row in range(20)}
    east = {owner[offset_to_axial(29, row)] for row in range(20)}
    assert west & east  # at least one region spans the seam


def test_weight_override_removes_biome(biomes):
    world = create_world(30, 20, biomes, GenParams(weight_overrides={"ocean": 0}, speckle=0.1), seed=9)
    assert "ocean" not in {c.biome for c in world.cells.values()}


def test_no_rift_option(biomes):
    world = create_world(20, 15, biomes, seed=1, rift=False)
    assert not world.rift
    assert biomes.rift not in {c.biome for c in world.cells.values()}
