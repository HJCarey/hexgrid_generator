# Character Sheets and Player Login — Design Proposal

Status: **built** (steps 1–4 of the build plan). Jake's decisions are recorded at the bottom and
folded into the sections below. Small differences from this plan in the build: sheet changes
are sent as `{"ops": [...]}` batches, the API also has `GET /api/auth/me`, and players can't
create sheets (the GM makes them).

## Goal

- A **Characters** tab in both the GM view and the player view.
- Sheets are 5e (2014) basics from the SRD. **Tracking only**: no rules automation and no dice
  rolling. The one exception is ability modifiers and skill/save bonuses, which are shown
  computed (see "Computed values").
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
- A player sees and edits every field of the sheets assigned to them, and **can't see other
  players' sheets at all** (the server never sends them). A player can own several sheets.
- A **GM notes** field on each sheet is never sent to players (filtered server-side, like hex
  private notes).
- Edits are pushed live: when the GM changes Sam's HP, Sam's screen updates, and vice versa.

### What's on a sheet (from the 5e SRD 5.1)

Everything is a plain field you type into or tick. Nothing is calculated.

**Header**: character name, class(es) and levels (a list, so multiclassing is just two rows),
race, background, alignment, experience points, inspiration (checkbox).

**Abilities**: STR, DEX, CON, INT, WIS, CHA, each with a score. The modifier is shown
computed.

**Saves and skills**: for each of the 6 saves and 18 skills, a proficiency marker
(none / proficient / expertise for skills; none / proficient for saves) and an optional
**misc** bonus. The total is shown computed. Also proficiency bonus and passive Perception.

### Computed values

The only math on the sheet, all display-only (nothing is stored except what you type):

| Shown | Formula | Can override? |
|---|---|---|
| Ability modifier | `floor((score − 10) / 2)` | No need |
| Proficiency bonus | from total character level: +2 at 1–4, +3 at 5–8, +4 at 9–12, +5 at 13–16, +6 at 17–20 | Yes, type a number to replace it |
| Save total | ability mod + (proficient ? prof. bonus : 0) + misc | Via misc |
| Skill total | ability mod + prof. bonus × (0, 1 or 2 for expertise) + misc | Via misc |
| Passive Perception | 10 + Perception total | Via a misc field |

On screen each skill is one compact row: a proficiency dot you click to cycle
(○ none → ● proficient → ◉ expertise), the skill name with its ability in small text, and
the total in bold, e.g. `● Athletics (Str) +5`. Clicking the total opens the misc box for
odd cases like Jack of All Trades or a magic item. The player only ever enters scores and
ticks dots. Each skill's ability is fixed by the SRD list (no per-skill ability switch in v1).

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
  "abilities": {"str": 16, "dex": 12, "con": 15, "int": 8, "wis": 13, "cha": 10},
  "prof_bonus": null,           // null = from level; a number overrides it
  "saves":  {"str": {"prof": true, "misc": 0}, …},
  "skills": {"athletics": {"prof": 1, "misc": 0}, …},   // prof 0, 1 or 2 (expertise)
  "passive_perception_misc": 0,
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
the field changed most mid-session. If the player has several sheets, a row of
name chips at the top switches between them (the last one used opens by default). If the player
has no sheet yet: "Your GM hasn't given you a character yet." Small "Logged in as Sam · Log out" in the header.

**GM view**: a new top-level tab, **Characters**, next to Map and World builder.
- Left: the sheet list, each row showing name, class/level, HP and owner, with a **New sheet**
  button, and an owner dropdown on each row for quick assignment.
- Right: the selected sheet, the same component players use plus the owner picker and GM notes.
- A **Players** section: each player's name, last seen, whether they're online now, and
  buttons for **New link**, **Log out everywhere** and **Remove**. **Add player** at the bottom.

The sheet UI is a new `web/sheet.js` module shared by both views, so the two never drift apart.

---

## Part 3: Playing beyond your home network

**Decided**: players are remote and shouldn't have to install anything, so it has to be a
normal `https://` web link.

### Is forwarding a port safe enough?

**With HTTPS in front, yes. Without it, no.** The login design itself is fine on the open
internet: invite links are one-time and unguessable, passphrases are hashed, guessing is
rate-limited, and there's no sign-up page. What breaks it is plain `http://`: the passphrase,
the invite link and the login cookie all cross the internet readable by anyone on the path
(public Wi-Fi, for example), and a stolen cookie is as good as the passphrase. So the rule is
simply: **forward a port only to something that speaks HTTPS**, never to `hexgen serve`
itself.

### The two good setups

**Option 1 (recommended for Jake): port forward + Caddy + a free DuckDNS name.**
Uses router skills you already have, costs nothing, and takes about 20 minutes.
1. Get a free name like `valtarra.duckdns.org` at duckdns.org and run its small updater so the
   name follows your home IP.
2. Install [Caddy](https://caddyserver.com) (one program, Windows or Linux). Its whole config
   file is two lines:
   ```
   valtarra.duckdns.org {
       reverse_proxy 127.0.0.1:8000
   }
   ```
   Caddy gets and renews a real HTTPS certificate from Let's Encrypt by itself.
3. Forward ports **443** and **80** on the router to that machine (80 is only used for the
   certificate check and redirecting to HTTPS). Keep `hexgen serve` on `127.0.0.1`, so the app
   itself is never reachable except through Caddy.
4. Start the app with `--public-url https://valtarra.duckdns.org`.
Trade-offs: your home IP is visible to anyone who looks up the name, and the open port gets
the usual background noise from internet scanners (which hit the login page and go nowhere).

**Option 2: Cloudflare Tunnel.** No router ports at all and your home IP stays hidden;
Cloudflare handles HTTPS. Needs a domain you've added to Cloudflare (about $10 a year), plus
the `cloudflared` program on your PC. Slightly more setup the first time, less to think about
afterwards. A good upgrade later if you want it.

Either way the README gets a step-by-step "Playing online" section, and the app gets:
`--public-url https://…` (sets the expected `Origin`, turns on `Secure` cookies, builds correct
invite links) and trusts `X-Forwarded-*` headers only from `127.0.0.1`, i.e. from Caddy or
`cloudflared` on the same machine.

Plus a few cheap habits: keep `campaign/accounts.json` out of git and out of shared folders,
back up the `campaign/` folder with the world file, and if you ever think a link or passphrase
leaked, "New link" for that player (or "Log out everywhere") fixes it.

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

## Decisions (round 1, Jake, 2026-12-10)

1. **Players are remote** and shouldn't install anything, so it's a normal HTTPS link.
   Recommended: port forward + Caddy + DuckDNS (Part 3); Cloudflare Tunnel is the alternative.
2. **GM-issued invite links plus a passphrase each.**
3. **Players can't see other players' sheets.**
4. **Ability modifiers and skill/save totals are computed**; players enter scores and tick
   proficiency (see "Computed values").
5. **Players can have several sheets.**
6. **Players can edit every field of their own sheets.** No locked fields.

## Open questions

- Option 1 (Caddy + DuckDNS) or Option 2 (Cloudflare Tunnel)? Only affects the README guide and
  can be decided when we get to step 4.
