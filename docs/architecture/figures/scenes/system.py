"""Every process and what it talks to."""

from kit import Scene

OPTIONS = {"height": 800, "scale": 0.62}


def scene() -> Scene:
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
