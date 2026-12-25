"""Draw the figures in docs/architecture/README.md.

    pip install pillow && npm i -g sculta-3d     # and the Inter font; set INTER_FONTS to its folder
    python docs/architecture/figures/build.py    # or name the figures to redraw
"""

import os
import sys
from concurrent.futures import ProcessPoolExecutor
from typing import Callable, Dict, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from kit import Scene, draw  # noqa: E402


def system() -> Scene:
    s = Scene()
    for v, name, note in ((6.3, "Claude Code", ""), (2.1, "Codex", ""), (-2.1, "Antigravity CLI", "")):
        s.terminal((-7.4, v, 0))
        s.label((-8.5, v, 0.75), name, note, "left")
        s.block((-4.4, v, 0), 0.9, 0.9, 0.7, "SLATE")
        s.rod((-6.7, v, 0.2), (-4.9, v, 0.2))
        s.rod((-3.9, v, 0.2), (-1.7 if v > 4 else -2.05, 0.25 * v, 0.2), tip=True)
    s.label((-3.9, 6.9, 0.75), "MCP server", "one small process per agent", "above")
    s.terminal((-7.4, -6.3, 0), "SLATE", "STEEL")
    s.label((-8.5, -6.3, 0.75), "Dashboard", "streamrag tui", "left")
    s.rod((-6.4, -6.1, 0.2), (-1.55, -1.35, 0.2), tip=True)
    s.graph((0, 0, 0), 1.35)
    s.label((0, -2.1, 0), "Daemon", "one per project,\nholds the live graph", "below", True)
    for i, (v, name, note) in enumerate(((6.3, "TypeScript parser", "Node.js"), (2.1, "Rust, C, C++ parser", "Rust"),
                                         (-2.1, "Java parser", "JVM"))):
        s.gear((5.4, v, 0))
        s.label((6.5, v, 0.3), name, note, "right")
        s.rod((1.7 if v > 4 else 2.1, 0.25 * v, 0.2), (4.35, v, 0.2), tip=True)
    s.disk((5.4, -6.3, 0))
    s.label((6.5, -6.3, 0.4), "Saved graph", "~/.claude/streamrag", "right")
    s.rod((1.55, -1.35, 0.2), (4.5, -5.7, 0.2), tip=True)
    s.sheets((-0.1, 9.0, 0), 4)
    s.label((0.05, 10.1, 0.6), "Your project", "read directly from disk", "above")
    s.rod((0, 8.0, 0.2), (0, 5.4, 0.2), tip=True)
    return s


def _row(s: Scene, stops: list, gap: float) -> None:
    """Numbered stations from left to right, joined by arrows."""
    first = -gap * (len(stops) - 1) / 2
    for i, (thing, half, title, note, accent) in enumerate(stops):
        u = first + gap * i
        thing(u)
        s.label((u, -1.45, 0), f"{i + 1}  {title}", note, "below", accent)
        if i:
            s.rod((u - gap + stops[i - 1][1] + 0.12, 0, 0.18), (u - half - 0.12, 0, 0.18), tip=True)


def question() -> Scene:
    s = Scene()
    _row(s, [
        (lambda u: s.terminal((u, 0, 0)), 0.95, "The agent asks", "who calls send?", False),
        (lambda u: s.block((u, 0, 0), 1.2, 1.2, 0.9, "SLATE"), 0.6, "MCP server", "passes it to\nthe daemon", False),
        (lambda u: s.sheets((u - 0.1, 0, 0), 4), 0.75, "Look at the disk", "has any file\nchanged?", True),
        (lambda u: s.gear((u, 0, 0), s=1.05), 1.05, "Read changes", "only the files\nthat did", False),
        (lambda u: s.graph((u, 0, 0), 0.85), 1.3, "Run the tool", "inside the daemon,\nnext to the graph", False),
        (lambda u: s.terminal((u, 0, 0)), 0.95, "Answer", "callers with\nfile and line", False),
    ], 3.75)
    return s


def edit() -> Scene:
    s = Scene()

    def gate(u: float) -> None:
        for side in (-0.62, 0.62):
            s.block((u + side, 0, 0), 0.3, 0.4, 1.4, "GLOW", 0.05)
        s.part("box(1.54,0.4,0.3,z0=0)", "GLOW", (u, 0, 1.4))

    def compare(u: float) -> None:
        s.sheets((u - 0.62, 0.35, 0), 1, "SLATE", "STEEL", 0.85)
        s.sheets((u + 0.5, -0.2, 0), 1, "STEEL", "SLATE", 0.85)

    def apply(u: float) -> None:
        s.part("cyl(1.0,0.22,segs=64,z0=0)", "SLATE", (u, 0, 0))
        for a, b, look in ((-0.45, 0.3, "STEEL"), (0.45, 0.3, "GLOW"), (0, -0.45, "STEEL")):
            s.ball((u + a, b, 0.5), 0.28, look)

    def link(u: float) -> None:
        s.part("cyl(1.0,0.22,segs=64,z0=0)", "SLATE", (u, 0, 0))
        spots = [(u - 0.5, 0.35, 0.55), (u + 0.5, 0.35, 0.55), (u, -0.45, 0.55)]
        for a, b in ((0, 2), (1, 2)):
            s.rod(spots[a], spots[b], 0.06, "GLOW")
        for p in spots:
            s.ball(p, 0.26)

    def others(u: float) -> None:
        s.sheets((u - 0.75, 0.55, 0), 2, s=0.7)
        s.sheets((u + 0.55, 0.75, 0), 2, s=0.7)
        s.sheets((u - 0.05, -0.6, 0), 2, s=0.7)

    _row(s, [
        (lambda u: s.sheets((u, 0, 0), 1), 0.7, "File saved", "old and new text\nare both parsed", False),
        (gate, 0.85, "Meaning changed?", "if not, only line\nnumbers move", True),
        (compare, 1.15, "Compare", "added, removed,\nchanged, renamed", False),
        (apply, 1.05, "Update nodes", "removals first", False),
        (link, 1.05, "Link its names", "calls, types,\nbases, decorators", False),
        (others, 1.3, "Relink others", "files that mention\na changed name", False),
    ], 3.85)
    return s


def parsing() -> Scene:
    s = Scene()
    rows = ((6.0, "Python", "Python ast", "built in, no process", "", ""),
            (2.0, "TypeScript, JavaScript", "TypeScript compiler", "needs Node.js", "tree-sitter or regex",
             "tree-sitter for TSX and JSX"),
            (-2.0, "Rust, C, C++", "syn and libclang", "you build it once", "tree-sitter or regex", "tree-sitter for Rust"),
            (-6.0, "Java", "JavaParser", "needs a JVM", "regex", ""))
    for v, language, parser, need, fallback, detail in rows:
        s.sheets((-6.6, v, 0), 2, s=0.95)
        s.label((-7.4, v, 0.3), language, "", "left")
        s.rod((-5.6, v, 0.18), (-3.95, v, 0.18), tip=True)
        s.gear((-2.8, v, 0), "GLOW" if v > 4 else "STEEL")
        s.label((-1.85, v + 0.75, 0.3), parser, need, "right")
        if fallback:
            s.rod((-1.75, v - 0.35, 0.18), (3.1, v - 0.35, 0.18), 0.035)
            s.gear((3.9, v - 0.35, 0), "SLATE", "STEEL", 0.7)
            s.label((4.6, v + 0.35, 0.3), fallback, detail or "if it does not answer", "right")
    return s


def model() -> Scene:
    s = Scene()
    at = {"imp": (-6.6, 3.6, 0), "encode": (-2.0, 4.6, 0.6), "send": (0.8, 0.2, 0.75), "client": (-5.4, -4.4, 0),
          "base": (-0.6, -6.2, 0), "response": (6.0, 2.6, 0), "retry": (5.6, -3.4, 0.6)}
    s.part("cone(0.62,0.12,1.2)", "SLATE", at["imp"])
    s.ball(at["encode"], 0.58)
    s.ball(at["send"], 0.75, "GLOW")
    for key in ("client", "base", "response"):
        s.block(at[key], 1.25, 1.25, 1.05, "STEEL")
    s.ball(at["retry"], 0.58)

    def edge(a: str, b: str, start: float, end: float, text: str, side: str) -> None:
        p, q = at[a], at[b]
        p, q = (p[0], p[1], 0.5), (q[0], q[1], 0.5)
        reach = ((q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2) ** 0.5
        cut = [tuple(m + (n - m) * k for m, n in zip(p, q)) for k in (start / reach, 1 - end / reach)]
        s.rod(cut[0], cut[1], 0.055, tip=True)
        u, v, z = ((m + n) / 2 for m, n in zip(*cut))
        s.label((u - (0.45 if side == "left" else 0), v, z + (0.25 if side == "above" else 0)), text, "", side, True)

    edge("imp", "encode", 0.75, 0.75, "imports", "above")
    edge("send", "encode", 0.85, 0.75, "calls", "right")
    edge("client", "base", 1.0, 1.0, "inherits", "above")
    edge("send", "response", 0.85, 1.1, "uses_type", "above")
    edge("send", "retry", 0.85, 0.75, "decorated_by", "left")
    s.label((-6.6, 2.2, 0), "import", "from codec import encode", "below")
    s.label((-2.0, 4.6, 1.2), "function", "encode", "above")
    s.label((-0.1, 0.0, 0.6), "function", "Client.send", "left")
    s.label((-6.2, -4.4, 0.5), "class", "Client", "left")
    s.label((0.3, -6.2, 0.5), "class", "Session", "right")
    s.label((6.9, 2.6, 0.5), "class", "Response", "right")
    s.label((6.3, -3.4, 0.6), "function", "retry", "right")
    return s


def resolution() -> Scene:
    s = Scene()
    steps = (("Follow it", "the import, or the\nclass it belongs to", "high"),
             ("Use the type", "annotation, assignment,\nself, super()", "high"),
             ("Look nearby", "the same file, or files\nthis one imports", "high"),
             ("One candidate", "only one method has\nthat name", "medium"),
             ("Closest match", "nearest file path and\nmost shared links", "medium or low"),
             ("No link", "built-in, external\nor unknown", "none"))
    for i, (title, note, sure) in enumerate(steps):
        u, h = -8.5 + 3.4 * i, 3.3 - 0.6 * i
        s.block((u, 0, 0), 3.2, 2.6, h, {"high": "STEEL", "medium": "STEEL", "medium or low": "SLATE", "none": "SLATE"}[sure], 0.08)
        s.label((u, -1.35, 0), title, note, "below")
        s.label((u + (0 if i else -1.2), 1.45, h), sure, "", "above", sure == "high")
    s.ball((-8.5, 0, 3.3 + 0.5), 0.5, "GLOW")
    for i in range(5):
        u, h = -8.5 + 3.4 * i, 3.3 - 0.6 * i
        s.rod((u + (0.62 if not i else 0.2), 0, h + 0.3), (u + 3.1, 0, h - 0.3), 0.05, "GLOW", tip=True)
    return s


def lifecycle() -> Scene:
    s = Scene()

    def lock(u: float) -> None:
        s.part("torus(0.42,0.12,segs=48,rings=16) | rot(90,0,0)", "STEEL", (u, 0, 1.0))
        s.block((u, 0, 0), 1.3, 0.6, 1.0, "SLATE")
        s.part("cyl(0.13,0.1,axis=y)", "GLOW", (u, -0.3, 0.5))

    def listen(u: float) -> None:
        for r in (1.0, 0.66, 0.32):
            s.part(f"pipe({r},{r - 0.14},0.22)", "GLOW" if r < 0.4 else "STEEL", (u, 0, 0.11 + (1.0 - r) * 0.9))

    _row(s, [
        (lock, 0.65, "Take the lock", "so one daemon\nowns the project", False),
        (lambda u: s.disk((u, 0, 0)), 0.75, "Load", "the saved graph, if\nless than a day old", False),
        (listen, 1.0, "Listen", "clients can already\nsee progress", True),
        (lambda u: s.sheets((u - 0.1, 0, 0), 4), 0.75, "Index", "files whose hash\nis different", False),
        (lambda u: s.graph((u, 0, 0), 0.85), 1.3, "Serve", "answer, watch files,\nsave every minute", False),
        (lambda u: s.disk((u, 0, 0), "SLATE", 0.9), 0.7, "Save and exit", "after an hour\nwith no requests", False),
    ], 3.75)
    return s


def dashboard() -> Scene:
    s = Scene()
    spots = [(-0.75, 0.5, 0.5), (-0.2, 0.75, 1.15), (0.55, 0.55, 0.65), (0.75, -0.3, 1.25), (-0.55, -0.45, 1.35),
             (0.05, -0.65, 0.45), (0.05, 0.05, 1.9)]

    def cloud(u: float, joined: bool) -> None:
        points = [(u + a, b, c) for a, b, c in spots]
        if joined:
            for a, b in ((0, 1), (1, 2), (2, 3), (3, 5), (4, 5), (0, 4), (6, 1), (6, 3), (6, 4)):
                s.rod(points[a], points[b], 0.045)
        for i, p in enumerate(points):
            s.ball(p, 0.3 if joined else 0.16, "GLOW" if joined and i in (2, 6) else "STEEL")

    def pixels(u: float) -> None:
        art = ("..##..", ".####.", "##o###", "###o##", ".####.", "..##..")
        for r, line in enumerate(art):
            for c, mark in enumerate(line):
                s.part("box(0.3,0.16,0.3,z0=0)", {"#": "STEEL", "o": "GLOW", ".": "SLATE"}[mark],
                       (u + (c - 2.5) * 0.33, 0, 0.1 + (5 - r) * 0.33))

    def rows(u: float) -> None:
        for i in range(5):
            s.block((u, 0.9 - 0.45 * i, 0), 1.5, 0.32, 0.22, "GLOW" if i == 1 else "STEEL", 0.05)

    _row(s, [
        (rows, 0.8, "data", "files, links, hotspots,\nfrom the daemon", False),
        (lambda u: cloud(u, False), 0.95, "layout", "linked files\npull together", False),
        (lambda u: cloud(u, True), 1.0, "scene", "Sculta, or a\nbuilt-in renderer", True),
        (pixels, 1.05, "picture", "2×2 pixels in\neach character", False),
        (lambda u: s.terminal((u, 0, 0), s=1.15), 1.1, "views and app", "tabs, keys\nand the frame", False),
    ], 4.3)
    return s


FIGURES: Dict[str, Tuple[Callable[[], Scene], dict]] = {
    "system": (system, {"height": 800, "scale": 0.62}),
    "question": (question, {"height": 430, "scale": 0.86, "shift": (0, -55)}),
    "edit": (edit, {"height": 430, "scale": 0.86, "shift": (0, -55)}),
    "parsing": (parsing, {"height": 700, "scale": 0.50, "shift": (0, 0)}),
    "model": (model, {"height": 720, "scale": 0.66, "shift": (0, 0)}),
    "resolution": (resolution, {"height": 560, "scale": 0.92, "shift": (0, -25)}),
    "lifecycle": (lifecycle, {"height": 430, "scale": 0.84, "shift": (0, -55)}),
    "dashboard": (dashboard, {"height": 440, "scale": 0.80, "shift": (0, -55)}),
}


def build(job: Tuple[str, str]) -> str:
    name, theme = job
    make, options = FIGURES[name]
    out = os.path.join(HERE, f"{name}-{theme}.webp")
    try:
        draw(make(), theme, out, **options)
    except RuntimeError as exc:
        return f"FAILED {name}-{theme}: {exc}"
    return f"{name}-{theme}.webp {os.path.getsize(out) // 1024} KB"


if __name__ == "__main__":
    wanted = sys.argv[1:] or list(FIGURES)
    with ProcessPoolExecutor(8) as pool:
        results = list(pool.map(build, [(n, t) for n in wanted for t in ("dark", "light")]))
    print("\n".join(results))
    sys.exit(any(r.startswith("FAILED") for r in results))
