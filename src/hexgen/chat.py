"""The session chat and its dice roller.

The chat belongs to the campaign (like logins and sheets), so storms and new
worlds never touch it. It's one log file, ``campaign/chat.jsonl``, with one
message per line; new messages are added to the end. When the GM clears the
chat, the old file is renamed (``chat-YYYYMMDD-HHMMSS.jsonl``) rather than
deleted, so old sessions can still be read.

Rolls happen here on the server, so nobody can fake a result in their browser.
``/gmroll`` rolls secretly: only the GM and the person who rolled see it.
"""

from __future__ import annotations

import json
import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

MAX_TEXT = 1000  # characters per message
MAX_DICE = 100
MAX_SIDES = 1000
MAX_MOD = 1000
HISTORY = 500  # messages sent to a browser when it opens the chat

_rng = secrets.SystemRandom()

# /roll 3d6, /roll 3d4+4, /roll d20 - 1 stealth
ROLL_RE = re.compile(
    r"^\s*(?P<n>\d*)\s*d\s*(?P<sides>\d+)\s*(?:(?P<sign>[+-])\s*(?P<mod>\d+))?(?:\s+(?P<label>.*?))?\s*$",
    re.IGNORECASE)
ROLL_COMMANDS = ("/roll", "/r")
SECRET_COMMANDS = ("/gmroll", "/gr")

ROLL_HELP = ("Roll dice like /roll 3d6, /roll 3d4+4 or /roll 1d20-1 stealth, or use /gmroll "
             f"to roll where only the GM sees it (up to {MAX_DICE} dice with up to {MAX_SIDES} sides).")


class ChatError(ValueError):
    """A message or roll the chat can't accept. The text is shown to the sender."""


@dataclass
class Roll:
    count: int
    sides: int
    modifier: int
    label: str
    dice: list[int]

    @property
    def total(self) -> int:
        return sum(self.dice) + self.modifier

    @property
    def expr(self) -> str:
        mod = f"{self.modifier:+d}" if self.modifier else ""
        return f"{self.count}d{self.sides}{mod}"

    def to_dict(self) -> dict[str, Any]:
        return {"expr": self.expr, "count": self.count, "sides": self.sides,
                "modifier": self.modifier, "label": self.label, "dice": self.dice,
                "total": self.total}


def parse_roll(text: str) -> tuple[int, int, int, str]:
    """``"3d4+4 stealth"`` -> (3, 4, 4, "stealth"). Raises ChatError if it isn't a roll."""
    m = ROLL_RE.match(text)
    if not m:
        raise ChatError(ROLL_HELP)
    count = int(m["n"]) if m["n"] else 1
    sides = int(m["sides"])
    mod = int(m["mod"]) if m["mod"] else 0
    if m["sign"] == "-":
        mod = -mod
    if not 1 <= count <= MAX_DICE:
        raise ChatError(f"You can roll 1 to {MAX_DICE} dice at once.")
    if not 2 <= sides <= MAX_SIDES:
        raise ChatError(f"Dice need 2 to {MAX_SIDES} sides.")
    if abs(mod) > MAX_MOD:
        raise ChatError(f"The + or - number can be at most {MAX_MOD}.")
    return count, sides, mod, (m["label"] or "").strip()


def roll(text: str, rng: Any = _rng) -> Roll:
    count, sides, mod, label = parse_roll(text)
    return Roll(count, sides, mod, label, [rng.randint(1, sides) for _ in range(count)])


def split_command(text: str) -> tuple[str | None, str]:
    """``"/roll 3d6"`` -> ("/roll", "3d6"); plain text -> (None, text)."""
    if not text.startswith("/"):
        return None, text
    cmd, _, rest = text.partition(" ")
    return cmd.lower(), rest


def can_see(msg: dict[str, Any], viewer_id: str | None, gm: bool) -> bool:
    return gm or not msg.get("secret") or msg.get("author_id") == viewer_id


class ChatLog:
    """Messages in memory, mirrored to an append-only JSON-lines file."""

    def __init__(self, path: Path):
        self.path = path
        self.messages: list[dict[str, Any]] = []
        self._next = 1
        self.load()

    def load(self) -> None:
        self.messages = []
        if self.path.exists():
            with self.path.open(encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        self.messages.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue  # a line cut short by a crash; skip it
        self._next = max((m.get("id", 0) for m in self.messages), default=0) + 1

    def recent(self, viewer_id: str | None = None, gm: bool = True,
               limit: int = HISTORY) -> list[dict[str, Any]]:
        """The last messages this viewer may see (secret rolls: the GM and the roller only)."""
        return [m for m in self.messages if can_see(m, viewer_id, gm)][-limit:]

    def post(self, author_id: str, author: str, role: str, text: str,
             character: str | None = None) -> dict[str, Any]:
        """Add a message (or run a /roll). Returns the stored message.
        ``character`` is the name of the character the author is playing, if any."""
        text = text.strip()
        if not text:
            raise ChatError("The message is empty.")
        if len(text) > MAX_TEXT:
            raise ChatError(f"Messages can be at most {MAX_TEXT} characters.")
        msg: dict[str, Any] = {"id": self._next, "time": time.time(), "author_id": author_id,
                               "author": author, "role": role}
        if character:
            msg["character"] = character
        cmd, rest = split_command(text)
        if cmd in ROLL_COMMANDS or cmd in SECRET_COMMANDS:
            msg["kind"] = "roll"
            msg["roll"] = roll(rest).to_dict()
            if cmd in SECRET_COMMANDS:
                msg["secret"] = True
        elif cmd is not None:
            raise ChatError(f"Unknown command {cmd}. {ROLL_HELP}")
        else:
            msg["kind"] = "text"
            msg["text"] = text
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.messages.append(msg)
        self._next += 1
        return msg

    def clear(self) -> str | None:
        """Start a fresh chat. The old log is renamed, not deleted. Returns its new name."""
        archived = None
        if self.path.exists():
            if self.messages:
                dest = self.path.with_name(f"{self.path.stem}-{datetime.now():%Y%m%d-%H%M%S}{self.path.suffix}")
                n = 1
                while dest.exists():
                    n += 1
                    dest = dest.with_name(f"{self.path.stem}-{datetime.now():%Y%m%d-%H%M%S}-{n}{self.path.suffix}")
                self.path.rename(dest)
                archived = dest.name
            else:
                self.path.unlink()
        self.messages = []
        # Keep ids increasing so a browser never confuses old and new messages.
        return archived
