"""Command-line tool for generating, storming, and previewing worlds."""

from __future__ import annotations

import argparse
import os
import random
import sys
from pathlib import Path

from .biomes import BiomeSet
from .generate import create_world, new_seed
from .hexmath import Hex
from .model import Feature, Reveal, World
from .params import GenParams, RiftParams
from .render import contact_sheet, render_play, render_world
from .serialize import load_world, save_world
from .storm import run_storm
from .tables import load_pack


def _hex(text: str) -> Hex:
    try:
        return Hex.parse(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected Q,R (e.g. 12,-3), got {text!r}") from exc


def _add_gen_args(p: argparse.ArgumentParser) -> None:
    d = GenParams()
    p.add_argument("--width", type=int, default=64, help="map width in hexes (default 64)")
    p.add_argument("--height", type=int, default=40, help="map height in hexes (default 40)")
    p.add_argument("--region-size", type=float, default=d.region_size,
                   help=f"average hexes per biome region (default {d.region_size:g})")
    p.add_argument("--size-variance", type=float, default=d.size_variance,
                   help=f"how much region sizes vary (default {d.size_variance:g})")
    p.add_argument("--raggedness", type=float, default=d.raggedness,
                   help=f"0 = round regions, 1 = ragged borders (default {d.raggedness:g})")
    p.add_argument("--affinity", type=float, default=d.affinity_strength,
                   help=f"how strongly neighbours follow the affinity table (default {d.affinity_strength:g})")
    p.add_argument("--speckle", type=float, default=d.speckle,
                   help=f"chance per hex of a small odd patch (default {d.speckle:g})")
    p.add_argument("--weight", action="append", default=[], metavar="BIOME=W",
                   help="override a biome's weight, e.g. --weight water=0 (repeatable)")
    p.add_argument("--layers", default="3,2", metavar="R1,R2",
                   help="cluster radius of each layer above play: regions, continents "
                        "(default 3,2 = 37-hex regions, 19-region continents)")
    p.add_argument("--no-rift", action="store_true", help="don't generate the rift")
    p.add_argument("--no-wrap", action="store_true", help="flat map that doesn't wrap east-west")
    p.add_argument("--rift-angle", type=float, default=20.0, metavar="DEG",
                   help="rift lean from straight north-south, in degrees; positive slants south-east, "
                        "negative south-west (default 20)")
    p.add_argument("--rift-position", type=float, default=0.5, metavar="F",
                   help="where the rift crosses the middle of the map, as a fraction of the width "
                        "(0 = west edge, 1 = east edge; default 0.5)")
    p.add_argument("--rift-width", default="7,10", metavar="MIN,MAX",
                   help="rift width in hexes; it swells and narrows between these (default 7,10)")
    p.add_argument("--rift-wobble", type=float, default=3.0, metavar="HEXES",
                   help="how much the rift meanders (default 3)")
    p.add_argument("--biomes", type=Path, help="custom biome TOML file")


def _params(args: argparse.Namespace) -> GenParams:
    overrides = {}
    for item in args.weight:
        name, _, value = item.partition("=")
        overrides[name.strip()] = float(value)
    return GenParams(
        region_size=args.region_size,
        size_variance=args.size_variance,
        raggedness=args.raggedness,
        affinity_strength=args.affinity,
        speckle=args.speckle,
        weight_overrides=overrides,
    )


def _rift(args: argparse.Namespace) -> RiftParams:
    widths = [float(x) for x in args.rift_width.split(",")]
    return RiftParams(enabled=not args.no_rift, angle=args.rift_angle, position=args.rift_position,
                      width_min=widths[0], width_max=widths[-1], wobble=args.rift_wobble)


def _radii(args: argparse.Namespace) -> list[int]:
    return [int(x) for x in args.layers.split(",") if x.strip()]


def _render_outputs(world: World, args: argparse.Namespace) -> None:
    size = args.hex_size
    if getattr(args, "png", None):
        render_play(world, size=size).save(args.png)
        print(f"play layer  -> {args.png}")
    if getattr(args, "world_png", None):
        render_world(world, size=size).save(args.world_png)
        print(f"region layer -> {args.world_png}")
    if getattr(args, "continent_png", None) and len(world.layer_radii) >= 2:
        render_world(world, size=size, level=2).save(args.continent_png)
        print(f"continent layer -> {args.continent_png}")
    if getattr(args, "player_png", None):
        render_play(world, size=size, view="player").save(args.player_png)
        print(f"player view -> {args.player_png}")


def _add_render_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--png", type=Path, help="write the GM play-layer image here")
    p.add_argument("--world-png", type=Path, help="write the region-layer image here")
    p.add_argument("--continent-png", type=Path, help="write the continent-layer image here")
    p.add_argument("--player-png", type=Path, help="write the player-view image here")
    p.add_argument("--hex-size", type=float, default=10, help="hex size in pixels (default 10)")


def cmd_generate(args: argparse.Namespace) -> None:
    biomes = BiomeSet.load(args.biomes)
    world = create_world(args.width, args.height, biomes, _params(args), seed=args.seed,
                         layer_radii=_radii(args), rift=_rift(args), wrap=not args.no_wrap)
    print(f"generated {args.width}x{args.height} world, seed {world.epoch_seed}")
    if args.output:
        save_world(world, args.output)
        print(f"world       -> {args.output}")
    _render_outputs(world, args)


def cmd_sweep(args: argparse.Namespace) -> None:
    biomes = BiomeSet.load(args.biomes)
    params = _params(args)
    rng = random.Random(args.seed)
    seeds = [rng.randrange(2**31) if args.seed is not None else new_seed() for _ in range(args.count)]
    images = []
    for seed in seeds:
        world = create_world(args.width, args.height, biomes, params, seed=seed,
                             layer_radii=_radii(args), rift=_rift(args), wrap=not args.no_wrap)
        images.append((f"seed {seed}", render_play(world, size=args.hex_size, legend=False)))
    contact_sheet(images, columns=args.columns).save(args.png)
    print(f"{len(seeds)} worlds -> {args.png}")
    for seed in seeds:
        print(f"  seed {seed}")


def cmd_storm(args: argparse.Namespace) -> None:
    world = load_world(args.world)
    report = run_storm(world, seed=args.seed)
    print(f"storm! epoch {report.epoch} (seed {report.seed}): {report.reshuffled} hexes reshuffled, "
          f"{report.protected} frozen, {report.displaced} features displaced, "
          f"{report.anchored} anchored by bubbles")
    save_world(world, args.output or args.world)
    _render_outputs(world, args)


def cmd_render(args: argparse.Namespace) -> None:
    world = load_world(args.world)
    if args.layer in ("region", "continent"):
        img = render_world(world, size=args.hex_size, level=1 if args.layer == "region" else 2)
    else:
        img = render_play(world, size=args.hex_size, view=args.view, coords=args.coords,
                          clusters=not args.no_clusters)
    img.save(args.png)
    print(f"{args.layer} layer ({args.view}) -> {args.png}")


def cmd_bubble(args: argparse.Namespace) -> None:
    world = load_world(args.world)
    bubble = world.add_bubble(args.name, world.grid.within(args.center, args.radius),
                              freeze_terrain=not args.no_freeze)
    save_world(world, args.world)
    print(f"bubble {bubble.name!r} ({bubble.id}) protects {len(bubble.hexes)} hexes")


def cmd_reveal(args: argparse.Namespace) -> None:
    world = load_world(args.world)
    level = Reveal(args.level)
    count = 0
    for h in world.grid.within(args.center, args.radius):
        if h in world.cells:
            world.cells[h].reveal = level
            if level == Reveal.FULL and args.features:
                for f in world.cells[h].features:
                    f.revealed = True
            count += 1
    save_world(world, args.world)
    print(f"set {count} hexes to {level.value}")


def cmd_feature(args: argparse.Namespace) -> None:
    world = load_world(args.world)
    if args.at not in world.cells:
        sys.exit(f"{args.at.key()} is not on the map")
    f = world.add_feature(args.at, Feature(kind=args.kind, name=args.name, bubble=args.bubble,
                                           public_text=args.public, private_text=args.private))
    save_world(world, args.world)
    print(f"added {f.kind} {f.name!r} at {args.at.key()}")


def cmd_info(args: argparse.Namespace) -> None:
    world = load_world(args.world)
    print(f"{world.width}x{world.height} hexes{' (wraps east-west)' if world.wrap else ''}, "
          f"epoch {world.epoch} (seed {world.epoch_seed}), {len(world.rift)} rift hexes, "
          f"layers {','.join(map(str, world.layer_radii))}")
    counts: dict[str, int] = {}
    for c in world.cells.values():
        counts[c.biome] = counts.get(c.biome, 0) + 1
    for bid, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {world.biomes[bid].name:<14}{n:>6}")
    for b in world.bubbles.values():
        print(f"bubble {b.name!r} ({b.id}): {len(b.hexes)} hexes")
    for i, d in enumerate(world.displaced):
        print(f"displaced [{i}] {d.feature.kind} {d.feature.name!r} from {d.from_hex.key()} "
              f"(epoch {d.epoch})")


def _campaign_dir(args: argparse.Namespace) -> Path:
    from .campaign import default_campaign_dir

    return args.campaign or default_campaign_dir(args.world)


def _ask_gm_login(accounts, folder: Path) -> None:
    """Ask in the terminal for the GM's name and passphrase."""
    import getpass

    from .auth import MIN_PASSPHRASE, AuthError

    current = accounts.gm()
    name = input(f"GM login name [{current.name if current else 'GM'}]: ").strip() or (
        current.name if current else "GM")
    while True:
        pw = getpass.getpass(f"GM passphrase (at least {MIN_PASSPHRASE} characters): ")
        if pw != getpass.getpass("Type it again: "):
            print("Those didn't match. Try again.")
            continue
        try:
            accounts.set_gm(name, pw)
        except AuthError as exc:
            print(exc)
            continue
        break
    print(f"Saved. Log in as {name!r} at /login. (Stored in {folder / 'accounts.json'}; keep that file private.)")


def cmd_gm_password(args: argparse.Namespace) -> None:
    from .auth import AccountStore

    folder = _campaign_dir(args)
    _ask_gm_login(AccountStore(folder / "accounts.json"), folder)


def cmd_serve(args: argparse.Namespace) -> None:
    from .auth import AccountStore
    from .server import serve

    folder = _campaign_dir(args)
    accounts = AccountStore(folder / "accounts.json")
    if accounts.gm() is None:
        if not sys.stdin.isatty():
            sys.exit(f"No GM login yet. Run: hexgen gm-password {args.world}")
        print("First run: set up the GM login. Players get invite links from the GM view later.")
        _ask_gm_login(accounts, folder)

    shown = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    base = args.public_url.rstrip("/") if args.public_url else f"http://{shown}:{args.port}"
    print(f"GM view:     {base}/gm")
    print(f"Player view: {base}/play  (players log in with their invite links)")
    print(f"Campaign:    {folder}  (logins and character sheets)")
    if args.host == "0.0.0.0":
        print("Listening on all network interfaces: other devices can use this computer's IP address.")
    pack = load_pack(args.content)
    print(f"Tables:      {pack.name} ({len(pack.entries)} entries from {pack.root})")
    for problem in pack.problems:
        print(f"  warning: {problem}")
    serve(args.world, host=args.host, port=args.port, content=args.content,
          campaign_dir=folder, public_url=args.public_url, dev=args.dev)


def cmd_tables(args: argparse.Namespace) -> None:
    from .tables import TYPES, dice_table, matching

    pack = load_pack(args.content)
    print(f"{pack.name}: {len(pack.entries)} entries in {pack.root}")
    for problem in pack.problems:
        print(f"  warning: {problem}")
    for etype in [args.type] if args.type else TYPES:
        entries = matching(pack, etype, args.biome, args.tier)
        die, rows = dice_table(entries)
        print(f"\n{etype.title()}s · {args.biome} · d{die}")
        width = len(str(die))
        for low, high, e in rows:
            faces = f"{low}" if low == high else f"{low}-{high}"
            extra = " · ".join(x for x in [e.kind, e.weight_label, "unique" if e.unique else "",
                                           e.status if e.status not in ("draft", "sample") else ""] if x)
            print(f"  {faces:>{width * 2 + 1}}  {e.name}  ({extra})")
        if not rows:
            print("  (nothing fits)")


def cmd_export(args: argparse.Namespace) -> None:
    import json

    from .transfer import export_content

    content = export_content(load_world(args.world))
    args.output.write_text(json.dumps(content, indent=1), encoding="utf-8")
    count = sum(len(h["features"]) for h in content["hexes"])
    print(f"exported {count} features, {len(content['bubbles'])} bubble areas, "
          f"{len(content['displaced'])} displaced, {len(content['names'])} names -> {args.output}")


def cmd_import(args: argparse.Namespace) -> None:
    import json

    from .transfer import CarryOptions, import_content

    world = load_world(args.world)
    opts = CarryOptions(player_knowledge=not args.fresh)
    report = import_content(world, json.loads(args.content.read_text(encoding="utf-8")), opts)
    save_world(world, args.world)
    print(f"placed {report.features} features ({report.to_displaced} went to the displaced pool), "
          f"{report.bubbles} bubble areas, {report.displaced} displaced, {report.names} names; "
          f"{report.skipped} already present")
    for note in report.notes:
        print(f"note: {note}")


def _content_default() -> Path | None:
    value = os.environ.get("HEXGEN_CONTENT")
    return Path(value) if value else None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hexgen", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("generate", help="create a new world")
    _add_gen_args(p)
    _add_render_args(p)
    p.add_argument("--seed", type=int, help="random seed (default: random)")
    p.add_argument("-o", "--output", type=Path, help="save the world JSON here")
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("sweep", help="render several seeds side by side to compare settings")
    _add_gen_args(p)
    p.add_argument("--count", type=int, default=6)
    p.add_argument("--columns", type=int, default=3)
    p.add_argument("--seed", type=int, help="seed for picking the seeds (default: random)")
    p.add_argument("--hex-size", type=float, default=6)
    p.add_argument("--png", type=Path, required=True)
    p.set_defaults(func=cmd_sweep)

    p = sub.add_parser("storm", help="run a portal storm over a saved world")
    p.add_argument("world", type=Path)
    p.add_argument("--seed", type=int)
    p.add_argument("-o", "--output", type=Path, help="save here instead of overwriting")
    _add_render_args(p)
    p.set_defaults(func=cmd_storm)

    p = sub.add_parser("render", help="render a saved world")
    p.add_argument("world", type=Path)
    p.add_argument("--png", type=Path, required=True)
    p.add_argument("--layer", choices=["play", "region", "continent"], default="play")
    p.add_argument("--view", choices=["gm", "player"], default="gm")
    p.add_argument("--hex-size", type=float, default=10)
    p.add_argument("--coords", action="store_true", help="label hexes with Q,R (needs --hex-size >= 16)")
    p.add_argument("--no-clusters", action="store_true", help="hide world-layer cluster borders")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("bubble", help="add a protective bubble")
    p.add_argument("world", type=Path)
    p.add_argument("--name", required=True)
    p.add_argument("--center", type=_hex, required=True, metavar="Q,R")
    p.add_argument("--radius", type=int, default=1)
    p.add_argument("--no-freeze", action="store_true",
                   help="protect features only; the terrain inside still reshuffles in storms")
    p.set_defaults(func=cmd_bubble)

    p = sub.add_parser("reveal", help="set what players can see")
    p.add_argument("world", type=Path)
    p.add_argument("--center", type=_hex, required=True, metavar="Q,R")
    p.add_argument("--radius", type=int, default=0)
    p.add_argument("--level", choices=[r.value for r in Reveal], default="biome")
    p.add_argument("--features", action="store_true", help="with --level full, also reveal features")
    p.set_defaults(func=cmd_reveal)

    p = sub.add_parser("feature", help="add a feature to a hex")
    p.add_argument("world", type=Path)
    p.add_argument("--at", type=_hex, required=True, metavar="Q,R")
    p.add_argument("--kind", required=True, help="e.g. ruin, lair, settlement")
    p.add_argument("--name", required=True)
    p.add_argument("--public", default="")
    p.add_argument("--private", default="")
    p.add_argument("--bubble", action="store_true", help="give it a bubble so it survives storms")
    p.set_defaults(func=cmd_feature)

    p = sub.add_parser("serve", help="run the web app (GM + player views) for a saved world")
    p.add_argument("world", type=Path)
    p.add_argument("--host", default="127.0.0.1",
                   help="127.0.0.1 = this computer only (default); 0.0.0.0 = your whole network")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--content", type=Path, default=_content_default(),
                   help="campaign folder with a hexgen.toml (or a tables folder) for the hex generator; "
                        "default: $HEXGEN_CONTENT, else the built-in sample tables")
    p.add_argument("--campaign", type=Path,
                   help="folder for logins and character sheets (default: campaign/ next to the world file)")
    p.add_argument("--public-url", metavar="URL",
                   help="the https:// address players use when playing online, e.g. https://valtarra.duckdns.org")
    p.add_argument("--dev", action="store_true", help="turn on the interactive API docs at /docs")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("gm-password", help="set or change the GM's login name and passphrase")
    p.add_argument("world", type=Path, help="the world file (its campaign folder is used)")
    p.add_argument("--campaign", type=Path, help="campaign folder, if not next to the world file")
    p.set_defaults(func=cmd_gm_password)

    p = sub.add_parser("tables", help="print the hex generator's tables as d20/d100 tables")
    p.add_argument("--content", type=Path, default=_content_default(),
                   help="campaign folder (default: $HEXGEN_CONTENT, else the built-in samples)")
    p.add_argument("--biome", default="any", help="e.g. forest (default: any, the shared entries only)")
    p.add_argument("--type", choices=["location", "event"], help="only this table")
    p.add_argument("--tier", type=int, help="only entries for this tier")
    p.set_defaults(func=cmd_tables)

    p = sub.add_parser("export", help="save a world's features, notes, bubbles and names to a file")
    p.add_argument("world", type=Path)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("import", help="add exported content to a world")
    p.add_argument("world", type=Path)
    p.add_argument("content", type=Path)
    p.add_argument("--fresh", action="store_true", help="hide everything from players (ignore what they knew)")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("info", help="summarize a saved world")
    p.add_argument("world", type=Path)
    p.set_defaults(func=cmd_info)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
