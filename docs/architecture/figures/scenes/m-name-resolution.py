"""Target design: a name becomes a link only through a rule with evidence, and the link stores that rule as `via`."""

from kit import Scene

OPTIONS = {"height": 520, "scale": 0.9, "shift": (0, -40)}

RULES = (("same-file", "defined in\nthe same file", 2.7),
         ("import", "module maps to\na project file", 2.7),
         ("inheritance", "one walk up\nthe base classes", 2.7),
         ("type", "from type\nevidence", 1.8),
         ("convention", "Tauri invoke to\na Rust command", 1.8),
         ("unique-name", "one definition,\nsame language", 0.9))
PITCH = 3.0


def scene() -> Scene:
    s = Scene()
    first = -PITCH * (len(RULES) - 1) / 2
    for i, (via, note, h) in enumerate(RULES):
        u = first + PITCH * i
        s.block((u, 0, 0), 2.7, 2.4, h, "STEEL" if h > 1 else "SLATE", 0.08)
        s.label((u, -1.3, 0), via, note, "below")
    for i, text in ((1, "high"), (3.5, "medium"), (5, "low")):
        h = RULES[int(i)][2]
        s.label((first + PITCH * i, 1.3, h), text, "", "above", True)

    start, end = first - 3.3, -first + 3.3
    s.ball((start, 0, 0.55), 0.55, "GLOW")
    s.label((start, -1.3, 0), "A name", "send, used\nin a.py", "below", True)
    s.rod((start + 0.7, 0, 0.55), (first - 1.45, 0, 0.55), 0.05, "GLOW", tip=True)
    s.cross((end, 0, 0))
    s.label((end, -1.3, 0), "No link", "no rule matched,\nno guess", "below", True)
    s.rod((-first + 1.45, 0, 0.5), (end - 0.75, 0, 0.5), 0.05, "GLOW", tip=True)
    return s
