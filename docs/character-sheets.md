# Character Sheets and Player Login — Design Proposal

Status: **proposal, nothing decided yet.** Questions for Jake are at the bottom. No app code
has been written for this.

## Goal

- A **Characters** tab in both the GM view and the player view.
- Sheets are 5e (2014) basics from the SRD. **Tracking only**: no rules automation, no dice
  math, nothing computed for you unless we agree on a tiny display helper (see Q4).
- The GM can create, edit and delete any sheet, and assigns each sheet to a player.
- All data lives on the host. The player's browser keeps only a login cookie, so a returning
  player gets the same character on any device.
- That needs a login, so this doc covers both. Login has to come first, because sheets hang off
  player accounts.

Target setting: a few trusted friends, the server running on Jake's tower PC or a home server,
the game itself run over Discord. "Reasonably safe", not "PayPal".

---

## Part 1: Login

### What we're protecting against

Being realistic about the threats keeps this small:

| Threat | Matters? | Why |
|---|---|---|
| A friend opens `/gm` and sees the whole map | **Yes** | Spoils the game. Today anyone who can reach the server can do this. |
| A friend edits someone else's sheet, by accident or as a joke | Yes, mildly | Each player should only change their own sheet. |
| A stranger on the internet finds the server | **Yes, if exposed beyond the LAN** | Bots scan the whole internet for open ports within hours. The GM view can delete the world. |
| Someone steals passwords off the wire | Only beyond the LAN | Needs HTTPS. Covered in Part 3. |
| A determined attacker | No | Out of scope. We're not a bank. |

So the real requirements are: the GM view needs a password, each player has their own login,
and anything reachable from the internet goes over HTTPS.

### Options considered

**A. Name only (pick your name from a list, no password).**
Simplest possible. Fine on a home LAN with friends, but anyone can pick anyone's name, and it's
unsafe the moment the server is reachable from outside. Not recommended on its own.

**B. One shared table password, then pick your name.**
Keeps strangers out. Friends can still pose as each other, and if the password leaks you have
to change it for everyone.

**C. Player picks a name and passphrase, the GM approves new accounts.**
Familiar sign-up flow, but more screens to build (sign up, pending approval, approve).

**D. GM-issued invite links, then each player sets a passphrase. (Recommended.)**
1. The GM adds "Sam" in the Players list and gets a one-time invite link, e.g.
   `https://…/join/Xk3…`, which they paste into Discord DMs.
2. Sam opens it, sets a passphrase (any length of 8+ characters; a short phrase is fine), and is
   logged in.
3. The browser stays logged in for 90 days. Sam rarely sees the login screen again.
4. Forgotten passphrase or new phone: the GM clicks **New link** for Sam. That replaces the
   passphrase and logs Sam out everywhere.

Why D: no sign-up page for strangers to find, no approval queue, the GM decides who exists, and
"forgot my password" is one click for the GM instead of a feature to build. It's about the same
amount of work as C.

### The GM's own login

- The GM is just an account with the `gm` role, logged in the same way.
- The first time `hexgen serve` runs with no GM account, it asks for a GM password in the
  terminal (or `hexgen gm-password` sets or changes it later). If you lock yourself out, that
  command is the fix, since only someone at the host machine can run it.
- **No "localhost is automatically GM" shortcut.** It's tempting, but behind a tunnel or
  reverse proxy every request looks like it comes from localhost, which would hand the GM view
  to the internet.

### How it works under the hood

Only Python's standard library is needed, no new dependencies.

- **Passphrases** are stored hashed with `hashlib.scrypt` and a random salt per account. The
  plain passphrase is never stored or logged.
- **Invite links** are random 32-byte tokens (`secrets.token_urlsafe`), used once, expiring
  after 7 days. Only a hash of the token is stored.
- **Sessions**: on login the server makes a random session token, stores its hash with the
  account and an expiry, and sets it as a cookie that is `HttpOnly` (page scripts can't read
  it), `SameSite=Lax`, and `Secure` when running over HTTPS. Storing sessions server-side means
  the GM can **log someone out everywhere** or **remove a player** instantly.
- **Who can reach what**:
  - `/api/gm/*` and `/ws/gm` need the `gm` role.
  - `/api/play/*` and `/ws/play` need any logged-in account.
  - `/gm` and `/play` send you to `/login` if you're not logged in. Logging in as the GM goes
    to `/gm`; a player goes to `/play`. The GM can still open `/play` to check the players'
    view.
  - `/login`, `/join/{token}` and the static files are open.
  The existing split into `/api/gm` and `/api/play` was made for exactly this, so the guard is
  one dependency per router rather than a change to every route.
- **Cross-site protection**: changes must be JSON requests, and the server checks the `Origin`
  header on requests that change things and on WebSocket connections. Together with
  `SameSite=Lax` this stops another website from acting through a logged-in player's browser.
- **Guessing passphrases**: after 5 failed logins for a name, that name waits a minute before
  trying again. Kept in memory; a restart clears it.
- **Interactive API docs** (`/docs`) are turned off unless `--dev` is passed.

### Where it's stored

Accounts and sheets are **campaign data**, not world data: publishing a new world or running a
storm must never touch them. So they live in a campaign folder next to the world file
(`--campaign DIR`, default `./campaign/` beside the world):

```
campaign/
  accounts.json      players, roles, passphrase hashes, sessions, invites (secret: don't share)
  sheets/
    3f9a…-brakka.json   one file per character sheet
```

Same saving approach as the world: atomic writes, batched about a second after edits, and the
previous version kept as `.bak`. One file per sheet keeps saves small, makes a single sheet
easy to copy or back up, and avoids rewriting everyone's sheet for one HP change.

---

## Part 2: Character sheets

### Ownership rules

- A sheet has an **owner**: one player account, or nobody (an unassigned or NPC sheet).
- The GM creates sheets, edits any field of any sheet, assigns or reassigns the owner, and
  deletes sheets (with a confirm, and a `.deleted` copy kept on disk).
- A player sees and edits the sheet(s) assigned to them. Whether they can see other players'
  sheets is Q3.
- A **GM notes** field on each sheet is never sent to players (filtered server-side, like hex
  private notes).
- Edits are pushed live: when the GM changes Sam's HP, Sam's screen updates, and vice versa.

### What's on a sheet (from the 5e SRD 5.1)

Everything is a plain field you type into or tick. Nothing is calculated.

**Header**: character name, class(es) and levels (a list, so multiclassing is just two rows),
race, background, alignment, experience points, inspiration (checkbox).

**Abilities**: STR, DEX, CON, INT, WIS, CHA, each with a score and a modifier field.

**Saves and skills**: for each of the 6 saves and 18 skills, a proficiency marker
(none / proficient / expertise) and a bonus field. Also proficiency bonus and passive
Perception.

**Combat**: armor class, initiative, speed, hit point maximum, current HP, temporary HP,
hit dice (total and remaining, e.g. `3d10`), death saves (3 successes, 3 failures).

**Conditions**: the 14 SRD conditions as toggles (blinded, charmed, …, unconscious), plus
exhaustion level 0–6. Shown as badges on the sheet header so they're easy to spot.

**Attacks**: a list of rows: name, attack bonus, damage and type, notes.

**Spellcasting** (collapsed unless used): spellcasting class, ability, spell save DC, spell
attack bonus; slots for levels 1–9 as total and used (tick boxes); a spell list with level,
name, prepared checkbox and notes.

**Equipment**: coins (CP, SP, EP, GP, PP); an item list with quantity, name, weight and notes.

**Proficiencies and languages**, **features and traits**: free text.

**Personality**: traits, ideals, bonds, flaws, backstory, appearance: free text.

**Player notes** (the player's own scratchpad) and **GM notes** (GM only).

Text from the SRD that we use for labels and suggestions (skill names and their abilities, the
condition list, class and race names offered as suggestions but not enforced) goes in a data
file, `src/hexgen/data/srd5e.toml`. The SRD 5.1 is licensed CC-BY-4.0, so the README gets the
attribution line it asks for. We use only names and labels, not rules text.

### Sheet data format

```json
{
  "id": "3f9a…",
  "owner": "acct_sam",          // or null
  "version": 42,                // goes up on every change
  "updated": "2026-12-10T05:30:00Z",
  "name": "Brakka",
  "classes": [{"name": "Fighter", "level": 3}],
  "race": "Dwarf", "background": "Soldier", "alignment": "LN", "xp": 900,
  "inspiration": false,
  "abilities": {"str": {"score": 16, "mod": 3}, "dex": {"score": 12, "mod": 1}, …},
  "saves":  {"str": {"prof": true, "bonus": 5}, …},
  "skills": {"athletics": {"prof": "proficient", "bonus": 5}, …},
  "combat": {"ac": 18, "initiative": 1, "speed": 25,
             "hp": {"max": 28, "current": 21, "temp": 0},
             "hit_dice": {"total": "3d10", "remaining": 2},
             "death_saves": {"success": 0, "fail": 0}},
  "conditions": ["poisoned"], "exhaustion": 0,
  "attacks": [{"name": "Warhammer", "bonus": "+5", "damage": "1d8+3 bludgeoning", "notes": "versatile"}],
  "spellcasting": null,
  "coins": {"cp": 0, "sp": 4, "ep": 0, "gp": 37, "pp": 0},
  "items": [{"qty": 1, "name": "Chain mail", "weight": 55, "notes": ""}],
  "proficiencies": "…", "features": "…",
  "personality": {"traits": "…", "ideals": "…", "bonds": "…", "flaws": "…",
                  "backstory": "…", "appearance": "…"},
  "player_notes": "…",
  "gm_notes": "…"               // never sent to players
}
```

Fields are deliberately loose (attack bonus is text, not a number) because it's a tracker, not
a rules engine. A `schema` number at the top lets us migrate old sheets later.

### Saving edits and two people editing at once

- The browser sends small changes, one field at a time:
  `PATCH /api/play/sheets/{id}` with `{"path": "combat.hp.current", "value": 17}`.
- The server checks the path is an allowed field (and that players aren't writing `gm_notes`
  or `owner`), applies it, bumps `version`, saves, and pushes the change to the sheet's owner
  and the GM.
- If the GM and the player change **different** fields at the same moment, both stick. If they
  change the **same** field, the later one wins and the other screen updates to show it. For a
  handful of people that's fine; no locking needed.
- Lists (items, attacks, spells) get add, remove and move operations by row id, so two people
  adding items at once don't overwrite each other.

### API sketch

| Route | Who | Does |
|---|---|---|
| `GET /api/play/me` | player | who am I, my sheets |
| `GET /api/play/sheets/{id}` | owner | full sheet minus GM notes |
| `PATCH /api/play/sheets/{id}` | owner | change one field / list row |
| `GET /api/gm/sheets` | GM | all sheets (summary list) |
| `POST /api/gm/sheets` | GM | new blank sheet |
| `GET/PATCH/DELETE /api/gm/sheets/{id}` | GM | any sheet, including owner and GM notes |
| `GET/POST /api/gm/players` | GM | list / add players (returns invite link) |
| `POST /api/gm/players/{id}/invite` | GM | new invite link (resets passphrase, logs out) |
| `POST /api/gm/players/{id}/logout` | GM | end all of that player's sessions |
| `DELETE /api/gm/players/{id}` | GM | remove a player (their sheets become unassigned) |
| `POST /login`, `POST /logout`, `GET/POST /join/{token}` | anyone | login flow |

Sheet changes go out over the existing `/ws/gm` and `/ws/play` sockets as
`{"type": "sheet", "id": …, "changes": […]}`. Today every player socket gets the same
messages; with logins the server knows which account each socket belongs to, so sheet
updates go only to the owner (and the GM).

### Screens

**Login page** (`/login`): name and passphrase, nothing else. **Join page** (`/join/…`): "Welcome,
Sam. Choose a passphrase", twice.

**Player view**: a new top-level tab bar, **Map | Character**. The Character tab shows the
player's sheet as a single scrolling page laid out in cards (Header, Abilities, Combat, …) that
stacks into one column on a phone. HP has big − / + buttons and a number box, because that's
the field changed most mid-session. If the player has no sheet yet: "Your GM hasn't given you a
character yet." Small "Logged in as Sam · Log out" in the header.

**GM view**: a new top-level tab, **Characters**, next to Map and World builder.
- Left: the sheet list, each row showing name, class/level, HP and owner, with a **New sheet**
  button, and an owner dropdown on each row for quick assignment.
- Right: the selected sheet, the same component players use plus the owner picker and GM notes.
- A **Players** section: each player's name, last seen, whether they're online now, and
  buttons for **New link**, **Log out everywhere** and **Remove**. **Add player** at the bottom.

The sheet UI is a new `web/sheet.js` module shared by both views, so the two never drift apart.

---

## Part 3: Playing beyond your home network

Since the game runs over Discord, friends are probably not on your Wi-Fi. Options, best first:

1. **Tailscale (recommended for a small fixed group).** A free-for-personal-use private network.
   You and each friend install the Tailscale app and you share the machine with them; they open
   `http://your-pc:8000/play`. **Nothing is exposed to the public internet at all**, traffic is
   encrypted, and there's no router setup. Cost: each friend installs one app and makes an
   account.
2. **Cloudflare Tunnel.** A small program on your PC gives you a public `https://` address
   without opening router ports. Friends need nothing installed. The app is now on the public
   internet, so the login in Part 1 is doing real work; Cloudflare Access can add a second gate
   (e.g. an emailed code) in front of it if you want belt and braces. Needs a domain on
   Cloudflare.
3. **Port forwarding plus a reverse proxy (Caddy) for HTTPS.** Works, but exposes your home IP
   and a port, and you maintain it. Not recommended unless you already run things this way.

**Never** port-forward the plain `hexgen serve` port directly: passphrases would cross the
internet unencrypted.

App-side settings for this: `--host` stays `127.0.0.1` by default; a `--public-url
https://…` option sets the expected `Origin`, turns on `Secure` cookies, and builds correct
invite links. The README gets a short "Playing online" section for whichever option you choose.

Plus a few cheap habits: keep `campaign/accounts.json` out of git and out of shared folders,
and back up the `campaign/` folder with the world file.

---

## Build plan

Assuming the six-biome and hex generator work lands first (it changes `server.py`, `gm.js` and
the panel layout), this would follow in small, separately testable steps:

1. **Accounts and login**: `auth.py` (hashing, sessions, invites, rate limit), `campaign.py`
   (campaign folder storage), login/join pages, the role guards on the existing routers, GM
   password setup, Players section in the GM view. Tests for every guard (player can't reach
   `/api/gm`, wrong passphrase, expired invite, logout everywhere).
2. **Sheets backend**: `sheets.py` (data format, allowed-field list, patch/list ops), routes,
   per-owner WebSocket pushes, tests.
3. **Sheet UI**: `web/sheet.js`, the Characters tab in both views, phone layout.
4. **Playing online**: `--public-url`, README section for the chosen option.

New code goes in new modules and routers (`auth.py`, `sheets.py`, `web/sheet.js`) so the
existing files only get a few lines each to plug them in. That keeps it from colliding with the
map work.

I'd build it as one thread, in order, after the hex generator work merges. Splitting sheets and
login across two agents saves little, since sheets need the account model and guards to exist
first.

---

## Questions for Jake

1. **Where are your players?** All on your home network, or remote (Discord suggests remote)?
   If remote: would your friends be OK installing Tailscale (recommended), or do you want a
   plain web link (Cloudflare Tunnel)?
2. **Login style**: OK with GM-issued invite links plus a passphrase each (option D)? The simpler
   alternative is one shared table password and then pick your name (option B).
3. **Seeing other sheets**: can players see each other's sheets? Options: no; a read-only
   party summary (name, class, level, AC, HP); or full read-only sheets.
4. **Modifiers**: fully typed by hand (strictly no automation), or show the ability modifier
   next to the score automatically? That's the only bit of math I'd consider, and I'd leave it
   out unless you want it.
5. **One character each, or several?** E.g. a backup character, a familiar or sidekick sheet.
   The data model allows several per player either way; this only affects the player screen.
6. **Locked fields**: can players edit everything on their own sheet, or should some fields
   (XP, level) be GM-only?
