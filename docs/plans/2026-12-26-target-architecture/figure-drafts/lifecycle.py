"""A daemon from start to exit."""

from kit import Scene

OPTIONS = {"height": 430, "scale": 0.84, "shift": (0, -55)}


def scene() -> Scene:
    s = Scene()

    def lock(u: float) -> None:
        s.part("torus(0.42,0.12,segs=48,rings=16) | rot(90,0,0)", "STEEL", (u, 0, 1.0))
        s.block((u, 0, 0), 1.3, 0.6, 1.0, "SLATE")
        s.part("cyl(0.13,0.1,axis=y)", "GLOW", (u, -0.3, 0.5))

    def listen(u: float) -> None:
        for r in (1.0, 0.66, 0.32):
            s.part(f"pipe({r},{r - 0.14},0.22)", "GLOW" if r < 0.4 else "STEEL", (u, 0, 0.11 + (1.0 - r) * 0.9))

    s.row([
        (lock, 0.65, "Take the lock", "so one daemon\nowns the project", False),
        (lambda u: s.disk((u, 0, 0)), 0.75, "Load", "the saved graph, if\nthis version wrote it", False),
        (listen, 1.0, "Listen", "clients can already\nsee progress", True),
        (lambda u: s.sheets((u - 0.1, 0, 0), 4), 0.75, "Index", "files whose hash\nis different", False),
        (lambda u: s.graph((u, 0, 0), 0.85), 1.3, "Serve", "answer, watch files,\nsave every minute", False),
        (lambda u: s.disk((u, 0, 0), "SLATE", 0.9), 0.7, "Save and exit", "after an hour\nwith no requests", False),
    ], 3.75)
    return s
