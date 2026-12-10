import json

from hexgen.biomes import BiomeSet
from hexgen.cli import main
from hexgen.generate import create_world
from hexgen.hexmath import Hex, offset_to_axial
from hexgen.model import Feature, RegionInfo, Reveal
from hexgen.serialize import load_world
from hexgen.transfer import CarryOptions, export_content, import_content


def make(width, height, seed):
    return create_world(width, height, BiomeSet.load(), seed=seed, rift=False)


def test_content_moves_to_a_new_world():
    old = make(40, 30, 1)
    city = offset_to_axial(5, 5)
    edge = offset_to_axial(38, 28)
    old.add_feature(city, Feature(kind="settlement", name="Aurelia", bubble=True, revealed=True, known=True))
    old.add_feature(edge, Feature(kind="ruin", name="Far Ruin", revealed=True))
    old.cells[city].public_notes = "Walls of white stone"
    old.cells[city].reveal = Reveal.FULL
    old.add_bubble("Aurelia lands", {city, city + Hex(1, 0)}, freeze_terrain=False)
    old.regions[(1, Hex(0, 0))] = RegionInfo(name="The March")
    content = json.loads(json.dumps(export_content(old)))  # survives a round trip through a file

    new = make(30, 20, 2)  # smaller: the edge ruin's hex doesn't exist here
    report = import_content(new, content)
    assert report.features == 1 and report.to_displaced == 1 and report.bubbles == 1 and report.names == 1
    assert [f.name for f in new.cells[city].features] == ["Aurelia"]
    assert new.cells[city].features[0].known and new.cells[city].reveal == Reveal.FULL
    assert new.cells[city].public_notes == "Walls of white stone"
    assert [d.feature.name for d in new.displaced] == ["Far Ruin"]
    assert not new.displaced[0].feature.revealed
    bubble = next(iter(new.bubbles.values()))
    assert bubble.name == "Aurelia lands" and bubble.freeze_terrain is False and len(bubble.hexes) == 2
    assert new.regions[(1, Hex(0, 0))].name == "The March"

    # Importing again doesn't duplicate anything.
    again = import_content(new, content)
    assert again.features == 0 and again.bubbles == 0 and again.skipped >= 2
    assert len(new.cells[city].features) == 1 and len(new.displaced) == 1


def test_fresh_import_hides_everything_and_options_filter():
    old = make(20, 15, 3)
    h = offset_to_axial(3, 3)
    old.add_feature(h, Feature(kind="lair", name="Den", revealed=True, known=True))
    old.cells[h].reveal = Reveal.FULL
    old.add_bubble("B", {h})
    new = make(20, 15, 4)
    import_content(new, export_content(old), CarryOptions(player_knowledge=False, bubbles=False))
    f = new.cells[h].features[0]
    assert not f.revealed and not f.known and new.cells[h].reveal == Reveal.HIDDEN
    assert not new.bubbles


def test_names_skipped_when_layers_differ():
    old = make(20, 15, 5)
    old.regions[(1, Hex(0, 0))] = RegionInfo(name="X")
    new = create_world(20, 15, BiomeSet.load(), seed=6, rift=False, layer_radii=[2, 2])
    report = import_content(new, export_content(old))
    assert report.names == 0 and report.notes


def test_cli_export_import(tmp_path, capsys):
    a, b, content = tmp_path / "a.json", tmp_path / "b.json", tmp_path / "content.json"
    main(["generate", "--width", "24", "--height", "16", "--seed", "1", "--no-rift", "-o", str(a)])
    main(["generate", "--width", "24", "--height", "16", "--seed", "2", "--no-rift", "-o", str(b)])
    main(["feature", str(a), "--at", "3,3", "--kind", "ruin", "--name", "Spire"])
    main(["export", str(a), "-o", str(content)])
    main(["import", str(b), str(content)])
    assert [f.name for f in load_world(b).cells[Hex(3, 3)].features] == ["Spire"]
    assert "placed 1 features" in capsys.readouterr().out
