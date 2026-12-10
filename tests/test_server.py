import pytest
from fastapi.testclient import TestClient

from hexgen.biomes import BiomeSet
from hexgen.generate import create_world
from hexgen.hexmath import Hex
from hexgen.model import Feature, Reveal
from hexgen.serialize import load_world, save_world
from hexgen.server import create_app

from conftest import login_gm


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
    return login_gm(TestClient(create_app(path))), path, seen, hidden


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
    assert play["markers"] == [[seen.q, seen.r, 1, 0, 1, 1, "Old Tower", 0]]  # only the revealed feature


def test_player_hex_details_are_filtered(setup):
    client, _, seen, hidden = setup
    h = client.get(f"/api/play/hex/{seen.q}/{seen.r}").json()
    assert h["public_notes"] == "a quiet meadow"
    assert [f["name"] for f in h["features"]] == ["Old Tower"]
    text = client.get(f"/api/play/hex/{seen.q}/{seen.r}").text
    assert "cursed" not in text and "lich" not in text and "Secret Den" not in text

    hid = client.get(f"/api/play/hex/{hidden.q}/{hidden.r}").json()
    assert hid["hidden"] is True and "biome" not in hid and hid["features"] == []


def test_gm_edits_persist(setup):
    client, path, seen, hidden = setup
    store = client.app.state.store
    client.post("/api/gm/reveal", json={"hexes": [[hidden.q, hidden.r]], "level": "biome"})
    client.patch(f"/api/gm/hex/{hidden.q}/{hidden.r}", json={"private_notes": "trap"})
    fid = client.get(f"/api/gm/hex/{hidden.q}/{hidden.r}").json()["features"][0]["id"]
    client.patch(f"/api/gm/features/{fid}", json={"revealed": True})
    client.patch("/api/gm/layer/1/0/0", json={"name": "The Verdant March"})
    client.patch("/api/gm/layer/2/0/0", json={"name": "Aldmere"})

    store.flush()  # saves are batched in the background; force one now
    world = load_world(path)
    cell = world.cells[hidden]
    assert cell.reveal == Reveal.BIOME and cell.private_notes == "trap" and cell.features[0].revealed
    assert world.regions[(1, Hex(0, 0))].name == "The Verdant March"
    assert world.regions[(2, Hex(0, 0))].name == "Aldmere"
    layer = client.get("/api/gm/layer/1/0/0").json()
    assert layer["kind"] == "region" and layer["parent"]["name"] == "Aldmere"
    assert client.get("/api/gm/layer/3/0/0").status_code == 404
    # Revealed feature still isn't shown: the hex is only biome-level.
    assert client.get(f"/api/play/hex/{hidden.q}/{hidden.r}").json()["features"] == []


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
    client.app.state.store.flush()
    assert len(load_world(path).displaced) == 2


def test_live_updates_are_small_and_filtered(setup):
    client, _, seen, hidden = setup
    with client.websocket_connect("/ws/gm") as gm, client.websocket_connect("/ws/play") as play:
        client.post("/api/gm/reveal", json={"hexes": [[hidden.q, hidden.r]], "level": "hidden"})
        gm_msg, play_msg = gm.receive_json(), play.receive_json()
    assert gm_msg["type"] == play_msg["type"] == "cells"
    [g], [p] = gm_msg["cells"], play_msg["cells"]
    assert g[0] == p[0]  # same hex index
    assert g[1] >= 0 and p[1] == -1  # players don't get the biome of a hidden hex
    assert g[3] == 1 and p[3] == 0  # GM sees the hidden lair marker; players don't


def test_scouted_plus_features_reveals_features(setup):
    client, _, seen, hidden = setup
    r = client.post("/api/gm/reveal", json={"hexes": [[hidden.q, hidden.r]], "level": "full", "features": True})
    assert r.json() == {"updated": 1, "features_revealed": 1}
    h = client.get(f"/api/play/hex/{hidden.q}/{hidden.r}").json()
    assert [f["name"] for f in h["features"]] == ["Hidden Lair"]


def test_world_builder_preview_and_publish(setup):
    client, path, seen, hidden = setup
    settings = client.get("/api/gm/builder/settings").json()
    assert settings["width"] == 24 and "region_size" in settings["gen"] and "angle" in settings["rift"]
    body = {"width": 30, "height": 20, "seed": 9, "wrap": True, "layers": [2, 2],
            "gen": {"region_size": 25}, "rift": {"angle": -15, "width_min": 3, "width_max": 4}}
    preview = client.post("/api/gm/builder/preview", json=body).json()
    assert preview["seed"] == 9 and preview["world"]["width"] == 30
    # Players still see the old world until it's published.
    assert client.get("/api/play/world").json()["width"] == 24
    with client.websocket_connect("/ws/play") as play:
        result = client.post("/api/gm/builder/publish").json()
        assert play.receive_json()["type"] == "reload"
    assert (path.parent / result["backup"]).exists()
    world = load_world(path)
    assert world.width == 30 and world.layer_radii == [2, 2] and world.rift_params.angle == -15
    assert client.get("/api/play/world").json()["width"] == 30
    assert client.post("/api/gm/builder/publish").status_code == 400  # draft used up


def test_storm_settings(setup):
    client, path, *_ = setup
    client.post("/api/gm/builder/storm-settings", json={"gen": {"region_size": 77}})
    assert client.app.state.store.world.gen_params.region_size == 77


def test_unknown_hex_404(setup):
    client, *_ = setup
    assert client.get("/api/play/hex/999/999").status_code == 404


def test_poi_lists(setup):
    client, _, seen, hidden = setup
    gm = client.get("/api/gm/pois").json()
    assert {p["name"] for p in gm} == {"Old Tower", "Secret Den", "Hidden Lair"}
    play = client.get("/api/play/pois").json()
    assert [p["name"] for p in play] == ["Old Tower"]  # only what the party discovered
    assert "revealed" not in play[0] and "areas" not in play[0]


def test_paint_terrain(setup):
    client, path, seen, hidden = setup
    store = client.app.state.store
    target = next(h for h in sorted(store.world.cells) if store.world.cells[h].biome != "desert"
                  and h not in store.world.rift)
    rift_hex = next(iter(store.world.rift))
    with client.websocket_connect("/ws/gm") as gm:
        res = client.post("/api/gm/terrain", json={"hexes": [[target.q, target.r], [rift_hex.q, rift_hex.r]],
                                                   "biome": "desert"}).json()
        assert res == {"updated": 1}  # the rift is left alone
        assert gm.receive_json()["type"] == "cells"
        assert gm.receive_json()["type"] == "layers_stale"
    assert store.world.cells[target].biome == "desert"
    assert client.post("/api/gm/terrain", json={"hexes": [], "biome": "rift"}).status_code == 400
    layers = client.get("/api/gm/layers").json()
    assert [l["name"] for l in layers] == ["region", "continent"]


def test_bubble_areas_crud_and_storm(setup):
    client, path, seen, hidden = setup
    store = client.app.state.store
    land = [h for h in sorted(store.world.cells) if h not in store.world.rift]
    city, outskirts = land[10], land[11]
    b = client.post("/api/gm/bubbles", json={"name": "Big City", "hexes": [[city.q, city.r]]}).json()
    client.patch(f"/api/gm/bubbles/{b['id']}", json={"add": [[outskirts.q, outskirts.r]]})
    second = client.post("/api/gm/bubbles", json={"name": "Ward", "freeze_terrain": False,
                                                  "hexes": [[hidden.q, hidden.r]]}).json()
    bubbles = client.get("/api/gm/bubbles").json()
    assert {x["name"]: (x["size"], x["freeze_terrain"]) for x in bubbles} == {"Big City": (2, True), "Ward": (1, False)}
    hex_info = client.get(f"/api/gm/hex/{hidden.q}/{hidden.r}").json()
    assert hex_info["bubble_areas"][0]["name"] == "Ward"

    before = {h: store.world.cells[h].biome for h in (city, outskirts)}
    client.post("/api/gm/storm", json={"seed": 8})
    # Frozen area keeps its terrain; the non-freezing ward keeps its feature.
    assert {h: store.world.cells[h].biome for h in (city, outskirts)} == before
    assert [f.name for f in store.world.cells[hidden].features] == ["Hidden Lair"]

    client.patch(f"/api/gm/bubbles/{b['id']}", json={"name": "Grand City", "freeze_terrain": False,
                                                       "remove": [[outskirts.q, outskirts.r]]})
    client.delete(f"/api/gm/bubbles/{second['id']}")
    bubbles = client.get("/api/gm/bubbles").json()
    assert [(x["name"], x["size"], x["freeze_terrain"]) for x in bubbles] == [("Grand City", 1, False)]


def test_known_location_shows_in_unexplored_hex(setup):
    client, _, seen, hidden = setup
    fid = client.get(f"/api/gm/hex/{hidden.q}/{hidden.r}").json()["features"][0]["id"]
    client.patch(f"/api/gm/features/{fid}", json={"known": True, "public_text": "secret details"})
    h = client.get(f"/api/play/hex/{hidden.q}/{hidden.r}").json()
    assert h["hidden"] is True and "biome" not in h
    assert h["features"] == [{"id": fid, "kind": "lair", "name": "Hidden Lair", "bubble": False, "location_only": True}]
    play = client.get("/api/play/world").json()
    marker = next(m for m in play["markers"] if m[:2] == [hidden.q, hidden.r])
    assert marker[-1] == 1  # drawn as a "known location" marker
    assert play["tiles"].count(-1) == len(play["tiles"]) - 1  # terrain still hidden
    pois = {p["name"]: p for p in client.get("/api/play/pois").json()}
    assert pois["Hidden Lair"]["location_only"] and pois["Hidden Lair"]["biome"] is None


def test_publish_carries_content_and_export_import(setup):
    client, path, seen, hidden = setup
    body = {"width": 24, "height": 16, "seed": 3, "wrap": False, "layers": [3, 2],
            "gen": {}, "rift": {"enabled": False}, "carry": {"features": True, "player_knowledge": True}}
    preview = client.post("/api/gm/builder/preview", json=body).json()
    assert preview["carried"]["features"] == 3
    # A feature added after the preview still comes along when publishing.
    client.post(f"/api/gm/hex/{seen.q}/{seen.r}/features", json={"kind": "event", "name": "Late Addition"})
    result = client.post("/api/gm/builder/publish").json()
    assert result["carried"]["features"] == 4
    names = {p["name"] for p in client.get("/api/gm/pois").json()}
    assert names == {"Old Tower", "Secret Den", "Hidden Lair", "Late Addition"}
    assert client.get("/api/play/pois").json()[0]["name"] == "Old Tower"  # players still know it

    exported = client.get("/api/gm/export")
    assert "attachment" in exported.headers["content-disposition"]
    content = exported.json()
    # Re-importing the same content is a no-op; garbage is rejected.
    report = client.post("/api/gm/import", json={"content": content}).json()
    assert report["features"] == 0 and report["skipped"] >= 4
    assert client.post("/api/gm/import", json={"content": {"nope": 1}}).status_code == 400
