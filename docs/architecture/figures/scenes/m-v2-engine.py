"""The v2 package is deleted; four smaller things take over, and zones and the stabilizer get no successor."""

from kit import Scene

OPTIONS = {"height": 800, "scale": 0.68, "shift": (90, -10)}

BACK, FRONT = 4.2, -3.6
GAP = 4.4


def scene() -> Scene:
    s = Scene()
    # (column, title, note, how far above FRONT the arrow stops; None means nothing takes over)
    removed = (
        (-2, "Versions", "and AI sessions", 1.6),
        (-1, "Propagator", "re-parses dependents", 3.0),
        (0, "Debouncer", "buffers small edits", 3.0),
        (1, "Operation batch", "and its rollback", 1.6),
        (2, "Zones", "and the stabilizer", None),
    )
    for col, title, note, stop in removed:
        u = col * GAP
        s.ghost((u, BACK, 0))
        s.label((u, BACK + 1.5, 0.5), title, note, "above")
        if stop is not None:
            s.rod((u, BACK - 1.0, 0.2), (u, FRONT + stop, 0.2), look="STEEL", tip=True)

    left = -2 * GAP - 2.2
    s.label((left, BACK, 0.5), "Deleted", "all of streamrag/v2", "left")
    s.label((left, FRONT, 0.5), "Takes over", "target design", "left")

    s.queue((-2 * GAP, FRONT, 0), 5, mark=4)
    s.label((-2 * GAP, FRONT - 1.3, 0), "Revision, journal", "one number and\nthe last 500 changes", "below", True)

    s.graph((-GAP, FRONT, 0), 0.7)
    s.label((-GAP, FRONT - 1.5, 0), "Relinking", "link_node on\nstored references", "below")

    s.funnel((0, FRONT, 0))
    s.label((0, FRONT - 1.3, 0), "ingest", "every save applied\nat once, one path", "below")

    s.sheets((GAP - 0.1, FRONT, 0), 1)
    s.label((GAP, FRONT - 1.3, 0), "ChangeSet", "the one\nchange record", "below")

    s.label((2 * GAP, FRONT - 1.3, 0), "Nothing new", "no successor", "below")
    return s
