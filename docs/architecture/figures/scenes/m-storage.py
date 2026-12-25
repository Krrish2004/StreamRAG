"""Target design of saved state: the daemon is the only writer and reader of one state file."""

from kit import Scene

OPTIONS = {"height": 620, "scale": 0.7, "shift": (0, -5)}


def scene() -> Scene:
    s = Scene()
    s.graph((-5.2, 0, 0), 1.2)
    s.label((-5.2, -2.0, 0), "Daemon", "the only writer\nand reader", "below", True)
    s.lock((-9.0, 0, 0))
    s.label((-9.0, 0.5, 1.6), "Instance lock", "held while it\nowns the file", "above")

    s.gear((0, 3.0, 0))
    s.label((0, 4.3, 0.6), "Worker thread", "temporary file, sync,\nthen replace", "above")
    s.rod((-3.7, 1.0, 0.2), (-1.2, 2.5, 0.2), tip=True)
    s.rod((1.2, 2.5, 0.2), (3.9, 0.9, 0.2), tip=True)

    s.gate((0, -3.0, 0))
    s.label((0, -4.2, 0), "Stamp check", "format 4, version,\nproject path", "below")
    s.rod((3.9, -0.9, 0.2), (1.2, -2.5, 0.2), tip=True)
    s.rod((-1.2, -2.5, 0.2), (-3.7, -1.0, 0.2), tip=True)

    s.disk((5.2, 0, 0), "GLOW", 1.15)
    s.label((5.2, -1.5, 0), "State file", "nodes, links, hash and\ntier per file, journal", "below", True)

    s.sheets((5.1, 6.2, 0), 3, "SLATE")
    s.cross((5.2, 3.4, 0))
    s.label((5.2, 7.4, 0.5), "Source text", "not saved", "above")

    for v in (2.4, 0, -2.4):
        s.block((10.4, v, 0), 0.9, 0.9, 0.7, "SLATE")
    s.cross((8.0, 0, 0))
    s.label((10.4, 3.2, 0.7), "Hook, proxy, scripts", "no access\nto the file", "above")
    return s
