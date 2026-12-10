# Sample tables

A small set of generic, setting-free table entries that ship with hexgen. The hex generator
rolls on these when the server is started without `--content`. They double as templates: copy
one into your campaign's tables folder and change it.

A campaign plugs in its own tables with a `hexgen.toml` at the top of its folder:

```toml
name = "My Campaign"
tables = "campaign/tables"   # folder holding the entries, relative to this file
```

Then run `hexgen serve world.json --content path/to/campaign`.

## One file per entry

Files can sit in any sub-folder (`locations/`, `events/`, `forest/`...). The filename is the
entry's ID, so it must be unique. Files without `type: location` or `type: event` in their
front matter (like this README) are skipped.

```markdown
---
type: location            # location | event
name: The Drowned Chapel
kind: ruin                # map marker: settlement, ruin, lair, wanderers, event, landmark, other
biomes: [forest, water]   # forest, plains, mountains, desert, water, snow, rift, or [any]
weight: uncommon          # common (x4), uncommon (x2), rare (x1), or a number
tier: 1                   # 5e tier (1 = levels 1-4); leave out to fit any tier
tags: [undead, ruin]      # for filtering in the generator
unique: false             # true = only one can be on the map at a time
lasts: until-storm        # until-storm | permanent (starts with its own bubble) | one-shot
status: draft             # draft | canon | shelved (shelved entries are never rolled)
---

# The Drowned Chapel

## Hook

What the players see or hear. Becomes the feature's public text.

## GM notes

What's really going on. Becomes the private text. {1d4+1} drowned acolytes...
```

Variables are filled in each time an entry is rolled:

- Dice: `{1d6+2}`, `{d20}`, `{2d10-1}`
- Choices: `{wolves|bandits|a lost child}`

To see a biome's table laid out as a d20 or d100 table:

```bash
uv run hexgen tables --biome forest --type location
uv run hexgen tables --content ../Valtarra --biome snow
```
