"""Target: where a published number comes from and what checks a change."""

from kit import Scene

OPTIONS = {"height": 680, "scale": 0.8, "shift": (0, 5)}


def scene() -> Scene:
    s = Scene()
    s.row([
        (lambda u: s.gear((u, 0, 0)), 0.95, "Benchmarks", "accuracy, scale, agent:\nnightly and on demand", False),
        (lambda u: s.disk((u, 0, 0), "GLOW"), 0.8, "Result files", "three committed files\nin benchmarks/results", True),
        (lambda u: s.sheets((u, 0, 0), 2), 0.75, "README", "every figure comes\nfrom those files", False),
        (lambda u: s.gate((u, 0, 0)), 0.9, "pytest", "every pull request;\nholds README to the files", True),
    ], 5.0)
    s.cross((0, 4.4, 0), 1.2)
    s.label((0, 4.4, 1.5), "Hand-copied figures", "removed", "above")
    s.table((4.6, 4.4, 0))
    s.label((4.6, 4.4, 1.6), "Limits table", "each row names\nits contract test", "above")
    s.rod((5.75, 3.2, 0.2), (6.75, 1.1, 0.2), tip=True)
    return s
