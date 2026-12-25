"""The path of one question."""

from kit import Scene

OPTIONS = {"height": 430, "scale": 0.86, "shift": (0, -55)}


def scene() -> Scene:
    s = Scene()
    s.row([
        (lambda u: s.terminal((u, 0, 0)), 0.95, "The agent asks", "who calls send?", False),
        (lambda u: s.block((u, 0, 0), 1.2, 1.2, 0.9, "SLATE"), 0.6, "Proxy", "passes it to\nthe daemon", False),
        (lambda u: s.sheets((u - 0.1, 0, 0), 4), 0.75, "Look at the disk", "has any file\nchanged?", True),
        (lambda u: s.gear((u, 0, 0), s=1.05), 1.05, "Read changes", "only the files\nthat did", False),
        (lambda u: s.graph((u, 0, 0), 0.85), 1.3, "Run the tool", "inside the daemon,\nnext to the graph", False),
        (lambda u: s.terminal((u, 0, 0)), 0.95, "Answer", "notices first, then\nfile and line", False),
    ], 3.75)
    return s
