"""The dashboard pipeline."""

from kit import Scene

OPTIONS = {"height": 440, "scale": 0.80, "shift": (0, -55)}


def scene() -> Scene:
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

    s.row([
        (rows, 0.8, "summary", "files, links, hotspots,\nfrom the daemon", False),
        (lambda u: cloud(u, False), 0.95, "layout", "linked files\npull together", False),
        (lambda u: cloud(u, True), 1.0, "scene", "drawn in 3D by the\nbuilt-in renderer", True),
        (pixels, 1.05, "picture", "2×2 pixels in\neach character", False),
        (lambda u: s.terminal((u, 0, 0), s=1.15), 1.1, "views and app", "tabs, keys\nand the frame", False),
    ], 4.3)
    return s
