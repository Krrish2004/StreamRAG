"""Which parser reads which language."""

from kit import Scene

OPTIONS = {"height": 700, "scale": 0.50, "shift": (0, 0)}


def scene() -> Scene:
    s = Scene()
    rows = ((6.0, "Python", "Python ast", "built in, no process", "", ""),
            (2.0, "TypeScript, JavaScript", "TypeScript compiler", "needs Node.js", "tree-sitter or regex",
             "tree-sitter for TSX and JSX"),
            (-2.0, "Rust, C, C++", "syn and libclang", "you build it once", "tree-sitter or regex", "tree-sitter for Rust"),
            (-6.0, "Java", "JavaParser", "needs a JVM", "regex", ""))
    for v, language, parser, need, fallback, detail in rows:
        s.sheets((-6.6, v, 0), 2, s=0.95)
        s.label((-7.4, v, 0.3), language, "", "left")
        s.rod((-5.6, v, 0.18), (-3.95, v, 0.18), tip=True)
        s.gear((-2.8, v, 0), "GLOW" if v > 4 else "STEEL")
        s.label((-1.85, v + 0.75, 0.3), parser, need, "right")
        if fallback:
            s.rod((-1.75, v - 0.35, 0.18), (3.1, v - 0.35, 0.18), 0.035)
            s.gear((3.9, v - 0.35, 0), "SLATE", "STEEL", 0.7)
            s.label((4.6, v + 0.35, 0.3), fallback, detail or "if it does not answer", "right")
    return s
