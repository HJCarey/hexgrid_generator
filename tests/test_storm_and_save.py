import pytest

from hexgen.biomes import BiomeSet
from hexgen.cli import main
from hexgen.generate import create_world
from hexgen.hexmath import Hex, hexes_within
from hexgen.model import Feature, RegionInfo, Reveal
from hexgen.render import render_play, render_world
from hexgen.serialize import load_world, save_world, world_from_dict, world_to_dict
from hexgen.storm import run_storm


@pytest.fixture
def world():
    return create_world(30, 20, BiomeSet.load(), seed=42)


def _land(world, h):
    return h in world.cells and h not in world.rift


def test_storm_keeps_protected_and_rift(world):
    center = next(h for h in sorted(world.cells) if _land(world, h) and h.r == 3)
    bubble = world.add_bubble("Haven", set(hexes_within(center, 2)))
    before = world.biome_map()
    report = run_storm(world, seed=1)

    assert report.epoch == 1 and world.epoch == 1
    for h in bubble.hexes | world.rift:
        assert world.cells[h].biome == before[h]
    changed = sum(1 for h, b in world.biome_map().items() if b != before[h])
    free = len(world.cells) - len(bubble.hexes | world.rift)
    assert changed > free // 3
    assert world.history[0].biomes == before


def test_storm_displaces_features_and_hides_hexes(world):
    inside, outside = sorted(h for h in world.cells if _land(world, h))[:2]
    world.add_bubble("Haven", {inside})
    world.add_feature(inside, Feature(kind="settlement", name="Haven"))
    world.add_feature(outside, Feature(kind="ruin", name="Spire", revealed=True, known=True))
    world.cells[inside].reveal = Reveal.FULL
    world.cells[outside].reveal = Reveal.FULL

    run_storm(world, seed=2)

    assert [f.name for f in world.cells[inside].features] == ["Haven"]
    assert world.cells[inside].reveal == Reveal.FULL
    assert world.cells[outside].features == []
    assert world.cells[outside].reveal == Reveal.HIDDEN
    assert len(world.displaced) == 1
    entry = world.displaced[0]
    assert entry.feature.name == "Spire" and entry.from_hex == outside and not entry.feature.revealed
    assert not entry.feature.known

    world.place_displaced(0, inside)
    assert world.displaced == []
    assert "Spire" in [f.name for f in world.cells[inside].features]


def test_bubbled_feature_stays_but_terrain_changes(world):
    h = next(h for h in sorted(world.cells) if _land(world, h))
    world.add_feature(h, Feature(kind="settlement", name="Haven", bubble=True, revealed=True))
    world.add_feature(h, Feature(kind="lair", name="Den"))
    world.cells[h].reveal = Reveal.FULL
    world.cells[h].public_notes = "A walled town"
    before = world.biome_map()
    report = run_storm(world, seed=6)
    cell = world.cells[h]
    assert [f.name for f in cell.features] == ["Haven"]
    assert cell.features[0].revealed and cell.reveal == Reveal.FULL
    assert cell.public_notes == "A walled town"
    assert report.anchored == 1 and [d.feature.name for d in world.displaced] == ["Den"]
    assert sum(b != before[x] for x, b in world.biome_map().items()) > 0


def test_bubble_area_without_freeze_keeps_features_not_terrain(world):
    land = [h for h in sorted(world.cells) if _land(world, h)]
    area = set(land[:12])
    world.add_bubble("Ward", area, freeze_terrain=False)
    world.add_feature(land[0], Feature(kind="ruin", name="Inside"))
    before = world.biome_map()
    report = run_storm(world, seed=12)
    assert [f.name for f in world.cells[land[0]].features] == ["Inside"]
    assert any(world.cells[h].biome != before[h] for h in area)  # terrain still shuffled
    assert report.protected == 0 and report.displaced == 0


def test_old_save_files_upgrade(world):
    data = world_to_dict(world)
    data["format_version"] = 1
    data["cluster_radius"] = data.pop("layer_radii")[0]
    data.pop("wrap")
    data["regions"] = {"0,0": {"name": "Old Region", "public_notes": "", "private_notes": ""}}
    for cell in data["cells"].values():
        for f in cell["features"]:
            f.pop("bubble")
    loaded = world_from_dict(data)
    assert loaded.layer_radii == [3, 2] and loaded.wrap is False
    assert loaded.regions[(1, Hex(0, 0))].name == "Old Region"


def test_save_load_round_trip(world, tmp_path):
    h = next(iter(world.cells))
    world.add_bubble("Haven", {h})
    world.add_feature(h, Feature(kind="lair", name="Den", private_text="owlbear", bubble=True))
    world.regions[(2, Hex(1, -1))] = RegionInfo(name="Aldmere")
    world.cells[h].reveal = Reveal.BIOME
    run_storm(world, seed=3)

    path = tmp_path / "w.json"
    save_world(world, path)
    loaded = load_world(path)
    assert world_to_dict(loaded) == world_to_dict(world)
    assert loaded.cells[h].features[0].private_text == "owlbear"
    assert world_to_dict(world_from_dict(world_to_dict(world))) == world_to_dict(world)


def test_render_smoke(world):
    world.cells[Hex(0, 0)].reveal = Reveal.BIOME
    assert render_play(world, size=6).size[0] > 0
    assert render_play(world, size=6, view="player").size[0] > 0
    assert render_world(world, size=6).size[0] > 0
    assert render_world(world, size=6, level=2).size[0] > 0


def test_cli_end_to_end(tmp_path, capsys):
    w = tmp_path / "w.json"
    main(["generate", "--width", "20", "--height", "12", "--seed", "1", "-o", str(w),
          "--rift-position", "0.9", "--rift-width", "2,3", "--rift-angle", "-10",
          "--png", str(tmp_path / "p.png"), "--world-png", str(tmp_path / "wl.png"),
          "--continent-png", str(tmp_path / "cl.png")])
    main(["bubble", str(w), "--name", "Haven", "--center", "5,2", "--radius", "1"])
    main(["feature", str(w), "--at", "10,0", "--kind", "ruin", "--name", "Spire", "--bubble"])
    main(["reveal", str(w), "--center", "5,2", "--radius", "3", "--level", "biome"])
    main(["storm", str(w), "--seed", "4", "--player-png", str(tmp_path / "pl.png")])
    main(["sweep", "--width", "12", "--height", "8", "--count", "2", "--seed", "1",
          "--png", str(tmp_path / "s.png")])
    main(["info", str(w)])
    out = capsys.readouterr().out
    assert "bubble 'Haven'" in out
    assert "1 anchored by bubbles" in out
    for name in ["p.png", "wl.png", "cl.png", "pl.png", "s.png"]:
        assert (tmp_path / name).exists()


def test_old_rift_name_becomes_void_rift(world):
    data = world_to_dict(world)
    data["biomes"]["biomes"][data["biomes"]["rift"]]["name"] = "Astral Rift"
    loaded = world_from_dict(data)
    assert loaded.biomes.biomes[loaded.biomes.rift].name == "Void Rift"


LEGACY_SET = {
    "rift": "rift",
    "biomes": {b: {"name": b.title(), "color": "#123456", "weight": 0 if b == "rift" else 1}
               for b in ["grassland", "forest", "hills", "mountains", "desert", "tundra", "taiga",
                         "jungle", "swamp", "ocean", "rift"]},
}


def test_old_ten_biome_saves_become_six(world):
    data = world_to_dict(world)
    data["format_version"] = 2
    data["biomes"] = LEGACY_SET
    keys = sorted(data["cells"])
    old = ["grassland", "hills", "taiga", "jungle", "swamp", "tundra", "ocean"]
    for k, b in zip(keys, old):
        data["cells"][k]["biome"] = b
    data["history"] = [{"epoch": 0, "seed": 1, "biomes": {keys[0]: "tundra"}}]
    data["gen_params"]["weight_overrides"] = {"ocean": 0, "taiga": 2}

    loaded = world_from_dict(data)
    assert set(loaded.biomes.biomes) == {"forest", "plains", "mountains", "desert", "water", "snow", "rift"}
    got = [loaded.cells[Hex.parse(k)].biome for k in keys[:len(old)]]
    assert got == ["plains", "plains", "forest", "forest", "forest", "snow", "water"]
    assert loaded.history[0].biomes[Hex.parse(keys[0])] == "snow"
    assert loaded.gen_params.weight_overrides == {"water": 0, "forest": 2}
    assert {c.biome for c in loaded.cells.values()} <= set(loaded.biomes.biomes)
    run_storm(loaded, seed=3)  # and storms still work


def test_custom_biome_sets_are_not_migrated(world):
    data = world_to_dict(world)
    data["format_version"] = 2
    loaded = world_from_dict(data)
    assert loaded.biomes.to_dict() == world.biomes.to_dict()
