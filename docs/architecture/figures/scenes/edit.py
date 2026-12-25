"""The path of one file change."""

from kit import Scene

OPTIONS = {"height": 430, "scale": 0.86, "shift": (0, -55)}


def scene() -> Scene:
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

    s.row([
        (lambda u: s.sheets((u, 0, 0), 1), 0.7, "File saved", "old and new text\nare both parsed", False),
        (gate, 0.85, "Meaning changed?", "if not, only line\nnumbers move", True),
        (compare, 1.15, "Compare", "added, removed,\nchanged, renamed", False),
        (apply, 1.05, "Update nodes", "removals first", False),
        (link, 1.05, "Link its names", "calls, types,\nbases, decorators", False),
        (others, 1.3, "Relink others", "files that mention\na changed name", False),
    ], 3.85)
    return s
