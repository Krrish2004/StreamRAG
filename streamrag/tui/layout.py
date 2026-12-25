"""Place files in 3D: linked files close together, groups in clusters."""

import math
from collections import Counter
from typing import Any, Dict, List, Sequence, Tuple

Vec = Tuple[float, float, float]
RADIUS = 3.0  # The scene always fits in a ball of this radius
PALETTE: Tuple[Tuple[float, float, float], ...] = (
    (0.33, 0.67, 1.00), (1.00, 0.52, 0.32), (0.42, 0.86, 0.52), (0.97, 0.77, 0.27),
    (0.75, 0.52, 1.00), (0.28, 0.85, 0.85), (1.00, 0.45, 0.65), (0.62, 0.66, 0.75),
)


def group_slots(files: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """Palette slot per group, biggest groups first; the rest share the last."""
    sizes = Counter(f["group"] for f in files)
    ranked = sorted(sizes, key=lambda g: (-sizes[g], g))
    return {group: min(i, len(PALETTE) - 1) for i, group in enumerate(ranked)}


def _sphere_point(i: int, n: int) -> Vec:
    """i-th of n evenly spread points on the unit sphere (Fibonacci lattice)."""
    z = 1 - 2 * (i + 0.5) / max(n, 1)
    ring, angle = math.sqrt(max(0.0, 1 - z * z)), i * math.pi * (3 - math.sqrt(5))
    return ring * math.cos(angle), ring * math.sin(angle), z


def positions(files: Sequence[Dict[str, Any]], links: Sequence[Sequence[int]],
              steps: int = 60) -> List[Vec]:
    """Deterministic force layout, scaled into the scene ball."""
    n = len(files)
    groups = sorted({f["group"] for f in files})
    home = {name: _sphere_point(i, len(groups)) for i, name in enumerate(groups)}
    pos = [[2.0 * h + 0.9 * p for h, p in zip(home[f["group"]], _sphere_point(i, n))]
           for i, f in enumerate(files)]
    for step in range(steps):
        heat = 0.25 * (1 - step / steps)
        force = [[0.0, 0.0, 0.0] for _ in range(n)]
        for a in range(n):
            pa, fa = pos[a], force[a]
            for b in range(a):
                pb = pos[b]
                dx, dy, dz = pa[0] - pb[0], pa[1] - pb[1], pa[2] - pb[2]
                push = 0.35 / (dx * dx + dy * dy + dz * dz + 0.02)
                fb = force[b]
                fa[0] += dx * push; fa[1] += dy * push; fa[2] += dz * push
                fb[0] -= dx * push; fb[1] -= dy * push; fb[2] -= dz * push
        for a, b in links:
            for k in range(3):
                pull = 0.25 * (pos[b][k] - pos[a][k])
                force[a][k] += pull
                force[b][k] -= pull
        for p, f in zip(pos, force):
            size = math.sqrt(sum(c * c for c in f)) or 1.0
            move = min(size, heat) / size
            for k in range(3):
                p[k] += f[k] * move - 0.01 * p[k]
    return _fit(pos)


def _fit(pos: Sequence[Sequence[float]]) -> List[Vec]:
    """Fill the ball with the bulk of the files; pull stragglers to its edge."""
    if not pos:
        return []
    lengths = [math.sqrt(sum(c * c for c in p)) or 1e-6 for p in pos]
    typical = sorted(lengths)[int(len(lengths) * 0.85)]
    return [tuple(c / d * RADIUS * 0.95 * min(1.0, 0.85 * d / typical) for c in p)
            for p, d in zip(pos, lengths)]


def node_radius(file: Dict[str, Any], most_dependents: int, count: int) -> float:
    """Ball size grows with the number of files depending on this one."""
    share = math.sqrt(file["dependents"] / max(most_dependents, 1))
    crowding = min(1.0, math.sqrt(40 / max(count, 1)) + 0.25)
    return (0.09 + 0.36 * share) * crowding


def spin(points: Sequence[Vec], angle: float) -> List[Vec]:
    """Rotate around the vertical axis."""
    c, s = math.cos(angle), math.sin(angle)
    return [(x * c - y * s, x * s + y * c, z) for x, y, z in points]
