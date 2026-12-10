import pytest

from hexgen.hexmath import Hex, hexes_within
from hexgen.layers import (
    ancestor,
    children_of,
    cluster_center,
    cluster_size,
    layer_center,
    layer_geometry,
    layer_members,
    parent_of,
    summarize,
)


@pytest.mark.parametrize("k", [1, 2, 3, 4])
def test_children_map_back_to_parent(k):
    for parent in hexes_within(Hex(0, 0), 2):
        kids = children_of(parent, k)
        assert len(kids) == cluster_size(k)
        assert all(parent_of(h, k) == parent for h in kids)


@pytest.mark.parametrize("k", [1, 2, 3])
def test_clusters_tile_the_plane(k):
    # Every hex in a big area belongs to exactly one cluster, and each cluster
    # fully inside the area has the right size.
    area = list(hexes_within(Hex(0, 0), 15))
    groups: dict[Hex, list[Hex]] = {}
    for h in area:
        groups.setdefault(parent_of(h, k), []).append(h)
    for parent, members in groups.items():
        if Hex(0, 0).distance(cluster_center(parent, k)) <= 15 - k:
            assert len(members) == cluster_size(k)


def test_neighbouring_parents_are_adjacent_clusters():
    k = 3
    center = cluster_center(Hex(0, 0), k)
    for n in Hex(0, 0).neighbors():
        assert center.distance(cluster_center(n, k)) == 2 * k + 1


def test_radius_zero_is_identity():
    assert parent_of(Hex(5, -2), 0) == Hex(5, -2)


def test_summarize():
    k = 1
    kids = children_of(Hex(0, 0), k)
    biomes = {h: ("forest" if i < 5 else "rift") for i, h in enumerate(kids)}
    summary = summarize(biomes, k, skip=["rift"])[Hex(0, 0)]
    assert summary.dominant == "forest"
    assert summary.total == 5


def test_multi_level_layers():
    radii = [3, 2]
    for p in hexes_within(Hex(0, 0), 2):
        members = layer_members(p, radii, 2)
        assert len(members) == cluster_size(3) * cluster_size(2)
        assert all(ancestor(h, radii, 2) == p for h in members)
        assert ancestor(layer_center(p, radii, 2), radii, 2) == p


def test_layer_geometry_matches_level_one():
    from hexgen.layers import parent_geometry

    assert layer_geometry([3, 2], 1, 10) == pytest.approx(parent_geometry(3, 10))
    big, _ = layer_geometry([3, 2], 2, 10)
    assert big > parent_geometry(3, 10)[0] * 4
