"""How a name is matched to a definition."""

from kit import Scene

OPTIONS = {"height": 560, "scale": 0.92, "shift": (0, -25)}


def scene() -> Scene:
    s = Scene()
    steps = (("Follow it", "the import, or the\nclass it belongs to", "high"),
             ("Use the type", "annotation, assignment,\nself, super()", "high"),
             ("Look nearby", "the same file, or files\nthis one imports", "high"),
             ("One candidate", "only one method has\nthat name", "medium"),
             ("Closest match", "nearest file path and\nmost shared links", "medium or low"),
             ("No link", "built-in, external\nor unknown", "none"))
    for i, (title, note, sure) in enumerate(steps):
        u, h = -8.5 + 3.4 * i, 3.3 - 0.6 * i
        s.block((u, 0, 0), 3.2, 2.6, h, {"high": "STEEL", "medium": "STEEL", "medium or low": "SLATE", "none": "SLATE"}[sure], 0.08)
        s.label((u, -1.35, 0), title, note, "below")
        s.label((u + (0 if i else -1.2), 1.45, h), sure, "", "above", sure == "high")
    s.ball((-8.5, 0, 3.3 + 0.5), 0.5, "GLOW")
    for i in range(5):
        u, h = -8.5 + 3.4 * i, 3.3 - 0.6 * i
        s.rod((u + (0.62 if not i else 0.2), 0, h + 0.3), (u + 3.1, 0, h - 0.3), 0.05, "GLOW", tip=True)
    return s
