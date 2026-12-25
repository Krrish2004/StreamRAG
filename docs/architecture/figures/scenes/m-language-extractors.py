"""Target: one table picks one parser per language, one guard wraps it, and the regex tier is gone."""

from kit import Scene

OPTIONS = {"height": 760, "scale": 0.56, "shift": (-10, 0)}


def scene() -> Scene:
    s = Scene()
    s.sheets((-8.6, 1.5, 0), 3)
    s.label((-8.5, 0.1, 0), "Source file", "any supported\nextension", "below")
    s.rod((-7.6, 1.5, 0.18), (-6.1, 1.5, 0.18), tip=True)
    s.table((-5.0, 1.5, 0), 5, 1)
    s.label((-5.0, 0.1, 0), "Language table", "the only\nextension list", "below")
    s.rod((-3.9, 1.5, 0.18), (-2.5, 1.5, 0.18), tip=True)
    s.gate((-1.4, 1.5, 0))
    s.label((-1.4, 0.1, 0), "One guard", "1 MB, 5 s,\ncatches every error", "below", True)
    parsers = ((6.5, "Python ast", "Python", "STEEL"),
               (1.5, "Node parser", "TypeScript, JavaScript", "STEEL"),
               (-3.5, "Tree-sitter", "Rust, C, C++, Java;\nfallback for the Node parser", "GLOW"))
    for v, name, note, look in parsers:
        s.gear((3.6, v, 0), look)
        s.label((4.7, v, 0.3), name, note, "right", look == "GLOW")
        s.rod((-0.3, 1.5 + (v - 1.5) * 0.12, 0.18), (2.5, v, 0.18), tip=True)
    s.rod((3.6, 0.35, 0.18), (3.6, -2.35, 0.18), 0.035, tip=True)
    s.ghost((3.6, -9.2, 0))
    s.cross((3.6, -9.2, 0.55), 1.2)
    s.label((4.7, -9.2, 0.4), "Regex tier", "eight files, deleted", "right")
    return s
