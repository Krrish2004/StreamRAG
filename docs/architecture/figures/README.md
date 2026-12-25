# Figures

Every figure in the architecture guide is modelled and rendered by [Sculta](https://www.npmjs.com/package/sculta-3d).
Sculta draws the objects. Labels are added afterwards in the Inter font, at positions computed from the geometry.

```bash
pip install pillow && npm i -g sculta-3d       # plus the Inter font; set INTER_FONTS to its folder if it is elsewhere
python docs/architecture/figures/build.py      # every figure
python docs/architecture/figures/build.py daemon system    # only these
```

Each file in `scenes/` is one figure and produces `<name>-dark.webp` and `<name>-light.webp`, 1600 pixels wide.
Use both in a document so the figure follows the reader's theme:

```html
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/NAME-dark.webp">
  <img alt="One or two sentences saying what the figure shows." src="figures/NAME-light.webp">
</picture>
```

## Writing a scene

```python
"""What the figure shows, in one line."""

from kit import Scene

OPTIONS = {"height": 430, "scale": 0.86, "shift": (0, -55)}


def scene() -> Scene:
    s = Scene()
    s.row([
        (lambda u: s.sheets((u, 0, 0)), 0.75, "File saved", "old and new text", False),
        (lambda u: s.gate((u, 0, 0)), 0.85, "Changed?", "if not, stop here", True),
        (lambda u: s.graph((u, 0, 0), 0.85), 1.3, "Graph", "nodes and links", False),
    ], 3.8)
    return s
```

**Coordinates** are `(u, v, z)`: `u` runs to the right, `v` away from the reader (up the page), `z` up out of the
ground. One unit is about the size of a small object. A typical figure spans `u` from -9 to 9.

**Options.** `height` is the figure's height in pixels. `scale` is the share of the width the objects fill; lower it to
make room for labels at the sides. `shift` moves the objects by `(x, y)` pixels, usually up to make room for labels below.

**Objects.** All take a position first. `scenes/shapes.py` draws every one of them.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="shapes-dark.webp">
  <img alt="The ready-made objects: terminal, sheets, gear, graph, block, ball, lock, rings, gate, stack, queue, table, clock, cross, funnel, ghost, pixels and disk." src="shapes-light.webp">
</picture>

| Method | Stands for |
|---|---|
| `terminal(at)` | An agent, or a screen a person reads |
| `sheets(at, n)` | Source files |
| `gear(at)` | A parser, or any worker that transforms |
| `graph(at, s)` | The code graph; use it for the daemon |
| `disk(at)` | Something saved |
| `lock(at)` · `rings(at)` · `gate(at)` | Exclusive ownership · a listening socket · a check |
| `stack(at, n, mark=)` · `queue(at, n, mark=)` · `table(at, rows, mark)` | Layers or a cache · things waiting · a list or index |
| `clock(at)` · `cross(at)` · `funnel(at)` | A timer or timeout · a failure · a filter or limit |
| `ghost(at)` | Code that exists but nothing calls |
| `block(at, w, d, h, look)` · `ball(at, r, look)` | A process or component · a node |
| `rod(a, b, tip=True)` | A link; with `tip` an arrow pointing at `b` |
| `part(shape, look, at)` | Any other Sculta expression |
| `row(stops, gap)` | Numbered stations from left to right |

`look` is `"STEEL"` (light), `"SLATE"` (dark) or `"GLOW"` (orange). Use orange for the one or two things the figure is
about, not for decoration.

**Labels.** `s.label(at, title, note, side, accent)`. `side` is `below`, `above`, `left` or `right` of the point. `note`
may contain one line break. An accented title is orange.

## Rules the build enforces

The build stops with a message if a label runs off the figure, if two labels touch, or if a label lies on an object.
Sculta runs in strict mode, so a shape that is not a closed solid is also refused.

## Rules it cannot enforce

- Look at both files after building. Arrows must point at what they mean, and nothing may hide behind anything else.
- A figure shows one idea. Six to eight labelled objects is the most that reads well.
- Name things as the text names them. A label is at most three words, a note at most two short lines.
- Objects further up the page are drawn behind nearer ones, so keep tall objects at the back.
