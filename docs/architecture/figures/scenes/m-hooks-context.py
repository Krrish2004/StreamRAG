"""Target design of the hooks: one thin edit hook asks the daemon, and the daemon's journal supplies the note."""

from kit import Scene

OPTIONS = {"height": 500, "scale": 0.86, "shift": (0, -25)}


def scene() -> Scene:
    s = Scene()

    def hook(u: float) -> None:
        s.block((u, 0, 0), 0.9, 0.9, 0.55, "GLOW")

    def note(u: float) -> None:
        s.sheets((u, 0, 0), 1, "GLOW", "SLATE")

    s.row([
        (lambda u: s.terminal((u, 0, 0)), 0.95, "Agent edits", "Edit, Write or\nMultiEdit", False),
        (hook, 0.6, "Edit hook", "sends notify_change,\nwaits 2 s at most", True),
        (lambda u: s.graph((u, 0, 0), 0.85), 1.3, "Daemon", "reads the file\nfrom disk", False),
        (lambda u: s.stack((u, 0, 0), 4, mark=3), 0.8, "Journal", "newest entry,\n5 s old at most", False),
        (note, 0.7, "Note", "600 characters\nat most", True),
        (lambda u: s.terminal((u, 0, 0), "SLATE", "STEEL"), 0.95, "Model reads it", "once the D-23\ncheck passed", False),
    ], 3.85)

    for u in (-3.4, -1.7, 0.0):
        s.ghost((u, 5.2, 0), 0.9)
    s.cross((1.9, 5.2, 0.2), 1.3)
    s.label((3.1, 5.2, 0.4), "Deleted", "four hook scripts, gating,\nembeddings, AI sessions", "right")
    return s
