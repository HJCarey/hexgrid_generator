"""Logins and character sheets: the campaign side of the server.

Accounts and sheets belong to the campaign, not to a world, so storms and
publishing a new world never touch them. They live in a campaign folder
(default: ``campaign/`` next to the world file):

    campaign/accounts.json     players, the GM, passphrase hashes, sessions (secret)
    campaign/sheets/*.json     one file per character sheet
    campaign/chat.jsonl        the session chat and dice rolls (see chat.py)

``install(app, ...)`` adds the login pages, the login check in front of every
GM and player route, the Players list for the GM, the sheet API and the chat.
"""

from __future__ import annotations

import asyncio
import copy
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from .auth import SESSION_DAYS, Account, AccountStore, AuthError
from .chat import ChatError, ChatLog, can_see
from .sheets import SheetError, SheetStore, apply_op, for_player, summary

COOKIE = "hexgen_session"
SAVE_DELAY = 1.0
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def default_campaign_dir(world_path: str | Path) -> Path:
    return Path(world_path).resolve().parent / "campaign"


class Campaign:
    def __init__(self, folder: Path, public_url: str | None = None):
        self.folder = folder
        self.public_url = public_url.rstrip("/") if public_url else None
        self.accounts = AccountStore(folder / "accounts.json")
        self.sheets = SheetStore(folder / "sheets")
        self.chat = ChatLog(folder / "chat.jsonl")
        self.lock = asyncio.Lock()
        self.sockets: dict[WebSocket, tuple[str, str]] = {}  # socket -> (account id, audience)
        self._save_task: asyncio.Task | None = None

    # --- saving -----------------------------------------------------------------

    def schedule_save(self) -> None:
        if self._save_task is None or self._save_task.done():
            self._save_task = asyncio.create_task(self._save_later())

    async def _save_later(self) -> None:
        await asyncio.sleep(SAVE_DELAY)
        async with self.lock:
            self.sheets.save_dirty()

    def flush(self) -> None:
        self.sheets.save_dirty()

    # --- who is asking --------------------------------------------------------------

    def allowed_origin(self, origin: str | None, host: str | None) -> bool:
        """Block other websites from acting through a logged-in browser."""
        if not origin:
            return True  # not a browser request (scripts, tests)
        netloc = urlsplit(origin).netloc
        if self.public_url and netloc == urlsplit(self.public_url).netloc:
            return True
        return bool(host) and netloc == host

    def account_for(self, cookies: dict[str, str]) -> Account | None:
        return self.accounts.session_account(cookies.get(COOKIE))

    def ws_account(self, ws: WebSocket, audience: str) -> Account | None:
        if not self.allowed_origin(ws.headers.get("origin"), ws.headers.get("host")):
            return None
        acct = self.account_for(ws.cookies)
        if acct is None or (audience == "gm" and acct.role != "gm"):
            return None
        return acct

    def base_url(self, request: Request) -> str:
        return self.public_url or str(request.base_url).rstrip("/")

    # --- live updates -------------------------------------------------------------

    async def _send(self, ws: WebSocket, msg: dict[str, Any]) -> None:
        try:
            await ws.send_json(msg)
        except Exception:
            self.sockets.pop(ws, None)

    async def push_sheet(self, doc: dict[str, Any], extra_accounts: tuple[str | None, ...] = ()) -> None:
        """Send a changed sheet to GM screens and to its owner only."""
        for ws, (aid, audience) in list(self.sockets.items()):
            if audience == "gm":
                await self._send(ws, {"type": "sheet", "sheet": doc})
            elif aid == doc["owner"]:
                await self._send(ws, {"type": "sheet", "sheet": for_player(doc)})
        if extra_accounts:  # the owner changed: both players' lists change
            await self.push_list({doc["owner"], *extra_accounts})

    async def push_list(self, accounts: set[str | None]) -> None:
        """Tell GM screens and these players that their list of sheets changed."""
        for ws, (aid, audience) in list(self.sockets.items()):
            if audience == "gm" or aid in accounts:
                await self._send(ws, {"type": "sheets_changed"})

    async def push_all(self, msg: dict[str, Any]) -> None:
        """Send to every logged-in screen, GM and players alike."""
        for ws in list(self.sockets):
            await self._send(ws, msg)

    async def push_chat(self, chat_msg: dict[str, Any]) -> None:
        """Send a new chat message to everyone allowed to see it."""
        for ws, (aid, audience) in list(self.sockets.items()):
            if can_see(chat_msg, aid, audience == "gm"):
                await self._send(ws, {"type": "chat", "message": chat_msg})

    async def push_players(self) -> None:
        for ws, (_, audience) in list(self.sockets.items()):
            if audience == "gm":
                await self._send(ws, {"type": "players_changed"})

    async def kick(self, account_id: str) -> None:
        """Close a player's live connections (after logout-everywhere or removal)."""
        for ws, (aid, _) in list(self.sockets.items()):
            if aid == account_id:
                self.sockets.pop(ws, None)
                try:
                    await ws.close(code=4401)
                except Exception:
                    pass

    def online(self) -> set[str]:
        return {aid for aid, _ in self.sockets.values()}


# --- request bodies -------------------------------------------------------------

class LoginBody(BaseModel):
    name: str
    passphrase: str


class JoinBody(BaseModel):
    token: str
    passphrase: str


class PlayerBody(BaseModel):
    name: str


class NewSheetBody(BaseModel):
    name: str = "New character"
    owner: str | None = None


class OwnerBody(BaseModel):
    owner: str | None = None


class OpsBody(BaseModel):
    ops: list[dict[str, Any]]


class ChatBody(BaseModel):
    text: str
    sheet: str | None = None  # the character the player is speaking as (default: their first)


def install(app: FastAPI, campaign: Campaign, static_dir: Path) -> None:
    accounts, sheets = campaign.accounts, campaign.sheets

    # --- the login check, in front of everything -----------------------------------

    @app.middleware("http")
    async def require_login(request: Request, call_next):
        path = request.url.path
        if request.method not in SAFE_METHODS and not campaign.allowed_origin(
                request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "request from another site was blocked"}, status_code=403)
        acct = campaign.account_for(request.cookies)
        request.state.account = acct
        is_page = path in ("/", "/gm", "/play")
        needs_gm = path == "/gm" or path.startswith("/api/gm/")
        needs_login = is_page or needs_gm or path.startswith("/api/play/")
        if needs_login and acct is None:
            if is_page:
                return RedirectResponse("/login", status_code=303)
            return JSONResponse({"detail": "Please log in"}, status_code=401)
        if needs_gm and acct.role != "gm":
            if is_page:
                return RedirectResponse("/play", status_code=303)
            return JSONResponse({"detail": "GM only"}, status_code=403)
        if path == "/":
            return RedirectResponse("/gm" if acct.role == "gm" else "/play", status_code=303)
        response = await call_next(request)
        if is_page:
            response.headers["Cache-Control"] = "no-store"
        return response

    def me(request: Request) -> Account:
        acct = request.state.account
        if acct is None:
            raise HTTPException(401, "Please log in")
        return acct

    def set_cookie(response: Response, request: Request, token: str) -> None:
        response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True,
                            samesite="lax", secure=request.url.scheme == "https", path="/")

    def logged_in(request: Request, acct: Account, token: str) -> JSONResponse:
        resp = JSONResponse({"name": acct.name, "role": acct.role,
                             "go": "/gm" if acct.role == "gm" else "/play"})
        set_cookie(resp, request, token)
        return resp

    # --- pages ------------------------------------------------------------------

    @app.get("/login")
    def login_page() -> FileResponse:
        return FileResponse(static_dir / "login.html")

    @app.get("/join/{token}")
    def join_page(token: str) -> FileResponse:
        return FileResponse(static_dir / "join.html", headers={"Referrer-Policy": "no-referrer"})

    # --- logging in -----------------------------------------------------------------

    @app.post("/api/auth/login")
    async def login(request: Request, body: LoginBody) -> JSONResponse:
        accounts.refresh()
        try:
            acct, token = accounts.login(body.name, body.passphrase)
        except AuthError as exc:
            await asyncio.sleep(0.5)
            raise HTTPException(401, str(exc)) from exc
        return logged_in(request, acct, token)

    @app.post("/api/auth/logout")
    def logout(request: Request) -> JSONResponse:
        accounts.end_session(request.cookies.get(COOKIE))
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(COOKIE, path="/")
        return resp

    @app.get("/api/auth/me")
    def whoami(request: Request) -> dict[str, Any]:
        acct = me(request)
        return {"id": acct.id, "name": acct.name, "role": acct.role}

    @app.get("/api/auth/invite/{token}")
    def invite_info(token: str) -> dict[str, Any]:
        acct = accounts.invite_account(token)
        if acct is None:
            raise HTTPException(404, "This invite link has expired or was already used. Ask your GM for a new one.")
        return {"name": acct.name}

    @app.post("/api/auth/join")
    async def join(request: Request, body: JoinBody) -> JSONResponse:
        try:
            acct = accounts.accept_invite(body.token, body.passphrase)
        except AuthError as exc:
            raise HTTPException(400, str(exc)) from exc
        await campaign.push_players()
        return logged_in(request, acct, accounts.start_session(acct))

    # --- the GM's players list ------------------------------------------------------

    def find_player(pid: str) -> Account:
        acct = accounts.accounts.get(pid)
        if acct is None or acct.role != "player":
            raise HTTPException(404, "player not found")
        return acct

    def invite_url(request: Request, token: str) -> str:
        return f"{campaign.base_url(request)}/join/{token}"

    @app.get("/api/gm/players")
    def gm_players() -> list[dict[str, Any]]:
        online = campaign.online()
        return [{**a.public(), "online": a.id in online} for a in accounts.players()]

    @app.post("/api/gm/players")
    async def gm_add_player(request: Request, body: PlayerBody) -> dict[str, Any]:
        try:
            acct = accounts.add(body.name)
        except AuthError as exc:
            raise HTTPException(400, str(exc)) from exc
        url = invite_url(request, accounts.new_invite(acct))
        await campaign.push_players()
        return {"player": acct.public(), "invite_url": url}

    @app.patch("/api/gm/players/{pid}")
    async def gm_rename_player(pid: str, body: PlayerBody) -> dict[str, Any]:
        acct = find_player(pid)
        try:
            accounts.rename(acct, body.name)
        except AuthError as exc:
            raise HTTPException(400, str(exc)) from exc
        await campaign.push_players()
        return acct.public()

    @app.post("/api/gm/players/{pid}/invite")
    async def gm_new_invite(request: Request, pid: str) -> dict[str, Any]:
        acct = find_player(pid)
        url = invite_url(request, accounts.new_invite(acct))
        await campaign.kick(acct.id)
        await campaign.push_players()
        return {"player": acct.public(), "invite_url": url}

    @app.post("/api/gm/players/{pid}/logout")
    async def gm_logout_player(pid: str) -> dict[str, Any]:
        acct = find_player(pid)
        accounts.end_sessions(acct)
        await campaign.kick(acct.id)
        await campaign.push_players()
        return acct.public()

    @app.delete("/api/gm/players/{pid}")
    async def gm_remove_player(pid: str) -> dict[str, Any]:
        acct = find_player(pid)
        async with campaign.lock:
            for doc in sheets.owned_by(acct.id):
                doc["owner"] = None
                sheets.touch(doc["id"])
            campaign.schedule_save()
        accounts.remove(acct)
        await campaign.kick(acct.id)
        await campaign.push_players()
        await campaign.push_list(set())
        return {"removed": pid}

    # --- character sheets -----------------------------------------------------------

    def find_sheet(sid: str) -> dict[str, Any]:
        doc = sheets.sheets.get(sid)
        if doc is None:
            raise HTTPException(404, "sheet not found")
        return doc

    def own_sheet(request: Request, sid: str) -> dict[str, Any]:
        doc = sheets.sheets.get(sid)
        if doc is None or doc["owner"] != me(request).id:
            raise HTTPException(404, "sheet not found")
        return doc

    async def apply(doc: dict[str, Any], ops: list[dict[str, Any]], gm: bool) -> dict[str, Any]:
        async with campaign.lock:
            data = copy.deepcopy(doc["data"])
            try:
                for op in ops:
                    apply_op(data, op, gm=gm)
            except SheetError as exc:
                raise HTTPException(400, str(exc)) from exc
            doc["data"] = data
            sheets.touch(doc["id"])
            campaign.schedule_save()
        await campaign.push_sheet(doc)
        return doc

    @app.get("/api/play/sheets")
    def play_sheets(request: Request) -> list[dict[str, Any]]:
        return [for_player(d) for d in sheets.owned_by(me(request).id)]

    @app.get("/api/play/sheets/{sid}")
    def play_sheet(request: Request, sid: str) -> dict[str, Any]:
        return for_player(own_sheet(request, sid))

    @app.patch("/api/play/sheets/{sid}")
    async def play_edit_sheet(request: Request, sid: str, body: OpsBody) -> dict[str, Any]:
        doc = await apply(own_sheet(request, sid), body.ops, gm=False)
        return for_player(doc)

    @app.get("/api/gm/sheets")
    def gm_sheets() -> list[dict[str, Any]]:
        return sorted((summary(d) for d in sheets.sheets.values()), key=lambda s: s["name"].casefold())

    def check_owner(owner: str | None) -> None:
        if owner is not None and owner not in accounts.accounts:
            raise HTTPException(400, "no such player")

    @app.post("/api/gm/sheets")
    async def gm_new_sheet(body: NewSheetBody) -> dict[str, Any]:
        check_owner(body.owner)
        async with campaign.lock:
            doc = sheets.create(body.name, body.owner)
        await campaign.push_list({body.owner})
        return doc

    @app.get("/api/gm/sheets/{sid}")
    def gm_sheet(sid: str) -> dict[str, Any]:
        return find_sheet(sid)

    @app.patch("/api/gm/sheets/{sid}")
    async def gm_edit_sheet(sid: str, body: OpsBody) -> dict[str, Any]:
        return await apply(find_sheet(sid), body.ops, gm=True)

    @app.put("/api/gm/sheets/{sid}/owner")
    async def gm_assign_sheet(sid: str, body: OwnerBody) -> dict[str, Any]:
        doc = find_sheet(sid)
        check_owner(body.owner)
        async with campaign.lock:
            old = doc["owner"]
            doc["owner"] = body.owner
            sheets.touch(sid)
            campaign.schedule_save()
        await campaign.push_sheet(doc, extra_accounts=(old,))
        return doc

    @app.delete("/api/gm/sheets/{sid}")
    async def gm_delete_sheet(sid: str) -> dict[str, Any]:
        doc = find_sheet(sid)
        async with campaign.lock:
            sheets.delete(sid)
        await campaign.push_list({doc["owner"]})
        return {"deleted": sid}

    # --- the session chat (everyone sees everything; only the GM can clear it) -------

    @app.get("/api/play/chat")
    def chat_history(request: Request) -> dict[str, Any]:
        acct = me(request)
        return {"messages": campaign.chat.recent(acct.id, acct.role == "gm")}

    def character_name(acct: Account, sheet_id: str | None) -> str | None:
        """The name of the character a player speaks as: the sheet they have open, or
        their first sheet. The GM speaks as themselves."""
        if acct.role == "gm":
            return None
        owned = sheets.owned_by(acct.id)
        doc = next((d for d in owned if d["id"] == sheet_id), owned[0] if owned else None)
        return (doc["data"].get("name") or "").strip() or None if doc else None

    @app.post("/api/play/chat")
    async def chat_post(request: Request, body: ChatBody) -> dict[str, Any]:
        acct = me(request)
        async with campaign.lock:
            try:
                msg = campaign.chat.post(acct.id, acct.name, acct.role, body.text,
                                         character=character_name(acct, body.sheet))
            except ChatError as exc:
                raise HTTPException(400, str(exc)) from exc
        await campaign.push_chat(msg)
        return msg

    @app.delete("/api/gm/chat")
    async def chat_clear() -> dict[str, Any]:
        async with campaign.lock:
            archived = campaign.chat.clear()
        await campaign.push_all({"type": "chat_cleared"})
        return {"cleared": True, "archived_as": archived}
