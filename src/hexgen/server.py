"""The web server: a JSON API plus the GM and player pages.

Routes under /api/gm/ are for the GM; routes under /api/play/ are for players
and only ever return player-filtered data (see views.py). There is no login
yet: anyone who can reach the server can open /gm. Add auth before exposing
this beyond your own network.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from importlib import resources
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .hexmath import Hex
from .model import Feature, RegionInfo, Reveal, World
from .serialize import load_world, world_to_dict
from .storm import run_storm
from .views import hex_payload, layer_cell_payload, world_payload

STATIC_DIR = Path(str(resources.files("hexgen") / "web"))


class WorldStore:
    """Holds the live world in memory, saves it after each change, and tells
    connected browsers to refresh."""

    def __init__(self, path: Path):
        self.path = path
        self.world: World = load_world(path)
        self.lock = asyncio.Lock()
        self.clients: set[WebSocket] = set()

    def save(self) -> None:
        data = json.dumps(world_to_dict(self.world), indent=1)
        # Write to a temp file then swap it in, so a crash never leaves half a file.
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".hexgen-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, self.path)

    async def changed(self) -> None:
        await run_in_threadpool(self.save)
        dead = []
        for ws in self.clients:
            try:
                await ws.send_json({"type": "changed", "epoch": self.world.epoch})
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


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


class FeatureUpdateBody(BaseModel):
    kind: str | None = None
    name: str | None = None
    public_text: str | None = None
    private_text: str | None = None
    revealed: bool | None = None
    bubble: bool | None = None


class PlaceBody(BaseModel):
    q: int
    r: int


class StormBody(BaseModel):
    seed: int | None = None


def create_app(world_path: str | Path) -> FastAPI:
    store = WorldStore(Path(world_path))
    app = FastAPI(title="Hexgrid Generator")
    app.state.store = store

    def cell_hex(q: int, r: int) -> Hex:
        h = Hex(q, r)
        if h not in store.world.cells:
            raise HTTPException(404, "hex is not on the map")
        return h

    def find_feature(fid: str) -> tuple[Hex, Feature]:
        for h, cell in store.world.cells.items():
            for f in cell.features:
                if f.id == fid:
                    return h, f
        raise HTTPException(404, "feature not found")

    # --- pages ----------------------------------------------------------

    @app.get("/")
    def index() -> RedirectResponse:
        return RedirectResponse("/play")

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
            cell = store.world.cells[cell_hex(q, r)]
            if body.public_notes is not None:
                cell.public_notes = body.public_notes
            if body.private_notes is not None:
                cell.private_notes = body.private_notes
            await store.changed()
            return hex_payload(store.world, Hex(q, r), player=False)

    @app.post("/api/gm/reveal")
    async def gm_reveal(body: RevealBody) -> dict[str, int]:
        async with store.lock:
            count = 0
            for q, r in body.hexes:
                cell = store.world.cells.get(Hex(q, r))
                if cell is None:
                    continue
                cell.reveal = body.level
                if body.features and body.level == Reveal.FULL:
                    for f in cell.features:
                        f.revealed = True
                count += 1
            await store.changed()
            return {"updated": count}

    @app.post("/api/gm/hex/{q}/{r}/features")
    async def gm_add_feature(q: int, r: int, body: NewFeatureBody) -> dict[str, Any]:
        async with store.lock:
            h = cell_hex(q, r)
            store.world.add_feature(h, Feature(**body.model_dump()))
            await store.changed()
            return hex_payload(store.world, h, player=False)

    @app.patch("/api/gm/features/{fid}")
    async def gm_update_feature(fid: str, body: FeatureUpdateBody) -> dict[str, Any]:
        async with store.lock:
            h, f = find_feature(fid)
            for key, value in body.model_dump(exclude_none=True).items():
                setattr(f, key, value)
            await store.changed()
            return hex_payload(store.world, h, player=False)

    @app.delete("/api/gm/features/{fid}")
    async def gm_delete_feature(fid: str) -> dict[str, Any]:
        async with store.lock:
            h, f = find_feature(fid)
            store.world.cells[h].features.remove(f)
            await store.changed()
            return hex_payload(store.world, h, player=False)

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
            await store.changed()
            return layer_cell_payload(store.world, level, Hex(q, r))

    @app.post("/api/gm/displaced/{index}/place")
    async def gm_place_displaced(index: int, body: PlaceBody) -> dict[str, Any]:
        async with store.lock:
            h = cell_hex(body.q, body.r)
            if not 0 <= index < len(store.world.displaced):
                raise HTTPException(404, "no such displaced feature")
            store.world.place_displaced(index, h)
            await store.changed()
            return hex_payload(store.world, h, player=False)

    @app.post("/api/gm/storm")
    async def gm_storm(body: StormBody) -> dict[str, Any]:
        async with store.lock:
            report = await run_in_threadpool(run_storm, store.world, body.seed)
            await store.changed()
            return report.__dict__

    # --- live updates -------------------------------------------------------

    @app.websocket("/ws")
    async def updates(ws: WebSocket) -> None:
        await ws.accept()
        store.clients.add(ws)
        try:
            while True:
                await ws.receive_text()  # we don't expect messages; this waits for disconnect
        except WebSocketDisconnect:
            pass
        finally:
            store.clients.discard(ws)

    return app


def serve(world_path: str | Path, host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn

    uvicorn.run(create_app(world_path), host=host, port=port)
