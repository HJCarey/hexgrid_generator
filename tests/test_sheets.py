import json

import pytest
from fastapi.testclient import TestClient

from hexgen.biomes import BiomeSet
from hexgen.generate import create_world
from hexgen.serialize import save_world
from hexgen.server import create_app
from hexgen.sheets import SheetError, apply_op, blank_sheet, upgrade

from conftest import login_gm


@pytest.fixture
def table(tmp_path):
    """A GM client plus two logged-in players, Sam and Alex."""
    world = create_world(16, 12, BiomeSet.load(), seed=3, wrap=False)
    path = tmp_path / "world.json"
    save_world(world, path)
    app = create_app(path)
    gm = login_gm(TestClient(app))
    players = {}
    for name in ("Sam", "Alex"):
        res = gm.post("/api/gm/players", json={"name": name}).json()
        c = TestClient(app)
        c.post("/api/auth/join", json={"token": res["invite_url"].rsplit("/", 1)[1], "passphrase": "pass phrase"})
        players[name] = (res["player"]["id"], c)
    return app, gm, players, tmp_path


def test_apply_op_checks_fields_and_types():
    d = blank_sheet()
    apply_op(d, {"op": "set", "path": "combat.hp.current", "value": 12}, gm=False)
    apply_op(d, {"op": "set", "path": "prof_bonus", "value": 3}, gm=False)
    apply_op(d, {"op": "set", "path": "prof_bonus", "value": None}, gm=False)
    apply_op(d, {"op": "set", "path": "conditions.poisoned", "value": True}, gm=False)
    apply_op(d, {"op": "set", "path": "skills.stealth.prof", "value": 2}, gm=False)
    assert d["combat"]["hp"]["current"] == 12 and d["conditions"]["poisoned"]
    bad = [
        {"op": "set", "path": "combat.hp.current", "value": "lots"},
        {"op": "set", "path": "combat.hp.current", "value": True},
        {"op": "set", "path": "name", "value": 5},
        {"op": "set", "path": "conditions.poisoned", "value": 1},
        {"op": "set", "path": "combat.hp", "value": {}},
        {"op": "set", "path": "nonsense", "value": 1},
        {"op": "set", "path": "combat.hp.current.x", "value": 1},
        {"op": "set", "path": "items", "value": []},
        {"op": "set", "path": "gm_notes", "value": "hi"},  # not for players
        {"op": "add", "list": "items", "value": {"price": 3}},
        {"op": "explode"},
    ]
    for op in bad:
        with pytest.raises(SheetError):
            apply_op(d, op, gm=False)
    apply_op(d, {"op": "set", "path": "gm_notes", "value": "secret"}, gm=True)


def test_list_ops():
    d = blank_sheet()
    for n in ("Rope", "Torch", "Rations"):
        apply_op(d, {"op": "add", "list": "items", "value": {"name": n}}, gm=False)
    ids = [r["id"] for r in d["items"]]
    assert d["items"][0]["qty"] == 1 and len(set(ids)) == 3
    apply_op(d, {"op": "set_row", "list": "items", "id": ids[1], "field": "qty", "value": 5}, gm=False)
    apply_op(d, {"op": "move", "list": "items", "id": ids[2], "to": 0}, gm=False)
    apply_op(d, {"op": "remove", "list": "items", "id": ids[0]}, gm=False)
    assert [(r["name"], r["qty"]) for r in d["items"]] == [("Rations", 1), ("Torch", 5)]
    with pytest.raises(SheetError):
        apply_op(d, {"op": "remove", "list": "items", "id": ids[0]}, gm=False)
    with pytest.raises(SheetError):
        apply_op(d, {"op": "set_row", "list": "items", "id": ids[1], "field": "qty", "value": "x"}, gm=False)


def test_upgrade_fills_new_fields():
    doc = {"id": "sh_x", "data": {"name": "Old", "combat": {"ac": 15}}}
    up = upgrade(doc)
    assert up["data"]["name"] == "Old" and up["data"]["combat"]["ac"] == 15
    assert up["data"]["combat"]["hp"]["max"] == 0 and up["owner"] is None


def test_gm_creates_assigns_and_players_only_see_their_own(table):
    app, gm, players, _ = table
    sam_id, sam = players["Sam"]
    alex_id, alex = players["Alex"]
    brakka = gm.post("/api/gm/sheets", json={"name": "Brakka", "owner": sam_id}).json()
    lyra = gm.post("/api/gm/sheets", json={"name": "Lyra"}).json()
    gm.patch(f"/api/gm/sheets/{brakka['id']}", json={"ops": [{"op": "set", "path": "gm_notes", "value": "cursed"}]})
    mine = sam.get("/api/play/sheets").json()
    assert [s["data"]["name"] for s in mine] == ["Brakka"]
    assert "gm_notes" not in mine[0]["data"]
    assert alex.get("/api/play/sheets").json() == []
    assert alex.get(f"/api/play/sheets/{brakka['id']}").status_code == 404
    assert alex.patch(f"/api/play/sheets/{brakka['id']}", json={"ops": []}).status_code == 404
    assert sam.get("/api/gm/sheets").status_code == 403
    # Several sheets per player.
    gm.put(f"/api/gm/sheets/{lyra['id']}/owner", json={"owner": sam_id})
    assert len(sam.get("/api/play/sheets").json()) == 2
    # Reassigning moves it.
    gm.put(f"/api/gm/sheets/{lyra['id']}/owner", json={"owner": alex_id})
    assert [s["data"]["name"] for s in alex.get("/api/play/sheets").json()] == ["Lyra"]
    assert gm.put(f"/api/gm/sheets/{lyra['id']}/owner", json={"owner": "acct_nope"}).status_code == 400
    summary = gm.get("/api/gm/sheets").json()
    assert {s["name"]: s["owner"] for s in summary} == {"Brakka": sam_id, "Lyra": alex_id}


def test_player_edits_own_sheet_but_not_gm_notes(table):
    app, gm, players, _ = table
    sam_id, sam = players["Sam"]
    sid = gm.post("/api/gm/sheets", json={"name": "Brakka", "owner": sam_id}).json()["id"]
    res = sam.patch(f"/api/play/sheets/{sid}", json={"ops": [
        {"op": "set", "path": "combat.hp.max", "value": 28},
        {"op": "set", "path": "combat.hp.current", "value": 21},
        {"op": "add", "list": "attacks", "value": {"name": "Warhammer", "damage": "1d8+3"}},
    ]})
    assert res.status_code == 200
    assert res.json()["data"]["combat"]["hp"] == {"max": 28, "current": 21, "temp": 0}
    # A bad change in a batch changes nothing.
    bad = sam.patch(f"/api/play/sheets/{sid}", json={"ops": [
        {"op": "set", "path": "combat.hp.current", "value": 1},
        {"op": "set", "path": "gm_notes", "value": "ha"},
    ]})
    assert bad.status_code == 400
    doc = gm.get(f"/api/gm/sheets/{sid}").json()
    assert doc["data"]["combat"]["hp"]["current"] == 21 and doc["data"]["gm_notes"] == ""
    assert doc["version"] == 2


def test_sheets_saved_and_survive_restart(table):
    app, gm, players, tmp_path = table
    sam_id, sam = players["Sam"]
    sid = gm.post("/api/gm/sheets", json={"name": "Brakka", "owner": sam_id}).json()["id"]
    sam.patch(f"/api/play/sheets/{sid}", json={"ops": [{"op": "set", "path": "xp", "value": 900}]})
    app.state.campaign.flush()
    saved = json.loads((tmp_path / "campaign" / "sheets" / f"{sid}.json").read_text())
    assert saved["data"]["xp"] == 900 and saved["owner"] == sam_id
    again = create_app(tmp_path / "world.json")
    assert again.state.campaign.sheets.sheets[sid]["data"]["xp"] == 900
    # Deleting keeps a copy.
    gm.delete(f"/api/gm/sheets/{sid}")
    assert not (tmp_path / "campaign" / "sheets" / f"{sid}.json").exists()
    assert list((tmp_path / "campaign" / "sheets" / "deleted").glob(f"{sid}-*.json"))


def test_removing_a_player_unassigns_their_sheets(table):
    app, gm, players, _ = table
    sam_id, _ = players["Sam"]
    sid = gm.post("/api/gm/sheets", json={"name": "Brakka", "owner": sam_id}).json()["id"]
    gm.delete(f"/api/gm/players/{sam_id}")
    assert gm.get(f"/api/gm/sheets/{sid}").json()["owner"] is None


def test_live_updates_go_to_owner_and_gm_only(table):
    app, gm, players, _ = table
    sam_id, sam = players["Sam"]
    alex_id, alex = players["Alex"]
    sid = gm.post("/api/gm/sheets", json={"name": "Brakka", "owner": sam_id}).json()["id"]
    gm.patch(f"/api/gm/sheets/{sid}", json={"ops": [{"op": "set", "path": "gm_notes", "value": "cursed"}]})
    with gm.websocket_connect("/ws/gm") as gm_ws, sam.websocket_connect("/ws/play") as sam_ws, \
            alex.websocket_connect("/ws/play") as alex_ws:
        # Players connecting refresh the GM's Players list.
        assert gm_ws.receive_json()["type"] == "players_changed"
        assert gm_ws.receive_json()["type"] == "players_changed"
        online = {p["name"]: p["online"] for p in gm.get("/api/gm/players").json()}
        assert online == {"Alex": True, "Sam": True}
        gm.patch(f"/api/gm/sheets/{sid}", json={"ops": [{"op": "set", "path": "combat.hp.current", "value": 3}]})
        msg = sam_ws.receive_json()
        assert msg["type"] == "sheet" and msg["sheet"]["data"]["combat"]["hp"]["current"] == 3
        assert "gm_notes" not in msg["sheet"]["data"]
        assert gm_ws.receive_json()["sheet"]["data"]["gm_notes"] == "cursed"
        # Alex gets nothing about Brakka; the next thing Alex hears is their own new sheet.
        gm.post("/api/gm/sheets", json={"name": "Lyra", "owner": alex_id})
        assert alex_ws.receive_json() == {"type": "sheets_changed"}
