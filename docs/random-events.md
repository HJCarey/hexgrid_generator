# Random Events — Requirements & Open Questions

Status: **rounds 1 and 2 answered. The current plan is "Proposed v1 design" in the synthesis, as
amended by "Round 2 answers" at the bottom.** v1 is built: the Generate tab, Locations and
Events (several events per location), table files with a manifest, generic samples, and party
tokens. Story threads (multi-part entries) are not built yet.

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
A1: This is a very important distinction, and yes I want both. However, they'll both have a very
similar role at the end of the day. Sometimes, a party might not run into any "encounter" through
the hex, and they'll just get straight to a ruin... but the encounter happens AT the ruin all in
one. I don't know the best way to split it up, but I like the split you have, because it lets
us generate hex contents that can have encounters rolled into them if we want, or left blank
for a custom encounter or something. Flexibility. I say we can focus on making them both work
in tandem, but with a small sample of each so we don't go overboard on our prototype.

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

A2: This proposal looks like a great start, no notes.

**Q3.** Should entries link to outside material, like D&D Beyond monster pages, Roll20 handouts
or page numbers? Or stay self-contained text?
A3: I've got my own world-building content saved at this github: https://github.com/HJCarey/Valtarra.
It's also being managed by a claude agent, so hopefully integration between these two projects
works well. We can use the world-building info there to help feed narrative and contextual information
into our encounter/event/hexgrid generator.
Feel free to take inspiration from other D&D related content as well, but keeping it within the
general theme and lens of the gameworld I'm building. We can always edit things, so we can
experiment a bit until we come into our own niche.

**Q4.** Which game system and party level? Is it 5e? If so, which tiers should the starter
content cover?
A4: D&D 5e 2014 edition, we haven't upgraded to the 2024 edition. Party starts in 
tier 1 (levels 1-4), so we'll want starter content at that level.

## Tables: how they're organised

**Q5.** One table per biome, plus a shared "any biome" table? Do you also want tables for:
- the **rift** and the hexes next to it? (astral weirdness feels like its own thing)
- **near settlements** versus deep wilderness?
- a **region or continent** with a theme, like a faction's territory?
A5: This is expanding on interesitng ideas, but we can keep this very simple for now
and probably just use some kind of tagging system? We'll definitely have political territory
that covers more than one hexgrid, so it'd be cool to visually see that, but I'm not as concerned
with this level of functionality yet. More to your direct quetsion, One table per biome plus
a shared "any biome" sounds good, we'll want tables for th erift eventually, but we can just
make sure it's expandable and don't need to build it out yet. Other more complex biomes
will come later.

**Q6.** Should tables use classic dice-table layouts (d20 or d100 ranges) so they feel familiar
and print well? Or just weights, where the app handles the maths?
A6: Behind the scenes it's pretty much the same, so we may as well map it to d20/d100 layout.
D20 or d100 depending on how big our tables are I guess.

**Q7.** Where should tables be stored?
- (a) files in the repo, such as `data/events/forest.toml`, that you can also edit by hand and
  keep in git;
- (b) inside the world save; or
- (c) a separate "campaign library" file shared across worlds.
A7: This is actually a really good question. My use-case plans for this are mostly just
personal games with my friends, so we have some flexibility. But I want to think about
the best way to keep this open/modular/easy-to-build/contribute-to and what not. I don't know
what makes the most sense here actually. I can see it being easy to just keep the details
in the repo itself, and since I'm not expecting many (if anyone) to use this repo themeslves,
we can get away with that if we want. But, since I'm pulling world data from my other
Valtarra repository, do I want to keep the data there so it's saved with my campaign world,
and that lets me pull in similar types of data from any campaign world setup to supply
data in the format we need? See what I mean? If we can make it work easily enough
for my personal campaign, it's probably not too much work to design even that part to 
be modular if we plan from the beginning with that in mind. That's my thoughts, we can
discuss how complex that is, and whether it's worth it as part of the main prototype.

## Rolling: when and how much

**Q8.** When should hex contents be rolled?
- (a) automatically for every newly shuffled hex after a storm;
- (b) when the GM presses "Populate region" (or a selection, or the whole map);
- (c) lazily, when players first reveal or scout a hex.
A8: "Playing" on this game board will be a very manaul thing. This will keep it simple
to program and easy to add new features as we want them. So for now, B makes the most sense,
because we'll discuss as a group what the players want to do, they pick a hex, I'll (DM) select
it in the backend and generate the hex on the spot. Then I can add in any plot features
if I need to. This also just lets me click on a few after a storm and generate what I want
at my own pace. The players don't have any "control" agency over the map from a "where
they move" perspective. I think we'll want to mark where the party is (maybe support
multiple parties in case they split the party), but the players won't be able to control
that, at least for now.

**Q9.** How dense should it be? For example, roughly 1 in 8 hexes has something, rarer deep in
the wild and more common near the rift. Should density be a slider per biome?
A9: I think since it's manual, and I likely won't be massively-generating events across
the entire world at once, we can have something like "I click on the hex in the GM window
and the side panel tab has the list of control options/sliders for the event generation
that I can tweak, then hit "generate". I can then just do that multiple times if I want
until I'm happy with what I want, and flip back to the the other tab or whatever.

**Q10.** Should rolls go through a **review step**? For example: roll a batch → see the drafts on
the map → keep, reroll or edit each one → publish. Or should rolled content go straight onto the
map, still hidden from players?
A10: Not even this complicated. Like I described in A9 above, since hexes are manually rolled by me,
and I can reroll them as many times as I want, whatever I leave it in will be what it has. I guess
if it's easier to make a "Roll" button and a "Publish" button, that's fine with me. We can always
tweak this if necessary.

**Q11.** Should the **displaced pool** feed the tables? A storm carried the ruin away, so "the
ruin reappears somewhere new" could be a possible roll. That fits the lore nicely.
A11: So lore-wise, the odds of territory nearby being displaced to another nearby location is 
extremely small. But having old encounters filter back up again is nice from a "we built this
encounter, let's make sure we actually play with it at some point", and it can always be reskinned
to fit wherever we're at in the campaign. I think we can probably leave this feature out for now,
and think about adding it in later. We don't need this level of complication to start off with.

## Story events

**Q12.** How should hand-written story events be placed?
- (a) by hand on a chosen hex (possible today);
- (b) queued in a **story deck**: "the next time the party scouts a forest hex, put *The
  Hermit's Warning* there";
- (c) triggered by conditions, like "after the next storm" or "within 5 hexes of the party".
A12: I don't want anything near this level of complication, at least for now. We're not going
to automatically place these events as the map is regenerated after each portal storm. The biomes
will be randomized, like we already have, but the event generator is a side-tool we can use to
create events that I can then fill into the hexes. I explained above in one of the other answers
how I see it working. But in short, again, I want to be able to click on a hex, and have a
"generate events" option that I can click to either cycle through some randomized options, or
pick from a list of 5-10 or something that fit the biome, and either select one, or generate
another random 10. We can get into the details when we get to this feature discussion.

**Q13.** Do we need to track the **party's location** on the map, as a party token? That would
make "near the party" rules and encounter rolls easy. Should players see it too?
A13: I explained in a different answer that we should be able to track where the party, or
multiple parties, are at any given time (in case the party is split). But it can be something
simple, and the players don't need to have control of it. I can just indicate by dragging
a marker, or even by just clicking on the hex and toggling something. Simplicity here
will help.

**Q14.** Should story events be able to **chain**? For example, resolving A unlocks B, or
"the cult's camp moves after each storm".
A14: I like the idea of our events being chained together, so I want to explore that somehow.
But I don't want to add in any kind of logic to automating the placement of these features. It
will be a much more manual task. So we could maybe generate complex story events, and mark
them somehow in our generator and save the other pieces to be placed manually later as
something that saves in a list of "active stories" or something? I don't know, we can explore
this, but it's an interesting idea.

## Lifecycle & play

**Q15.** Do you want statuses on events and features, like *unresolved / in progress / resolved
/ looted*, plus a session log of what happened?
A15: No, nothing this complex. The features listed on the map will be indicators during gameplay,
but everything will happen in the actual D&D game itself, we don't need to track things on the
map. We can always revisit this later if it turns out to be something useful.

**Q16.** Should encounters, when rolled during play, be logged to the hex or to a session
journal?
A16: I'm not sure how to answer this one yet. I think while I'm creating the event for the hex,
it's going to be ephemeral until I actually finalize the event. Then it's on the hex itself,
and will be come available if the players explore the hex and find the feature itself. I think
it sounds like to the hex is fine, and no session journal needed? We can discuss further ideas
around this, but let's keep it simple for now and just say nothing needed here for now.

**Q17.** Should players ever see rolled content before scouting, for example as rumours using the
new "location known" marker?
A17: So there's a bit of a difference here in topics. The "ruins/towns/physical locations" are 
landmarks or areas of interest in the hex. But they themselves are not events. Rolling physical
locations vs events should be handled differently. We can roll to select a handful of different
events we can pick from for the hex, or roll for ruins/features/physical locations. I'm not sure
quite yet how I want this to work, but there should be some kind of split between the two, but
allow for events to take place within the generated locations too? Needs further thought and 
discussion.

## Claude-generated content

**Q18.** Two options:
- (a) **Now, offline**: I write the starter tables into files in this repo. No API key needed,
  you review everything, and it's free to run.
- (b) **Later, live**: a "✨ Flesh this out" button in the app calls the Claude API to expand a
  rolled entry using the biome, nearby features and your campaign notes. That needs an API key
  and costs a little per use.
I'd start with (a) and design the entry format so (b) can slot in later.

A18: Yea I think this is a good enough format to use for now. We'll likely have a lot of changes
on things before we really think about going with the actual Claude updates.


**Q19.** For (a), what should I know about the setting so the entries fit?
- Tone (grim? whimsical? high magic?)
- Factions and peoples
- Gods
- What the astral rift does to creatures and places
- How common magic and protective crystals are
- Naming style

A one-page "campaign bible" would be ideal.
A19: You should see this github repo: https://github.com/HJCarey/Valtarra.
I'm already working on building this out with one of the other Claude 
agent tools. Hopefully you can find a way to coordinate between repos so we can contribute
effectively to both the World Building and the actual game tool.

**Q20.** How many entries per biome to start? I'd suggest about 12 hex contents and 12
encounters per biome across tiers, plus about 20 rift entries. That's 250–300 entries.
A20: Again, I don't want to automatically fill all the hexes with pregenerated content. As
we get to the hexes in real world game time, I'll fill the hexes by using the hex-generator
tool that we're trying to build out here.

## Proposed first slice (superseded by the synthesis below)

1. An entry format and a tables library file, with import and export.
2. An "Events" tab: browse and edit tables, and add, remove or edit entries.
3. "Roll for this hex" and "Populate selection", with a review step, creating hidden features.
4. Starter content for 2–3 biomes, so we can check the format before writing the rest.

Proposed slice human review: Given the responses to these questions, let's do some review
and talk through how your vision and mine align, and where we differ. We might need to do
some back and forth before we get to exactly what I want to start with, but we have a good
starting framework I think.

---

# Synthesis (Claude, after reading the answers and the Valtarra repo)

## Where we agree

- **Two kinds of content:**
  - **Locations**: physical places in a hex, like ruins, camps, shrines or towns.
  - **Events**: things that happen, either on the way through a hex or *at* a location.

  They're rolled separately, and an event can be attached to a location ("the encounter
  happens at the ruin"). A location can also be left with no event, so you can run your own.
- **Entry fields** are as proposed in Q2: tier, tags, variables like `{1d6+2}`, a "unique"
  flag, and how long it lasts.
- **D&D 5e (2014), tier 1** (levels 1–4) for starter content. The tier field stays, so higher
  tiers can be added later.
- **One table per biome plus an "any biome" table.** It needs to be easy to add more later
  (rift, political territory, more complex biomes), using tags rather than new machinery.
- **Tables use d20 or d100 layouts** for display and printing; the app does the weighting
  behind the scenes.
- **Claude writes starter content offline** into files you review. A live "✨ Flesh this out"
  button comes later, if at all.

## Where my proposal was over-engineered (dropping these)

| I proposed | Your answer | So v1 does |
|---|---|---|
| Rolling hexes automatically or lazily | Manual: you pick a hex during play and generate on the spot | A generator panel for the **selected hex** only |
| A review/approval pipeline for batches | Roll as often as you like; what you keep is what it has | Roll → pick from options → **Use** → done (re-roll any time) |
| A story deck with triggers and conditions | No automatic placement | Multi-part stories: using part 1 puts the later parts on a **"To place" list** you place by hand |
| Statuses, session log, encounter journal | Not needed; the game happens at the table | Nothing. Content lives on the hex as features |
| Displaced pool feeding back into tables | Later | Left out |
| 250–300 entries to pre-fill the world | No pre-filling | A small sample to prove the format (see below) |

One clarification on Q20: the tables still need *some* entries to roll from, even though the
map isn't pre-filled. I'd start with **~10 locations and ~10 events each for Forest and "any
biome"**, which is enough to test the whole flow. I'd fill in the other biomes once the format
feels right.

## Proposed v1 design

1. **"Generate" tab in the hex side panel**, next to Details, Points of interest and Bubbles.
   With a hex selected:
   - Choose **Location** or **Event**. Biome defaults to the hex's; tier defaults to 1;
     optional tag filter; number of options 5–10.
   - **Roll** shows that many option cards, with variables already rolled
     (`{1d6+2}` → "5 cultists").
   - Each card has **Use**, **Re-roll this one** and **Edit before using**.
   - **Use** creates a feature on the hex, hidden from players, using the existing reveal and
     known-location controls.
   - Rolling an **Event** with a location selected attaches it to that location.
2. ~~**"Tables" top-level tab** (like World builder): browse each biome's tables as a d20/d100
   list, and add, edit or remove entries.~~ Dropped for v1 (round 2, Q6): tables are edited as
   files.
3. **Story threads.** An entry can have **parts**. Using part 1 adds the remaining parts to a
   **"To place"** list. That list sits next to the displaced pool, which already works the same
   way: it holds things waiting to be put on the map. You place the parts by hand whenever the
   story calls for it.
4. **Party tokens.** One or more named, coloured markers. The GM moves them with "Move party
   here" on a hex, or by dragging. Players can't move them.
5. **Storage: a content pack in the campaign repo.** See Q7 below.

### Q7 storage: proposal

Keep the tables **in the campaign repo (Valtarra)**. hexgen just points at a folder:
`hexgen serve world.json --content ../valtarra`. To make this work with any campaign:

- The campaign repo has a small manifest, for example `hexgen.toml`, saying where the tables
  are.
- **One Markdown file per entry, with front matter.** This matches Valtarra's own conventions
  (one entity per file, IDs from filenames, front matter). It also means you, the Valtarra
  agent and hexgen can all read and edit the same files:

```markdown
---
type: location            # location | event
name: The Drowned Chapel
biomes: [swamp, forest]
weight: uncommon          # common ×4 · uncommon ×2 · rare ×1
tier: 1
tags: [undead, ruin]
unique: false
lasts: until-storm        # until-storm | permanent | one-shot
status: draft             # Valtarra's own status field: draft until you approve it
---

## Hook
A bell tolls somewhere beneath the black water.

## GM notes
{1d4+1} drowned acolytes (use zombie stats) guard a sunken reliquary…
```

- Editing in the app writes these files. You commit them in the campaign repo as usual.
- A different campaign just needs its own folder and manifest. The same code works.

Cost: modest. It's a file reader/writer plus a manifest, so it's barely more work than keeping
tables in this repo. I think it's worth doing from the start.

## Things I noticed in Valtarra that affect the tool

- **Name mismatch:** the tool calls the rift biome **"Astral Rift"**, but Valtarra calls it
  **the Void Rift** (the Void Realm is the *inverse* of the Astral Realm). It should probably be
  renamed.
- **Scale:** Valtarra says the Rift is "a few miles wide", but the tool draws it 7–10 hexes
  wide. At ~6 miles per hex that's 40–60 miles. Either the hexes include the tainted land around
  the chasm, or hexes are smaller, or it's simply a gameplay choice.
- **Biome names:** Valtarra's notes use *plains, forest, ice, swamp, mountains, dunes*. The
  tool has *grassland, forest, hills, mountains, desert, tundra, taiga, jungle, swamp, ocean*.
  We should agree one list, since tables are keyed by biome.
- **Seeds for starter content** already exist in `campaign/encounters/biome-encounters.md`:
  forest has bandits, wolves, kobolds and gnolls; plains has ankhegs and undead; ice has wolves
  and bears; mountains has orcs. There are also the Thossian Scouts' four-day post-storm patrols,
  salvage expeditions, Void Nomad airships, rift creatures that can't survive long outside the
  Rift, and druid territory.
- **Future map idea from canon:** druid circles *reverse* the bubble, so their whole territory
  travels together during a storm. That could become a "travelling bubble" type: the area keeps
  its contents and terrain, but moves somewhere new.
- **Valtarra's rules for AI agents:** don't invent canon; mark undecided things as drafts or
  ideas; the whole repo is GM-only. Generated table entries are invented content, so they'd go in
  with `status: draft` until you approve them.

## Round 2 questions

1. **Storage:** put the content pack in Valtarra (my suggestion) or keep it in this repo? If
   Valtarra, should I write there directly on a branch, or hand files to its agent and let it
   add them?
2. **Rift name:** rename the tool's biome to "Void Rift"? And are you happy with the rift's width
   versus "a few miles"?
3. **Biome list:** which names win? Should the tool adopt Valtarra's (plains, ice, dunes…), or
   should Valtarra adopt the tool's? Do you want hills, taiga, jungle and ocean?
4. **Events at locations:** can a location hold more than one event, or exactly zero or one?
5. **Party tokens:** can players see where their own party token is?
6. **In-app editing:** is editing the tables inside the app needed in v1, or is it fine to edit
   them as files (with me or the Valtarra agent) at first, with an in-app editor next?

---

# Round 2 answers (GM, 2026-12-10)

General notes from the GM:

- **Void Rift** is the official name; don't use "Astral Rift". *(Done: renamed in the tool.
  Older saves are upgraded when loaded.)*
- Biome names were placeholders. Start with normal biomes and expand later.
- AI agents *can* propose new content, and bouncing ideas back and forth is expected. The GM
  verifies anything invented before it becomes canon.

1. **Storage:** tooling, mapping and future character sheets live in this repo; campaign
   details live in Valtarra. Keep a small set of generic sample entries in this repo as
   templates, and read the campaign's own tables from the campaign repo. Any campaign set up the
   same way works.
2. **Rift width:** keep 7–10 hexes for now and revisit later (hex size may change too).
3. **Biomes:** start with six simple biomes: forest, plains, mountains, desert, water, snow.
4. **Events at locations:** a location can hold multiple events.
5. **Party tokens:** players can see them. Tokens stay put during storms; if a party is carried
   off, the GM moves it by hand.
6. **Table editing:** not in the app for now. Tables are edited directly as files.
