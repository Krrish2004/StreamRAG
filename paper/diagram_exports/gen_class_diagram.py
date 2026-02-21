#!/usr/bin/env python3
"""
Generate a production-grade UML Class Diagram for the StreamRAG Code Graph Engine.
Uses matplotlib with FancyBboxPatch for class rectangles, proper UML notation for
relationships (composition diamonds, generalization triangles), and multiplicity labels.
"""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from matplotlib.path import Path
import matplotlib.patheffects as pe
import numpy as np

# ---------------------------------------------------------------------------
# Class definitions
# ---------------------------------------------------------------------------
classes = {
    "StreamRAGDaemon": {
        "attrs": [
            "project_path: str",
            "_dirty: bool",
            "_initialized: bool",
        ],
        "methods": [
            "+ dispatch(request): dict",
            "+ handle_process_change(req): dict",
            "+ handle_ping(req): dict",
            "+ handle_rescan(req): dict",
            "+ run(): void",
            "- _maybe_auto_init(): void",
            "- _save_if_dirty(): void",
        ],
    },
    "StreamRAGMCPServer": {
        "attrs": [
            "project_path: str",
            "_bridge: DeltaGraphBridge",
        ],
        "methods": [
            "+ _query_daemon(request): dict",
            "+ _get_bridge(): DeltaGraphBridge",
            "+ _ensure_graph_loaded(): void",
        ],
    },
    "DeltaGraphBridge": {
        "attrs": [
            "graph: LiquidGraph",
            "_file_contents: Dict",
            "_tracked_files: Set",
            "_dependency_index: Dict",
            "_module_file_index: Dict",
        ],
        "methods": [
            "+ process_change(change): List[GraphOp]",
            "+ compute_delta(file, old, new): tuple",
            "+ process_directory(dir): void",
            "+ remove_file(file): void",
            "+ get_affected_files(file): List",
            "- _extract(source, file): List[ASTEntity]",
            "- _apply_operations(ops): void",
            "- _resolve_edges_two_pass(file, ents): void",
        ],
    },
    "LiquidGraph": {
        "attrs": [
            "_nodes: Dict",
            "_nodes_by_file: Dict",
            "_nodes_by_type: Dict",
            "_outgoing_edges: Dict",
            "_incoming_edges: Dict",
            "_callers_of: Dict",
        ],
        "methods": [
            "+ add_node(node): void",
            "+ remove_node(id): void",
            "+ add_edge(edge): void",
            "+ query(file?, type?, name?): List",
            "+ traverse(start, edge_types, dir, depth): List",
            "+ find_dead_code(): List",
            "+ find_cycles(): List",
            "+ find_path(src, tgt): List",
            "+ compute_hash(): str",
        ],
    },
    "GraphNode": {
        "attrs": [
            "id: str",
            "type: str",
            "name: str",
            "file_path: str",
            "line_start: int",
            "line_end: int",
            "properties: Dict",
        ],
        "methods": [],
    },
    "GraphEdge": {
        "attrs": [
            "source_id: str",
            "target_id: str",
            "edge_type: str",
            "properties: Dict",
        ],
        "methods": [],
    },
    "ASTEntity": {
        "attrs": [
            "entity_type: str",
            "name: str",
            "line_start: int",
            "line_end: int",
            "signature_hash: str",
            "calls: List[str]",
            "uses: List[str]",
            "inherits: List[str]",
            "imports: List",
        ],
        "methods": [],
    },
    "CodeChange": {
        "attrs": [
            "file_path: str",
            "old_content: str",
            "new_content: str",
            "change_type: str",
        ],
        "methods": [],
    },
    "GraphOperation": {
        "attrs": [
            "op_type: str",
            "node_id: str",
            "node_type: str",
            "properties: Dict",
            "edges: List",
        ],
        "methods": [],
    },
    "ExtractorRegistry": {
        "attrs": [
            "_extractors: List",
            "_extension_cache: Dict",
        ],
        "methods": [
            "+ register(extractor): void",
            "+ get_extractor(file): LanguageExtractor",
            "+ can_handle(file): bool",
        ],
    },
    "LanguageExtractor": {
        "attrs": [],
        "methods": [
            "+ extract(source, file): List[ASTEntity]",
            "+ can_handle(file): bool",
        ],
        "abstract": True,
    },
    "ASTExtractor": {
        "attrs": [
            "_current_scope: List",
            "_entities: List",
        ],
        "methods": [
            "+ extract(source, file): List[ASTEntity]",
            "+ visit_FunctionDef(node): void",
            "+ visit_ClassDef(node): void",
        ],
    },
    "InjectionGate": {
        "attrs": [
            "graph: LiquidGraph",
            "HUB_THRESHOLD: float",
            "MINI_THRESHOLD: float",
        ],
        "methods": [
            "+ should_inject_on_read(file): GateDecision",
            "+ classify_query(prompt): GateDecision",
        ],
    },
    "EmbeddingIndex": {
        "attrs": [
            "_node_ids: List",
            "embeddings: ndarray",
        ],
        "methods": [
            "+ build_from_graph(graph): void",
            "+ search(query, top_k): List",
            "+ update_node(node): void",
            "+ save(path): void",
            "+ load(path): void",
        ],
    },
    "ParserDaemonManager": {
        "attrs": [
            "_processes: Dict",
            "_socket_dir: str",
        ],
        "methods": [
            "+ start(language): bool",
            "+ stop(language): void",
            "+ ensure_running(language): bool",
            "+ stop_all(): void",
        ],
    },
}

# ---------------------------------------------------------------------------
# Layout positions (x, y) -- top-left anchor of each class box
# Coordinate system: x 0..31, y 0..23  (matches 32x24 inch figure)
# ---------------------------------------------------------------------------
positions = {
    "StreamRAGMCPServer":   (1.5,  20.5),
    "CodeChange":           (12.0, 21.5),
    "StreamRAGDaemon":      (12.0, 17.0),
    "DeltaGraphBridge":     (11.5, 10.2),
    "LiquidGraph":          (21.0, 11.0),
    "GraphNode":            (26.0, 18.5),
    "GraphEdge":            (26.0, 14.0),
    "ASTEntity":            (1.0,  10.0),
    "GraphOperation":       (12.0, 4.5),
    "ExtractorRegistry":    (5.5,  15.5),
    "LanguageExtractor":    (1.5,  5.5),
    "ASTExtractor":         (1.5,  1.0),
    "InjectionGate":        (6.5,  0.5),
    "EmbeddingIndex":       (13.0, 0.5),
    "ParserDaemonManager":  (22.5, 4.5),
}

# ---------------------------------------------------------------------------
# Drawing parameters
# ---------------------------------------------------------------------------
CLASS_WIDTH = 4.6
LINE_HEIGHT = 0.28
HEADER_HEIGHT = 0.42
COMPARTMENT_PAD = 0.12
FONT_SIZE_NAME = 9
FONT_SIZE_BODY = 7.5
BORDER_COLOR = "#222222"
FILL_COLOR = "#FFFFFF"
HEADER_FILL = "#F0F0F0"
ABSTRACT_HEADER_FILL = "#E8E8F0"


def draw_class_box(ax, name, data, pos):
    """Draw a UML class box with 3 compartments at the given position.
    Returns (x, y, w, h) bounding box for connection routing.
    """
    x0, y_top = pos
    is_abstract = data.get("abstract", False)
    attrs = data["attrs"]
    methods = data["methods"]

    # Compute heights
    attr_lines = max(len(attrs), 1)
    meth_lines = max(len(methods), 1)
    attr_height = attr_lines * LINE_HEIGHT + 2 * COMPARTMENT_PAD
    meth_height = meth_lines * LINE_HEIGHT + 2 * COMPARTMENT_PAD
    if not methods:
        meth_height = COMPARTMENT_PAD * 2 + LINE_HEIGHT * 0.3
    total_height = HEADER_HEIGHT + attr_height + meth_height

    y_bottom = y_top - total_height

    # --- Background box (full) ---
    bg = FancyBboxPatch(
        (x0, y_bottom), CLASS_WIDTH, total_height,
        boxstyle="round,pad=0.03",
        facecolor=FILL_COLOR, edgecolor=BORDER_COLOR, linewidth=1.3,
        zorder=3,
    )
    ax.add_patch(bg)

    # --- Header background ---
    hdr_fill = ABSTRACT_HEADER_FILL if is_abstract else HEADER_FILL
    hdr = FancyBboxPatch(
        (x0, y_top - HEADER_HEIGHT), CLASS_WIDTH, HEADER_HEIGHT,
        boxstyle="round,pad=0.03",
        facecolor=hdr_fill, edgecolor="none", linewidth=0,
        zorder=4,
    )
    ax.add_patch(hdr)

    # --- Header text ---
    header_y = y_top - HEADER_HEIGHT / 2
    style = "italic" if is_abstract else "normal"
    stereotype = ""
    if is_abstract:
        stereotype = "<<abstract>>"
        ax.text(
            x0 + CLASS_WIDTH / 2, header_y + 0.1, stereotype,
            ha="center", va="center", fontsize=6.5,
            fontstyle="italic", color="#555555", zorder=5,
        )
        header_y -= 0.07
    ax.text(
        x0 + CLASS_WIDTH / 2, header_y, name,
        ha="center", va="center", fontsize=FONT_SIZE_NAME,
        fontweight="bold", fontstyle=style, zorder=5,
    )

    # --- Separator line 1 (below header) ---
    sep1_y = y_top - HEADER_HEIGHT
    ax.plot([x0, x0 + CLASS_WIDTH], [sep1_y, sep1_y],
            color=BORDER_COLOR, linewidth=0.8, zorder=5)

    # --- Attributes ---
    attr_start_y = sep1_y - COMPARTMENT_PAD
    for i, attr in enumerate(attrs):
        ay = attr_start_y - i * LINE_HEIGHT - LINE_HEIGHT * 0.35
        ax.text(
            x0 + 0.12, ay, attr,
            ha="left", va="center", fontsize=FONT_SIZE_BODY,
            fontfamily="monospace", zorder=5,
        )
    if not attrs:
        ax.text(
            x0 + 0.12, attr_start_y - LINE_HEIGHT * 0.35, " ",
            ha="left", va="center", fontsize=FONT_SIZE_BODY, zorder=5,
        )

    # --- Separator line 2 (below attributes) ---
    sep2_y = sep1_y - attr_height
    ax.plot([x0, x0 + CLASS_WIDTH], [sep2_y, sep2_y],
            color=BORDER_COLOR, linewidth=0.8, zorder=5)

    # --- Methods ---
    meth_start_y = sep2_y - COMPARTMENT_PAD
    for i, meth in enumerate(methods):
        my = meth_start_y - i * LINE_HEIGHT - LINE_HEIGHT * 0.35
        ax.text(
            x0 + 0.12, my, meth,
            ha="left", va="center", fontsize=FONT_SIZE_BODY,
            fontfamily="monospace", zorder=5,
        )

    return (x0, y_bottom, CLASS_WIDTH, total_height)


def box_center(bbox):
    x, y, w, h = bbox
    return (x + w / 2, y + h / 2)


def box_top(bbox):
    x, y, w, h = bbox
    return (x + w / 2, y + h)


def box_bottom(bbox):
    x, y, w, h = bbox
    return (x + w / 2, y)


def box_left(bbox):
    x, y, w, h = bbox
    return (x, y + h / 2)


def box_right(bbox):
    x, y, w, h = bbox
    return (x + w, y + h / 2)


def box_left_at(bbox, frac=0.5):
    """Left edge at vertical fraction (0=bottom, 1=top)."""
    x, y, w, h = bbox
    return (x, y + h * frac)


def box_right_at(bbox, frac=0.5):
    x, y, w, h = bbox
    return (x + w, y + h * frac)


def box_top_at(bbox, frac=0.5):
    x, y, w, h = bbox
    return (x + w * frac, y + h)


def box_bottom_at(bbox, frac=0.5):
    x, y, w, h = bbox
    return (x + w * frac, y)


def draw_filled_diamond(ax, tip_x, tip_y, dx, dy, size=0.25):
    """Draw a filled diamond (composition) at the tip pointing in direction (dx, dy)."""
    length = np.hypot(dx, dy)
    if length == 0:
        return
    ux, uy = dx / length, dy / length
    px, py = -uy, ux  # perpendicular

    half_w = size * 0.4
    full_l = size

    pts = [
        (tip_x, tip_y),
        (tip_x + ux * full_l / 2 + px * half_w, tip_y + uy * full_l / 2 + py * half_w),
        (tip_x + ux * full_l, tip_y + uy * full_l),
        (tip_x + ux * full_l / 2 - px * half_w, tip_y + uy * full_l / 2 - py * half_w),
    ]
    diamond = plt.Polygon(pts, closed=True, facecolor="black", edgecolor="black",
                          linewidth=0.8, zorder=6)
    ax.add_patch(diamond)
    # Return the far end of the diamond so the line starts there
    return (tip_x + ux * full_l, tip_y + uy * full_l)


def draw_hollow_triangle(ax, tip_x, tip_y, dx, dy, size=0.30):
    """Draw a hollow triangle (generalization) at the tip pointing towards parent."""
    length = np.hypot(dx, dy)
    if length == 0:
        return
    ux, uy = dx / length, dy / length
    px, py = -uy, ux

    half_w = size * 0.5
    full_l = size

    pts = [
        (tip_x, tip_y),
        (tip_x + ux * full_l + px * half_w, tip_y + uy * full_l + py * half_w),
        (tip_x + ux * full_l - px * half_w, tip_y + uy * full_l - py * half_w),
    ]
    tri = plt.Polygon(pts, closed=True, facecolor="white", edgecolor="black",
                      linewidth=1.0, zorder=6)
    ax.add_patch(tri)
    return (tip_x + ux * full_l, tip_y + uy * full_l)


def draw_arrow_tip(ax, tip_x, tip_y, dx, dy, size=0.18):
    """Draw an open arrowhead for association/dependency."""
    length = np.hypot(dx, dy)
    if length == 0:
        return
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    half_w = size * 0.5

    ax.plot(
        [tip_x + ux * size + px * half_w, tip_x, tip_x + ux * size - px * half_w],
        [tip_y + uy * size + py * half_w, tip_y, tip_y + uy * size - py * half_w],
        color="black", linewidth=1.0, zorder=6, solid_capstyle="round",
    )


def connect(ax, p1, p2, waypoints=None, style="-", color="#333333", lw=1.0):
    """Draw a line/path between two points with optional waypoints."""
    pts = [p1] + (waypoints or []) + [p2]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    ax.plot(xs, ys, linestyle=style, color=color, linewidth=lw, zorder=2)


def add_label(ax, x, y, text, fontsize=6.5, ha="center", va="center",
              bg=True, color="#333333"):
    """Add a multiplicity or role label near a connection point."""
    txt = ax.text(x, y, text, ha=ha, va=va, fontsize=fontsize, color=color, zorder=7)
    if bg:
        txt.set_bbox(dict(facecolor="white", edgecolor="none", alpha=0.85, pad=0.5))


# ===========================================================================
# MAIN
# ===========================================================================
fig, ax = plt.subplots(figsize=(32, 24), dpi=150)
ax.set_xlim(-0.5, 32)
ax.set_ylim(-1.0, 24.0)
ax.set_aspect("equal")
ax.axis("off")

# Light background
fig.patch.set_facecolor("#FAFAFA")
ax.set_facecolor("#FAFAFA")

# Title
ax.text(
    16, 23.5, "Class Diagram \u2014 StreamRAG Code Graph Engine",
    ha="center", va="center", fontsize=16, fontweight="bold",
    color="#222222",
)

# Subtle subtitle
ax.text(
    16, 23.1, "Core domain model with composition, generalization, and dependency relationships",
    ha="center", va="center", fontsize=9, color="#777777", fontstyle="italic",
)

# Draw all classes
bboxes = {}
for name, data in classes.items():
    pos = positions[name]
    bboxes[name] = draw_class_box(ax, name, data, pos)


# ===========================================================================
# RELATIONSHIPS
# ===========================================================================

# Helper: get edge attachment points smartly
def best_connection(src_bb, tgt_bb):
    """Choose the best side pair for connecting two boxes."""
    sc = box_center(src_bb)
    tc = box_center(tgt_bb)
    dx = tc[0] - sc[0]
    dy = tc[1] - sc[1]
    if abs(dx) > abs(dy):
        if dx > 0:
            return box_right(src_bb), box_left(tgt_bb)
        else:
            return box_left(src_bb), box_right(tgt_bb)
    else:
        if dy > 0:
            return box_top(src_bb), box_bottom(tgt_bb)
        else:
            return box_bottom(src_bb), box_top(tgt_bb)


# --- 1. StreamRAGDaemon  composition --> DeltaGraphBridge ---
p1 = box_bottom_at(bboxes["StreamRAGDaemon"], 0.5)
p2 = box_top_at(bboxes["DeltaGraphBridge"], 0.55)
diamond_end = draw_filled_diamond(ax, p1[0], p1[1], 0, -1)
connect(ax, diamond_end, p2, color="#333333", lw=1.1)
add_label(ax, p1[0] + 0.3, p1[1] - 0.15, "1", fontsize=6.5)
add_label(ax, p2[0] + 0.3, p2[1] + 0.2, "1", fontsize=6.5)

# --- 2. StreamRAGDaemon  composition --> ParserDaemonManager ---
p1 = box_right_at(bboxes["StreamRAGDaemon"], 0.25)
p2 = box_top(bboxes["ParserDaemonManager"])
wp = [(p1[0] + 1.0, p1[1]), (p1[0] + 1.0, p2[1] + 2.5), (p2[0], p2[1] + 2.5)]
diamond_end = draw_filled_diamond(ax, p1[0], p1[1], 1, 0)
connect(ax, diamond_end, p2, waypoints=wp, color="#333333", lw=1.1)
add_label(ax, p1[0] + 0.05, p1[1] - 0.25, "1", fontsize=6.5)
add_label(ax, p2[0] + 0.3, p2[1] + 0.2, "1", fontsize=6.5)

# --- 3. StreamRAGDaemon ---> EmbeddingIndex (optional, 0..1) ---
p1 = box_bottom_at(bboxes["StreamRAGDaemon"], 0.3)
p2 = box_top(bboxes["EmbeddingIndex"])
wp1 = [(p1[0], p1[1] - 0.4), (p2[0], p2[1] + 0.5)]
connect(ax, p1, p2, waypoints=wp1, style="--", color="#555555", lw=0.9)
draw_arrow_tip(ax, p2[0], p2[1], 0, -1)
add_label(ax, p1[0] - 0.35, p1[1] - 0.25, "1", fontsize=6.5)
add_label(ax, p2[0] + 0.35, p2[1] + 0.3, "0..1", fontsize=6.5)

# --- 4. StreamRAGMCPServer ----> DeltaGraphBridge (uses, 0..1) ---
p1 = box_bottom(bboxes["StreamRAGMCPServer"])
p2 = box_left_at(bboxes["DeltaGraphBridge"], 0.8)
wp = [(p1[0], p2[1])]
connect(ax, p1, p2, waypoints=wp, style="--", color="#555555", lw=0.9)
draw_arrow_tip(ax, p2[0], p2[1], -1, 0)
add_label(ax, p1[0] - 0.4, p1[1] - 0.3, "1", fontsize=6.5)
add_label(ax, p2[0] - 0.5, p2[1] + 0.25, "0..1", fontsize=6.5)
add_label(ax, p1[0] + 0.15, p2[1] + 0.25, "\u00ABuses\u00BB", fontsize=6, color="#666666")

# --- 5. DeltaGraphBridge  composition --> LiquidGraph ---
p1 = box_right_at(bboxes["DeltaGraphBridge"], 0.6)
p2 = box_left_at(bboxes["LiquidGraph"], 0.6)
diamond_end = draw_filled_diamond(ax, p1[0], p1[1], 1, 0)
connect(ax, diamond_end, p2, color="#333333", lw=1.1)
add_label(ax, p1[0] + 0.05, p1[1] + 0.25, "1", fontsize=6.5)
add_label(ax, p2[0] - 0.3, p2[1] + 0.25, "1", fontsize=6.5)

# --- 6. DeltaGraphBridge  composition --> ExtractorRegistry ---
p1 = box_left_at(bboxes["DeltaGraphBridge"], 0.6)
p2 = box_right_at(bboxes["ExtractorRegistry"], 0.5)
diamond_end = draw_filled_diamond(ax, p1[0], p1[1], -1, 0)
connect(ax, diamond_end, p2, color="#333333", lw=1.1)
add_label(ax, p1[0] - 0.05, p1[1] + 0.25, "1", fontsize=6.5)
add_label(ax, p2[0] + 0.35, p2[1] + 0.25, "1", fontsize=6.5)

# --- 7. DeltaGraphBridge ----> CodeChange (receives, *) ---
p1 = box_top_at(bboxes["DeltaGraphBridge"], 0.3)
p2 = box_bottom(bboxes["CodeChange"])
connect(ax, p1, p2, style="--", color="#555555", lw=0.9)
draw_arrow_tip(ax, p2[0], p2[1], 0, -1)
add_label(ax, p1[0] - 0.4, p1[1] + 0.2, "*", fontsize=6.5)
add_label(ax, p2[0] - 0.45, p2[1] - 0.25, "\u00ABreceives\u00BB", fontsize=6, color="#666666")

# --- 8. DeltaGraphBridge ----> GraphOperation (creates, *) ---
p1 = box_bottom_at(bboxes["DeltaGraphBridge"], 0.5)
p2 = box_top(bboxes["GraphOperation"])
connect(ax, p1, p2, style="--", color="#555555", lw=0.9)
draw_arrow_tip(ax, p2[0], p2[1], 0, -1)
add_label(ax, p1[0] + 0.3, p1[1] - 0.2, "*", fontsize=6.5)
add_label(ax, p2[0] - 0.5, p2[1] + 0.2, "\u00ABcreates\u00BB", fontsize=6, color="#666666")

# --- 9. LiquidGraph  composition --> GraphNode ---
p1 = box_right_at(bboxes["LiquidGraph"], 0.8)
p2 = box_left_at(bboxes["GraphNode"], 0.5)
wp = [(p1[0] + 0.5, p1[1]), (p1[0] + 0.5, p2[1])]
diamond_end = draw_filled_diamond(ax, p1[0], p1[1], 1, 0)
connect(ax, diamond_end, p2, waypoints=wp, color="#333333", lw=1.1)
add_label(ax, p1[0] + 0.05, p1[1] + 0.25, "1", fontsize=6.5)
add_label(ax, p2[0] - 0.35, p2[1] + 0.25, "*", fontsize=6.5)

# --- 10. LiquidGraph  composition --> GraphEdge ---
p1 = box_right_at(bboxes["LiquidGraph"], 0.35)
p2 = box_left_at(bboxes["GraphEdge"], 0.5)
diamond_end = draw_filled_diamond(ax, p1[0], p1[1], 1, 0)
connect(ax, diamond_end, p2, color="#333333", lw=1.1)
add_label(ax, p1[0] + 0.05, p1[1] - 0.25, "1", fontsize=6.5)
add_label(ax, p2[0] - 0.35, p2[1] + 0.25, "*", fontsize=6.5)

# --- 11. ExtractorRegistry  composition --> LanguageExtractor ---
p1 = box_bottom(bboxes["ExtractorRegistry"])
p2 = box_top(bboxes["LanguageExtractor"])
diamond_end = draw_filled_diamond(ax, p1[0], p1[1], 0, -1)
connect(ax, diamond_end, p2, color="#333333", lw=1.1)
add_label(ax, p1[0] + 0.3, p1[1] - 0.15, "1", fontsize=6.5)
add_label(ax, p2[0] + 0.3, p2[1] + 0.2, "*", fontsize=6.5)

# --- 12. LanguageExtractor <|-- ASTExtractor (generalization) ---
p1 = box_top(bboxes["ASTExtractor"])
p2 = box_bottom(bboxes["LanguageExtractor"])
tri_end = draw_hollow_triangle(ax, p2[0], p2[1], 0, 1)
# line from ASTExtractor top to base of triangle
connect(ax, p1, (p2[0], p2[1] - 0.0), color="#333333", lw=1.1)

# --- 13. ASTExtractor ----> ASTEntity (creates, *) ---
p1 = box_right_at(bboxes["ASTExtractor"], 0.5)
p2 = box_bottom_at(bboxes["ASTEntity"], 0.5)
wp = [(p1[0] + 0.4, p1[1]), (p1[0] + 0.4, p2[1] - 0.5), (p2[0], p2[1] - 0.5)]
connect(ax, p1, p2, waypoints=wp, style="--", color="#555555", lw=0.9)
draw_arrow_tip(ax, p2[0], p2[1], 0, -1)
add_label(ax, p1[0] + 0.6, p1[1] + 0.2, "\u00ABcreates\u00BB", fontsize=6, color="#666666")
add_label(ax, p2[0] + 0.3, p2[1] - 0.35, "*", fontsize=6.5)

# --- 14. InjectionGate ----> LiquidGraph (uses, 1) ---
p1 = box_right_at(bboxes["InjectionGate"], 0.7)
p2 = box_bottom_at(bboxes["LiquidGraph"], 0.25)
wp = [(p1[0] + 0.5, p1[1]), (p1[0] + 0.5, p2[1] - 1.8), (p2[0], p2[1] - 1.8)]
connect(ax, p1, p2, waypoints=wp, style="--", color="#555555", lw=0.9)
draw_arrow_tip(ax, p2[0], p2[1], 0, -1)
add_label(ax, p1[0] + 0.6, p1[1] + 0.2, "\u00ABuses\u00BB", fontsize=6, color="#666666")
add_label(ax, p2[0] + 0.3, p2[1] - 0.2, "1", fontsize=6.5)

# --- 15. EmbeddingIndex ----> LiquidGraph (uses, 1) ---
p1 = box_right_at(bboxes["EmbeddingIndex"], 0.7)
p2 = box_bottom_at(bboxes["LiquidGraph"], 0.55)
wp = [(p2[0], p1[1])]
connect(ax, p1, p2, waypoints=wp, style="--", color="#555555", lw=0.9)
draw_arrow_tip(ax, p2[0], p2[1], 0, -1)
add_label(ax, p1[0] + 0.5, p1[1] + 0.2, "\u00ABuses\u00BB", fontsize=6, color="#666666")
add_label(ax, p2[0] + 0.3, p2[1] - 0.2, "1", fontsize=6.5)


# ===========================================================================
# LEGEND
# ===========================================================================
leg_x, leg_y = 24.5, 2.5

ax.text(leg_x, leg_y + 1.5, "Legend", fontsize=9, fontweight="bold", color="#333333")

# Composition
draw_filled_diamond(ax, leg_x, leg_y + 1.0, 1, 0, size=0.25)
ax.plot([leg_x + 0.25, leg_x + 1.0], [leg_y + 1.0, leg_y + 1.0],
        color="#333333", lw=1.1)
ax.text(leg_x + 1.15, leg_y + 1.0, "Composition", fontsize=7, va="center")

# Generalization
draw_hollow_triangle(ax, leg_x, leg_y + 0.5, 1, 0, size=0.25)
ax.plot([leg_x + 0.25, leg_x + 1.0], [leg_y + 0.5, leg_y + 0.5],
        color="#333333", lw=1.1)
ax.text(leg_x + 1.15, leg_y + 0.5, "Generalization", fontsize=7, va="center")

# Dependency / Association
ax.plot([leg_x, leg_x + 1.0], [leg_y + 0.0, leg_y + 0.0],
        linestyle="--", color="#555555", lw=0.9)
draw_arrow_tip(ax, leg_x + 1.0, leg_y + 0.0, 1, 0, size=0.15)
ax.text(leg_x + 1.15, leg_y + 0.0, "Dependency / Uses", fontsize=7, va="center")


# ===========================================================================
# Save
# ===========================================================================
out_path = "/Users/krrish/StreamRAG/diagram_exports/3_ClassDiagram.png"
fig.savefig(out_path, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor(),
            pad_inches=0.4)
plt.close(fig)
print(f"Saved: {out_path}")
