"""Kinds of node and link."""

from kit import Scene

OPTIONS = {"height": 720, "scale": 0.66, "shift": (0, 0)}


def scene() -> Scene:
    s = Scene()
    at = {"imp": (-6.6, 3.6, 0), "encode": (-2.0, 4.6, 0.6), "send": (0.8, 0.2, 0.75), "client": (-5.4, -4.4, 0),
          "base": (-0.6, -6.2, 0), "response": (6.0, 2.6, 0), "retry": (5.6, -3.4, 0.6)}
    s.part("cone(0.62,0.12,1.2)", "SLATE", at["imp"])
    s.ball(at["encode"], 0.58)
    s.ball(at["send"], 0.75, "GLOW")
    for key in ("client", "base", "response"):
        s.block(at[key], 1.25, 1.25, 1.05, "STEEL")
    s.ball(at["retry"], 0.58)

    def edge(a: str, b: str, start: float, end: float, text: str, side: str) -> None:
        p, q = at[a], at[b]
        p, q = (p[0], p[1], 0.5), (q[0], q[1], 0.5)
        reach = ((q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2) ** 0.5
        cut = [tuple(m + (n - m) * k for m, n in zip(p, q)) for k in (start / reach, 1 - end / reach)]
        s.rod(cut[0], cut[1], 0.055, tip=True)
        u, v, z = ((m + n) / 2 for m, n in zip(*cut))
        s.label((u - (0.45 if side == "left" else 0), v, z + (0.25 if side == "above" else 0)), text, "", side, True)

    edge("imp", "encode", 0.75, 0.75, "imports", "above")
    edge("send", "encode", 0.85, 0.75, "calls", "right")
    edge("client", "base", 1.0, 1.0, "inherits", "above")
    edge("send", "response", 0.85, 1.1, "uses_type", "above")
    edge("send", "retry", 0.85, 0.75, "decorated_by", "left")
    s.label((-6.6, 2.2, 0), "import", "from codec import encode", "below")
    s.label((-2.0, 4.6, 1.2), "function", "encode", "above")
    s.label((-0.1, 0.0, 0.6), "function", "Client.send", "left")
    s.label((-6.2, -4.4, 0.5), "class", "Client", "left")
    s.label((0.3, -6.2, 0.5), "class", "Session", "right")
    s.label((6.9, 2.6, 0.5), "class", "Response", "right")
    s.label((6.3, -3.4, 0.6), "function", "retry", "right")
    return s
