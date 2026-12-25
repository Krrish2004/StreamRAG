"""Render the file graph as a 3D picture.

Sculta (https://github.com/wrong-nebula/sculta) builds and renders the solid
scene when it is installed. Otherwise a small built-in renderer draws the
same scene, so the dashboard never needs anything beyond Python.
"""

import math
import os
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Sequence

from streamrag.tui.layout import PALETTE, RADIUS, Vec, group_slots, node_radius
from streamrag.tui.png import Image, Pixel, decode

MAX_BALLS = 160
MAX_TUBES = 260
LINK_COLOR = (0.50, 0.58, 0.76)
CAMERA_SIN, CAMERA_COS = 0.486, 0.874
RENDER_TIMEOUT_SECONDS = 10


def find_sculta() -> Optional[str]:
    """Path of the sculta binary, or None. STREAMRAG_SCULTA=off disables it."""
    chosen = os.environ.get("STREAMRAG_SCULTA", "sculta")
    return None if chosen == "off" else shutil.which(chosen)


def _vec(p: Sequence[float]) -> str:
    return "(" + ",".join(f"{c:.3f}" for c in p) + ")"


def to_sculta(files: Sequence[Dict[str, Any]], links: Sequence[Sequence[int]],
              points: Sequence[Vec]) -> str:
    """Sculta-Pipe source: one instanced ball per file, one tube per link."""
    count = min(len(files), MAX_BALLS)
    most = max((f["dependents"] for f in files), default=1)
    slots = group_slots(files)
    lines = ["_ball = icosphere(1, subdiv=2)"]
    for slot, rgb in enumerate(PALETTE):
        chosen = [i for i in range(count) if slots[files[i]["group"]] == slot]
        if not chosen:
            continue
        radii = [node_radius(files[i], most, count) for i in chosen]
        lines += [
            f'_m{slot} = _ball | mat("folder{slot}", color={rgb}, roughness=0.55)',
            f"files{slot} = inst(_m{slot}, at=[{','.join(_vec(points[i]) for i in chosen)}], "
            f"scale=[{','.join(_vec((r, r, r)) for r in radii)}])",
        ]
    drawn = [(a, b) for a, b in links if a < count and b < count][:MAX_TUBES]
    lines += [f'link{i} = tube([{_vec(points[a])},{_vec(points[b])}], r=0.016) '
              f'| mat("link", color={LINK_COLOR})' for i, (a, b) in enumerate(drawn)
              if math.dist(points[a], points[b]) > 0.05]
    # Invisible specks pin the camera, so a spinning graph does not wobble.
    corners = [_vec(p) for axis in range(3) for s in (1, -1)
               for p in [tuple(s * RADIUS if k == axis else 0.0 for k in range(3))]]
    lines.append(f"frame = inst(_ball, at=[{','.join(corners)}], "
                 f"scale=[{','.join(['(0.001,0.001,0.001)'] * 6)}])")
    return "\n".join(lines) + "\n"


def _without_background(image: Image) -> Image:
    """Sculta paints a vertical gradient and a view label; drop both."""
    label_w, label_h = 40, 24  # Fixed pixels, whatever the image size
    rows: List[List[Pixel]] = []
    for y, row in enumerate(image.rows):
        backdrop = row[-1]
        rows.append([None if p == backdrop or (y < label_h and x < label_w) else p
                     for x, p in enumerate(row)])
    return Image(image.width, image.height, rows)


def render_with_sculta(binary: str, script: str, size: int) -> Image:
    """Raises OSError, ValueError or subprocess.SubprocessError on failure."""
    with tempfile.TemporaryDirectory(prefix="streamrag-") as folder:
        source, target = os.path.join(folder, "graph.sculta"), os.path.join(folder, "graph.png")
        with open(source, "w", encoding="utf-8") as f:
            f.write(script)
        subprocess.run(
            [binary, "eval", "--no-strict", "--scene", "--render", target,
             "--view", "iso", "--size", str(size), source],
            check=True, capture_output=True, timeout=RENDER_TIMEOUT_SECONDS)
        with open(target, "rb") as f:
            return _without_background(decode(f.read()))


def render_builtin(files: Sequence[Dict[str, Any]], links: Sequence[Sequence[int]],
                   points: Sequence[Vec], size: int) -> Image:
    """The same scene from the same angle, drawn as shaded discs and lines."""
    count = min(len(files), MAX_BALLS)
    most = max((f["dependents"] for f in files), default=1)
    slots = group_slots(files)
    zoom, half = size / (2.3 * RADIUS), math.sqrt(0.5)

    def project(p: Vec):  # Sculta's iso camera: from +x -y, 29 degrees up
        x, y, z = p
        across, away = (x + y) * half, (y - x) * half
        return (size * 0.5 + zoom * across,
                size * 0.548 - zoom * (CAMERA_SIN * away + CAMERA_COS * z),
                CAMERA_SIN * z - CAMERA_COS * away)

    rows: List[List[Pixel]] = [[None] * size for _ in range(size)]
    flat = [project(p) for p in points[:count]]
    gray = tuple(int(255 * c) for c in LINK_COLOR)
    for a, b in [(a, b) for a, b in links if a < count and b < count][:MAX_TUBES]:
        (x0, y0, _), (x1, y1, _) = flat[a], flat[b]
        steps = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        for i in range(steps + 1):
            x, y = int(x0 + (x1 - x0) * i / steps), int(y0 + (y1 - y0) * i / steps)
            if 0 <= x < size and 0 <= y < size:
                rows[y][x] = gray
    for i in sorted(range(count), key=lambda i: flat[i][2]):
        cx, cy, _ = flat[i]
        radius = max(1.5, zoom * node_radius(files[i], most, count))
        rgb = PALETTE[slots[files[i]["group"]]]
        for y in range(max(0, int(cy - radius)), min(size, int(cy + radius) + 1)):
            for x in range(max(0, int(cx - radius)), min(size, int(cx + radius) + 1)):
                dx, dy = (x + 0.5 - cx) / radius, (y + 0.5 - cy) / radius
                if dx * dx + dy * dy <= 1:
                    light = 0.35 + 0.65 * max(0.0, 0.6 * math.sqrt(1 - dx * dx - dy * dy)
                                              - 0.35 * dx - 0.55 * dy)
                    rows[y][x] = tuple(min(255, int(255 * c * light * 1.15)) for c in rgb)
    return Image(size, size, rows)


def render(files: Sequence[Dict[str, Any]], links: Sequence[Sequence[int]],
           points: Sequence[Vec], size: int) -> Image:
    """Best available picture; falls back rather than failing."""
    binary = find_sculta()
    if binary:
        try:
            return render_with_sculta(binary, to_sculta(files, links, points), size)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return render_builtin(files, links, points, size)
