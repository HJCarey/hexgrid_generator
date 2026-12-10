import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from hexgen.auth import AccountStore, check_passphrase, hash_passphrase
from hexgen.biomes import BiomeSet
from hexgen.generate import create_world
from hexgen.serialize import save_world
from hexgen.server import create_app

from conftest import login_gm


@pytest.fixture
def app(tmp_path):
    world = create_world(16, 12, BiomeSet.load(), seed=3, wrap=False)
    path = tmp_path / "world.json"
    save_world(world, path)
    return create_app(path)


def invite(gm: TestClient, name: str) -> tuple[str, str]:
    res = gm.post("/api/gm/players", json={"name": name}).json()
    return res["player"]["id"], res["invite_url"].rsplit("/", 1)[1]


def join(app, token: str, passphrase: str = "correct horse") -> TestClient:
    c = TestClient(app)
    res = c.post("/api/auth/join", json={"token": token, "passphrase": passphrase})
    assert res.status_code == 200, res.text
    return c


def test_passphrase_hashing():
    h = hash_passphrase("open sesame")
    assert "open sesame" not in h
    assert check_passphrase("open sesame", h)
    assert not check_passphrase("open sesamE", h)
    assert not check_passphrase("x", None)
    assert hash_passphrase("same") != hash_passphrase("same")  # salted


def test_everything_needs_a_login(app):
    c = TestClient(app)
    assert c.get("/api/gm/world").status_code == 401
    assert c.get("/api/play/world").status_code == 401
    for page in ("/", "/gm", "/play"):
        res = c.get(page, follow_redirects=False)
        assert res.status_code == 303 and res.headers["location"] == "/login"
    assert c.get("/login").status_code == 200
    assert c.get("/static/sheet.js").status_code == 200
    assert c.get("/docs").status_code == 404
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/ws/play") as ws:
            ws.receive_json()


def test_gm_login_and_wrong_passphrase(app):
    gm = login_gm(TestClient(app))
    assert gm.get("/api/gm/world").status_code == 200
    assert gm.get("/", follow_redirects=False).headers["location"] == "/gm"
    bad = TestClient(app).post("/api/auth/login", json={"name": "GM", "passphrase": "nope-nope"})
    assert bad.status_code == 401 and "Wrong name or passphrase" in bad.text
    unknown = TestClient(app).post("/api/auth/login", json={"name": "Nobody", "passphrase": "nope-nope"})
    assert unknown.json() == bad.json()  # doesn't reveal which names exist


def test_cookie_flags(app):
    c = TestClient(app)
    app.state.campaign.accounts.set_gm("GM", "gm-passphrase")
    res = c.post("/api/auth/login", json={"name": "gm", "passphrase": "gm-passphrase"})  # any case
    cookie = res.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    https = TestClient(app, base_url="https://testserver")
    res = https.post("/api/auth/login", json={"name": "GM", "passphrase": "gm-passphrase"})
    assert "secure" in res.headers["set-cookie"].lower()


def test_lockout_after_repeated_failures(app):
    app.state.campaign.accounts.set_gm("GM", "gm-passphrase")
    c = TestClient(app)
    for _ in range(5):
        c.post("/api/auth/login", json={"name": "GM", "passphrase": "wrong-wrong"})
    res = c.post("/api/auth/login", json={"name": "GM", "passphrase": "gm-passphrase"})
    assert res.status_code == 401 and "Too many" in res.text


def test_invite_flow(app):
    gm = login_gm(TestClient(app))
    pid, token = invite(gm, "Sam")
    assert TestClient(app).get(f"/api/auth/invite/{token}").json() == {"name": "Sam"}
    short = TestClient(app).post("/api/auth/join", json={"token": token, "passphrase": "short"})
    assert short.status_code == 400
    sam = join(app, token)
    assert sam.get("/api/auth/me").json()["name"] == "Sam"
    assert sam.get("/api/play/world").status_code == 200
    # Players can't reach the GM side.
    assert sam.get("/api/gm/world").status_code == 403
    assert sam.get("/gm", follow_redirects=False).headers["location"] == "/play"
    with pytest.raises(WebSocketDisconnect):
        with sam.websocket_connect("/ws/gm") as ws:
            ws.receive_json()
    # The link works once.
    assert TestClient(app).post("/api/auth/join", json={"token": token, "passphrase": "another one"}).status_code == 400
    # And Sam can log in normally afterwards.
    again = TestClient(app).post("/api/auth/login", json={"name": "Sam", "passphrase": "correct horse"})
    assert again.status_code == 200 and again.json()["go"] == "/play"
    players = gm.get("/api/gm/players").json()
    assert [p["name"] for p in players] == ["Sam"] and players[0]["has_passphrase"]
    assert "pw" not in players[0]


def test_invites_expire(app):
    gm = login_gm(TestClient(app))
    pid, token = invite(gm, "Sam")
    app.state.campaign.accounts.accounts[pid].invite["expires"] = time.time() - 1
    assert TestClient(app).get(f"/api/auth/invite/{token}").status_code == 404


def test_new_link_logout_and_remove(app):
    gm = login_gm(TestClient(app))
    pid, token = invite(gm, "Sam")
    sam = join(app, token)
    gm.post(f"/api/gm/players/{pid}/logout")
    assert sam.get("/api/play/world").status_code == 401
    # A new link replaces the passphrase.
    token2 = gm.post(f"/api/gm/players/{pid}/invite").json()["invite_url"].rsplit("/", 1)[1]
    old = TestClient(app).post("/api/auth/login", json={"name": "Sam", "passphrase": "correct horse"})
    assert old.status_code == 401
    sam = join(app, token2, "brand new phrase")
    assert sam.get("/api/play/world").status_code == 200
    assert gm.delete(f"/api/gm/players/{pid}").status_code == 200
    assert sam.get("/api/play/world").status_code == 401
    assert gm.get("/api/gm/players").json() == []


def test_duplicate_names_rejected(app):
    gm = login_gm(TestClient(app))
    invite(gm, "Sam")
    assert gm.post("/api/gm/players", json={"name": " sam "}).status_code == 400
    assert gm.post("/api/gm/players", json={"name": "gm"}).status_code == 400


def test_other_sites_are_blocked(app):
    gm = login_gm(TestClient(app))
    evil = gm.post("/api/gm/players", json={"name": "Mallory"}, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    ok = gm.post("/api/gm/players", json={"name": "Sam"}, headers={"Origin": "http://testserver"})
    assert ok.status_code == 200
    with pytest.raises(WebSocketDisconnect):
        with gm.websocket_connect("/ws/gm", headers={"Origin": "https://evil.example"}) as ws:
            ws.receive_json()


def test_public_url_used_for_invites(tmp_path):
    world = create_world(16, 12, BiomeSet.load(), seed=3, wrap=False)
    save_world(world, tmp_path / "w.json")
    app = create_app(tmp_path / "w.json", public_url="https://table.example/")
    gm = login_gm(TestClient(app))
    url = gm.post("/api/gm/players", json={"name": "Sam"}).json()["invite_url"]
    assert url.startswith("https://table.example/join/")
    assert gm.post("/api/gm/players", json={"name": "Al"}, headers={"Origin": "https://table.example"}).status_code == 200


def test_secrets_not_stored_in_plain_text(app, tmp_path):
    gm = login_gm(TestClient(app))
    pid, token = invite(gm, "Sam")
    join(app, token, "my secret phrase")
    text = (tmp_path / "campaign" / "accounts.json").read_text()
    assert token not in text and "my secret phrase" not in text
    assert gm.cookies["hexgen_session"] not in text
    # A fresh store reads the same accounts and sessions back.
    store = AccountStore(tmp_path / "campaign" / "accounts.json")
    assert store.session_account(gm.cookies["hexgen_session"]).role == "gm"
