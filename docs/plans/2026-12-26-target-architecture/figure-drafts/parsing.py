"""Which parser reads which language."""

from kit import Scene

OPTIONS = {"height": 600, "scale": 0.50, "shift": (0, 0)}


def scene() -> Scene:
    s = Scene()
    rows = ((4.4, "Python", "Python ast", "built in"),
            (0.0, "TypeScript, JavaScript", "TypeScript compiler", "needs Node.js"),
            (-4.4, "Rust, C, C++, Java", "tree-sitter", "installed with StreamRAG"))
    for v, language, parser, need in rows:
        s.sheets((-6.6, v, 0), 2, s=0.95)
        s.label((-7.4, v, 0.3), language, "", "left")
        s.rod((-5.6, v, 0.18), (-3.95, v, 0.18), tip=True)
        s.gear((-2.8, v, 0), "STEEL" if v else "GLOW")
        s.label((-1.85, v + 0.75, 0.3), parser, need, "right")
    s.rod((-1.75, -0.35, 0.18), (3.1, -0.35, 0.18), 0.035)
    s.gear((3.9, -0.35, 0), "SLATE", "STEEL", 0.7)
    s.label((4.6, 0.35, 0.3), "tree-sitter", "only when Node.js\nis not available", "right")
    return s
