"""The target: every process, and the one daemon that owns the graph."""

from kit import Scene

OPTIONS = {"height": 860, "scale": 0.6, "shift": (-10, -25)}


def scene() -> Scene:
    s = Scene()
    s.block((-5.7, 0, 0), 0.6, 14.6, 0.45)
    s.label((-5.7, -7.7, 0), "Launcher", "the only entry point", "below")
    for v, name in ((6.3, "Claude Code"), (2.1, "Codex"), (-2.1, "Antigravity CLI")):
        s.terminal((-7.4, v, 0))
        s.label((-8.5, v, 0.75), name, "", "left")
        s.block((-4.0, v, 0), 0.7, 0.7, 0.35, "SLATE", 0.08)
        s.rod((-6.7, v, 0.2), (-4.35, v, 0.2))
        s.rod((-3.65, v, 0.2), (-1.7 if v > 4 else -2.05, 0.25 * v, 0.2), tip=True)
    s.label((-3.9, 6.75, 0.4), "Proxy", "holds no graph,\nonly forwards calls", "above")
    s.terminal((-7.4, -6.3, 0), "SLATE", "STEEL")
    s.label((-8.5, -6.3, 0.75), "Dashboard", "a client that polls", "left")
    s.rod((-6.7, -6.3, 0.2), (-5.4, -6.3, 0.2))
    s.rod((-5.4, -6.3, 0.2), (-1.55, -1.35, 0.2), tip=True)

    s.block((-7.4, 10.9, 0), 0.7, 0.7, 0.35, "STEEL", 0.08)
    s.label((-8.0, 10.9, 0.3), "Edit hook", "says one file changed", "left")
    for a, b, tip in (((-7.4, 7.0, 0.2), (-7.4, 10.5, 0.2), False), ((-7.05, 10.9, 0.2), (0, 10.9, 0.2), False),
                      ((0, 10.9, 0.2), (0, 6.5, 0.2), True)):
        s.rod(a, b, tip=tip)
    s.ball((0, 10.9, 0.2), 0.05, "LINK")

    s.graph((0, 0, 0), 1.35)
    s.label((0, -2.1, 0), "Daemon", "one per project, owns graph,\njournal and state file", "below", True)
    s.gear((5.4, 5.6, 0))
    s.label((6.5, 5.6, 0.3), "TypeScript parser", "a child of the daemon,\nover pipes", "right")
    s.rod((1.75, 1.3, 0.2), (4.35, 5.2, 0.2), tip=True)
    s.table((5.4, 0, 0), 5, -1)
    s.label((6.5, 0, 0.2), "Journal", "applied changes,\neach with its revision", "right")
    s.rod((2.15, 0, 0.2), (4.5, 0, 0.2), tip=True)
    s.disk((5.4, -5.6, 0))
    s.label((6.5, -5.6, 0.4), "State file", "the saved graph", "right")
    s.rod((1.75, -1.3, 0.2), (4.55, -5.0, 0.2), tip=True)
    return s
