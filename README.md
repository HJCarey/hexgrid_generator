# Hexgrid Generator

Randomized hexgrid world maps for a D&D world reshaped by portal storms. Design notes live in
[`docs/design.md`](docs/design.md).

Current state: **Milestone 1**, the Python engine plus a command-line preview tool. The web UI
comes later.

## Example output

Seed 7, with two bubbles added and the area around one revealed to players:

| GM play layer | World layer (37-hex clusters) |
|---|---|
| ![play layer](docs/images/play_layer.png) | ![world layer](docs/images/world_layer.png) |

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
uv run hexgen generate --seed 7 -o world.json --png play.png --world-png world.png

# Compare 6 random seeds side by side with some settings
uv run hexgen sweep --region-size 60 --raggedness 0.8 --png sweep.png

# Protect a city, add a ruin outside it, then run a storm
uv run hexgen bubble world.json --name Haven --center 20,10 --radius 2
uv run hexgen feature world.json --at 30,5 --kind ruin --name "Sunken Spire"
uv run hexgen storm world.json --png after_storm.png

# Show players the terrain around the city
uv run hexgen reveal world.json --center 20,10 --radius 4 --level biome
uv run hexgen render world.json --view player --png player.png

uv run hexgen info world.json
```

Hex coordinates are axial `Q,R`. To find them, render with
`--hex-size 20 --coords` to label each hex.

## Tuning the generator

| Option | Effect |
|---|---|
| `--region-size` | Average hexes per biome region. Bigger means larger, calmer regions. |
| `--size-variance` | 0 makes all regions a similar size; higher mixes big and small. |
| `--raggedness` | 0 gives round blobs; 1 gives ragged, fingery borders. |
| `--affinity` | 0 ignores which biomes "belong" together; higher follows the affinity table more strictly. |
| `--speckle` | Chance of small out-of-place patches inside regions. |
| `--weight BIOME=W` | Make a biome more or less common, e.g. `--weight ocean=0`. |
| `--cluster-radius` | Size of world-layer hexes (radius 3 = 37 play hexes). |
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
  cli.py        the `hexgen` command
```
