# Hexgrid Generator — Design Doc

Living document. Decisions are marked **Decided**; things still in discussion are under
**Open questions**.

## Goal

A self-hosted web app for running a D&D campaign in a world reshaped by portal storms:

1. **Player view** — players log in from their own devices (game is run over Discord) and see
   only the hexes and information the GM has revealed.
2. **GM view** — full map, every layer, private notes, events, and tools to generate, preview,
   edit, and publish the world.

## World rules the software must model

- A fixed **rift**, the **Void Rift** (visible on every layer), that runs from the north edge of the map to the
  south edge, splitting the world into east and west. Its angle, position and meander are set by
  the GM (default: leaning 20° so it runs south-east). It's a wide tear (7–10 hexes by default,
  swelling and narrowing) that's a real obstacle to cross. Valtarra's notes call it "a few
  miles wide"; 7–10 hexes is a gameplay choice for now and may be revisited along with hex size.
- The world is a **globe**: the map wraps east–west (the poles don't wrap). The poles are
  ordinary terrain and get shuffled like everywhere else. It's drawn as an
  equirectangular map (columns = longitude, rows = latitude).
- **Portal storms** every 7–24 in-game days reshuffle all terrain not inside a protective
  **bubble**. Lore-wise chunks are rearranged; mechanically we simply regenerate.
- **Bubbles** are centred on a magical artifact and have arbitrary shapes and sizes. Two forms:
  - A **feature's own bubble**: a town smaller than its hex. The feature stays put; the hex's
    terrain still reshuffles around it ("the terrain comes to the city").
  - A **bubble area**: a GM-painted, named set of hexes (a big city's territory). Features inside
    always survive; a per-area **freeze terrain** switch decides whether the terrain inside is
    frozen too. Borders are allowed to be jarring.
- The GM can also set any hex's terrain by hand.
- Biomes form **large contiguous regions** with some variability.
- Distance from the rift has no effect on storm behaviour.

## Decided

### Architecture

- **Engine (pure Python, no UI)**: hex math, layered world model, generation, storm logic,
  serialization. Fully unit-testable.
- **Backend**: FastAPI (Python) serving a REST API + WebSockets for live updates (e.g. GM
  reveals a hex → players' maps update instantly). Hidden data is filtered **server-side**;
  the player client never receives it.
- **Frontend**: plain JavaScript modules served by FastAPI, with **no build step** (no Node
  needed on either OS). The map is a custom HTML canvas renderer (`web/hexmap.js`): only visible
  hexes are drawn, zoomed-out views use pre-rendered bitmaps, so 100k-hex maps stay smooth.
  Two routes: `/gm` and `/play`. API is split into `/api/gm/...` and `/api/play/...` so auth can
  later guard the GM prefix. We can move to TypeScript/a framework later if the UI outgrows this.
- **Persistence**: the world JSON file, rewritten atomically after each change. Move to SQLite
  when we need multiple worlds/campaigns or history gets large.
- Runs anywhere Python runs (Ubuntu, Windows, a home server). Hosting/exposure to the internet
  is deferred.

### Performance

- Target: smooth use up to about 300×200 (60k hexes); 400×300 is the practical ceiling.
- Small edits (reveals, notes, features) push only the changed hexes over the WebSocket,
  filtered separately for GM and players. Browsers patch their copy and redraw just those hexes.
  Only storms and publishing a new world trigger a full reload.
- Saves are batched: edits are written to disk about a second later, in the background, and
  flushed on shutdown.
- The zoomed-out play layer is a bitmap rasterised pixel by pixel and patched in place.

### Hex model

- Axial coordinates `(q, r)` (see Red Blob Games' hex grid guide).
- Each hex holds: biome, a list of **features**, public notes, private notes, a reveal level,
  and whether it is protected by a bubble.
- Two audiences only: **GM** (sees everything) and **players** (share one view).
- Reveal level per hex: `hidden` → `biome` (players see the terrain type only, e.g. hexes seen
  from a distance) → `full` (scouted: public notes and revealed features are visible).
  Each feature also has its own revealed flag.

### Layered map

- The world is a stack of **layers**: Continent → Region → Play (→ Local, later).
- The **play layer** (individual biome hexes) is the source of truth that storms act on.
- **Coarser layers are aggregates**: a region is a fixed group of play hexes (a "super-hex" of
  radius *k*, which tiles the plane), and a continent is a super-hex of regions. Radii are set
  per world (default 3 and 2: 37 play hexes per region, 19 regions per continent). Each shows a
  summary (dominant biome / composition) and can carry its own name and notes.
- On a wrapping map, regions and continents are cut at the east–west seam (like the date line).
- **Finer layers are generated on demand** when the GM zooms into a hex, seeded by the parent
  hex's biome and features, then saved.
- Hex scale (miles per hex) is a per-layer setting, adjustable later.

### Generation

- Region growing: scatter seed points, assign each a biome, grow regions outward with noise
  for organic borders.
- A biome-affinity table biases neighbours (snow next to mountains, not next to desert).
- Tunable parameters: region size, variance, border raggedness, biome weights.
- Every generation is seeded so results are reproducible.
- **Draft → publish** workflow: the GM generates/edits a draft, previews it, then pushes it
  live.

### Storms

- v1: a storm regenerates the whole play layer at once, skipping protected hexes.
- Later: storm front propagates outward from the rift (e.g. 5 hexes/day), configurable.
- Each storm produces a new **epoch**; history is kept so the GM can see what used to be where.
- A **feature can have its own bubble** (e.g. a settlement's ward). It stays in its hex through
  storms, and the hex keeps its notes and reveal level, but the hex's terrain still changes
  ("the terrain comes to the city"). Bubble *areas* (painted hex sets) keep their terrain too.
- Other features in unprotected hexes leave with their hex (lore: teleported elsewhere on the planet).
  They go into a **displaced pool** the GM can hand-place from later ("the ruin suddenly
  returns"). Freshly arrived hexes get new features.
- Unprotected hexes reset to `hidden` for players after a storm.

### Biomes (starting list, will change)

**Decided:** six simple biomes: forest, plains, mountains, desert, water, snow, plus the
special Void Rift. Details and more biomes come later.

Worlds saved with the old ten-biome default are converted when loaded: grassland and hills →
plains; jungle, taiga and swamp → forest; tundra → snow; ocean → water. Worlds that use a
custom biome file (`--biomes`) are left alone.

### Features & events

- A hex contains zero or more typed **features**: settlement, ruin, lair, wandering group,
  event, etc. Each has public/private text and its own visibility.
- v1: weighted **random tables** (per biome, editable data files) for rolling features/events.
  Full requirements and decisions: [`random-events.md`](random-events.md).
- Later: a pluggable generator interface, with an **LLM-backed generator** that writes
  scenarios from the biome, nearby features, and campaign style notes.

### Repos and campaign content

- **This repo** holds the tooling: map, generator, future character sheets, the table format,
  and a small set of generic sample entries that double as templates.
- **The campaign repo** (Valtarra) holds the campaign's own tables and lore. The tool reads
  them from a folder, so it works with any campaign set up the same way.
- Tables are edited as files (by hand or with an AI agent), not in the app, for now.
- AI may propose new content; the GM verifies it. Generated entries start as `status: draft`.

### Party tokens

- One or more named party tokens, moved by the GM only. Players can see them.
- Tokens stay where they are during a storm. If a party is carried off, the GM moves it by hand.

## Milestones

1. ✅ **Engine + preview CLI** — hex math, layers, biome generation, render to PNG for tuning.
2. ✅ **Storms, bubbles, epochs, persistence** — storms, bubbles, epochs, displaced pool,
   JSON save/load.
3. 🟡 **Backend + GM UI** — done: pan/zoom map with automatic layer switching, hex/region/
   continent inspector, notes, features, reveal painting, displaced pool, storm button, and a
   **World builder** tab (sliders for every generation setting, preview a draft, publish it to
   the table with an automatic backup), biome painting and bubble areas. To do: multiple saved
   worlds.
4. 🟡 **Player UI** — done: filtered map, hex details, live updates over WebSockets, phone layout.
   Login done (GM-issued invite links, see [`character-sheets.md`](character-sheets.md)).
5. 🟡 **Features & random tables.** Done: features, known locations, bubbles, POI lists, content
   carry-over, the hex generator (Locations and Events, events attached to locations, tables
   read from a campaign folder or the built-in samples) and party tokens. Next: story threads
   (multi-part entries with a "To place" list). Requirements in [`random-events.md`](random-events.md).
6. **LLM event generation.**
7. **Hosting** — expose the home server to players. Guide in the README ("Playing online").
8. ✅ **Logins and character sheets** — [`character-sheets.md`](character-sheets.md).

## Out of scope (for now)

- In-game calendar and storm countdown — the GM triggers storms manually.

## Open questions

- Should players keep a stale "remembered" view of hexes after a storm, or do they reset to
  hidden (current default)?
