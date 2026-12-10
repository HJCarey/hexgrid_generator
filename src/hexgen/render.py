"""Render worlds to PNG images for previewing and tuning (no UI needed)."""

from __future__ import annotations

import math
from collections.abc import Iterable

from PIL import Image, ImageDraw, ImageFont

from .hexmath import Hex, corners, to_pixel
from .layers import ancestor, layer_center, layer_geometry, level_name, summarize_layer
from .model import Reveal, World

BACKGROUND = (22, 22, 26)
HIDDEN = (48, 48, 56)
CLUSTER_LINE = (25, 25, 30)
BUBBLE_LINE = (255, 214, 90)
TEXT = (230, 230, 230)
LEGEND_WIDTH = 150


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # older Pillow
        return ImageFont.load_default()


def _shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(c * factor))) for c in rgb)  # type: ignore[return-value]


class _Frame:
    """Maps hex-space pixel coordinates into the image with a margin."""

    def __init__(self, points: Iterable[tuple[float, float]], pad: float, extra_width: int = 0):
        pts = list(points)
        self.min_x = min(p[0] for p in pts) - pad
        self.min_y = min(p[1] for p in pts) - pad
        max_x = max(p[0] for p in pts) + pad
        max_y = max(p[1] for p in pts) + pad
        self.map_width = math.ceil(max_x - self.min_x)
        self.width = self.map_width + extra_width
        self.height = math.ceil(max_y - self.min_y)

    def __call__(self, x: float, y: float) -> tuple[float, float]:
        return x - self.min_x, y - self.min_y


def _edge(a: Hex, b: Hex, size: float) -> tuple[tuple[float, float], tuple[float, float]]:
    """Endpoints of the shared edge between neighbouring hexes a and b."""
    ax, ay = to_pixel(a, size)
    bx, by = to_pixel(b, size)
    mx, my = (ax + bx) / 2, (ay + by) / 2
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    px, py = -dy / length * size / 2, dx / length * size / 2
    return (mx + px, my + py), (mx - px, my - py)


def _legend(draw: ImageDraw.ImageDraw, world: World, biome_ids: Iterable[str], x: int, size: int = 14) -> None:
    font = _font(size)
    y = 12
    for bid in biome_ids:
        b = world.biomes[bid]
        draw.rectangle([x, y, x + size, y + size], fill=b.rgb, outline=(0, 0, 0))
        draw.text((x + size + 8, y), b.name, fill=TEXT, font=font)
        y += size + 8


def render_play(
    world: World,
    *,
    size: float = 10,
    view: str = "gm",
    clusters: bool = True,
    bubbles: bool = True,
    coords: bool = False,
    legend: bool = True,
) -> Image.Image:
    """The play layer. view="player" shows only what players can see."""
    player = view == "player"
    clusters = clusters and not player  # players don't get the world layer yet
    centers = {h: to_pixel(h, size) for h in world.cells}
    frame = _Frame(centers.values(), size * 1.5, LEGEND_WIDTH if legend else 0)
    img = Image.new("RGB", (frame.width, frame.height), BACKGROUND)
    draw = ImageDraw.Draw(img)

    for h, cell in world.cells.items():
        cx, cy = frame(*centers[h])
        visible = not player or cell.reveal != Reveal.HIDDEN
        color = world.biomes[cell.biome].rgb if visible else HIDDEN
        draw.polygon(corners(cx, cy, size), fill=color, outline=_shade(color, 0.8))
        shown = cell.features if not player else (
            [f for f in cell.features if f.revealed] if cell.reveal == Reveal.FULL else []
        )
        if shown:
            r = max(2.0, size * 0.3)
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(15, 15, 15), outline=(250, 250, 250))

    if clusters:
        parents = {h: ancestor(h, world.layer_radii, 1) for h in world.cells}
        width = max(1, round(size / 6))
        for h in world.cells:
            for n in h.neighbors():
                if n in parents and h < n and parents[h] != parents[n]:
                    p1, p2 = _edge(h, n, size)
                    draw.line([frame(*p1), frame(*p2)], fill=CLUSTER_LINE, width=width)

    if bubbles:
        width = max(2, round(size / 4))
        for bubble in world.bubbles.values():
            for h in bubble.hexes:
                if player and world.cells[h].reveal == Reveal.HIDDEN:
                    continue
                for n in h.neighbors():
                    if n not in bubble.hexes:
                        p1, p2 = _edge(h, n, size)
                        draw.line([frame(*p1), frame(*p2)], fill=BUBBLE_LINE, width=width)

    if coords and size >= 16:
        font = _font(max(8, int(size / 2.2)))
        for h in world.cells:
            cx, cy = frame(*centers[h])
            draw.text((cx, cy), h.key(), fill=(0, 0, 0), font=font, anchor="mm")

    if legend:
        present = {c.biome for c in world.cells.values()
                   if not player or c.reveal != Reveal.HIDDEN}
        _legend(draw, world, [b for b in world.biomes.biomes if b in present], frame.map_width + 10)
    return img


def render_world(world: World, *, size: float = 10, level: int = 1, legend: bool = True) -> Image.Image:
    """A layer above play (1 = regions, 2 = continents): one big hex per cell,
    colored by its dominant biome.

    `size` is the play-layer hex size, so this image lines up with render_play.
    """
    radii = world.layer_radii
    if not 1 <= level <= len(radii):
        raise ValueError(f"this world has no {level_name(level)} layer")
    big, rotation = layer_geometry(radii, level, size)
    summaries = summarize_layer(world.biome_map(), radii, level, skip=[world.biomes.rift])
    center = {p: to_pixel(layer_center(p, radii, level), size) for p in summaries}
    shapes = {p: corners(*center[p], big, rotation) for p in summaries}
    frame = _Frame((pt for pts in shapes.values() for pt in pts), size, LEGEND_WIDTH if legend else 0)
    img = Image.new("RGB", (frame.width, frame.height), BACKGROUND)
    draw = ImageDraw.Draw(img)

    for p, summary in summaries.items():
        pts = [frame(*pt) for pt in shapes[p]]
        draw.polygon(pts, fill=world.biomes[summary.dominant].rgb, outline=CLUSTER_LINE,
                     width=max(1, round(size / 5)))
        # Inner hex showing the second-biggest biome when it's a big share.
        fractions = summary.fractions()
        if len(fractions) > 1 and fractions[1][1] >= 0.25:
            cx, cy = frame(*center[p])
            draw.polygon(corners(cx, cy, big * 0.4, rotation), fill=world.biomes[fractions[1][0]].rgb)

    # The rift is a fixed landmark, drawn on top at play-layer detail.
    rift_color = world.biomes[world.biomes.rift].rgb
    for h in world.rift:
        cx, cy = frame(*to_pixel(h, size))
        draw.polygon(corners(cx, cy, size * 1.05), fill=rift_color)

    if legend:
        present = {s.dominant for s in summaries.values()} | {world.biomes.rift}
        _legend(draw, world, [b for b in world.biomes.biomes if b in present], frame.map_width + 10)
    return img


def contact_sheet(images: list[tuple[str, Image.Image]], columns: int = 3) -> Image.Image:
    """Tile labelled images into one sheet (for comparing seeds/settings)."""
    w = max(im.width for _, im in images)
    h = max(im.height for _, im in images) + 24
    rows = math.ceil(len(images) / columns)
    sheet = Image.new("RGB", (w * columns, h * rows), BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    font = _font(16)
    for i, (label, im) in enumerate(images):
        x, y = (i % columns) * w, (i // columns) * h
        draw.text((x + 8, y + 4), label, fill=TEXT, font=font)
        sheet.paste(im, (x, y + 24))
    return sheet
