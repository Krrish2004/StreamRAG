"""What the agent keeps when its context is compacted."""

from kit import Scene

OPTIONS = {"height": 760, "scale": 0.56, "shift": (-40, 20)}


def scene() -> Scene:
    s = Scene()
    s.stack((-6.5, 4.5, 0), 6)
    s.label((-6.5, 5.2, 2.2), "Context before", "tool answers with file\nand line, hook notes", "above")
    s.funnel((-1.5, 4.5, 0))
    s.label((-1.5, 5.4, 1.3), "Compaction", "done by the client", "above")
    s.stack((4.5, 4.5, 0), 2)
    s.label((4.5, 5.2, 0.7), "Context after", "what the client's\nsummary keeps", "above")
    s.rod((-5.5, 4.5, 0.2), (-2.6, 4.5, 0.2), tip=True)
    s.rod((-0.4, 4.5, 0.2), (3.5, 4.5, 0.2), tip=True)

    s.graph((-1.5, -3.5, 0), 0.8)
    s.label((-1.5, -4.9, 0), "Daemon", "graph, journal and revision\nstay outside the context", "below", True)
    s.rod((-1.5, -0.4, 0.2), (-1.5, 1.3, 0.2), tip=True)
    s.cross((-1.5, 2.1, 0))
    s.label((-0.7, 2.1, 0.5), "Nothing injected", "no hook at compaction", "right")

    s.table((-6.5, -3.5, 0), 5, -1)
    s.label((-6.5, -4.9, 0), "Journal", "applied changes,\neach with its revision", "below")
    s.rod((-2.85, -3.5, 0.2), (-5.6, -3.5, 0.2), tip=True)

    s.block((4.5, -3.5, 0), 0.7, 0.7, 0.35, "SLATE", 0.08)
    s.label((4.5, -4.1, 0), "Proxy", "keeps base_revision\nand seen_revision", "below")
    s.rod((4.5, 3.7, 0.2), (4.5, -3.0, 0.2), tip=True)
    s.label((4.9, 0.6, 0.2), "Asked again", "by name, file and line,\nor revision", "right")
    s.rod((4.0, -3.5, 0.2), (-0.15, -3.5, 0.2), tip=True)
    return s
