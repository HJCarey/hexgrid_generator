import json
import random

import pytest
from fastapi.testclient import TestClient

from hexgen.biomes import BiomeSet
from hexgen.chat import ChatError, ChatLog, parse_roll, roll
from hexgen.generate import create_world
from hexgen.serialize import save_world
from hexgen.server import create_app

from conftest import login_gm


def test_parse_roll():
    assert parse_roll("3d6") == (3, 6, 0, "")
    assert parse_roll("3d4+4") == (3, 4, 4, "")
    assert parse_roll(" 1d20 - 1 ") == (1, 20, -1, "")
    assert parse_roll("d20") == (1, 20, 0, "")
    assert parse_roll("2D8+3 longsword damage") == (2, 8, 3, "longsword damage")
    assert parse_roll("1d20 stealth") == (1, 20, 0, "stealth")
    for bad in ("", "3", "3d", "d", "3d6+", "x3d6", "0d6", "101d6", "1d1", "1d1001", "1d6+1001"):
        with pytest.raises(ChatError):
            parse_roll(bad)


def test_roll_totals_and_ranges():
    rng = random.Random(1)
    for _ in range(200):
        r = roll("3d4-2", rng)
        assert len(r.dice) == 3 and all(1 <= d <= 4 for d in r.dice)
        assert r.total == sum(r.dice) - 2
        assert r.expr == "3d4-2"
    assert roll("d6", rng).expr == "1d6"


def test_log_persists_and_clear_archives(tmp_path):
    path = tmp_path / "chat.jsonl"
    log = ChatLog(path)
    log.post("a1", "Sam", "player", "hello")
    log.post("a1", "Sam", "player", "/roll 2d6+1 test")
    with pytest.raises(ChatError):
        log.post("a1", "Sam", "player", "/dance")
    with pytest.raises(ChatError):
        log.post("a1", "Sam", "player", "   ")
    path.open("a").write('{"broken\n')  # a line cut short by a crash is skipped

    again = ChatLog(path)
    assert [m["kind"] for m in again.messages] == ["text", "roll"]
    assert again.messages[1]["roll"]["label"] == "test"
    assert again.post("a1", "Sam", "player", "next")["id"] == 3

    archived = again.clear()
    assert archived and (tmp_path / archived).exists() and not path.exists()
    assert ChatLog(path).messages == []
    assert again.clear() is None  # nothing to archive


@pytest.fixture
def table(tmp_path):
    world = create_world(16, 12, BiomeSet.load(), seed=3, wrap=False)
    path = tmp_path / "world.json"
    save_world(world, path)
    app = create_app(path)
    gm = login_gm(TestClient(app))
    res = gm.post("/api/gm/players", json={"name": "Sam"}).json()
    sam = TestClient(app)
    sam.post("/api/auth/join", json={"token": res["invite_url"].rsplit("/", 1)[1], "passphrase": "pass phrase"})
    return app, gm, sam, tmp_path


def test_chat_api(table):
    app, gm, sam, tmp_path = table
    assert TestClient(app).get("/api/play/chat").status_code == 401

    with gm.websocket_connect("/ws/gm") as ws:
        msg = sam.post("/api/play/chat", json={"text": "/roll 3d4+4"}).json()
        assert msg["author"] == "Sam" and msg["role"] == "player"
        assert msg["roll"]["total"] == sum(msg["roll"]["dice"]) + 4
        assert ws.receive_json() == {"type": "chat", "message": msg}

    gm.post("/api/play/chat", json={"text": "Welcome back"})
    assert sam.post("/api/play/chat", json={"text": "/roll 1d1"}).status_code == 400
    history = sam.get("/api/play/chat").json()["messages"]
    assert [m["author"] for m in history] == ["Sam", "GM"]
    lines = (tmp_path / "campaign" / "chat.jsonl").read_text().splitlines()
    assert json.loads(lines[1])["text"] == "Welcome back"

    # Only the GM can clear the chat.
    assert sam.delete("/api/gm/chat").status_code == 403
    with sam.websocket_connect("/ws/play") as ws:
        res = gm.delete("/api/gm/chat").json()
        assert ws.receive_json() == {"type": "chat_cleared"}
    assert res["archived_as"].startswith("chat-")
    assert sam.get("/api/play/chat").json()["messages"] == []

    # A restarted server loads the same log.
    sam.post("/api/play/chat", json={"text": "still here"})
    fresh = create_app(tmp_path / "world.json")
    assert [m["text"] for m in fresh.state.campaign.chat.recent()] == ["still here"]


def test_character_names_and_secret_rolls(table):
    app, gm, sam, tmp_path = table
    sam_id = next(p["id"] for p in gm.get("/api/gm/players").json() if p["name"] == "Sam")
    # No character yet: just the login name.
    assert "character" not in sam.post("/api/play/chat", json={"text": "hi"}).json()
    a = gm.post("/api/gm/sheets", json={"name": "Aravilar Moonglow", "owner": sam_id}).json()
    b = gm.post("/api/gm/sheets", json={"name": "Bram", "owner": sam_id}).json()
    assert sam.post("/api/play/chat", json={"text": "hi"}).json()["character"] == "Aravilar Moonglow"
    assert sam.post("/api/play/chat", json={"text": "hi", "sheet": b["id"]}).json()["character"] == "Bram"
    other = gm.post("/api/gm/sheets", json={"name": "Not Sam's"}).json()
    assert sam.post("/api/play/chat", json={"text": "hi", "sheet": other["id"]}).json()["character"] == "Aravilar Moonglow"
    assert "character" not in gm.post("/api/play/chat", json={"text": "GM here", "sheet": a["id"]}).json()

    # A second player, Alex, doesn't see Sam's /gmroll; Sam and the GM do.
    res = gm.post("/api/gm/players", json={"name": "Alex"}).json()
    alex = TestClient(app)
    alex.post("/api/auth/join", json={"token": res["invite_url"].rsplit("/", 1)[1], "passphrase": "pass phrase"})
    with alex.websocket_connect("/ws/play") as alex_ws, gm.websocket_connect("/ws/gm") as gm_ws:
        secret = sam.post("/api/play/chat", json={"text": "/gmroll 1d20+2 insight"}).json()
        assert secret["secret"] and secret["roll"]["label"] == "insight"
        assert gm_ws.receive_json()["message"]["id"] == secret["id"]
        sam.post("/api/play/chat", json={"text": "out loud"})
        assert alex_ws.receive_json()["message"]["text"] == "out loud"  # the secret roll was skipped
    ids = lambda c: [m["id"] for m in c.get("/api/play/chat").json()["messages"]]
    assert secret["id"] in ids(gm) and secret["id"] in ids(sam) and secret["id"] not in ids(alex)
    gm_secret = gm.post("/api/play/chat", json={"text": "/gr d100"}).json()
    assert gm_secret["id"] not in ids(sam) and gm_secret["id"] not in ids(alex)
