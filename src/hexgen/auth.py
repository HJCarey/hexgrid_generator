"""Player accounts, passphrases, invite links and login sessions.

Kept deliberately small: a handful of trusted players and one GM. Uses only the
standard library.

- Passphrases are hashed with scrypt and a random salt; the plain text is never stored.
- Invite links and session cookies are random tokens. Only their SHA-256 hashes are
  stored, so a copy of accounts.json can't be used to log in.
- Sessions live on the server, so the GM can log a player out everywhere.
- Failed logins are rate-limited per name (in memory).

Everything is saved in ``<campaign>/accounts.json``. Treat that file as secret.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .storage import atomic_write_json

SESSION_DAYS = 90
INVITE_DAYS = 7
MIN_PASSPHRASE = 8
MAX_NAME = 40
LOCKOUT_FAILS = 5
LOCKOUT_SECONDS = 60
LAST_SEEN_EVERY = 300  # seconds; how often "last seen" is refreshed

_SCRYPT = {"n": 2**14, "r": 8, "p": 1}


def hash_passphrase(passphrase: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(passphrase.encode(), salt=salt, dklen=32, **_SCRYPT)
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${salt.hex()}${digest.hex()}"


def check_passphrase(passphrase: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        assert algo == "scrypt"
        test = hashlib.scrypt(passphrase.encode(), salt=bytes.fromhex(salt), dklen=32,
                              n=int(n), r=int(r), p=int(p))
    except Exception:
        return False
    return hmac.compare_digest(test.hex(), digest)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AuthError(Exception):
    """Something the user did wrong; the message is safe to show them."""


@dataclass
class Account:
    id: str
    name: str
    role: str = "player"  # "player" | "gm"
    pw: str | None = None
    invite: dict[str, Any] | None = None  # {"hash": ..., "expires": ...}
    created: float = field(default_factory=time.time)
    last_seen: float | None = None

    def public(self) -> dict[str, Any]:
        """What the GM's Players list shows (no secrets)."""
        return {
            "id": self.id, "name": self.name, "role": self.role,
            "has_passphrase": self.pw is not None,
            "invite_pending": bool(self.invite and self.invite["expires"] > time.time()),
            "invite_expires": self.invite["expires"] if self.invite else None,
            "created": self.created, "last_seen": self.last_seen,
        }


class AccountStore:
    def __init__(self, path: Path):
        self.path = path
        self.accounts: dict[str, Account] = {}
        self.sessions: dict[str, dict[str, Any]] = {}  # token hash -> {account, expires}
        self._fails: dict[str, list[float]] = {}
        self._mtime = 0.0
        self.load()

    # --- persistence ----------------------------------------------------------

    def load(self) -> None:
        if not self.path.exists():
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.accounts = {a["id"]: Account(**a) for a in data.get("accounts", [])}
        self.sessions = data.get("sessions", {})
        self._mtime = self.path.stat().st_mtime

    def refresh(self) -> None:
        """Pick up changes made by `hexgen gm-password` while the server runs."""
        if self.path.exists() and self.path.stat().st_mtime > self._mtime + 1e-6:
            self.load()

    def save(self) -> None:
        now = time.time()
        self.sessions = {h: s for h, s in self.sessions.items() if s["expires"] > now}
        data = {"accounts": [a.__dict__ for a in self.accounts.values()], "sessions": self.sessions}
        atomic_write_json(self.path, data, private=True)
        self._mtime = self.path.stat().st_mtime

    # --- accounts -------------------------------------------------------------

    def by_name(self, name: str) -> Account | None:
        key = name.strip().casefold()
        return next((a for a in self.accounts.values() if a.name.casefold() == key), None)

    def gm(self) -> Account | None:
        return next((a for a in self.accounts.values() if a.role == "gm"), None)

    def players(self) -> list[Account]:
        return sorted((a for a in self.accounts.values() if a.role == "player"),
                      key=lambda a: a.name.casefold())

    def _check_name(self, name: str, ignore: Account | None = None) -> str:
        name = " ".join(name.split())
        if not name:
            raise AuthError("Name can't be empty")
        if len(name) > MAX_NAME:
            raise AuthError(f"Name is too long (max {MAX_NAME} characters)")
        other = self.by_name(name)
        if other is not None and other is not ignore:
            raise AuthError(f"There's already someone called {other.name}")
        return name

    def add(self, name: str, role: str = "player") -> Account:
        acct = Account(id="acct_" + secrets.token_hex(6), name=self._check_name(name), role=role)
        self.accounts[acct.id] = acct
        self.save()
        return acct

    def rename(self, acct: Account, name: str) -> None:
        acct.name = self._check_name(name, ignore=acct)
        self.save()

    def remove(self, acct: Account) -> None:
        self.end_sessions(acct, save=False)
        del self.accounts[acct.id]
        self.save()

    def set_passphrase(self, acct: Account, passphrase: str) -> None:
        if len(passphrase) < MIN_PASSPHRASE:
            raise AuthError(f"Use at least {MIN_PASSPHRASE} characters")
        acct.pw = hash_passphrase(passphrase)
        self.save()

    def set_gm(self, name: str, passphrase: str) -> Account:
        """Create the GM account, or change the GM's name and passphrase."""
        acct = self.gm()
        if acct is None:
            acct = self.add(name, role="gm")
        else:
            self.rename(acct, name)
        self.set_passphrase(acct, passphrase)
        self.end_sessions(acct)
        return acct

    # --- invites --------------------------------------------------------------

    def new_invite(self, acct: Account) -> str:
        """Make a one-time join link token. Replaces the passphrase and logs the player out."""
        token = secrets.token_urlsafe(32)
        acct.invite = {"hash": token_hash(token), "expires": time.time() + INVITE_DAYS * 86400}
        acct.pw = None
        self.end_sessions(acct, save=False)
        self.save()
        return token

    def invite_account(self, token: str) -> Account | None:
        h = token_hash(token)
        for a in self.accounts.values():
            if a.invite and hmac.compare_digest(a.invite["hash"], h) and a.invite["expires"] > time.time():
                return a
        return None

    def accept_invite(self, token: str, passphrase: str) -> Account:
        acct = self.invite_account(token)
        if acct is None:
            raise AuthError("This invite link has expired or was already used. Ask your GM for a new one.")
        if len(passphrase) < MIN_PASSPHRASE:
            raise AuthError(f"Use at least {MIN_PASSPHRASE} characters")
        acct.pw = hash_passphrase(passphrase)
        acct.invite = None
        self.save()
        return acct

    # --- login and sessions ---------------------------------------------------

    def _locked(self, key: str) -> bool:
        now = time.time()
        fails = [t for t in self._fails.get(key, []) if t > now - LOCKOUT_SECONDS]
        self._fails[key] = fails
        return len(fails) >= LOCKOUT_FAILS

    def login(self, name: str, passphrase: str) -> tuple[Account, str]:
        key = name.strip().casefold()
        if self._locked(key):
            raise AuthError("Too many wrong tries. Wait a minute and try again.")
        acct = self.by_name(name)
        ok = check_passphrase(passphrase, acct.pw if acct else None)
        if acct is None:
            # Spend the same time as a real check, so timing doesn't reveal which names exist.
            check_passphrase(passphrase, "scrypt$16384$8$1$00$00")
        if not ok or acct is None:
            if len(self._fails) > 10_000:
                self._fails.clear()
            self._fails.setdefault(key, []).append(time.time())
            raise AuthError("Wrong name or passphrase")
        self._fails.pop(key, None)
        return acct, self.start_session(acct)

    def start_session(self, acct: Account) -> str:
        token = secrets.token_urlsafe(32)
        self.sessions[token_hash(token)] = {"account": acct.id, "expires": time.time() + SESSION_DAYS * 86400}
        acct.last_seen = time.time()
        self.save()
        return token

    def session_account(self, token: str | None) -> Account | None:
        if not token:
            return None
        s = self.sessions.get(token_hash(token))
        if s is None or s["expires"] < time.time():
            return None
        acct = self.accounts.get(s["account"])
        if acct is not None and (acct.last_seen or 0) < time.time() - LAST_SEEN_EVERY:
            acct.last_seen = time.time()
            self.save()
        return acct

    def end_session(self, token: str | None) -> None:
        if token and self.sessions.pop(token_hash(token), None):
            self.save()

    def end_sessions(self, acct: Account, save: bool = True) -> None:
        self.sessions = {h: s for h, s in self.sessions.items() if s["account"] != acct.id}
        if save:
            self.save()
