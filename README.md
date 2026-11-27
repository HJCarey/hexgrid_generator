# Hexgrid Generator

Randomized hexgrid world maps for a D&D world reshaped by portal storms. Design notes live in
[`docs/design.md`](docs/design.md).

Current state: the Python engine, a command-line preview tool, and a first version of the web
app (GM view + player view with a pannable, zoomable map).

## Example output

A 96×56 wrapping world, seed 7. The purple band is the astral rift, a great circle around the
globe that skims both poles:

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
uv run hexgen bubble world.json --name Haven --center 20,10 --radius 2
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

Then open <http://localhost:8000/gm> (you) and <http://localhost:8000/play> (players). To let other
devices on your network connect, add `--host 0.0.0.0` and give players
`http://<your-computer's-IP>:8000/play`. There is no login yet, so only do this on a network you trust.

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
- **Features with a bubble** (🛡, gold ring on the map) stay in their hex through storms. The
  hex's terrain still changes around them. New settlements get a bubble by default.
- **Hide / Biome / Scouted**: paint what players can see (set the brush size with the slider).
  Right-drag pans while painting. **Fog** darkens what players can't see.
- **⚡ Storm**: runs a portal storm. Players' screens update live.

![GM view while painting reveals](docs/images/web_gm_paint.png)

## Tuning the generator

| Option | Effect |
|---|---|
| `--region-size` | Average hexes per biome region. Bigger means larger, calmer regions. |
| `--size-variance` | 0 makes all regions a similar size; higher mixes big and small. |
| `--raggedness` | 0 gives round blobs; 1 gives ragged, fingery borders. |
| `--affinity` | 0 ignores which biomes "belong" together; higher follows the affinity table more strictly. |
| `--speckle` | Chance of small out-of-place patches inside regions. |
| `--weight BIOME=W` | Make a biome more or less common, e.g. `--weight ocean=0`. |
| `--layers R1,R2` | Cluster radius of regions and continents (default `3,2`: 37-hex regions, 19-region continents). |
| `--no-wrap` | Flat map that doesn't wrap east–west. |
| `--rift-width MIN,MAX` | How wide the rift is, in hexes; it swells and narrows between these (default `7,10`). |
| `--rift-tilt DEG` | Rift angle from the equator (0–90). Higher passes closer to the poles. Default: random 74–84. |
| `--biomes FILE` | Use your own biome list. Copy `src/hexgen/data/biomes.toml` to start. |

## Code layout

```
src/hexgen/
  hexmath.py    hex coordinates, neighbours, distances, pixel conversion
  layers.py     super-hex clusters: play layer -> world layer
  biomes.py     biome definitions, loaded from data/biomes.toml
  params.py     generator settings
  generate.py   region-growing biome generation and the rift
  model.py      World, HexCell, Feature, Bubble, history
  storm.py      portal storms
  serialize.py  save/load JSON
  render.py     PNG previews
  views.py      what the GM sees vs. what players see (server-side filtering)
  server.py     FastAPI web server + live updates
  web/          browser code: hexmap.js (the map), gm.js, play.js, ui.js, style.css
  cli.py        the `hexgen` command
```
