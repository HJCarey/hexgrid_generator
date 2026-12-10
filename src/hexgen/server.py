"""The web server: a JSON API plus the GM and player pages.

Routes under /api/gm/ are for the GM; routes under /api/play/ are for players
and only ever return player-filtered data (see views.py). Both need a login:
see campaign.py (login check, Players list, character sheets) and auth.py.

Live updates go over two WebSockets, /ws/gm and /ws/play. Small edits (reveals,
notes, features) send just the changed hexes, filtered separately for each
audience; big changes (storms, a new world) tell browsers to reload.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import time
from contextlib import asynccontextmanager
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .campaign import Campaign, default_campaign_dir, install
from .generate import create_world, new_seed
from .hexmath import Hex
from .model import Feature, Party, RegionInfo, Reveal, World
from .params import GenParams, RiftParams
from .serialize import load_world, world_to_dict
from .storm import run_storm
from .tables import TYPES, load_pack, roll_options
from .transfer import CarryOptions, export_content, import_content
from .views import (
    bubbles_payload,
    cell_patch,
    hex_payload,
    layer_cell_payload,
    layers_payload,
    parties_payload,
    poi_list,
    world_payload,
)

STATIC_DIR = Path(str(resources.files("hexgen") / "web"))
SAVE_DELAY = 1.0  # seconds; bursts of edits are saved together


class WorldStore:
    """Holds the live world in memory, saves it shortly after changes, and
    pushes updates to connected browsers."""

    def __init__(self, path: Path, content: Path | None = None):
        self.path = path
        self.content = content  # campaign folder for the hex generator's tables (None = samples)
        self.world: World = load_world(path)
        self.draft: World | None = None  # world builder preview, not visible to players
        self.draft_recipe: dict[str, Any] | None = None  # how to rebuild the draft at publish time
        self.lock = asyncio.Lock()
        self.clients: dict[str, set[WebSocket]] = {"gm": set(), "play": set()}
        self._save_task: asyncio.Task | None = None
        self._dirty = False

    # --- saving ---------------------------------------------------------------

    def _write(self, data: dict[str, Any]) -> None:
        text = json.dumps(data, separators=(",", ":"))
        # Write to a temp file then swap it in, so a crash never leaves half a file.
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".hexgen-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, self.path)

    def save_now(self) -> None:
        self._write(world_to_dict(self.world))
        self._dirty = False

    def schedule_save(self) -> None:
        """Save soon, in the background. Many quick edits become one save."""
        self._dirty = True
        if self._save_task is None or self._save_task.done():
            self._save_task = asyncio.create_task(self._save_later())

    async def _save_later(self) -> None:
        await asyncio.sleep(SAVE_DELAY)
        async with self.lock:
            if not self._dirty:
                return
            data = await run_in_threadpool(world_to_dict, self.world)
            self._dirty = False
        await run_in_threadpool(self._write, data)

    def flush(self) -> None:
        if self._dirty:
            self.save_now()

    # --- pushing updates ------------------------------------------------------

    async def send(self, audience: str, message: dict[str, Any]) -> None:
        dead = []
        for ws in list(self.clients[audience]):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients[audience].discard(ws)

    async def push_cells(self, hexes: list[Hex]) -> None:
        """Send changed hexes to everyone, filtered per audience."""
        await self.send("gm", {"type": "cells", "cells": cell_patch(self.world, hexes, player=False)})
        await self.send("play", {"type": "cells", "cells": cell_patch(self.world, hexes, player=True)})

    async def push_bubbles(self) -> None:
        for audience in self.clients:
            await self.send(audience, {"type": "bubbles",
                                       "bubbles": bubbles_payload(self.world, audience == "play")})

    async def push_parties(self) -> None:
        for audience in self.clients:
            await self.send(audience, {"type": "parties", "parties": parties_payload(self.world)})

    async def push_reload(self) -> None:
        for audience in self.clients:
            await self.send(audience, {"type": "reload", "epoch": self.world.epoch})


# --- request bodies ---------------------------------------------------------


class RevealBody(BaseModel):
    hexes: list[tuple[int, int]]
    level: Reveal
    features: bool = False  # with level=full, also reveal the hexes' features


class NotesBody(BaseModel):
    public_notes: str | None = None
    private_notes: str | None = None


class RegionBody(NotesBody):
    name: str | None = None


class NewFeatureBody(BaseModel):
    kind: str
    name: str
    public_text: str = ""
    private_text: str = ""
    revealed: bool = False
    bubble: bool = False
    known: bool = False
    source: str = ""  # the table entry it was rolled from


class FeatureUpdateBody(BaseModel):
    kind: str | None = None
    name: str | None = None
    public_text: str | None = None
    private_text: str | None = None
    revealed: bool | None = None
    bubble: bool | None = None
    known: bool | None = None


class GenerateBody(BaseModel):
    q: int
    r: int
    type: str = "location"
    biome: str | None = None  # default: the hex's own
    tier: int | None = 1  # None = any tier
    tags: list[str] = Field(default_factory=list)
    count: int = Field(default=6, ge=1, le=10)
    exclude: list[str] = Field(default_factory=list)  # entries already on screen


class PartyBody(BaseModel):
    name: str = "The party"
    color: str = Field(default="#e8463c", pattern=r"^#[0-9a-fA-F]{6}$")
    q: int
    r: int


class PartyUpdateBody(BaseModel):
    name: str | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    q: int | None = None
    r: int | None = None


class PlaceBody(BaseModel):
    q: int
    r: int


class StormBody(BaseModel):
    seed: int | None = None


class BuilderBody(BaseModel):
    width: int = Field(ge=8, le=500)
    height: int = Field(ge=8, le=400)
    seed: int | None = None
    wrap: bool = True
    layers: list[int] = Field(default_factory=lambda: [3, 2], min_length=1, max_length=3)
    gen: dict[str, Any] = Field(default_factory=dict)
    rift: dict[str, Any] = Field(default_factory=dict)
    # What to bring over from the live world (None = start completely fresh).
    carry: dict[str, bool] | None = None


class ImportBody(BaseModel):
    content: dict[str, Any]
    options: dict[str, bool] | None = None


class StormSettingsBody(BaseModel):
    gen: dict[str, Any]


class TerrainBody(BaseModel):
    hexes: list[tuple[int, int]]
    biome: str


class BubbleBody(BaseModel):
    name: str = "New bubble"
    freeze_terrain: bool = True
    hexes: list[tuple[int, int]] = Field(default_factory=list)


class BubbleUpdateBody(BaseModel):
    name: str | None = None
    freeze_terrain: bool | None = None
    add: list[tuple[int, int]] = Field(default_factory=list)
    remove: list[tuple[int, int]] = Field(default_factory=list)


def world_payload_displaced(world: World) -> list[dict[str, Any]]:
    return [
        {"index": i, "kind": d.feature.kind, "name": d.feature.name,
         "from": [d.from_hex.q, d.from_hex.r], "epoch": d.epoch}
        for i, d in enumerate(world.displaced)
    ]


def create_app(world_path: str | Path, content: str | Path | None = None,
               campaign_dir: str | Path | None = None, public_url: str | None = None,
               dev: bool = False) -> FastAPI:
    store = WorldStore(Path(world_path), Path(content) if content else None)
    campaign = Campaign(Path(campaign_dir) if campaign_dir else default_campaign_dir(world_path),
                        public_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        store.flush()  # don't lose edits made in the last second before shutdown
        campaign.flush()

    # The interactive API docs are only switched on for development.
    docs = {} if dev else {"docs_url": None, "redoc_url": None, "openapi_url": None}
    app = FastAPI(title="Hexgrid Generator", lifespan=lifespan, **docs)
    app.state.store = store
    app.state.campaign = campaign
    install(app, campaign, STATIC_DIR)

    def cell_hex(q: int, r: int) -> Hex:
        h = Hex(q, r)
        if h not in store.world.cells:
            raise HTTPException(404, "hex is not on the map")
        return h

    def find_feature(fid: str) -> tuple[Hex, Feature, Feature | None]:
        """(hex, feature, the location it's attached to if it's an event)."""
        found = store.world.find_feature(fid)
        if found is None:
            raise HTTPException(404, "feature not found")
        return found

    # --- pages ----------------------------------------------------------

    @app.get("/")
    def index() -> RedirectResponse:
        return RedirectResponse("/play")  # the login check sends the GM to /gm

    @app.get("/gm")
    def gm_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "gm.html")

    @app.get("/play")
    def play_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "play.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    # --- player API (filtered) ----------------------------------------------

    @app.get("/api/play/world")
    def play_world() -> dict[str, Any]:
        return world_payload(store.world, player=True)

    @app.get("/api/play/hex/{q}/{r}")
    def play_hex(q: int, r: int) -> dict[str, Any]:
        return hex_payload(store.world, cell_hex(q, r), player=True)

    @app.get("/api/play/pois")
    def play_pois() -> list[dict[str, Any]]:
        """Points of interest the party has discovered."""
        return poi_list(store.world, player=True)

    # --- GM API ---------------------------------------------------------

    @app.get("/api/gm/world")
    def gm_world() -> dict[str, Any]:
        return world_payload(store.world, player=False)

    @app.get("/api/gm/hex/{q}/{r}")
    def gm_hex(q: int, r: int) -> dict[str, Any]:
        return hex_payload(store.world, cell_hex(q, r), player=False)

    @app.patch("/api/gm/hex/{q}/{r}")
    async def gm_update_hex(q: int, r: int, body: NotesBody) -> dict[str, Any]:
        async with store.lock:
            h = cell_hex(q, r)
            cell = store.world.cells[h]
            if body.public_notes is not None:
                cell.public_notes = body.public_notes
            if body.private_notes is not None:
                cell.private_notes = body.private_notes
            store.schedule_save()
        await store.push_cells([h])
        return hex_payload(store.world, h, player=False)

    @app.post("/api/gm/reveal")
    async def gm_reveal(body: RevealBody) -> dict[str, int]:
        async with store.lock:
            changed: list[Hex] = []
            features = 0
            for q, r in body.hexes:
                h = Hex(q, r)
                cell = store.world.cells.get(h)
                if cell is None:
                    continue
                cell.reveal = body.level
                if body.features and body.level == Reveal.FULL:
                    for f in cell.features:
                        if not f.revealed:
                            f.revealed = True
                            features += 1
                changed.append(h)
            store.schedule_save()
        await store.push_cells(changed)
        return {"updated": len(changed), "features_revealed": features}

    @app.post("/api/gm/hex/{q}/{r}/features")
    async def gm_add_feature(q: int, r: int, body: NewFeatureBody) -> dict[str, Any]:
        async with store.lock:
            h = cell_hex(q, r)
            store.world.add_feature(h, Feature(**body.model_dump()))
            store.schedule_save()
        await store.push_cells([h])
        return hex_payload(store.world, h, player=False)

    @app.patch("/api/gm/features/{fid}")
    async def gm_update_feature(fid: str, body: FeatureUpdateBody) -> dict[str, Any]:
        async with store.lock:
            h, f, _ = find_feature(fid)
            for key, value in body.model_dump(exclude_none=True).items():
                setattr(f, key, value)
            store.schedule_save()
        await store.push_cells([h])
        return hex_payload(store.world, h, player=False)

    @app.delete("/api/gm/features/{fid}")
    async def gm_delete_feature(fid: str) -> dict[str, Any]:
        async with store.lock:
            h, f, parent = find_feature(fid)
            (parent.events if parent else store.world.cells[h].features).remove(f)
            store.schedule_save()
        await store.push_cells([h])
        return hex_payload(store.world, h, player=False)

    @app.post("/api/gm/features/{fid}/events")
    async def gm_attach_event(fid: str, body: NewFeatureBody) -> dict[str, Any]:
        """Attach an event to a location: it happens there, and goes wherever the location goes."""
        async with store.lock:
            h, location, parent = find_feature(fid)
            if parent is not None:
                raise HTTPException(400, "events can only be attached to a location, not to another event")
            location.events.append(Feature(**body.model_dump()))
            store.schedule_save()
        await store.push_cells([h])
        return hex_payload(store.world, h, player=False)

    # --- hex generator ------------------------------------------------------

    @app.get("/api/gm/tables")
    def gm_tables() -> dict[str, Any]:
        """What the hex generator can roll on (read fresh from the files)."""
        return load_pack(store.content).summary()

    @app.post("/api/gm/generate")
    def gm_generate(body: GenerateBody) -> dict[str, Any]:
        """Roll some options for a hex. Nothing changes until the GM uses one."""
        if body.type not in TYPES:
            raise HTTPException(400, f"type must be one of {', '.join(TYPES)}")
        h = cell_hex(body.q, body.r)
        biome = body.biome or store.world.cells[h].biome
        pack = load_pack(store.content)
        options, pool = roll_options(pack, body.type, biome, body.count, body.tier, body.tags,
                                     used=store.world.used_sources(), exclude=body.exclude)
        return {"biome": biome, "pool": pool, "options": options, "pack": pack.name,
                "problems": pack.problems}

    # --- party tokens -------------------------------------------------------

    def find_party(pid: str) -> Party:
        party = store.world.parties.get(pid)
        if party is None:
            raise HTTPException(404, "no such party")
        return party

    @app.get("/api/gm/parties")
    def gm_parties() -> list[dict[str, Any]]:
        return parties_payload(store.world)

    @app.post("/api/gm/parties")
    async def gm_new_party(body: PartyBody) -> dict[str, Any]:
        async with store.lock:
            party = Party(body.name, cell_hex(body.q, body.r), body.color)
            store.world.parties[party.id] = party
            store.schedule_save()
        await store.push_parties()
        return {"id": party.id}

    @app.patch("/api/gm/parties/{pid}")
    async def gm_update_party(pid: str, body: PartyUpdateBody) -> dict[str, Any]:
        async with store.lock:
            party = find_party(pid)
            if body.name is not None:
                party.name = body.name
            if body.color is not None:
                party.color = body.color
            if body.q is not None and body.r is not None:
                party.hex = cell_hex(body.q, body.r)
            store.schedule_save()
        await store.push_parties()
        return {"id": party.id}

    @app.delete("/api/gm/parties/{pid}")
    async def gm_delete_party(pid: str) -> dict[str, Any]:
        async with store.lock:
            store.world.parties.pop(find_party(pid).id)
            store.schedule_save()
        await store.push_parties()
        return {"deleted": pid}

    @app.get("/api/gm/pois")
    def gm_pois() -> list[dict[str, Any]]:
        return poi_list(store.world, player=False)

    @app.get("/api/gm/layers")
    def gm_layers() -> list[dict[str, Any]]:
        return layers_payload(store.world)

    @app.post("/api/gm/terrain")
    async def gm_set_terrain(body: TerrainBody) -> dict[str, int]:
        """Set the biome of hexes by hand. The rift can't be painted over or painted on."""
        world = store.world
        if body.biome not in world.biomes.biomes or body.biome == world.biomes.rift:
            raise HTTPException(400, "unknown biome")
        async with store.lock:
            changed = []
            for q, r in body.hexes:
                h = Hex(q, r)
                cell = world.cells.get(h)
                if cell is None or h in world.rift or cell.biome == body.biome:
                    continue
                cell.biome = body.biome
                changed.append(h)
            if changed:
                world.terrain_version += 1
                store.schedule_save()
        if changed:
            await store.push_cells(changed)
            await store.send("gm", {"type": "layers_stale"})
        return {"updated": len(changed)}

    def find_bubble(bid: str):
        bubble = store.world.bubbles.get(bid)
        if bubble is None:
            raise HTTPException(404, "no such bubble")
        return bubble

    @app.get("/api/gm/bubbles")
    def gm_bubbles() -> list[dict[str, Any]]:
        return bubbles_payload(store.world, player=False)

    @app.post("/api/gm/bubbles")
    async def gm_new_bubble(body: BubbleBody) -> dict[str, Any]:
        async with store.lock:
            b = store.world.add_bubble(body.name, {Hex(q, r) for q, r in body.hexes}, body.freeze_terrain)
            store.schedule_save()
        await store.push_bubbles()
        await store.push_cells(sorted(b.hexes))  # markers inside become "protected"
        return {"id": b.id, "name": b.name, "freeze_terrain": b.freeze_terrain, "size": len(b.hexes)}

    @app.patch("/api/gm/bubbles/{bid}")
    async def gm_update_bubble(bid: str, body: BubbleUpdateBody) -> dict[str, Any]:
        async with store.lock:
            b = find_bubble(bid)
            if body.name is not None:
                b.name = body.name
            if body.freeze_terrain is not None:
                b.freeze_terrain = body.freeze_terrain
            grid = store.world.grid
            touched = set()
            for q, r in body.add:
                if (c := grid.canon(Hex(q, r))) is not None:
                    b.hexes.add(c)
                    touched.add(c)
            for q, r in body.remove:
                if (c := grid.canon(Hex(q, r))) is not None:
                    b.hexes.discard(c)
                    touched.add(c)
            store.schedule_save()
        await store.push_bubbles()
        if touched:
            await store.push_cells(sorted(touched))
        return {"id": b.id, "name": b.name, "freeze_terrain": b.freeze_terrain, "size": len(b.hexes)}

    @app.delete("/api/gm/bubbles/{bid}")
    async def gm_delete_bubble(bid: str) -> dict[str, Any]:
        async with store.lock:
            b = store.world.bubbles.pop(find_bubble(bid).id)
            store.schedule_save()
        await store.push_bubbles()
        await store.push_cells(sorted(b.hexes))
        return {"deleted": b.id}

    def check_level(level: int) -> None:
        if not 1 <= level <= len(store.world.layer_radii):
            raise HTTPException(404, "no such layer")

    @app.get("/api/gm/layer/{level}/{q}/{r}")
    def gm_layer_cell(level: int, q: int, r: int) -> dict[str, Any]:
        check_level(level)
        return layer_cell_payload(store.world, level, Hex(q, r))

    @app.patch("/api/gm/layer/{level}/{q}/{r}")
    async def gm_update_layer_cell(level: int, q: int, r: int, body: RegionBody) -> dict[str, Any]:
        check_level(level)
        async with store.lock:
            info = store.world.regions.setdefault((level, Hex(q, r)), RegionInfo())
            for key, value in body.model_dump(exclude_none=True).items():
                setattr(info, key, value)
            store.schedule_save()
        await store.send("gm", {"type": "layer_name", "level": level, "hex": [q, r], "name": info.name})
        return layer_cell_payload(store.world, level, Hex(q, r))

    @app.post("/api/gm/displaced/{index}/place")
    async def gm_place_displaced(index: int, body: PlaceBody) -> dict[str, Any]:
        async with store.lock:
            h = cell_hex(body.q, body.r)
            if not 0 <= index < len(store.world.displaced):
                raise HTTPException(404, "no such displaced feature")
            store.world.place_displaced(index, h)
            store.schedule_save()
        await store.push_cells([h])
        await store.send("gm", {"type": "displaced", "displaced": world_payload_displaced(store.world)})
        return hex_payload(store.world, h, player=False)

    @app.post("/api/gm/storm")
    async def gm_storm(body: StormBody) -> dict[str, Any]:
        async with store.lock:
            report = await run_in_threadpool(run_storm, store.world, body.seed)
            await run_in_threadpool(store.save_now)
        await store.push_reload()
        return report.__dict__

    # --- world builder ------------------------------------------------------

    @app.get("/api/gm/builder/settings")
    def builder_settings() -> dict[str, Any]:
        """The live world's generation settings, as a starting point."""
        w = store.world
        return {
            "width": w.width,
            "height": w.height,
            "wrap": w.wrap,
            "layers": list(w.layer_radii),
            "seed": w.epoch_seed,
            "gen": w.gen_params.to_dict(),
            "rift": w.rift_params.to_dict(),
            "biomes": [
                {"id": b.id, "name": b.name, "color": b.color, "weight": b.weight}
                for b in w.biomes.biomes.values() if b.id != w.biomes.rift
            ],
        }

    def build_draft(recipe: dict[str, Any]) -> tuple[World, dict[str, Any] | None]:
        """Generate a draft world and, if asked, carry the live world's content into it."""
        draft = create_world(recipe["width"], recipe["height"], store.world.biomes,
                             GenParams.from_dict(recipe["gen"]), recipe["seed"], recipe["layers"],
                             RiftParams.from_dict(recipe["rift"]), recipe["wrap"])
        report = None
        if recipe["carry"] is not None:
            r = import_content(draft, export_content(store.world), CarryOptions.from_dict(recipe["carry"]))
            report = r.__dict__
        return draft, report

    @app.post("/api/gm/builder/preview")
    async def builder_preview(body: BuilderBody) -> dict[str, Any]:
        recipe = body.model_dump()
        recipe["seed"] = body.seed if body.seed is not None else new_seed()
        start = time.perf_counter()
        draft, report = await run_in_threadpool(build_draft, recipe)
        payload = await run_in_threadpool(world_payload, draft, False)
        store.draft, store.draft_recipe = draft, recipe
        return {"seed": recipe["seed"], "seconds": round(time.perf_counter() - start, 2),
                "carried": report, "world": payload}

    @app.post("/api/gm/builder/publish")
    async def builder_publish() -> dict[str, Any]:
        if store.draft is None:
            raise HTTPException(400, "generate a preview first")
        async with store.lock:
            report = None
            if store.draft_recipe and store.draft_recipe["carry"] is not None:
                # Rebuild from the same seed so content edited since the preview comes along too.
                store.draft, report = await run_in_threadpool(build_draft, store.draft_recipe)
            backup = store.path.with_name(
                f"{store.path.stem}.backup-{datetime.now():%Y%m%d-%H%M%S}{store.path.suffix}")
            store.flush()
            await run_in_threadpool(shutil.copy2, store.path, backup)
            store.world = store.draft
            store.draft = store.draft_recipe = None
            await run_in_threadpool(store.save_now)
        await store.push_reload()
        return {"published": True, "backup": backup.name, "carried": report}

    @app.get("/api/gm/export")
    def gm_export() -> JSONResponse:
        """Download the live world's content (features, notes, bubbles, names) as a file."""
        name = f"{store.path.stem}-content-{datetime.now():%Y%m%d-%H%M}.json"
        return JSONResponse(export_content(store.world),
                            headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.post("/api/gm/import")
    async def gm_import(body: ImportBody) -> dict[str, Any]:
        """Add content from an exported file to the live world."""
        async with store.lock:
            try:
                report = import_content(store.world, body.content, CarryOptions.from_dict(body.options))
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            await run_in_threadpool(store.save_now)
        await store.push_reload()
        return report.__dict__

    @app.post("/api/gm/builder/storm-settings")
    async def builder_storm_settings(body: StormSettingsBody) -> dict[str, Any]:
        """Use these terrain settings for future storms on the live world."""
        async with store.lock:
            store.world.gen_params = GenParams.from_dict(body.gen)
            store.schedule_save()
        return {"gen": store.world.gen_params.to_dict()}

    # --- live updates -------------------------------------------------------

    async def listen(ws: WebSocket, audience: str) -> None:
        acct = campaign.ws_account(ws, audience)
        if acct is None:
            await ws.close(code=4401)  # not logged in (or not the GM)
            return
        await ws.accept()
        store.clients[audience].add(ws)
        campaign.sockets[ws] = (acct.id, audience)
        player = acct.role == "player"
        if player:
            await campaign.push_players()  # the GM's Players list shows who's online
        try:
            while True:
                await ws.receive_text()  # we don't expect messages; this waits for disconnect
        except WebSocketDisconnect:
            pass
        finally:
            store.clients[audience].discard(ws)
            campaign.sockets.pop(ws, None)
            if player:
                await campaign.push_players()

    @app.websocket("/ws/gm")
    async def gm_updates(ws: WebSocket) -> None:
        await listen(ws, "gm")

    @app.websocket("/ws/play")
    async def play_updates(ws: WebSocket) -> None:
        await listen(ws, "play")

    return app


def serve(world_path: str | Path, host: str = "127.0.0.1", port: int = 8000,
          content: str | Path | None = None, campaign_dir: str | Path | None = None,
          public_url: str | None = None, dev: bool = False) -> None:
    import uvicorn

    # A short graceful-shutdown window: open browser tabs keep live connections,
    # and without this Ctrl+C can wait on them indefinitely.
    # proxy_headers: trust X-Forwarded-* only from this machine (Caddy or cloudflared).
    app = create_app(world_path, content, campaign_dir=campaign_dir, public_url=public_url, dev=dev)
    uvicorn.run(app, host=host, proxy_headers=True, forwarded_allow_ips="127.0.0.1", port=port, timeout_graceful_shutdown=2)
