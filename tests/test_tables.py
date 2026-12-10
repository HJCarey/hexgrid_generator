import random

import pytest
from fastapi.testclient import TestClient

from hexgen.biomes import BiomeSet
from hexgen.generate import create_world
from hexgen.model import Feature, Reveal
from hexgen.serialize import load_world, save_world
from hexgen.server import create_app

from conftest import login_gm
from hexgen.storm import run_storm
from hexgen.tables import dice_table, fill_variables, load_pack, matching, parse_entry, roll_options

ENTRY = """---
type: location
name: The Drowned Chapel
kind: ruin
biomes: [forest, water]
weight: uncommon
tier: 1
tags: [undead, ruin]
unique: true
lasts: until-storm
status: draft
---

# The Drowned Chapel

## Hook

A bell tolls beneath {black|grey} water.

## GM notes

{1d4+1} drowned acolytes.
"""


def write(folder, name, text):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


def test_parse_entry():
    e = parse_entry(ENTRY, "drowned-chapel")
    assert (e.type, e.name, e.kind, e.biomes, e.weight, e.tier, e.unique) == (
        "location", "The Drowned Chapel", "ruin", ["forest", "water"], 2.0, 1, True)
    assert e.tags == ["undead", "ruin"]
    assert e.hook.startswith("A bell tolls") and e.gm == "{1d4+1} drowned acolytes."
    assert e.fits("water") and not e.fits("desert")


def test_non_entries_are_skipped():
    assert parse_entry("# Just a README\n", "readme") is None
    assert parse_entry("---\ntype: character\nname: Bob\n---\n", "bob") is None


def test_variables():
    rng = random.Random(1)
    for _ in range(50):
        n = int(fill_variables("{1d4+1}", rng))
        assert 2 <= n <= 5
        assert fill_variables("{a|b}", rng) in ("a", "b")
    assert fill_variables("{not a roll}", rng) == "{not a roll}"
    assert 1 <= int(fill_variables("{d20}", rng)) <= 20


def test_samples_cover_every_default_biome():
    pack = load_pack()
    assert pack.builtin and not pack.problems
    for biome in BiomeSet.load().generated():
        for etype in ("location", "event"):
            assert matching(pack, etype, biome), (etype, biome)


def test_campaign_folder_with_manifest(tmp_path):
    write(tmp_path, "hexgen.toml", 'name = "Testland"\ntables = "campaign/tables"\n')
    write(tmp_path / "campaign/tables/locations", "drowned-chapel.md", ENTRY)
    write(tmp_path / "campaign/tables", "README.md", "# Tables\n")
    write(tmp_path / "campaign/tables/events", "broken.md", "---\ntype: event\nweight: lots\n---\n")
    write(tmp_path / "campaign/tables/events", "shelved-one.md", "---\ntype: event\nstatus: shelved\n---\nx\n")
    pack = load_pack(tmp_path)
    assert pack.name == "Testland"
    assert [e.id for e in pack.entries] == ["shelved-one", "drowned-chapel"]
    assert len(pack.problems) == 1 and "broken.md" in pack.problems[0]
    assert matching(pack, "event", "forest") == []  # shelved entries never roll


def test_folder_without_manifest_is_the_tables_folder(tmp_path):
    write(tmp_path, "drowned-chapel.md", ENTRY)
    assert [e.id for e in load_pack(tmp_path).entries] == ["drowned-chapel"]


def test_roll_options_are_distinct_and_respect_unique():
    pack = load_pack()
    options, pool = roll_options(pack, "event", "forest", count=10, rng=random.Random(3))
    ids = [o["entry"] for o in options]
    assert len(ids) == len(set(ids)) == min(10, pool)
    unique = next(e for e in pack.entries if e.unique)
    biome = next(b for b in unique.biomes if b != "any")
    rolled, _ = roll_options(pack, unique.type, biome, count=10, used={unique.id})
    assert unique.id not in [o["entry"] for o in rolled]


def test_reroll_prefers_entries_not_on_screen():
    pack = load_pack()
    first, pool = roll_options(pack, "location", "forest", count=pool_size(pack) - 1)
    again, _ = roll_options(pack, "location", "forest", count=1, exclude=[o["entry"] for o in first])
    assert again[0]["entry"] not in [o["entry"] for o in first]


def pool_size(pack):
    return len(matching(pack, "location", "forest"))


def test_dice_table_covers_the_die():
    pack = load_pack()
    die, rows = dice_table(matching(pack, "event", "forest"))
    assert die == 20 and rows[0][0] == 1 and rows[-1][1] == 20
    assert all(low <= high for low, high, _ in rows)


# --- the world model and server ---------------------------------------------


@pytest.fixture
def client(tmp_path):
    world = create_world(24, 16, BiomeSet.load(), seed=11, wrap=False)
    land = [h for h in sorted(world.cells) if h not in world.rift]
    world.cells[land[0]].reveal = Reveal.FULL
    path = tmp_path / "world.json"
    save_world(world, path)
    return login_gm(TestClient(create_app(path))), path, land[0], land[1]


def test_generate_and_use(client):
    c, path, h, _ = client
    info = c.get("/api/gm/tables").json()
    assert info["builtin"] and info["entries"] >= 20
    res = c.post("/api/gm/generate", json={"q": h.q, "r": h.r, "type": "location", "count": 5}).json()
    assert res["options"] and res["biome"] == load_world(path).cells[h].biome
    o = res["options"][0]
    hexp = c.post(f"/api/gm/hex/{h.q}/{h.r}/features", json={
        "kind": o["kind"], "name": o["name"], "public_text": o["public_text"],
        "private_text": o["private_text"], "source": o["entry"]}).json()
    loc = hexp["features"][0]
    assert loc["source"] == o["entry"] and loc["revealed"] is False
    bad = c.post("/api/gm/generate", json={"q": h.q, "r": h.r, "type": "monster"})
    assert bad.status_code == 400


def test_events_attach_to_locations(client):
    c, path, h, _ = client
    loc = c.post(f"/api/gm/hex/{h.q}/{h.r}/features", json={"kind": "ruin", "name": "Tower"}).json()["features"][0]
    for name in ("Ambush", "Ghost"):
        hexp = c.post(f"/api/gm/features/{loc['id']}/events", json={"kind": "event", "name": name,
                                                                  "public_text": f"{name}!"}).json()
    events = hexp["features"][0]["events"]
    assert [e["name"] for e in events] == ["Ambush", "Ghost"]
    # Can't attach an event to an event.
    assert c.post(f"/api/gm/features/{events[0]['id']}/events", json={"kind": "event", "name": "x"}).status_code == 400

    # Players see an event only once the place and the event are both revealed.
    c.patch(f"/api/gm/features/{loc['id']}", json={"revealed": True})
    assert c.get(f"/api/play/hex/{h.q}/{h.r}").json()["features"][0]["events"] == []
    c.patch(f"/api/gm/features/{events[1]['id']}", json={"revealed": True})
    shown = c.get(f"/api/play/hex/{h.q}/{h.r}").json()["features"][0]["events"]
    assert [e["name"] for e in shown] == ["Ghost"] and "private_text" not in shown[0]

    hexp = c.delete(f"/api/gm/features/{events[0]['id']}").json()
    assert [e["name"] for e in hexp["features"][0]["events"]] == ["Ghost"]

    c.app.state.store.save_now()
    world = load_world(path)
    assert [e.name for e in world.cells[h].features[0].events] == ["Ghost"]


def test_events_travel_with_their_location_in_storms(tmp_path):
    world = create_world(20, 12, BiomeSet.load(), seed=5)
    h = next(h for h in sorted(world.cells) if h not in world.rift)
    loc = world.add_feature(h, Feature(kind="ruin", name="Tower", revealed=True))
    loc.events.append(Feature(kind="event", name="Ghost", revealed=True, source="ghost"))
    run_storm(world, seed=2)
    moved = world.displaced[0].feature
    assert moved.name == "Tower" and moved.events[0].name == "Ghost"
    assert not moved.events[0].revealed
    assert world.used_sources() == {"ghost"}


def test_party_tokens(client):
    c, path, h, other = client
    pid = c.post("/api/gm/parties", json={"name": "Main party", "q": h.q, "r": h.r}).json()["id"]
    assert c.get("/api/play/world").json()["parties"] == [
        {"id": pid, "name": "Main party", "color": "#e8463c", "hex": [h.q, h.r]}]
    c.patch(f"/api/gm/parties/{pid}", json={"q": other.q, "r": other.r, "color": "#3b82f6"})
    assert c.get("/api/gm/parties").json()[0]["hex"] == [other.q, other.r]
    assert c.patch(f"/api/gm/parties/{pid}", json={"color": "red"}).status_code == 422
    # Storms leave parties where they are.
    c.post("/api/gm/storm", json={"seed": 4})
    assert c.get("/api/gm/parties").json()[0]["hex"] == [other.q, other.r]
    assert load_world(path).parties[pid].hex == other
    c.delete(f"/api/gm/parties/{pid}")
    assert c.get("/api/play/world").json()["parties"] == []


def test_generate_reads_campaign_tables(tmp_path):
    world = create_world(16, 10, BiomeSet.load(), seed=1)
    h = next(h for h in sorted(world.cells) if world.cells[h].biome == "forest")
    path = tmp_path / "world.json"
    save_world(world, path)
    camp = tmp_path / "campaign"
    write(camp, "hexgen.toml", 'name = "Testland"\ntables = "tables"\n')
    write(camp / "tables", "drowned-chapel.md", ENTRY)
    c = login_gm(TestClient(create_app(path, content=camp)))
    res = c.post("/api/gm/generate", json={"q": h.q, "r": h.r, "count": 6}).json()
    assert res["pack"] == "Testland" and [o["entry"] for o in res["options"]] == ["drowned-chapel"]
    # Unique: once it's on the map it stops coming up. New files show up without a restart.
    c.post(f"/api/gm/hex/{h.q}/{h.r}/features", json={"kind": "ruin", "name": "x", "source": "drowned-chapel"})
    write(camp / "tables", "bandit-camp.md", ENTRY.replace("unique: true", "unique: false"))
    res = c.post("/api/gm/generate", json={"q": h.q, "r": h.r, "count": 6}).json()
    assert [o["entry"] for o in res["options"]] == ["bandit-camp"]
