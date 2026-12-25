"""Target design of the native parsers: one Node child per daemon over pipes; shared sockets and two parsers removed."""

from kit import Scene

OPTIONS = {"height": 720, "scale": 0.60, "shift": (0, -10)}


def scene() -> Scene:
    s = Scene()

    # Back row: what is deleted. Each one carries a cross.
    for u, title, note, kind in ((-6.5, "Sockets, PID files", "deleted: nothing is shared", "rings"),
                                 (0.0, "Rust binary", "deleted: Rust, C, C++", "ghost"),
                                 (6.5, "JVM parser", "deleted: Java", "ghost")):
        if kind == "rings":
            s.rings((u, 6.5, 0), 0.8)
        else:
            s.ghost((u, 6.5, 0), 0.95)
        s.cross((u, 6.5, 1.15), 1.1)
        s.label((u, 8.3, 1.4), title, note, "above")

    # Front row: what remains.
    s.sheets((-8.6, -1.5, 0), 3)
    s.label((-8.6, -3.2, 0), "TypeScript, JavaScript", "files being ingested", "below")
    s.rod((-7.5, -1.5, 0.2), (-5.4, -1.5, 0.2), tip=True)

    s.graph((-3.6, -1.5, 0), 1.1)
    s.label((-3.6, -3.6, 0), "Daemon", "one per project,\nowns its parser", "below")

    # Two pipes: requests out on stdin, answers back on stdout.
    s.rod((-1.8, -1.1, 0.2), (2.5, -1.1, 0.2), tip=True)
    s.rod((2.5, -1.9, 0.2), (-1.8, -1.9, 0.2), tip=True)
    s.gear((3.9, -1.5, 0), "GLOW", "SLATE", 1.25)
    s.label((5.5, -1.5, 0.4), "Node parser", "child process on\nstdin and stdout", "right", True)

    # Fallback, used only when the child is unavailable.
    s.rod((-2.4, -2.9, 0.2), (2.7, -6.2, 0.2), 0.035, tip=True)
    s.gear((3.9, -6.9, 0), "SLATE", "STEEL", 0.9)
    s.label((5.1, -6.9, 0.3), "tree-sitter", "fallback in the daemon, when\nthe child is not running", "right")
    return s
