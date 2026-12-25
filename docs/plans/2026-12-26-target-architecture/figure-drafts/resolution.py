"""How a name is matched to a definition."""

from kit import Scene

OPTIONS = {"height": 560, "scale": 0.94, "shift": (0, -25)}
LOOK = {"high": "STEEL", "medium": "STEEL", "low": "SLATE", "none": "SLATE"}


def scene() -> Scene:
    s = Scene()
    steps = (("Same file", "defined in\nthis file", "high"),
             ("Import", "follow it to a\nproject file", "high"),
             ("Base class", "walk up what it\ninherits from", "high"),
             ("Type", "annotation or\nassignment", "medium"),
             ("Convention", "Tauri invoke to\na Rust command", "medium"),
             ("Only one", "a single match in\nthat language", "low"),
             ("No link", "no evidence,\nso no guess", "none"))
    pitch = 3.3
    left = -pitch * (len(steps) - 1) / 2
    tops = [3.6 - 0.55 * i for i in range(len(steps))]
    for i, (title, note, sure) in enumerate(steps):
        u, h = left + pitch * i, tops[i]
        s.block((u, 0, 0), 3.1, 2.6, h, LOOK[sure], 0.08)
        s.label((u, -1.35, 0), title, note, "below")
        s.label((u + (0 if i else -1.0), 1.45, h), sure, "", "above", sure == "high")
    s.ball((left, 0, tops[0] + 0.5), 0.5, "GLOW")
    for i in range(len(steps) - 1):
        u, h = left + pitch * i, tops[i]
        s.rod((u + (0.62 if not i else 0.2), 0, h + 0.3), (u + pitch - 0.3, 0, tops[i + 1] + 0.3), 0.05, "GLOW", tip=True)
    return s
