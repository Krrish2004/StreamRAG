"""
Generate a production-grade Data Flow Diagram (DFD) for the StreamRAG system.
StreamRAG: Real-time incremental code graph engine for Claude Code.
"""

import matplotlib
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import numpy as np
import os

# ---------------------------------------------------------------------------
# Canvas setup
# ---------------------------------------------------------------------------
fig, ax = plt.subplots(figsize=(24, 16), dpi=150)
ax.set_xlim(0, 24)
ax.set_ylim(0, 16)
ax.set_aspect("equal")
ax.axis("off")

# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------
COL_EXT      = "#FFF3CD"   # external entity fill (warm yellow)
COL_EXT_EC   = "#C9971A"   # external entity edge (darker gold)
COL_PROC     = "#D6EAF8"   # process fill (light blue)
COL_PROC_EC  = "#2471A3"   # process edge
COL_STORE    = "#D5F5E3"   # data store fill (light green)
COL_STORE_EC = "#229954"   # data store edge
COL_ARROW    = "#5B6770"   # arrow colour (softer dark)
COL_BG       = "#F8FAFD"   # background

fig.patch.set_facecolor(COL_BG)
ax.set_facecolor(COL_BG)

# ---------------------------------------------------------------------------
# Drawing helpers
# ---------------------------------------------------------------------------
def draw_external_entity(x, y, w, h, label):
    """Yellow rectangle for external entities."""
    rect = FancyBboxPatch(
        (x - w / 2, y - h / 2), w, h,
        boxstyle="round,pad=0.08",
        facecolor=COL_EXT, edgecolor=COL_EXT_EC,
        linewidth=2.5, zorder=3,
    )
    ax.add_patch(rect)
    # Drop shadow
    shadow = FancyBboxPatch(
        (x - w / 2 + 0.06, y - h / 2 - 0.06), w, h,
        boxstyle="round,pad=0.08",
        facecolor="#00000008", edgecolor="none",
        linewidth=0, zorder=2,
    )
    ax.add_patch(shadow)
    ax.text(x, y, label, ha="center", va="center",
            fontsize=11, fontweight="bold", color="#7D6608", zorder=4)
    return (x, y)


def draw_process(x, y, w, h, pid, label):
    """Light-blue rounded rectangle for processes."""
    # Drop shadow
    shadow = FancyBboxPatch(
        (x - w / 2 + 0.06, y - h / 2 - 0.06), w, h,
        boxstyle="round,pad=0.12",
        facecolor="#00000008", edgecolor="none",
        linewidth=0, zorder=2,
    )
    ax.add_patch(shadow)
    rect = FancyBboxPatch(
        (x - w / 2, y - h / 2), w, h,
        boxstyle="round,pad=0.12",
        facecolor=COL_PROC, edgecolor=COL_PROC_EC,
        linewidth=2, zorder=3,
    )
    ax.add_patch(rect)
    ax.text(x, y + 0.20, pid, ha="center", va="center",
            fontsize=8.5, fontweight="bold", color=COL_PROC_EC, zorder=4)
    ax.text(x, y - 0.18, label, ha="center", va="center",
            fontsize=8.5, fontweight="semibold", color="#1B4F72", zorder=4)
    return (x, y)


def draw_data_store(x, y, w, h, did, label):
    """Open-ended rectangle (DFD data store convention) with left ID column."""
    left = x - w / 2
    right = x + w / 2
    top = y + h / 2
    bot = y - h / 2
    # Fill
    fill = FancyBboxPatch(
        (left, bot), w, h,
        boxstyle="square,pad=0",
        facecolor=COL_STORE, edgecolor="none",
        linewidth=0, zorder=2,
    )
    ax.add_patch(fill)
    # Top and bottom lines
    ax.plot([left, right], [top, top], color=COL_STORE_EC, linewidth=2.2, zorder=3)
    ax.plot([left, right], [bot, bot], color=COL_STORE_EC, linewidth=2.2, zorder=3)
    # Left wall and separator
    sep_x = left + 0.58
    ax.plot([left, left], [bot, top], color=COL_STORE_EC, linewidth=2.2, zorder=3)
    ax.plot([sep_x, sep_x], [bot, top], color=COL_STORE_EC, linewidth=1.2, zorder=3)
    # ID text
    ax.text(left + 0.29, y, did, ha="center", va="center",
            fontsize=7.5, fontweight="bold", color=COL_STORE_EC, zorder=4)
    # Label text
    ax.text((sep_x + right) / 2, y, label, ha="center", va="center",
            fontsize=8.5, fontweight="semibold", color="#1E8449", zorder=4)
    return (x, y)


def draw_arrow(start, end, label, color=COL_ARROW, curve=0.0,
               label_offset=(0, 0), fontsize=7, connectionstyle=None):
    """Draw a labeled FancyArrowPatch between two points."""
    if connectionstyle is None:
        connectionstyle = f"arc3,rad={curve}"

    arrow = FancyArrowPatch(
        start, end,
        arrowstyle="-|>",
        mutation_scale=15,
        color=color,
        linewidth=1.4,
        connectionstyle=connectionstyle,
        zorder=2,
        shrinkA=14, shrinkB=14,
    )
    ax.add_patch(arrow)

    # Label at midpoint with offset
    mx = (start[0] + end[0]) / 2 + label_offset[0]
    my = (start[1] + end[1]) / 2 + label_offset[1]

    ax.text(mx, my, label, ha="center", va="center",
            fontsize=fontsize, fontstyle="italic", color="#2C3E50",
            zorder=5,
            bbox=dict(boxstyle="round,pad=0.18", facecolor="white",
                      edgecolor="#D5D8DC", alpha=0.92, linewidth=0.5))


# ===========================================================================
# LAYOUT COORDINATES  (carefully tuned for no overlap)
# ===========================================================================

# --- External Entities (top row) ---
ext_developer   = draw_external_entity(2.2,  14.2, 2.8, 0.95, "Developer")
ext_claude      = draw_external_entity(8.5,  14.2, 3.0, 0.95, "Claude Code")
ext_filesystem  = draw_external_entity(21.0, 14.2, 2.8, 0.95, "File System")

# --- Processes ---
p5  = draw_process(8.5,  12.2, 3.4, 1.05, "P5", "Context Injection / Gating")
p1  = draw_process(8.5,  9.8,  3.4, 1.1,  "P1", "Incremental Graph Update")
p7  = draw_process(18.5, 12.2, 3.4, 1.1,  "P7", "Daemon Lifecycle Mgmt")
p4  = draw_process(15.0, 9.8,  3.4, 1.1,  "P4", "MCP Tool Query Processing")
p2  = draw_process(3.2,  7.0,  3.2, 1.1,  "P2", "AST Extraction (multi-lang)")
p3  = draw_process(8.5,  5.2,  3.2, 1.1,  "P3", "Edge Resolution (2-pass)")
p6  = draw_process(18.5, 6.2,  3.4, 1.1,  "P6", "Embedding Search & Cluster")
p8  = draw_process(3.2,  4.0,  3.2, 1.1,  "P8", "Native Parser Mgmt")

# --- Data Stores ---
d1  = draw_data_store(12.5, 6.8,  3.8, 0.8, "D1", "LiquidGraph (in-mem)")
d2  = draw_data_store(22.0, 10.2, 3.6, 0.8, "D2", "Graph Persist. Store")
d3  = draw_data_store(22.0, 4.2,  3.6, 0.8, "D3", "Embedding Index Cache")
d4  = draw_data_store(8.5,  2.8,  3.6, 0.8, "D4", "File Content Cache")

# ===========================================================================
# DATA FLOWS  (all 24 arrows, tuned label offsets)
# ===========================================================================

# 1. Developer -> Claude Code: "Code edit request"
draw_arrow(ext_developer, ext_claude, "Code edit request",
           label_offset=(0, 0.55), fontsize=7.5)

# 2. Claude Code -> P5: "File read / user prompt"
draw_arrow(ext_claude, p5, "File read /\nuser prompt",
           label_offset=(-1.2, 0.0), curve=-0.25)

# 3. P5 -> Claude Code: "systemMessage (context injection)"
draw_arrow(p5, ext_claude, "systemMessage\n(context injection)",
           label_offset=(1.2, 0.0), curve=-0.25)

# 4. Claude Code -> P1: "CodeChange (file path, old/new content)"
draw_arrow((ext_claude[0] - 1.0, ext_claude[1] - 0.48), (p1[0] - 1.0, p1[1] + 0.55),
           "CodeChange\n(file, old/new)",
           label_offset=(-1.5, 0.0), curve=0.0)

# 5. Claude Code -> P4: "MCP tool call (get_callers, analyze_impact, etc.)"
draw_arrow((ext_claude[0] + 0.8, ext_claude[1]), (p4[0], p4[1] + 0.55),
           "MCP tool call\n(get_callers, analyze_impact...)",
           label_offset=(0.0, 0.55), curve=-0.15)

# 6. P4 -> Claude Code: "Formatted results"
draw_arrow((p4[0] - 0.4, p4[1] + 0.55), (ext_claude[0] + 1.2, ext_claude[1]),
           "Formatted results",
           label_offset=(-1.2, -0.45), curve=0.15)

# 7. P1 -> P2: "Source code + file path"
draw_arrow(p1, p2, "Source code\n+ file path",
           label_offset=(0.15, 0.55), curve=0.15)

# 8. P2 -> P1: "List[ASTEntity]"
draw_arrow(p2, p1, "List[ASTEntity]",
           label_offset=(-0.15, -0.5), curve=0.15)

# 9. P1 -> P3: "Unresolved entities"
draw_arrow(p1, p3, "Unresolved\nentities",
           label_offset=(-1.0, 0.0), curve=0.0)

# 10. P3 -> D1: "GraphNode + GraphEdge mutations"
draw_arrow(p3, d1, "GraphNode +\nGraphEdge mutations",
           label_offset=(0.0, 0.55), curve=0.0)

# 11. P1 -> D1: "GraphOperation (add/remove/update)"
draw_arrow((p1[0] + 1.2, p1[1] - 0.55), (d1[0] - 0.8, d1[1] + 0.4),
           "GraphOperation\n(add/remove/update)",
           label_offset=(0.0, 0.55), curve=-0.15)

# 12. D1 -> P4: "Query results (nodes, edges, paths)"
draw_arrow((d1[0] + 1.5, d1[1] + 0.4), (p4[0] - 0.5, p4[1] - 0.55),
           "Query results\n(nodes, edges, paths)",
           label_offset=(0.0, 0.55), curve=0.0)

# 13. File System -> P7: "File change notifications"
draw_arrow(ext_filesystem, p7, "File change\nnotifications",
           label_offset=(0.6, 0.35), curve=0.1)

# 14. P7 -> P1: "Detected file changes"
draw_arrow(p7, (p1[0] + 1.2, p1[1] + 0.55), "Detected file changes",
           label_offset=(0.0, 0.5), curve=0.0)

# 15. P7 -> D2: "Save graph state"
draw_arrow((p7[0] + 1.2, p7[1] - 0.55), (d2[0], d2[1] + 0.4),
           "Save graph state",
           label_offset=(0.0, 0.5), curve=0.25)

# 16. D2 -> P7: "Persisted graph data"
draw_arrow((d2[0] - 1.2, d2[1] + 0.4), (p7[0] + 1.5, p7[1] - 0.55),
           "Persisted\ngraph data",
           label_offset=(0.0, -0.5), curve=0.25)

# 17. P5 -> D1: "Connectivity score query"
draw_arrow((p5[0] + 1.0, p5[1] - 0.52), (d1[0], d1[1] + 0.4),
           "Connectivity\nscore query",
           label_offset=(1.2, 0.0), curve=0.0)

# 18. P6 -> D3: "Save embeddings"
draw_arrow((p6[0] + 1.2, p6[1] - 0.55), (d3[0], d3[1] + 0.4),
           "Save\nembeddings",
           label_offset=(0.0, 0.5), curve=0.25)

# 19. D3 -> P6: "Cached embeddings"
draw_arrow((d3[0] - 1.2, d3[1] + 0.4), (p6[0] + 1.5, p6[1] - 0.55),
           "Cached\nembeddings",
           label_offset=(0.0, -0.5), curve=0.25)

# 20. P6 -> D1: "Node data for embedding"
draw_arrow((p6[0] - 1.7, p6[1] + 0.0), (d1[0] + 1.9, d1[1]),
           "Node data for embedding",
           label_offset=(0.0, 0.45), curve=0.0)

# 21. P4 -> P6: "scope_task query"
draw_arrow((p4[0] + 0.5, p4[1] - 0.55), (p6[0] - 0.5, p6[1] + 0.55),
           "scope_task query",
           label_offset=(0.65, 0.0), curve=0.15)

# 22. P6 -> P4: "Ranked relevant files"
draw_arrow((p6[0] - 1.0, p6[1] + 0.55), (p4[0] + 1.0, p4[1] - 0.55),
           "Ranked\nrelevant files",
           label_offset=(-0.65, 0.0), curve=0.15)

# 23. P8 -> P2: "Parser daemon socket"
draw_arrow(p8, p2, "Parser daemon\nsocket",
           label_offset=(-1.1, 0.0), curve=0.0)

# 24. P1 -> D4: "Cache file contents"
draw_arrow((p1[0] - 0.3, p1[1] - 0.55), (d4[0] + 0.5, d4[1] + 0.4),
           "Cache file contents",
           label_offset=(-1.5, 0.0), curve=0.2)

# 25. D4 -> P1: "Cached old content"
draw_arrow((d4[0] + 1.0, d4[1] + 0.4), (p1[0] - 1.0, p1[1] - 0.55),
           "Cached old content",
           label_offset=(1.2, 0.2), curve=0.2)


# ===========================================================================
# TITLE
# ===========================================================================
ax.text(12, 15.55, "Data Flow Diagram  --  StreamRAG Code Graph Engine",
        ha="center", va="center", fontsize=19, fontweight="bold",
        color="#1B2631",
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#EBF5FB",
                  edgecolor=COL_PROC_EC, linewidth=1.8))

ax.text(12, 14.9,
        "Real-time incremental AST-based dependency graph for Claude Code   |   "
        "15 MCP tools   |   Multi-language support",
        ha="center", va="center", fontsize=9, color="#5D6D7E", fontstyle="italic")

# ===========================================================================
# LEGEND (bottom-left)
# ===========================================================================
lx = 14.5
ly = 2.2

# Legend background
legend_bg = FancyBboxPatch(
    (lx - 0.3, ly - 1.05), 9.4, 2.4,
    boxstyle="round,pad=0.15",
    facecolor="white", edgecolor="#ABB2B9", linewidth=1.2, zorder=6,
)
ax.add_patch(legend_bg)
ax.text(lx + 4.4, ly + 1.1, "Legend", ha="center", va="center",
        fontsize=11, fontweight="bold", color="#2C3E50", zorder=7)

col_w = 4.5  # column width

# Row 1: External Entity
r1 = FancyBboxPatch((lx, ly + 0.35), 1.6, 0.45,
                     boxstyle="round,pad=0.05", facecolor=COL_EXT,
                     edgecolor=COL_EXT_EC, linewidth=1.5, zorder=7)
ax.add_patch(r1)
ax.text(lx + 0.8, ly + 0.575, "Entity", ha="center", va="center",
        fontsize=7.5, fontweight="bold", color="#7D6608", zorder=8)
ax.text(lx + 1.9, ly + 0.575, "= External Entity", ha="left", va="center",
        fontsize=8.5, color="#2C3E50", zorder=8)

# Row 1 col 2: Process
r2 = FancyBboxPatch((lx + col_w, ly + 0.35), 1.6, 0.45,
                     boxstyle="round,pad=0.08", facecolor=COL_PROC,
                     edgecolor=COL_PROC_EC, linewidth=1.5, zorder=7)
ax.add_patch(r2)
ax.text(lx + col_w + 0.8, ly + 0.575, "Process", ha="center", va="center",
        fontsize=7.5, fontweight="bold", color="#1B4F72", zorder=8)
ax.text(lx + col_w + 1.9, ly + 0.575, "= Process (P1-P8)", ha="left", va="center",
        fontsize=8.5, color="#2C3E50", zorder=8)

# Row 2: Data Store
r3 = FancyBboxPatch((lx, ly - 0.35), 1.6, 0.45,
                     boxstyle="square,pad=0", facecolor=COL_STORE,
                     edgecolor=COL_STORE_EC, linewidth=1.5, zorder=7)
ax.add_patch(r3)
ax.text(lx + 0.8, ly - 0.125, "D#  Store", ha="center", va="center",
        fontsize=7.5, fontweight="bold", color="#1E8449", zorder=8)
ax.text(lx + 1.9, ly - 0.125, "= Data Store (D1-D4)", ha="left", va="center",
        fontsize=8.5, color="#2C3E50", zorder=8)

# Row 2 col 2: Data Flow arrow
arrow_legend = FancyArrowPatch(
    (lx + col_w, ly - 0.125), (lx + col_w + 1.6, ly - 0.125),
    arrowstyle="-|>", mutation_scale=15, color=COL_ARROW,
    linewidth=1.5, zorder=7,
)
ax.add_patch(arrow_legend)
ax.text(lx + col_w + 1.9, ly - 0.125, "= Data Flow (labeled)", ha="left", va="center",
        fontsize=8.5, color="#2C3E50", zorder=8)

# Watermark
ax.text(23.6, 0.3, "StreamRAG DFD v1.0", ha="right", va="bottom",
        fontsize=7, color="#C0C5CA", fontstyle="italic")

# ===========================================================================
# SAVE
# ===========================================================================
out_path = "/Users/krrish/StreamRAG/diagram_exports/1_DFD.png"
os.makedirs(os.path.dirname(out_path), exist_ok=True)
fig.savefig(out_path, dpi=150, bbox_inches="tight",
            facecolor=fig.get_facecolor(), edgecolor="none", pad_inches=0.3)
plt.close(fig)
print(f"DFD saved to {out_path}")
print(f"Size: {os.path.getsize(out_path) / 1024:.1f} KB")
