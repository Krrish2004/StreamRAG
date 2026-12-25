"""Target design of the MCP tools: one table feeds the proxy and the daemon's host; the proxy's own copy is gone."""

from kit import Scene

OPTIONS = {"height": 880, "scale": 0.7, "shift": (20, 25)}


def scene() -> Scene:
    s = Scene()

    # The call, left to right
    s.terminal((-8.4, 0, 0))
    s.label((-8.4, -1.5, 0), "Agent", "calls one tool", "below")
    s.block((-3.6, 0, 0), 1.3, 1.3, 0.9, "SLATE")
    s.label((-3.6, -1.5, 0), "Proxy", "lists and forwards,\nholds no graph", "below")
    s.gear((1.8, 0, 0), s=1.15)
    s.label((1.8, -1.6, 0), "ToolHost", "runs the tool\nin the daemon", "below")
    s.graph((7.2, 0, 0), 0.95)
    s.label((7.2, -2.0, 0), "Graph", "the only copy", "below")
    s.rod((-7.3, 0, 0.2), (-4.45, 0, 0.2), tip=True)
    s.rod((-2.75, 0, 0.2), (0.7, 0, 0.2), tip=True)
    s.rod((2.9, 0, 0.2), (5.6, 0, 0.2), tip=True)

    # The one table both sides read
    s.table((-0.9, 6.2, 0), 5, 1, 1.15)
    s.label((-0.9, 7.9, 0.3), "Tool table", "15 tools: name,\nfunction, description", "above", True)
    s.rod((-1.5, 4.7, 0.2), (-3.15, 1.7, 0.2), tip=True)
    s.rod((-0.3, 4.7, 0.2), (1.25, 1.6, 0.2), tip=True)

    # What is removed
    s.ghost((-4.6, -10.4, 0))
    s.cross((-4.6, -10.4, 1.05))
    s.label((-3.5, -10.4, 0.6), "Removed", "tools run in the proxy,\nask_graph, content search", "right")
    return s
