"""Target: every start goes through one launcher, which picks a private environment by fingerprint."""

from kit import Scene

OPTIONS = {"height": 640, "scale": 0.62, "shift": (10, -10)}


def scene() -> Scene:
    s = Scene()
    s.ghost((-3.2, 6.0, 0))
    s.cross((-3.2, 6.0, 1.0), 0.9)
    s.label((-3.2, 7.2, 1.2), "Removed", "pip script, python -m,\nthe :-. default", "above")
    s.sheets((4.0, 4.6, 0), 2)
    s.label((4.1, 5.9, 0.5), "requirements.lock", "lock hash, Python version,\ninterpreter location", "above")
    s.rod((3.3, 3.7, 0.3), (1.75, 0.75, 1.15), tip=True)

    s.terminal((-8.0, 2.6, 0))
    s.label((-9.1, 2.6, 0.75), "Agents", "streamrag mcp", "left")
    s.terminal((-8.0, -2.6, 0), "SLATE", "STEEL")
    s.label((-9.1, -2.6, 0.75), "A person", "setup, status,\ndoctor", "left")
    s.rod((-7.0, 2.3, 0.2), (-4.3, 0.35, 0.2), tip=True)
    s.rod((-7.0, -2.3, 0.2), (-4.3, -0.35, 0.2), tip=True)

    s.gate((-3.2, 0, 0), 1.25)
    s.label((-3.2, -1.3, 0), "bin/streamrag", "the only entry point", "below", True)
    s.rod((-2.1, 0, 0.2), (0.2, 0, 0.2), tip=True)

    s.stack((1.3, 0, 0), 3, mark=2)
    s.label((1.3, -1.5, 0), "Environments", "one per fingerprint,\nnone cleared in place", "below")
    s.rod((2.4, 0, 0.2), (4.6, 0, 0.2), tip=True)

    s.block((5.6, 0, 0), 1.6, 1.2, 1.0, "SLATE")
    s.label((6.7, 0, 0.5), "streamrag.cli", "runs the command", "right")
    return s
