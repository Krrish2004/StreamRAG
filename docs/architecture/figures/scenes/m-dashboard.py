"""Target dashboard: the daemon side builds the summary and the feed, the client only fetches and draws."""

from kit import Scene

OPTIONS = {"height": 640, "scale": 0.78, "shift": (0, -10)}


def scene() -> Scene:
    s = Scene()
    s.graph((-7.6, 0, 0), 1.0)
    s.label((-7.6, -2.0, 0), "Daemon", "owns the graph", "below")

    s.stack((-3.4, 2.7, 0), 3, mark=2)
    s.label((-3.4, 2.7, 1.5), "overview.py", "summary: at most\n160 files, 260 links", "above", True)
    s.rod((-6.0, 0.7, 0.2), (-4.5, 2.2, 0.2), tip=True)

    s.queue((-3.4, -2.7, 0), 4, mark=3)
    s.label((-3.4, -3.9, 0), "Feed", "numbered events", "below")
    s.rod((-6.0, -0.7, 0.2), (-4.8, -2.2, 0.2), tip=True)

    s.clock((1.0, 0, 0))
    s.label((1.0, -1.45, 0), "Poll thread", "fetches only,\nwith a cursor", "below")
    s.rod((-2.3, 2.2, 0.2), (0.0, 0.5, 0.2), tip=True)
    s.rod((-1.9, -2.2, 0.2), (0.0, -0.5, 0.2), tip=True)

    s.gear((4.5, 0, 0))
    s.label((4.5, -1.45, 0), "Painter thread", "layout and the\none renderer", "below")
    s.rod((1.95, 0, 0.2), (3.4, 0, 0.2), tip=True)

    s.terminal((8.0, 0, 0))
    s.label((8.0, -1.45, 0), "Dashboard", "streamrag tui", "below")
    s.rod((5.6, 0, 0.2), (6.9, 0, 0.2), tip=True)

    s.ghost((4.5, 5.2, 0))
    s.cross((4.5, 4.4, 0.25))
    s.label((5.7, 5.2, 0.5), "Removed", "Sculta path, png.py", "right")
    return s
