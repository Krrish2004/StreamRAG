"""Shapes, camera and lettering shared by the architecture figures.

Sculta models and renders every object. Its own lettering is made of blocks, so labels are set
in Inter afterwards, at positions worked out from the geometry Sculta exports.

Coordinates here are (u, v, z): right on the page, away from the reader, up.
"""

import math
import os
import subprocess
import tempfile
from typing import List, NamedTuple, Sequence, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

Point = Tuple[float, float, float]
RENDER, WIDTH = 2048, 1600  # Sculta's largest picture; the width of a finished figure
SIN, COS = math.sin(math.radians(29)), math.cos(math.radians(29))  # Sculta's iso camera
LIGHT = (0.55, -0.25)  # How far a shadow falls per unit of height, in u and v
OVERLAP = 0.22  # Share of a label that may lie over an object before the figure is refused
FONTS = os.environ.get("INTER_FONTS", "/usr/share/fonts/opentype/inter")
THEMES = {
    "dark": {"back": (34, 35, 38), "ink": (240, 240, 240), "soft": (176, 178, 184), "line": (112, 115, 123),
             "accent": (255, 166, 77), "shadow": 120,
             "steel": (0.82, 0.83, 0.86), "slate": (0.36, 0.38, 0.43), "link": (0.60, 0.62, 0.68), "glow": (0.99, 0.60, 0.18)},
    "light": {"back": (247, 248, 250), "ink": (28, 30, 34), "soft": (88, 92, 101), "line": (150, 155, 165),
              "accent": (178, 88, 6), "shadow": 60,
              "steel": (0.80, 0.82, 0.86), "slate": (0.33, 0.36, 0.42), "link": (0.45, 0.48, 0.55), "glow": (0.99, 0.60, 0.18)},
}


class Label(NamedTuple):
    at: Point
    title: str
    note: str = ""
    side: str = "below"  # below, above, left or right of the point
    accent: bool = False


def xyz(p: Point) -> Point:
    u, v, z = p
    return (u - v) * math.sqrt(0.5), (u + v) * math.sqrt(0.5), z


def flat(x: float, y: float, z: float) -> Tuple[float, float]:
    """Screen position in model units, y downwards."""
    return (x + y) * math.sqrt(0.5), -(SIN * (y - x) * math.sqrt(0.5) + COS * z)


class Scene:
    """Collects Sculta parts and labels."""

    def __init__(self) -> None:
        self.lines: List[str] = []
        self.labels: List[Label] = []

    def part(self, shape: str, look: str, at: Point = (0, 0, 0), turn: float = 45) -> None:
        """Turned 45 degrees, a shape faces the reader instead of the corner."""
        x, y, z = xyz(at)
        self.lines.append(f"p{len(self.lines)} = {shape} | rot(0,0,{turn}) | move({x:.4f},{y:.4f},{z:.4f}) | {look}")

    def label(self, at: Point, title: str, note: str = "", side: str = "below", accent: bool = False) -> None:
        self.labels.append(Label(at, title, note, side, accent))

    # -- things -------------------------------------------------------------

    def block(self, at: Point, w: float, d: float, h: float, look: str = "STEEL", round_: float = 0.12) -> None:
        self.part(f"box({w},{d},{h},z0=0) | bevel(vertical,{round_},segs=4)", look, at)

    def ball(self, at: Point, r: float, look: str = "STEEL") -> None:
        self.part(f"sphere({r},segs=40)", look, at)

    def rod(self, a: Point, b: Point, r: float = 0.05, look: str = "LINK", tip: bool = False) -> None:
        """A straight link, with an arrowhead at b if asked."""
        if tip:
            length = math.dist(a, b)
            cut = tuple(q + (p - q) * min(0.9, 0.5 / length) for p, q in zip(a, b))
            ax, ay, az = xyz(cut)
            bx, by, bz = xyz(b)
            steps = 18
            for i in range(steps):  # Sculta cones stand upright, so an arrowhead is a stack of rings
                s, t = i / steps, (i + 1.02) / steps
                p, q = ([m + (n - m) * k for m, n in zip((ax, ay, az), (bx, by, bz))] for k in (s, t))
                self.lines.append(f"p{len(self.lines)} = tube([({p[0]:.4f},{p[1]:.4f},{p[2]:.4f}),"
                                  f"({q[0]:.4f},{q[1]:.4f},{q[2]:.4f})], r={r * 3.2 * (1 - s) + 0.012:.4f}) | {look}")
            b = cut  # type: ignore[assignment]
        ends = ",".join("({:.4f},{:.4f},{:.4f})".format(*xyz(p)) for p in (a, b))
        self.lines.append(f"p{len(self.lines)} = tube([{ends}], r={r}) | {look}")

    def terminal(self, at: Point, look: str = "STEEL", screen: str = "SLATE", s: float = 1.0) -> None:
        """An agent, or anything else a person reads."""
        u, v, z = at
        self.block((u, v, z), 1.3 * s, 0.75 * s, 0.1 * s, look, 0.08)
        self.part(f"box({1.9 * s},{0.14 * s},{1.25 * s},z0=0) | bevel(vertical,0.05,segs=2)", look, (u, v, z + 0.22 * s))
        self.block((u, v, z), 0.3 * s, 0.14 * s, 0.3 * s, look, 0.03)
        self.part(f"box({1.68 * s},{0.05 * s},{1.03 * s},z0=0)", screen, (u, v - 0.075 * s, z + 0.33 * s))
        for i, w in enumerate((0.9, 1.2, 0.6)):
            self.part(f"box({w * s},{0.04 * s},{0.08 * s},z0=0)", "GLOW" if i == 0 else look,
                      (u - (1.4 - w) * s / 2, v - 0.11 * s, z + (1.08 - 0.27 * i) * s))

    def sheets(self, at: Point, n: int = 3, look: str = "STEEL", mark: str = "SLATE", s: float = 1.0) -> None:
        """Source files."""
        u, v, z = at
        for i in range(n):
            self.block((u + 0.1 * i * s, v + 0.07 * i * s, z + 0.17 * i * s), 1.15 * s, 1.5 * s, 0.1 * s, look, 0.07)
        top = z + (0.17 * (n - 1) + 0.1) * s
        for i, w in enumerate((0.8, 0.55, 0.75, 0.4)):
            self.part(f"box({w * s},{0.11 * s},{0.03 * s},z0=0)", mark,
                      (u + (0.1 * (n - 1) - (0.8 - w) / 2) * s, v + (0.07 * (n - 1) + 0.48 - 0.32 * i) * s, top))

    def gear(self, at: Point, look: str = "STEEL", hub: str = "SLATE", s: float = 1.0) -> None:
        """A parser."""
        self.part(f"gear(14,module={0.13 * s},h={0.36 * s},bore={0.2 * s},z0=0)", look, at)
        self.part(f"cyl({0.19 * s},{0.6 * s},z0=0)", hub, at)

    def disk(self, at: Point, look: str = "STEEL", s: float = 1.0, n: int = 3) -> None:
        """Something saved."""
        for i in range(n):
            self.part(f"cyl({0.75 * s},{0.26 * s},segs=64,z0=0)", look, (at[0], at[1], at[2] + 0.34 * s * i))
            if i:
                self.part(f"cyl({0.66 * s},{0.1 * s},segs=64,z0=0)", "SLATE", (at[0], at[1], at[2] + (0.34 * i - 0.09) * s))

    def lock(self, at: Point, s: float = 1.0) -> None:
        """Exclusive ownership."""
        u, v, z = at
        self.part(f"torus({0.42 * s},{0.12 * s},segs=48,rings=16) | rot(90,0,0)", "STEEL", (u, v, z + 1.0 * s))
        self.block(at, 1.3 * s, 0.6 * s, 1.0 * s, "SLATE")
        self.part(f"cyl({0.13 * s},{0.1 * s},axis=y)", "GLOW", (u, v - 0.3 * s, z + 0.5 * s))

    def rings(self, at: Point, s: float = 1.0) -> None:
        """A socket that listens."""
        for r in (1.0, 0.66, 0.32):
            self.part(f"pipe({r * s},{(r - 0.14) * s},{0.22 * s})", "GLOW" if r < 0.4 else "STEEL",
                      (at[0], at[1], at[2] + (0.11 + (1.0 - r) * 0.9) * s))

    def gate(self, at: Point, s: float = 1.0) -> None:
        """A check that lets things through or stops them."""
        u, v, z = at
        for side in (-0.62, 0.62):
            self.block((u + side * s, v, z), 0.3 * s, 0.4 * s, 1.4 * s, "GLOW", 0.05)
        self.part(f"box({1.54 * s},{0.4 * s},{0.3 * s},z0=0)", "GLOW", (u, v, z + 1.4 * s))

    def stack(self, at: Point, n: int = 3, look: str = "STEEL", s: float = 1.0, mark: int = -1) -> None:
        """Layers, or a cache. `mark` picks one layer to highlight."""
        for i in range(n):
            self.block((at[0], at[1], at[2] + 0.36 * s * i), 1.6 * s, 1.2 * s, 0.24 * s, "GLOW" if i == mark else look, 0.1)

    def queue(self, at: Point, n: int = 4, look: str = "STEEL", s: float = 1.0, mark: int = -1) -> None:
        """Things waiting their turn, left to right."""
        for i in range(n):
            self.block((at[0] + (i - (n - 1) / 2) * 0.62 * s, at[1], at[2]), 0.48 * s, 0.7 * s, 0.6 * s,
                       "GLOW" if i == mark else look, 0.06)

    def table(self, at: Point, rows: int = 5, mark: int = 1, s: float = 1.0) -> None:
        """A list or an index. `mark` picks one row to highlight."""
        for i in range(rows):
            self.block((at[0], at[1] + (0.45 * (rows - 1) / 2 - 0.45 * i) * s, at[2]), 1.5 * s, 0.32 * s, 0.22 * s,
                       "GLOW" if i == mark else "STEEL", 0.05)

    def clock(self, at: Point, s: float = 1.0) -> None:
        """A timer, an interval or a timeout."""
        u, v, z = at
        self.part(f"cyl({0.8 * s},{0.22 * s},segs=64,axis=y)", "STEEL", (u, v, z + 0.8 * s))
        self.part(f"cyl({0.66 * s},{0.06 * s},segs=64,axis=y)", "SLATE", (u, v - 0.1 * s, z + 0.8 * s))
        self.part(f"box({0.08 * s},{0.06 * s},{0.5 * s})", "GLOW", (u, v - 0.15 * s, z + 1.03 * s))
        self.part(f"box({0.36 * s},{0.06 * s},{0.08 * s})", "GLOW", (u + 0.16 * s, v - 0.15 * s, z + 0.8 * s))

    def cross(self, at: Point, s: float = 1.0) -> None:
        """A failure, or something that is refused."""
        for angle in (45, -45):
            self.part(f"box({1.1 * s},{0.16 * s},{0.2 * s}) | rot(0,{angle},0)", "GLOW", (at[0], at[1], at[2] + 0.5 * s))

    def funnel(self, at: Point, s: float = 1.0, look: str = "STEEL") -> None:
        """Many things reduced to few: a filter or a limit."""
        self.part(f"cone({0.22 * s},{0.85 * s},{0.9 * s}) | align_z0(0)", look, (at[0], at[1], at[2] + 0.35 * s))
        self.part(f"cyl({0.22 * s},{0.4 * s},z0=0)", look, at)

    def pixels(self, at: Point, art: Sequence[str], s: float = 1.0) -> None:
        """A small picture. In `art`, # is light, o is highlighted and . is dark."""
        for r, line in enumerate(art):
            for c, mark in enumerate(line):
                self.part(f"box({0.3 * s},{0.16 * s},{0.3 * s},z0=0)", {"#": "STEEL", "o": "GLOW", ".": "SLATE"}[mark],
                          (at[0] + (c - (len(line) - 1) / 2) * 0.33 * s, at[1], at[2] + (0.1 + (len(art) - 1 - r) * 0.33) * s))

    def ghost(self, at: Point, s: float = 1.0) -> None:
        """Code that exists but nothing calls: an outline with nothing in it."""
        self.part(f"box({1.3 * s},{1.3 * s},{1.0 * s},z0=0) | shell({0.09 * s}, open_top=true)", "SLATE", at)

    def row(self, stops: Sequence[tuple], gap: float, v: float = 0.0, number: bool = True) -> None:
        """Stations from left to right, joined by arrows.

        Each stop is (draw, half_width, title, note, accent), where draw(u) places the object at (u, v, 0).
        """
        first = -gap * (len(stops) - 1) / 2
        for i, (thing, half, title, note, accent) in enumerate(stops):
            u = first + gap * i
            thing(u)
            self.label((u, v - 1.45, 0), f"{i + 1}  {title}" if number else title, note, "below", accent)
            if i:
                self.rod((u - gap + stops[i - 1][1] + 0.12, v, 0.18), (u - half - 0.12, v, 0.18), tip=True)

    def graph(self, at: Point, s: float = 1.0, base: bool = True) -> None:
        """The code graph on its stand, as in the banner."""
        u, v, z = at
        if base:
            self.part(f"cyl({1.5 * s},{0.3 * s},segs=72,z0=0) | bevel(top_rim,{0.07 * s},segs=3)", "SLATE", at)
            z += 0.3 * s
            self.part(f"cyl({0.09 * s},{0.8 * s},z0=0)", "SLATE", (u, v, z))
        core = (u, v, z + 0.95 * s)
        around = [(math.cos(a) * s, math.sin(a) * s, z + h * s) for a, h in
                  ((0.35, 0.75), (1.6, 0.6), (2.75, 0.95), (3.95, 0.5), (5.2, 0.62))] + [(0.1 * s, 0.1 * s, z + 1.95 * s)]
        nodes = [(u + a, v + b, c) for a, b, c in around]
        for i, j in ((0, 1), (1, 2), (2, 3), (3, 4), (4, 0), (5, 0), (5, 2), (5, 3)):
            self.rod(nodes[i], nodes[j], 0.035 * s)
        for n in nodes:
            self.rod(core, n, 0.035 * s)
            self.ball(n, 0.19 * s)
        self.ball(core, 0.32 * s, "GLOW")


def _look(name: str, rgb: Sequence[float]) -> str:
    return f'mat("{name}", color=({rgb[0]},{rgb[1]},{rgb[2]}), metallic=0.2, roughness=0.45)'


def _render(scene: Scene, theme: dict) -> Tuple[Image.Image, Image.Image, List[Point], list]:
    """Sculta's picture, a mask of what is not backdrop, and the exported vertices and faces."""
    script = "\n".join(scene.lines)
    for name in ("steel", "slate", "link", "glow"):
        script = script.replace(f"| {name.upper()}", f"| {_look(name, theme[name])}")
    with tempfile.TemporaryDirectory() as folder:
        source, png, obj = (os.path.join(folder, f"f.{e}") for e in ("sculta", "png", "obj"))
        with open(source, "w", encoding="utf-8") as f:
            f.write(script + "\n")
        done = subprocess.run([os.environ.get("SCULTA", "sculta"), "eval", "--strict", "--scene", "--view", "iso", "--size",
                               str(RENDER), "--render", png, "--out", obj, source], capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(done.stderr[-800:] + done.stdout[-400:])
        picture = Image.open(png).convert("RGB")
        vertices, faces = [], []
        with open(obj, encoding="utf-8") as f:
            for line in f:
                if line.startswith("v "):
                    vertices.append(tuple(map(float, line.split()[1:4])))
                elif line.startswith("f "):
                    faces.append([int(w.split("/")[0]) - 1 for w in line.split()[1:]])
    backdrop = picture.crop((RENDER - 1, 0, RENDER, RENDER)).resize((RENDER, RENDER))
    mask = ImageChops.difference(picture, backdrop).convert("L").point(lambda p: 255 if p else 0)
    mask.paste(0, (0, 0, 60, 40))  # Sculta writes the view's name here
    return picture, mask, vertices, faces


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(os.path.join(FONTS, f"Inter-{name}.otf"), size)


def draw(scene: Scene, theme_name: str, out: str, height: int, scale: float = 1.0, shift: Tuple[int, int] = (0, 0)) -> None:
    """Compose shadow, picture and lettering. `scale` is the scene's width as a share of the figure's."""
    theme = THEMES[theme_name]
    picture, mask, vertices, faces = _render(scene, theme)
    spots = [flat(*v) for v in vertices]
    left, right = min(s[0] for s in spots), max(s[0] for s in spots)
    top, bottom = min(s[1] for s in spots), max(s[1] for s in spots)
    box = mask.getbbox()
    zoom = (box[2] - box[0]) / (right - left)
    if abs(zoom * (bottom - top) - (box[3] - box[1])) > 6:
        raise RuntimeError("the camera is not where the labels expect it")

    # Everything is laid out at Sculta's scale and reduced once, which also smooths its edges
    grow = (box[2] - box[0]) / (WIDTH * scale)
    size = (int(WIDTH * grow), int(height * grow))
    ox = (size[0] - (box[2] - box[0])) // 2 + int(shift[0] * grow)
    oy = (size[1] - (box[3] - box[1])) // 2 + int(shift[1] * grow)

    def place(p: Tuple[float, float]) -> Tuple[float, float]:
        return ox + (p[0] - left) * zoom, oy + (p[1] - top) * zoom

    shade = Image.new("L", size, 0)
    pen = ImageDraw.Draw(shade)
    sx, sy, _ = xyz((LIGHT[0], LIGHT[1], 0))
    ground = [place(flat(x + sx * max(z, 0), y + sy * max(z, 0), 0)) for x, y, z in vertices]
    for face in faces:
        pen.polygon([ground[i] for i in face], fill=theme["shadow"])
    shade = shade.filter(ImageFilter.GaussianBlur(9 * grow))
    canvas = Image.new("RGB", size, theme["back"])
    canvas.paste((0, 0, 0), (0, 0), shade)
    canvas.paste(picture.crop(box), (ox, oy), mask.crop(box))
    canvas = canvas.resize((WIDTH, height), Image.LANCZOS)

    solid = Image.new("L", size, 0)
    solid.paste(mask.crop(box), (ox, oy))
    solid = solid.resize((WIDTH, height), Image.BILINEAR)
    pen, bold, plain = ImageDraw.Draw(canvas), _font("SemiBold", 27), _font("Regular", 22)
    placed: List[Tuple[str, Tuple[float, float, float, float]]] = []
    for item in scene.labels:
        px, py = (c / grow for c in place(flat(*xyz(item.at))))
        rows = [(item.title, bold, theme["accent"] if item.accent else theme["ink"], 35)]
        rows += [(t, plain, theme["soft"], 29) for t in item.note.split("\n") if t]
        tall = sum(r[3] for r in rows)
        y = {"below": py + 10, "above": py - tall - 8}.get(item.side, py - tall / 2)
        anchor, x = {"left": ("ra", px - 14), "right": ("la", px + 14)}.get(item.side, ("ma", px))
        area = None
        for text, font, fill, step in rows:
            extent = pen.textbbox((x, y), text, font=font, anchor=anchor)
            if extent[0] < 12 or extent[2] > WIDTH - 12 or extent[1] < 8 or extent[3] > height - 8:
                raise RuntimeError(f"label runs off the figure: {text}")
            pen.text((x, y), text, font=font, fill=fill, anchor=anchor)
            area = extent if area is None else (min(area[0], extent[0]), min(area[1], extent[1]),
                                                max(area[2], extent[2]), max(area[3], extent[3]))
            y += step
        if area is None:
            continue
        for other, (l, t, r, b) in placed:
            if area[0] < r + 6 and l < area[2] + 6 and area[1] < b + 2 and t < area[3] + 2:
                raise RuntimeError(f"labels collide: '{item.title}' and '{other}'")
        placed.append((item.title, area))
        covered = solid.crop(tuple(int(c) for c in area)).resize((1, 1), Image.BOX).getpixel((0, 0)) / 255
        if covered > OVERLAP:
            raise RuntimeError(f"label '{item.title}' sits on an object ({covered:.0%} covered): move it or the object")
    canvas.save(out, quality=88, method=6)
