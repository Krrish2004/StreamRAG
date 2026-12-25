"""Every ready-made object in kit.py, by the name of its method."""

from kit import Scene

OPTIONS = {"height": 980, "scale": 0.7}


def scene() -> Scene:
    s = Scene()
    top = [("lock", s.lock), ("rings", s.rings), ("gate", s.gate), ("stack", lambda a: s.stack(a, 3, mark=2)),
           ("queue", lambda a: s.queue(a, 4, mark=0)), ("table", s.table)]
    low = [("clock", s.clock), ("cross", s.cross), ("funnel", s.funnel), ("ghost", s.ghost),
           ("pixels", lambda a: s.pixels(a, ("#o#", "###"))), ("disk", s.disk)]
    more = [("terminal", s.terminal), ("sheets", s.sheets), ("gear", s.gear), ("graph", lambda a: s.graph(a, 0.8)),
            ("block", lambda a: s.block(a, 1.2, 1.2, 0.9, "SLATE")), ("ball", lambda a: s.ball((a[0], a[1], 0.6), 0.6, "GLOW"))]
    for v, items in ((9.5, more), (1.0, top), (-7.5, low)):
        for i, (name, make) in enumerate(items):
            u = -8.75 + 3.5 * i
            make((u, v, 0))
            s.label((u, v - 1.5, 0), name, "", "below")
    return s
