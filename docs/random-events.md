# Random Events — Requirements & Open Questions

Status: **gathering requirements**. Nothing here is built yet. Answers go straight into this doc.

## What we know so far

- Filling hexes with things to do is one of the main reasons for this tool.
- Content will be organised as **random tables per biome**, which the GM can add to, remove from
  and edit inside the app.
- Claude will write a starter set of entries for each biome, both basic and moderately
  in-depth.
- The GM also needs **hand-written story events** for the campaign's plot, kept separate from
  the random tables.
- It gets its own **tab in the GM screen**.
- Most hexes have no bubble, so most rolled content gets wiped (sent to the displaced pool) by
  the next storm. Points of interest pile up between storms, then get swept away.
- What we already have to build on:
  - Features (kind, name, public and private text) that can be revealed or have a known location.
  - The displaced pool.
  - Bubbles.
  - Per-hex notes.
  - The design's pluggable "generator" idea: tables first, an LLM-backed generator later.

## Two kinds of "event"? (the most important question)

I suspect we're talking about two different things, and the system should handle them differently:

1. **Hex contents**: persistent points of interest *in* a hex, like a ruin, a lair, a
   shrine or a camp. They're rolled when the terrain is created (after a storm) and stay until
   the next storm. These are features.
2. **Encounters**: things that *happen* while the party travels through a hex, like a wandering
   patrol, a sudden astral squall or a merchant caravan. They're rolled on the spot during
   play, used once, and maybe logged.

**Q1.** Do you want both? Which matters more to start with?

## Content: what's in an entry

**Q2.** Which fields should an entry have? My proposal:

| Field | Example | Notes |
|---|---|---|
| Title | "The Drowned Chapel" | becomes the feature name |
| Kind | ruin / lair / settlement / wanderers / event / landmark / other | the existing kinds |
| Biomes | forest, swamp | one or more; "any" for generic entries |
| Weight / rarity | common (×4), uncommon (×2), rare (×1) | how often it's rolled |
| Hook (player-facing) | "A bell tolls under the black water." | becomes the public text |
| GM details | what's really going on, NPCs, treasure | becomes the private text |
| Danger / tier | 1–4, or a level range | lets us match the party's level |
| Tags | undead, astral, faction:Ashen Court | for filtering and special tables |
| Unique? | yes / no | unique entries leave the table once used |
| Lasts | until next storm / permanent / one-shot | |
| Variables | `{1d6+2} cultists`, `{npc_name}` | filled in when rolled |

**Q3.** Should entries link to outside material, like D&D Beyond monster pages, Roll20 handouts
or page numbers? Or stay self-contained text?

**Q4.** Which game system and party level? Is it 5e? If so, which tiers should the starter
content cover?

## Tables: how they're organised

**Q5.** One table per biome, plus a shared "any biome" table? Do you also want tables for:
- the **rift** and the hexes next to it? (astral weirdness feels like its own thing)
- **near settlements** versus deep wilderness?
- a **region or continent** with a theme, like a faction's territory?

**Q6.** Should tables use classic dice-table layouts (d20 or d100 ranges) so they feel familiar
and print well? Or just weights, where the app handles the maths?

**Q7.** Where should tables be stored?
- (a) files in the repo, such as `data/events/forest.toml`, that you can also edit by hand and
  keep in git;
- (b) inside the world save; or
- (c) a separate "campaign library" file shared across worlds.

I'd lean towards (c), with import and export, so tables outlive any one world, just like the
content files we just added.

## Rolling: when and how much

**Q8.** When should hex contents be rolled?
- (a) automatically for every newly shuffled hex after a storm;
- (b) when the GM presses "Populate region" (or a selection, or the whole map);
- (c) lazily, when players first reveal or scout a hex.

(c) avoids filling 60,000 hexes nobody will visit. My suggestion is (c) plus (b) for prep.

**Q9.** How dense should it be? For example, roughly 1 in 8 hexes has something, rarer deep in
the wild and more common near the rift. Should density be a slider per biome?

**Q10.** Should rolls go through a **review step**? For example: roll a batch → see the drafts on
the map → keep, reroll or edit each one → publish. Or should rolled content go straight onto the
map, still hidden from players?

**Q11.** Should the **displaced pool** feed the tables? A storm carried the ruin away, so "the
ruin reappears somewhere new" could be a possible roll. That fits the lore nicely.

## Story events

**Q12.** How should hand-written story events be placed?
- (a) by hand on a chosen hex (possible today);
- (b) queued in a **story deck**: "the next time the party scouts a forest hex, put *The
  Hermit's Warning* there";
- (c) triggered by conditions, like "after the next storm" or "within 5 hexes of the party".

**Q13.** Do we need to track the **party's location** on the map, as a party token? That would
make "near the party" rules and encounter rolls easy. Should players see it too?

**Q14.** Should story events be able to **chain**? For example, resolving A unlocks B, or
"the cult's camp moves after each storm".

## Lifecycle & play

**Q15.** Do you want statuses on events and features, like *unresolved / in progress / resolved
/ looted*, plus a session log of what happened?

**Q16.** Should encounters, when rolled during play, be logged to the hex or to a session
journal?

**Q17.** Should players ever see rolled content before scouting, for example as rumours using the
new "location known" marker?

## Claude-generated content

**Q18.** Two options:
- (a) **Now, offline**: I write the starter tables into files in this repo. No API key needed,
  you review everything, and it's free to run.
- (b) **Later, live**: a "✨ Flesh this out" button in the app calls the Claude API to expand a
  rolled entry using the biome, nearby features and your campaign notes. That needs an API key
  and costs a little per use.

I'd start with (a) and design the entry format so (b) can slot in later.

**Q19.** For (a), what should I know about the setting so the entries fit?
- Tone (grim? whimsical? high magic?)
- Factions and peoples
- Gods
- What the astral rift does to creatures and places
- How common magic and protective crystals are
- Naming style

A one-page "campaign bible" would be ideal.

**Q20.** How many entries per biome to start? I'd suggest about 12 hex contents and 12
encounters per biome across tiers, plus about 20 rift entries. That's 250–300 entries.

## Proposed first slice (once we've answered the above)

1. An entry format and a tables library file, with import and export.
2. An "Events" tab: browse and edit tables, and add, remove or edit entries.
3. "Roll for this hex" and "Populate selection", with a review step, creating hidden features.
4. Starter content for 2–3 biomes, so we can check the format before writing the rest.
