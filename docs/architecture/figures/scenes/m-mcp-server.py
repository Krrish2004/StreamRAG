"""Target design of the MCP server: a proxy that forwards every call and never answers by itself."""

from kit import Scene

OPTIONS = {"height": 640, "scale": 0.66, "shift": (0, -10)}


def scene() -> Scene:
    s = Scene()
    s.terminal((-9.2, 0, 0))
    s.label((-9.2, -1.3, 0), "Agent", "calls a tool", "below")
    s.rod((-8.1, 0, 0.2), (-5.5, 0, 0.2), tip=True)

    s.block((-4.6, 0, 0), 1.4, 1.4, 1.0, "GLOW")
    s.label((-4.6, -1.3, 0), "Proxy", "forwards the call,\nholds no graph", "below", True)
    s.rod((-3.7, 0, 0.2), (-0.75, 0, 0.2), tip=True)

    s.clock((0.25, 0, 0))
    s.label((0.25, -1.3, 0), "One deadline", "60 s for the\nwhole call", "below")
    s.rod((1.25, 0, 0.2), (3.6, 0, 0.2), tip=True)

    s.graph((5.6, 0, 0), 1.2)
    s.label((5.6, -2.0, 0), "Daemon", "runs the tool,\nwrites the notices", "below")

    s.table((0.25, 5.2, 0), 5, 1)
    s.label((0.25, 6.6, 0.4), "Tool table", "15 names, read by both", "above")
    s.rod((-0.8, 4.6, 0.2), (-3.9, 0.95, 0.2), tip=True)
    s.rod((1.3, 4.6, 0.2), (3.95, 2.05, 0.2), tip=True)

    s.disk((-9.2, 5.2, 0), "SLATE")
    s.label((-9.2, 6.4, 1.1), "Saved graph", "no local answer", "above")
    s.rod((-5.3, 0.9, 0.2), (-6.7, 2.55, 0.2))
    s.cross((-7.05, 2.95, 0))
    s.rod((-7.4, 3.35, 0.2), (-8.6, 4.75, 0.2))
    return s
