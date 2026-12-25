"""Target design of Python extraction: one pure function whose named result decides what happens to a file's nodes."""

from kit import Scene

OPTIONS = {"height": 620, "scale": 0.74, "shift": (-95, 10)}


def scene() -> Scene:
    s = Scene()
    # Left to right: source text, the registry's guard, the pure function, its result
    s.sheets((-11.0, 0, 0), 2)
    s.label((-11.0, -1.3, 0), "Python file", ".py or .pyi", "below")
    s.rod((-10.0, 0, 0.18), (-8.0, 0, 0.18), tip=True)
    s.gate((-6.9, 0, 0))
    s.label((-6.9, -1.3, 0), "Guard", "1,000,000 bytes,\n5 s, every exception", "below")
    s.rod((-5.8, 0, 0.18), (-3.4, 0, 0.18), tip=True)
    s.gear((-2.2, 0, 0), "GLOW")
    s.label((-2.2, -1.3, 0), "extract_python", "pure function of\nsource, file_path", "below", True)
    s.rod((-1.0, 0, 0.18), (1.4, 0, 0.18), tip=True)
    s.block((2.6, 0, 0), 1.7, 1.3, 0.7, "STEEL")
    s.label((2.6, -1.3, 0), "ExtractionResult", "status, entities,\nreason, tier", "below")

    # The status decides what happens to the nodes the graph holds for the file
    s.rod((3.7, 0.5, 0.3), (6.4, 3.0, 0.3), tip=True)
    s.graph((7.8, 3.6, 0), 0.8)
    s.label((9.2, 3.6, 0.9), "ok", "nodes replaced,\neven by none", "right")
    s.rod((3.7, -0.5, 0.3), (6.4, -3.0, 0.3), tip=True)
    s.stack((7.8, -3.6, 0), 3)
    s.label((8.9, -3.6, 0.5), "failed", "last good nodes kept,\nfile is listed", "right")

    s.rod((3.7, 0, 0.3), (6.6, 0, 0.3), tip=True)
    s.cross((7.8, 0, 0))
    s.label((8.9, 0, 0.5), "unsupported", "nodes removed,\nfile is not listed", "right")

    # What is removed
    s.ghost((-10.6, 4.4, 0))
    s.label((-9.6, 4.4, 0.5), "Deleted", "ShadowAST,\nSemanticPath", "right")
    return s
