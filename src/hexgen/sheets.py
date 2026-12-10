"""Character sheets: 5e (2014 SRD) basics, for tracking only.

A sheet is a plain JSON document. The shape of a blank sheet (``blank_sheet``)
is also the schema: a change may only set a field that exists in the blank
sheet, and only to a value of the same kind (text, whole number or empty,
true/false). Lists (classes, attacks, spells, items) are changed row by row.

Nothing is calculated here. The sheet page shows ability modifiers and skill
totals, but only the numbers the players type are stored.

Sheets are saved one file per sheet in ``<campaign>/sheets/``.
"""

from __future__ import annotations

import copy
import json
import secrets
import time
from pathlib import Path
from typing import Any

from .storage import atomic_write_json

SCHEMA = 1
ABILITIES = ["str", "dex", "con", "int", "wis", "cha"]
SKILLS = {
    "acrobatics": "dex", "animal_handling": "wis", "arcana": "int", "athletics": "str",
    "deception": "cha", "history": "int", "insight": "wis", "intimidation": "cha",
    "investigation": "int", "medicine": "wis", "nature": "int", "perception": "wis",
    "performance": "cha", "persuasion": "cha", "religion": "int", "sleight_of_hand": "dex",
    "stealth": "dex", "survival": "wis",
}
CONDITIONS = ["blinded", "charmed", "deafened", "frightened", "grappled", "incapacitated",
              "invisible", "paralyzed", "petrified", "poisoned", "prone", "restrained",
              "stunned", "unconscious"]
MAX_TEXT = 20_000
MAX_ROWS = 500

# Fields players may not change (the GM can change everything).
GM_ONLY = {"gm_notes"}

# One blank row of each list.
ROWS: dict[str, dict[str, Any]] = {
    "classes": {"name": "", "level": 1},
    "attacks": {"name": "", "bonus": "", "damage": "", "notes": ""},
    "spells": {"level": 0, "name": "", "prepared": False, "notes": ""},
    "items": {"qty": 1, "name": "", "weight": None, "notes": ""},
}


def blank_sheet(name: str = "New character") -> dict[str, Any]:
    return {
        "name": name,
        "classes": [],
        "race": "", "background": "", "alignment": "", "xp": 0,
        "inspiration": False,
        "abilities": {a: 10 for a in ABILITIES},
        "prof_bonus": None,  # empty = worked out from level on the page
        "saves": {a: {"prof": False, "misc": 0} for a in ABILITIES},
        "skills": {s: {"prof": 0, "misc": 0} for s in SKILLS},  # prof: 0 none, 1 proficient, 2 expertise
        "passive_perception_misc": 0,
        "combat": {
            "ac": 10, "initiative": 0, "speed": 30,
            "hp": {"max": 0, "current": 0, "temp": 0},
            "hit_dice": {"total": "", "remaining": 0},
            "death_saves": {"success": 0, "fail": 0},
        },
        "conditions": {c: False for c in CONDITIONS},
        "exhaustion": 0,
        "attacks": [],
        "spellcasting": {
            "class": "", "ability": "", "save_dc": None, "attack_bonus": "",
            "slots": {str(lvl): {"total": 0, "used": 0} for lvl in range(1, 10)},
        },
        "spells": [],
        "coins": {"cp": 0, "sp": 0, "ep": 0, "gp": 0, "pp": 0},
        "items": [],
        "proficiencies": "", "features": "",
        "personality": {"traits": "", "ideals": "", "bonds": "", "flaws": "",
                        "backstory": "", "appearance": ""},
        "player_notes": "",
        "gm_notes": "",
    }


_TEMPLATE = blank_sheet()


class SheetError(ValueError):
    pass


def _check_value(template: Any, value: Any, where: str) -> Any:
    """Return value if it is the same kind as template, else raise."""
    if isinstance(template, bool):
        if not isinstance(value, bool):
            raise SheetError(f"{where} must be true or false")
    elif template is None or isinstance(template, int):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
            raise SheetError(f"{where} must be a whole number or empty")
        if value is not None and abs(value) > 10**9:
            raise SheetError(f"{where} is too large")
    elif isinstance(template, str):
        if not isinstance(value, str):
            raise SheetError(f"{where} must be text")
        if len(value) > MAX_TEXT:
            raise SheetError(f"{where} is too long")
    else:
        raise SheetError(f"{where} can't be set directly")
    return value


def _walk(template: Any, sheet: Any, path: str) -> tuple[Any, Any, str]:
    """Find (template value, parent container in sheet, last key) for a dotted path."""
    parts = path.split(".")
    t, s = template, sheet
    for part in parts[:-1]:
        if not isinstance(t, dict) or part not in t:
            raise SheetError(f"unknown field {path}")
        t, s = t[part], s.setdefault(part, copy.deepcopy(t[part]))
    last = parts[-1]
    if not isinstance(t, dict) or last not in t:
        raise SheetError(f"unknown field {path}")
    return t[last], s, last


def _row(sheet: dict[str, Any], lst: str, row_id: str) -> tuple[list, int]:
    rows = sheet.get(lst, [])
    for i, row in enumerate(rows):
        if row.get("id") == row_id:
            return rows, i
    raise SheetError("that row no longer exists")


def apply_op(sheet: dict[str, Any], op: dict[str, Any], gm: bool) -> None:
    """Apply one change to a sheet's data, in place. Raises SheetError if it isn't allowed.

    Changes:
      {"op": "set", "path": "combat.hp.current", "value": 17}
      {"op": "add", "list": "items", "value": {...partial row...}}   -> new row gets an id
      {"op": "remove", "list": "items", "id": "..."}
      {"op": "move", "list": "items", "id": "...", "to": 0}
      {"op": "set_row", "list": "items", "id": "...", "field": "qty", "value": 2}
    """
    kind = op.get("op")
    if kind == "set":
        path = op.get("path")
        if not isinstance(path, str):
            raise SheetError("missing path")
        if path.split(".")[0] in GM_ONLY and not gm:
            raise SheetError("only the GM can change that")
        if path.split(".")[0] in ROWS:
            raise SheetError("use row changes for lists")
        template, parent, key = _walk(_TEMPLATE, sheet, path)
        parent[key] = _check_value(template, op.get("value"), path)
        return
    lst = op.get("list")
    if lst not in ROWS:
        raise SheetError("unknown list")
    rows = sheet.setdefault(lst, [])
    if kind == "add":
        if len(rows) >= MAX_ROWS:
            raise SheetError("that list is full")
        row = dict(ROWS[lst])
        for k, v in (op.get("value") or {}).items():
            if k not in ROWS[lst]:
                raise SheetError(f"unknown field {lst}.{k}")
            row[k] = _check_value(ROWS[lst][k], v, f"{lst}.{k}")
        row["id"] = secrets.token_hex(4)
        rows.append(row)
    elif kind == "remove":
        rows, i = _row(sheet, lst, op.get("id"))
        rows.pop(i)
    elif kind == "move":
        rows, i = _row(sheet, lst, op.get("id"))
        to = op.get("to")
        if not isinstance(to, int) or isinstance(to, bool):
            raise SheetError("move needs a position")
        rows.insert(max(0, min(to, len(rows) - 1)), rows.pop(i))
    elif kind == "set_row":
        rows, i = _row(sheet, lst, op.get("id"))
        fname = op.get("field")
        if fname not in ROWS[lst]:
            raise SheetError(f"unknown field {lst}.{fname}")
        rows[i][fname] = _check_value(ROWS[lst][fname], op.get("value"), f"{lst}.{fname}")
    else:
        raise SheetError("unknown change")


class SheetStore:
    """All character sheets, kept in memory and saved one file each."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.sheets: dict[str, dict[str, Any]] = {}
        self.dirty: set[str] = set()
        if folder.exists():
            for f in sorted(folder.glob("*.json")):
                try:
                    doc = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if isinstance(doc, dict) and "id" in doc:
                    self.sheets[doc["id"]] = upgrade(doc)

    def _file(self, sid: str) -> Path:
        return self.folder / f"{sid}.json"

    def create(self, name: str, owner: str | None = None) -> dict[str, Any]:
        sid = "sh_" + secrets.token_hex(6)
        doc = {"id": sid, "schema": SCHEMA, "owner": owner, "version": 1,
               "updated": time.time(), "data": blank_sheet(name.strip()[:200] or "New character")}
        self.sheets[sid] = doc
        self.save(sid)
        return doc

    def touch(self, sid: str) -> None:
        doc = self.sheets[sid]
        doc["version"] += 1
        doc["updated"] = time.time()
        self.dirty.add(sid)

    def save(self, sid: str) -> None:
        self.dirty.discard(sid)
        if sid in self.sheets:
            atomic_write_json(self._file(sid), self.sheets[sid])

    def save_dirty(self) -> None:
        for sid in list(self.dirty):
            self.save(sid)

    def delete(self, sid: str) -> None:
        """Remove a sheet. Its file is moved to sheets/deleted/ rather than destroyed."""
        self.sheets.pop(sid)
        self.dirty.discard(sid)
        f = self._file(sid)
        if f.exists():
            bin_ = self.folder / "deleted"
            bin_.mkdir(exist_ok=True)
            f.replace(bin_ / f"{sid}-{int(time.time())}.json")

    def owned_by(self, account_id: str) -> list[dict[str, Any]]:
        return sorted((d for d in self.sheets.values() if d["owner"] == account_id),
                      key=lambda d: d["data"]["name"].casefold())


def upgrade(doc: dict[str, Any]) -> dict[str, Any]:
    """Fill in any fields added since this sheet was saved."""
    def merge(template: Any, value: Any) -> Any:
        if isinstance(template, dict):
            value = value if isinstance(value, dict) else {}
            return {**value, **{k: merge(t, value.get(k, copy.deepcopy(t))) for k, t in template.items()}}
        return value
    doc["data"] = merge(_TEMPLATE, doc.get("data", {}))
    doc.setdefault("owner", None)
    doc.setdefault("version", 1)
    doc.setdefault("updated", time.time())
    doc["schema"] = SCHEMA
    return doc


def for_player(doc: dict[str, Any]) -> dict[str, Any]:
    """A sheet as its player sees it: without the GM's notes."""
    out = copy.deepcopy(doc)
    for k in GM_ONLY:
        out["data"].pop(k, None)
    return out


def summary(doc: dict[str, Any]) -> dict[str, Any]:
    d = doc["data"]
    return {
        "id": doc["id"], "owner": doc["owner"], "version": doc["version"], "name": d["name"],
        "classes": " / ".join(f"{c['name']} {c['level']}".strip() for c in d["classes"]),
        "hp": d["combat"]["hp"], "ac": d["combat"]["ac"],
    }
