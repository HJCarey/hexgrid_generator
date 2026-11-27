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
- **Bubbles** have arbitrary shapes and sizes (set by the GM), usually covering a settlement's
  territory. Everything inside is anchored and unchanged by storms. Borders are allowed to be
  jarring.
- Biomes form **large contiguous regions** with some variability.
- Distance from the rift has no effect on storm behaviour.

## Decided

### Architecture

- **Engine (pure Python, no UI)**: hex math, layered world model, generation, storm logic,
  serialization. Fully unit-testable.
- **Backend**: FastAPI (Python) serving a REST API + WebSockets for live updates (e.g. GM
  reveals a hex → players' maps update instantly). Hidden data is filtered **server-side**;
  the player client never receives it.
- **Frontend**: browser app in TypeScript (Claude drives this part). Two routes: `/gm` and
  `/play`.
- **Persistence**: SQLite to start (single file, easy backups, fine for a handful of users).
- Runs anywhere Python runs (Ubuntu, Windows, a home server). Hosting/exposure to the internet
  is deferred.

### Hex model

- Axial coordinates `(q, r)` (see Red Blob Games' hex grid guide).
- Each hex holds: biome, a list of **features**, public notes, private notes, visibility state,
  and whether it is protected by a bubble.
- Visibility states: `hidden`, `visible`, `remembered` (players saw it before the last storm;
  their map may now be out of date).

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

1. **Engine + preview CLI** — hex math, layers, biome generation, render to PNG for tuning.
2. **Storms, bubbles, epochs, persistence** — still CLI-driven.
3. **Backend + GM UI** — view/zoom layers, regenerate draft, paint biomes, draw bubbles,
   publish.
4. **Player UI** — login, per-player visibility, live updates.
5. **Features & random tables.**
6. **LLM event generation.**
7. **Hosting** — expose the home server to players.

## Open questions

- Bubble borders: when a bubble covers a city's territory, does the city's own hex change,
  or does everything inside the bubble (city included) stay put?
- Is revealed information shared by the whole party, or tracked per player (e.g. a scout who
  went ahead alone)?
- What happens to features in unprotected hexes during a storm: wiped, or can some (wandering
  groups) survive and get relocated?
- Should the app track the in-game calendar and roll the 7–24 day storm countdown?
- Frontend framework/rendering library (leaning Svelte + PixiJS; decide at Milestone 3).
