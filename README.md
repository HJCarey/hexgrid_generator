# Hexgrid Generator

Randomized hexgrid world maps for a D&D world reshaped by portal storms. Design notes live in
[`docs/design.md`](docs/design.md).

Current state: the Python engine, a command-line preview tool, and a first version of the web
app (GM view + player view with a pannable, zoomable map).

## Example output

A 96×56 wrapping world, seed 7. The purple band is the Void Rift, a wide tear from the north
edge to the south edge that splits the world into east and west:

| GM play layer | Region layer (37 play hexes each) | Continent layer (19 regions each) |
|---|---|---|
| ![play layer](docs/images/play_layer.png) | ![region layer](docs/images/world_layer.png) | ![continent layer](docs/images/continent_layer.png) |

After adding a bubble area (Haven) and a settlement with its own bubble (Stonewatch):

| After a storm (gold = bubbles) | Player view |
|---|---|
| ![after storm](docs/images/after_storm.png) | ![player view](docs/images/player_view.png) |

## Setup

You need Python 3.11+ and [uv](https://docs.astral.sh/uv/). Install uv with:

- Ubuntu: `curl -LsSf https://astral.sh/uv/install.sh | sh`
- Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

Then, from the repo folder:

```bash
uv sync
```

Run commands with `uv run hexgen ...`, and the tests with `uv run pytest`.

## Quick tour

```bash
# Make a world, save it, and render the play layer + world layer
uv run hexgen generate --seed 7 -o world.json --png play.png --world-png regions.png --continent-png continents.png

# Compare 6 random seeds side by side with some settings
uv run hexgen sweep --region-size 60 --raggedness 0.8 --png sweep.png

# Protect a city, add a ruin outside it, then run a storm
uv run hexgen bubble world.json --name Haven --center 20,10 --radius 2   # add --no-freeze to protect features only
uv run hexgen feature world.json --at 30,5 --kind ruin --name "Sunken Spire"
uv run hexgen feature world.json --at 40,30 --kind settlement --name Stonewatch --bubble
uv run hexgen storm world.json --png after_storm.png

# Show players the terrain around the city
uv run hexgen reveal world.json --center 20,10 --radius 4 --level biome
uv run hexgen render world.json --view player --png player.png

uv run hexgen info world.json
```

Hex coordinates are axial `Q,R`. To find them, render with
`--hex-size 20 --coords` to label each hex.

## The web app

```bash
uv run hexgen serve world.json
```

The first time, it asks you in the terminal for a GM login name and passphrase. Then open
<http://localhost:8000/gm> and log in. Players join with invite links you make in the
**Characters** tab (see [Logins and players](#logins-and-players)). To let other devices on your
home network connect, add `--host 0.0.0.0` and make invite links from
`http://<your-computer's-IP>:8000/gm`. To play over the internet, see
[Playing online](#playing-online).

Map controls (both views):

- **Scroll wheel / pinch**: zoom toward the cursor. **Drag**: pan. **Double-click**: zoom in.
- `+` / `-` / `F` keys, or the buttons at top right: zoom in, zoom out, fit the map.
- The GM view has three layers: **continents** (furthest out), **regions**, and the **play
  layer** of single hexes. "Auto" picks one by zoom level; the Layer menu can force one.
  Double-click a continent or region to zoom into it. At high zoom, terrain icons appear.
- Worlds wrap east–west like a globe: keep panning sideways to go round the planet.

GM tools:

- **Inspect**: click a hex to edit notes, features and visibility, or click a region/continent
  to name it.
- **Two kinds of protection from storms:**
  - A **feature's own bubble** (checkbox on the feature): the feature stays in its hex, but the
    hex's terrain still reshuffles around it. Good for a village smaller than its hex. New
    settlements get one by default.
  - **Bubble areas** (🛡 Bubble tool, or the Bubbles tab): named groups of hexes, like a big
    city's territory. Every feature inside survives storms. Each area has a **Freeze terrain**
    switch: on = the terrain inside never changes (solid gold border); off = only the features
    are protected (dashed gold border).
- **⛰ Terrain tool** (or the Terrain dropdown on a hex): set biomes by hand. The rift can't be
  painted.
- **Points of interest** are coloured by kind and shown on every layer, so you can find them
  zoomed out. Settlements and protected places show their names from far out. A gold ring means
  it survives storms; a dark centre means players haven't discovered it yet.
- **Points of interest tab**: every feature in the world, searchable and filterable (known to
  players, undiscovered, survives storms, lost in the next storm). Click one to fly to it.
- **Bubbles tab**: list, rename, delete, paint, and toggle "freeze terrain" for bubble areas.
- **Hide / Biome / Scouted**: paint what players can see (set the brush size with the slider).
  Right-drag pans while painting. **Fog** darkens what players can't see.
- **⚡ Storm**: runs a portal storm. Players' screens update live.
- Players get a **Discovered** tab listing every point of interest they've scouted or know the
  location of (until a storm carries it off).
- **📍 Location known** (button on a feature): players see a hollow marker and the name on their
  map even if the hex is unexplored, like a place someone pointed out on a map. Full details still
  need the hex scouted and the feature revealed.
- **Scouted + reveal all features**: marks a hex scouted and shows players every feature in it.
  Features players can see are tagged "👁 players can see"; on the GM map, features still hidden
  from players have a grey centre.

### Hex generator (Generate tab)

Select a hex, open **Generate** in the side panel (or press **🎲 Generate a location / an
event** on a hex), and roll 1–10 options from the tables that fit the hex's biome. Biome, tier
and tags can be changed before rolling. Each option card has **Use**, **🎲 Re-roll this one** and
**✎ Edit** (change the text before using it). Nothing changes until you press Use: the option
becomes a feature on the hex, hidden from players until you reveal it.

- **Locations** are places in a hex (ruins, lairs, camps, villages).
- **Events** are things that happen. Use one on its own (it goes in the hex), or pick a location
  under **Where it happens** to attach it there. A location can hold several events; they travel
  with it through storms. Players see an attached event once you reveal both the place and the
  event. **＋ Write an event here** on a location adds your own.
- Entries marked `unique` stop coming up while one is on the map. `lasts: permanent` entries
  start with their own bubble.

Tables are plain Markdown files, one entry per file, and are read fresh on every roll, so edits
show up without a restart. With no options, hexgen rolls on its small generic sample set in
[`src/hexgen/data/tables/`](src/hexgen/data/tables/), which also explains the file format.
To use a campaign's own tables, point the server at its folder:

```bash
uv run hexgen serve world.json --content ../Valtarra     # or set HEXGEN_CONTENT=../Valtarra
uv run hexgen tables --content ../Valtarra --biome forest # print the tables as d20/d100 tables
```

The folder needs a `hexgen.toml` saying where its tables live (`tables = "campaign/tables"`), so
any campaign repo set up the same way works.

![Hex generator](docs/images/web_gm_generate.png)

### Party tokens

In a hex's Details, **＋ New party token here** places a named, coloured flag; **Move here** moves
a token to the selected hex. Use several for a split party. Players see the tokens on their map
and under "Where you are". Storms leave tokens where they are; if a party is carried off, move it
by hand.

### World builder tab

Sliders for every generation setting (size, layers, rift, terrain, biome weights). Press
**Preview** to generate a draft; zoom around it like the real map. Players never see the draft.
**Publish to table** replaces the live world (a backup of the old world file is saved next to it
as `world.backup-<date>-<time>.json`). **Carry over** (on by default) brings your features, hex
notes, bubble areas, displaced pool, region names and what players know onto the new terrain, at
the same coordinates; anything that falls off a smaller map goes to the displaced pool.
**Export / Import content** saves all of that to a file and loads it into any world (also on the
command line: `hexgen export world.json -o content.json`, `hexgen import world.json content.json`).
Importing twice never duplicates anything. **Use terrain settings for storms** makes future storms
on the live world regenerate terrain with the current terrain sliders.

To stop the server, press Ctrl+C in its terminal.

### Logins and players

Everyone logs in, including you. Logins and character sheets are saved in a **campaign folder**
(`campaign/` next to the world file, or `--campaign DIR`), separate from the world, so storms and
publishing a new world never touch them. `campaign/accounts.json` holds passphrase hashes and
login sessions: keep it private and out of git.

- **Add a player**: Characters tab → type their name → **Add player**. You get a one-time invite
  link (valid 7 days), copied to your clipboard. Send it privately, e.g. a Discord DM.
- They open it, choose a passphrase (8+ characters) and are logged in. Their browser stays
  logged in for 90 days; after that they log in with their name and passphrase.
- **Forgot their passphrase / new phone**: **New link**. The old passphrase stops working and
  they're logged out everywhere.
- **Log out**: ends all of that player's sessions. **Remove**: they can't log in any more; their
  sheets are kept, unassigned.
- A green dot means the player has the app open right now.
- **Your own login**: `uv run hexgen gm-password world.json` changes the GM name or passphrase.
  It's also the fix if you forget it.

Passphrases are stored only as salted scrypt hashes, five wrong tries locks a name out for a
minute, and requests from other websites are refused.

### Character sheets (Characters tab)

5e (2014 SRD) sheets for tracking, with no rules automation and no dice. **+ New sheet** makes a
sheet; **Played by** assigns it to a player (a player can have several, and switches between
them with the chips at the top of their Character tab). You can edit any sheet; players edit
every field of their own sheets and can't see anyone else's. **GM notes** at the bottom are
never sent to players. Changes show up live on both screens and are saved as you type.

The only math the sheet does is on screen: ability modifiers, proficiency bonus from total
level (type a number to override it), saving throw and skill totals, and passive Perception.
Click a skill's dot to cycle ○ none → ● proficient → ◉ expertise; the small box next to each
total is for extra bonuses. Sheets are saved one file each in `campaign/sheets/` (deleted
sheets go to `campaign/sheets/deleted/`).

| GM: Characters tab | Player: Character tab on a phone |
|---|---|
| ![GM characters tab](docs/images/web_gm_characters.png) | ![Player character sheet](docs/images/web_player_sheet.png) |

### Chat and dice

Every page (GM and players, on every tab) has a **💬 Chat** button at the bottom right. It opens
a session chat that everyone logged in can read and write, and it shows a count of unread
messages while it's folded away. Messages are saved as they arrive in `campaign/chat.jsonl`, so
the chat is still there after a restart. Storms and new worlds don't touch it.

Roll dice by typing a command in the chat. The server rolls, so nobody can fake a result:

- `/roll 3d6`, `/roll 3d4+4`, `/roll 1d20-1`. `/roll d20` means `1d20`, and `/r` is short for `/roll`.
- Text after the dice is a label: `/roll 1d20+5 stealth` shows as *Sam rolled 1d20+5 (stealth)*.
- Up to 100 dice with 2 to 1000 sides, plus one `+` or `-` number. No stat math: add your own
  modifiers.
- `/gmroll` (or `/gr`) rolls secretly: only the GM and the person who rolled see it, marked 🔒.
  The GM can use it for rolls the players shouldn't see.
- In the message box, the up arrow brings back your earlier messages, so re-rolling is quick.

Players show up by their character's name with their login name after it, like
*Aravilar Moonglow (Sam)*. A player with several characters speaks as the one open on their
Character tab. A player with no character yet, and the GM, show their login name.

The GM has a **Clear chat** link in the chat header. It empties the chat for everyone. The old
log isn't deleted: it's renamed to `campaign/chat-<date>-<time>.jsonl`.

![Chat with dice rolls](docs/images/web_chat.png)

### Playing online

Players open a normal `https://` link; they don't install anything. **Never forward a router
port straight to `hexgen serve`**: logins would cross the internet unencrypted. Put something
that speaks HTTPS in front of it. Two good ways:

**Option 1: port forward + Caddy + a free DuckDNS name** (no cost, about 20 minutes)

1. At <https://www.duckdns.org>, sign in and pick a name, e.g. `valtarra.duckdns.org`. Set up
   their small updater (instructions on the site for Windows and Linux) so the name follows
   your home IP.
2. Install [Caddy](https://caddyserver.com/docs/install). Make a file called `Caddyfile`:
   ```
   valtarra.duckdns.org {
       reverse_proxy 127.0.0.1:8000
   }
   ```
   and run `caddy run` in that folder (or install it as a service). Caddy gets and renews a
   free HTTPS certificate by itself.
3. On your router, forward ports **443** and **80** (TCP) to this computer. Port 80 is only used
   for the certificate check and to redirect to HTTPS.
4. Start the app on this computer only (the default `--host`), with its public address:
   ```bash
   uv run hexgen serve world.json --public-url https://valtarra.duckdns.org
   ```
5. Open <https://valtarra.duckdns.org/gm> and make invite links from there.

Your home IP is visible to anyone who looks up the name, and internet scanners will poke at the
login page now and then; that's expected and goes nowhere.

**Option 2: Cloudflare Tunnel** (no router ports, home IP hidden; needs a domain on Cloudflare,
about $10 a year): install `cloudflared`, create a tunnel for e.g. `game.yourdomain.com` pointing
to `http://localhost:8000` (see Cloudflare's "Create a tunnel" guide), and start the app with
`--public-url https://game.yourdomain.com`.

The app trusts the forwarded-for headers only from this same computer (where Caddy or
`cloudflared` run), and keeps the interactive API docs off unless you pass `--dev`.

![GM view while painting reveals](docs/images/web_gm_paint.png)

![Points of interest](docs/images/web_gm_pois.png)

![World builder](docs/images/web_builder.png)

## Tuning the generator

| Option | Effect |
|---|---|
| `--region-size` | Average hexes per biome region. Bigger means larger, calmer regions. |
| `--size-variance` | 0 makes all regions a similar size; higher mixes big and small. |
| `--raggedness` | 0 gives round blobs; 1 gives ragged, fingery borders. |
| `--affinity` | 0 ignores which biomes "belong" together; higher follows the affinity table more strictly. |
| `--speckle` | Chance of small out-of-place patches inside regions. |
| `--weight BIOME=W` | Make a biome more or less common, e.g. `--weight water=0`. |
| `--layers R1,R2` | Cluster radius of regions and continents (default `3,2`: 37-hex regions, 19-region continents). |
| `--no-wrap` | Flat map that doesn't wrap east–west. |
| `--rift-angle DEG` | Rift lean from straight north–south. Positive slants south-east, negative south-west (default 20). |
| `--rift-position F` | Where the rift crosses the middle of the map: 0 = west edge, 0.5 = centre, 1 = east edge. |
| `--rift-width MIN,MAX` | How wide the rift is, in hexes; it swells and narrows between these (default `7,10`). |
| `--rift-wobble N` | How much the rift meanders, in hexes (default 3). |
| `--biomes FILE` | Use your own biome list. Copy `src/hexgen/data/biomes.toml` to start. |

## Code layout

```
src/hexgen/
  hexmath.py    hex coordinates, neighbours, distances, pixel conversion
  layers.py     super-hex clusters: play layer -> world layer
  biomes.py     biome definitions, loaded from data/biomes.toml
  data/tables/  generic sample tables for the hex generator (also templates)
  params.py     generator settings
  generate.py   region-growing biome generation and the rift
  model.py      World, HexCell, Feature (+ attached events), Bubble, Party, history
  tables.py     hex generator tables: reading entry files, rolling options, d20/d100 layout
  storm.py      portal storms
  serialize.py  save/load JSON
  render.py     PNG previews
  views.py      what the GM sees vs. what players see (server-side filtering)
  server.py     FastAPI web server + live updates
  campaign.py   login check, Players list, character sheet and chat API (campaign folder)
  chat.py       session chat log and the /roll dice parser
  auth.py       accounts, passphrase hashing, invite links, sessions
  sheets.py     character sheet format and the checks on every change
  storage.py    safe (atomic) file saves
  web/          browser code: hexmap.js (the map), gm.js, play.js, ui.js, style.css,
                sheet.js (character sheet), characters.js (GM Characters tab), chat.js, login pages
  cli.py        the `hexgen` command
```

## Licence notes

The character sheet uses names from the System Reference Document 5.1 ("SRD 5.1") by Wizards
of the Coast LLC, available at <https://dnd.wizards.com/resources/systems-reference-document>.
The SRD 5.1 is licensed under the Creative Commons Attribution 4.0 International License,
available at <https://creativecommons.org/licenses/by/4.0/legalcode>.
