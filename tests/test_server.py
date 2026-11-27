import pytest
from fastapi.testclient import TestClient

from hexgen.biomes import BiomeSet
from hexgen.generate import create_world
from hexgen.hexmath import Hex
from hexgen.model import Feature, Reveal
from hexgen.serialize import load_world, save_world
from hexgen.server import create_app


@pytest.fixture
def setup(tmp_path):
    world = create_world(24, 16, BiomeSet.load(), seed=11, wrap=False)
    land = [h for h in sorted(world.cells) if h not in world.rift]
    seen, hidden = land[0], land[1]
    world.cells[seen].reveal = Reveal.FULL
    world.cells[seen].public_notes = "a quiet meadow"
    world.cells[seen].private_notes = "the meadow is cursed"
    world.add_feature(seen, Feature(kind="ruin", name="Old Tower", private_text="lich inside", revealed=True))
    world.add_feature(seen, Feature(kind="lair", name="Secret Den"))
    world.add_feature(hidden, Feature(kind="lair", name="Hidden Lair"))
    path = tmp_path / "world.json"
    save_world(world, path)
    return TestClient(create_app(path)), path, seen, hidden


def test_pages_served(setup):
    client, *_ = setup
    assert "Hexgrid · GM" in client.get("/gm").text
    assert client.get("/play").status_code == 200
    assert client.get("/static/hexmap.js").status_code == 200


def test_player_world_hides_unrevealed(setup):
    client, _, seen, hidden = setup
    gm = client.get("/api/gm/world").json()
    play = client.get("/api/play/world").json()
    assert -1 not in gm["tiles"]
    assert play["tiles"].count(-1) == len(play["tiles"]) - 1
    assert play["layers"] is None and play["displaced"] is None
    assert [l["name"] for l in gm["layers"]] == ["region", "continent"]
    assert play["markers"] == [[seen.q, seen.r, 1, 0]]  # only the revealed feature


def test_player_hex_details_are_filtered(setup):
    client, _, seen, hidden = setup
    h = client.get(f"/api/play/hex/{seen.q}/{seen.r}").json()
    assert h["public_notes"] == "a quiet meadow"
    assert [f["name"] for f in h["features"]] == ["Old Tower"]
    text = client.get(f"/api/play/hex/{seen.q}/{seen.r}").text
    assert "cursed" not in text and "lich" not in text and "Secret Den" not in text

    hid = client.get(f"/api/play/hex/{hidden.q}/{hidden.r}").json()
    assert hid["hidden"] is True and "biome" not in hid and "features" not in hid


def test_gm_edits_persist(setup):
    client, path, seen, hidden = setup
    client.post("/api/gm/reveal", json={"hexes": [[hidden.q, hidden.r]], "level": "biome"})
    client.patch(f"/api/gm/hex/{hidden.q}/{hidden.r}", json={"private_notes": "trap"})
    fid = client.get(f"/api/gm/hex/{hidden.q}/{hidden.r}").json()["features"][0]["id"]
    client.patch(f"/api/gm/features/{fid}", json={"revealed": True})
    client.patch("/api/gm/layer/1/0/0", json={"name": "The Verdant March"})
    client.patch("/api/gm/layer/2/0/0", json={"name": "Aldmere"})

    world = load_world(path)
    cell = world.cells[hidden]
    assert cell.reveal == Reveal.BIOME and cell.private_notes == "trap" and cell.features[0].revealed
    assert world.regions[(1, Hex(0, 0))].name == "The Verdant March"
    assert world.regions[(2, Hex(0, 0))].name == "Aldmere"
    layer = client.get("/api/gm/layer/1/0/0").json()
    assert layer["kind"] == "region" and layer["parent"]["name"] == "Aldmere"
    assert client.get("/api/gm/layer/3/0/0").status_code == 404
    # Revealed feature still isn't shown: the hex is only biome-level.
    assert client.get(f"/api/play/hex/{hidden.q}/{hidden.r}").json().get("features") is None


def test_bubbled_feature_survives_storm_via_api(setup):
    client, path, seen, hidden = setup
    fid = client.get(f"/api/gm/hex/{hidden.q}/{hidden.r}").json()["features"][0]["id"]
    client.patch(f"/api/gm/features/{fid}", json={"bubble": True})
    report = client.post("/api/gm/storm", json={"seed": 5}).json()
    assert report["anchored"] == 1
    assert [f["name"] for f in client.get(f"/api/gm/hex/{hidden.q}/{hidden.r}").json()["features"]] == ["Hidden Lair"]


def test_storm_and_place_displaced(setup):
    client, path, seen, hidden = setup
    report = client.post("/api/gm/storm", json={"seed": 5}).json()
    assert report["epoch"] == 1 and report["displaced"] == 3
    displaced = client.get("/api/gm/world").json()["displaced"]
    assert len(displaced) == 3
    client.post("/api/gm/displaced/0/place", json={"q": seen.q, "r": seen.r})
    assert len(load_world(path).displaced) == 2


def test_websocket_notified(setup):
    client, _, seen, _ = setup
    with client.websocket_connect("/ws") as ws:
        client.post("/api/gm/reveal", json={"hexes": [[seen.q, seen.r]], "level": "hidden"})
        assert ws.receive_json()["type"] == "changed"


def test_unknown_hex_404(setup):
    client, *_ = setup
    assert client.get("/api/play/hex/999/999").status_code == 404
