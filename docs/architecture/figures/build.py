"""Draw the architecture figures. Each file in scenes/ is one figure.

    pip install pillow && npm i -g sculta-3d      # and the Inter font; set INTER_FONTS to its folder
    python docs/architecture/figures/build.py     # all figures, or name the ones to redraw

Writing a figure is explained in README.md, next to this file.
"""

import importlib.util
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from typing import List, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
SCENES = os.path.join(HERE, "scenes")
sys.path.insert(0, HERE)
from kit import draw  # noqa: E402


def names() -> List[str]:
    return sorted(f[:-3] for f in os.listdir(SCENES) if f.endswith(".py"))


def build(job: Tuple[str, str]) -> str:
    name, theme = job
    spec = importlib.util.spec_from_file_location("scene_" + name.replace("-", "_"), os.path.join(SCENES, name + ".py"))
    module = importlib.util.module_from_spec(spec)
    out = os.path.join(HERE, f"{name}-{theme}.webp")
    try:
        spec.loader.exec_module(module)
        draw(module.scene(), theme, out, **module.OPTIONS)
    except Exception as exc:  # One broken figure must not hide the others
        return f"FAILED {name}-{theme}: {type(exc).__name__}: {exc}"
    return f"{name}-{theme}.webp {os.path.getsize(out) // 1024} KB"


if __name__ == "__main__":
    wanted = sys.argv[1:] or names()
    unknown = sorted(set(wanted) - set(names()))
    if unknown:
        sys.exit(f"No such figure: {', '.join(unknown)}. There are: {', '.join(names())}")
    with ProcessPoolExecutor(8) as pool:
        results = list(pool.map(build, [(n, t) for n in wanted for t in ("dark", "light")]))
    print("\n".join(results))
    sys.exit(any(r.startswith("FAILED") for r in results))
