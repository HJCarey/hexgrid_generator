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

- A fixed, planet-spanning **rift** (visible on the world layer).
- **Portal storms** every 7–24 in-game days reshuffle all terrain not inside a protective
  **bubble**. Lore-wise chunks are rearranged; mechanically we simply regenerate.
- **Bubbles** are centred on a magical artifact and have arbitrary shapes and sizes. Anything
  inside is immune to the storm. Mechanically a bubble is **a set of hexes the GM paints**;
  those hexes keep their biome and features. Borders are allowed to be jarring ("the terrain
  comes to the city").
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

### Hex model

- Axial coordinates `(q, r)` (see Red Blob Games' hex grid guide).
- Each hex holds: biome, a list of **features**, public notes, private notes, a reveal level,
  and whether it is protected by a bubble.
- Two audiences only: **GM** (sees everything) and **players** (share one view).
- Reveal level per hex: `hidden` → `biome` (players see the terrain type only, e.g. hexes seen
  from a distance) → `full` (scouted: public notes and revealed features are visible).
  Each feature also has its own revealed flag.

### Layered map

- The world is a stack of **layers** at different scales (e.g. World → Region → Local).
- The **play layer** (individual biome hexes) is the source of truth that storms act on.
- **Coarser layers are aggregates**: a world-layer hex is a fixed group of play-layer hexes
  (a "super-hex" of radius *k*, which tiles the plane). It displays a summary (dominant biome /
  composition) and can carry its own name and notes.
- **Finer layers are generated on demand** when the GM zooms into a hex, seeded by the parent
  hex's biome and features, then saved.
- Hex scale (miles per hex) is a per-layer setting, adjustable later.

### Generation

- Region growing: scatter seed points, assign each a biome, grow regions outward with noise
  for organic borders.
- A biome-affinity table biases neighbours (taiga next to tundra, not next to desert).
- Tunable parameters: region size, variance, border raggedness, biome weights.
- Every generation is seeded so results are reproducible.
- **Draft → publish** workflow: the GM generates/edits a draft, previews it, then pushes it
  live.

### Storms

- v1: a storm regenerates the whole play layer at once, skipping protected hexes.
- Later: storm front propagates outward from the rift (e.g. 5 hexes/day), configurable.
- Each storm produces a new **epoch**; history is kept so the GM can see what used to be where.
- Features in unprotected hexes leave with their hex (lore: teleported elsewhere on the planet).
  They go into a **displaced pool** the GM can hand-place from later ("the ruin suddenly
  returns"). Freshly arrived hexes get new features.
- Unprotected hexes reset to `hidden` for players after a storm.

### Biomes (starting list, will change)

Grassland, forest, jungle, desert, tundra, taiga, swamp, mountains, hills, ocean/lake. Plus
special: rift.

### Features & events

- A hex contains zero or more typed **features**: settlement, ruin, lair, wandering group,
  event, etc. Each has public/private text and its own visibility.
- v1: weighted **random tables** (per biome, editable data files) for rolling features/events.
- Later: a pluggable generator interface, with an **LLM-backed generator** that writes
  scenarios from the biome, nearby features, and campaign style notes.

## Milestones

1. ✅ **Engine + preview CLI** — hex math, layers, biome generation, render to PNG for tuning.
2. ✅ **Storms, bubbles, epochs, persistence** — storms, bubbles, epochs, displaced pool,
   JSON save/load.
3. 🟡 **Backend + GM UI** — done: pan/zoom map with automatic world/play layer switching, hex and
   region inspector, notes, features, reveal painting, displaced pool, storm button.
   To do: generate/re-roll a draft world with live settings and publish it, paint biomes, draw
   bubbles, multiple saved worlds.
4. 🟡 **Player UI** — done: filtered map, hex details, live updates over WebSockets, phone layout.
   To do: login.
5. **Features & random tables.**
6. **LLM event generation.**
7. **Hosting** — expose the home server to players.

## Out of scope (for now)

- In-game calendar and storm countdown — the GM triggers storms manually.

## Open questions

- Large maps: with a 400×250 play layer, 37-hex regions make the world layer a busy mosaic.
  Should region size scale up (radius 5 = 91 hexes), or should we add a third layer?

- Map edges: should the play layer wrap east–west (it's a planet), or is a flat rectangle fine?
- Should players keep a stale "remembered" view of hexes after a storm, or do they reset to
  hidden (current default)?
- Frontend framework/rendering library (leaning Svelte + PixiJS; decide at Milestone 3).
