"""Target: four change sources pass through one ingest function into one graph, one revision and one journal."""

from kit import Scene

OPTIONS = {"height": 520, "scale": 0.6, "shift": (40, -15)}


def scene() -> Scene:
    s = Scene()
    sources = (
        (5.4, "First index", "every listed file", lambda p: s.sheets(p, 3, s=0.8)),
        (1.8, "Watcher", "polls the disk", lambda p: s.clock(p, 0.8)),
        (-1.8, "Catch-up", "before a question", lambda p: s.terminal(p, s=0.8)),
        (-5.4, "Edit hook", "notify_change", lambda p: s.block(p, 1.1, 1.1, 0.8, "SLATE")),
    )
    for v, title, note, thing in sources:
        thing((-7.6, v, 0))
        s.label((-8.7, v, 0.5), title, note, "left")
        s.rod((-6.5, v, 0.2), (-2.6, 0.16 * v, 0.2), tip=True)

    s.gate((-1.5, 0, 0), 1.15)
    s.label((-1.5, -1.5, 0), "ingest(rel_path)", "one set of rules\nfor every source", "below", True)
    s.rod((-0.4, 0, 0.2), (1.9, 0, 0.2), tip=True)

    s.graph((3.8, 0, 0), 1.2)
    s.label((3.8, -1.9, 0), "Graph", "one revision,\n+1 per change", "below")
    s.rod((5.7, 0, 0.2), (7.2, 0, 0.2), tip=True)

    s.queue((8.6, 0, 0), 4, mark=3)
    s.label((8.6, -1.2, 0), "Journal", "ring of 500 entries,\nsaved with the graph", "below")
    return s
