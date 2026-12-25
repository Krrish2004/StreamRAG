"""Target design of the graph store: one closed store, reached only through public methods."""

from kit import Scene

OPTIONS = {"height": 900, "scale": 0.60, "shift": (20, -45)}


def scene() -> Scene:
    s = Scene()
    s.graph((0, 10.5, 0), 1.25)
    s.label((2.2, 10.5, 0.9), "graph.py", "the store: nodes, links\nand every index", "right")
    s.gate((0, 0.8, 0), 1.35)
    s.label((1.5, 0.8, 0.9), "Public methods", "the only way in", "right", True)
    s.rod((0, 2.6, 0.2), (0, 7.6, 0.2), tip=True)

    s.block((-5.5, -5.5, 0), 1.5, 1.2, 0.9, "STEEL")
    s.label((-5.5, -6.6, 0), "Bridge", "adds and removes\nnodes and links", "below")
    s.terminal((0, -5.5, 0))
    s.label((0, -6.6, 0), "Tools", "look up and walk", "below")
    s.gear((5.5, -5.5, 0))
    s.label((5.5, -6.8, 0), "analysis.py", "cycles, unused code, paths", "below")
    for u in (-5.5, 0, 5.5):
        s.rod((u * 0.8, -4.2, 0.2), (u * 0.08, -0.3, 0.2), tip=True)

    s.table((11.0, -5.5, 0), 4, 1)
    s.label((11.0, -6.8, 0), "languages/table.py", "rules per language", "below")
    s.rod((10.0, -5.5, 0.2), (6.6, -5.5, 0.2), tip=True)

    # The bypass: aimed straight at the store, past the gate, and stopped.
    s.rod((-6.0, -4.3, 0.2), (-3.2, 2.6, 0.2))
    s.cross((-2.9, 3.6, 0), 1.2)
    s.label((-3.9, 3.6, 0.5), "graph._nodes", "private access fails\na lint test", "left")
    return s
