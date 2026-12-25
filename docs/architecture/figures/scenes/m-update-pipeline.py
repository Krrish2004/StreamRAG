"""Target design of the update pipeline: one reconcile that plans against the graph's own nodes, then applies."""

from kit import Scene

OPTIONS = {"height": 640, "scale": 0.8, "shift": (0, 10)}


def scene() -> Scene:
    s = Scene()

    def compare(u: float) -> None:
        s.sheets((u - 0.6, 0.1, 0), 1, s=0.85)
        s.part("cyl(0.62,0.2,segs=48,z0=0)", "SLATE", (u + 0.62, 0, 0))
        for a, b in ((0.4, 0.22), (0.84, 0.22), (0.62, -0.26)):
            s.ball((u + a, b, 0.42), 0.19)

    def apply(u: float) -> None:
        s.part("cyl(1.0,0.22,segs=64,z0=0)", "SLATE", (u, 0, 0))
        for a, b in ((-0.45, 0.3), (0.45, 0.3), (0, -0.45)):
            s.ball((u + a, b, 0.5), 0.28, "GLOW")

    def link(u: float) -> None:
        s.part("cyl(1.0,0.22,segs=64,z0=0)", "SLATE", (u, 0, 0))
        spots = [(u - 0.5, 0.35, 0.55), (u + 0.5, 0.35, 0.55), (u, -0.45, 0.55)]
        for a, b in ((0, 2), (1, 2)):
            s.rod(spots[a], spots[b], 0.06)
        for p in spots:
            s.ball(p, 0.26)

    s.row([
        (lambda u: s.sheets((u, 0, 0), 1), 0.7, "New text", "the only text\nthat is read", False),
        (lambda u: s.gear((u, 0, 0)), 1.0, "Parse once", "ok, failed or\nunsupported", False),
        (compare, 1.3, "Compare", "with the nodes\nthe graph holds", False),
        (lambda u: s.table((u, 0, 0), 4, -1), 0.9, "Plan", "complete before\nanything changes", True),
        (apply, 1.05, "Apply", "one step; then hash\nand revision", True),
        (link, 1.05, "link_node", "the one linker,\n500 dependents inline", False),
    ], 3.85)

    s.graph((1.9, 5.6, 0), 1.2)
    s.label((1.9, 7.3, 2.6), "Graph", "its nodes are the\nfile's previous version", "above")
    s.rod((0.55, 3.85, 0.2), (-1.5, 1.25, 0.2), tip=True)
    s.rod((5.5, 1.45, 0.2), (3.55, 3.85, 0.2), tip=True)
    return s
