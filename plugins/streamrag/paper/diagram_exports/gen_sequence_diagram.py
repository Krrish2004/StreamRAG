#!/usr/bin/env python3
"""
Generate a production-grade UML Sequence Diagram for the StreamRAG
Incremental Graph Update Pipeline using matplotlib.
"""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import numpy as np

# ---------------------------------------------------------------------------
# Canvas setup
# ---------------------------------------------------------------------------
fig, ax = plt.subplots(figsize=(26, 20), dpi=150)
ax.set_xlim(0, 26)
ax.set_ylim(0, 20)
ax.set_aspect("equal")
ax.axis("off")
fig.patch.set_facecolor("white")

# ---------------------------------------------------------------------------
# Title
# ---------------------------------------------------------------------------
ax.text(
    13, 19.45,
    "Sequence Diagram  \u2014  Incremental Graph Update Pipeline",
    fontsize=18, fontweight="bold", ha="center", va="center",
    fontfamily="sans-serif", color="#212121",
)

# Subtle line under title
ax.plot([1.5, 24.5], [19.15, 19.15], color="#B0BEC5", linewidth=0.8)

# ---------------------------------------------------------------------------
# Lifeline definitions  (x-positions)
# ---------------------------------------------------------------------------
participants = [
    (":ClaudeCode",        2.0),
    (":PostToolUseHook",   5.5),
    (":StreamRAGDaemon",   9.0),
    (":DeltaGraphBridge", 13.0),
    (":ASTExtractor",     17.0),
    (":LiquidGraph",      21.0),
    (":FileSystem",       24.5),
]

HEADER_Y_TOP    = 18.85
HEADER_Y_BOT    = 18.25
HEADER_H        = HEADER_Y_TOP - HEADER_Y_BOT
HEADER_W        = 2.6
LIFELINE_BOTTOM = 0.65

HEADER_FILL   = "#E8EAF6"
HEADER_EDGE   = "#5C6BC0"
HEADER_TXT    = "#1A237E"
ACTIV_FILL    = "#E8EAF6"
ACTIV_EDGE    = "#7986CB"

# ---------------------------------------------------------------------------
# Draw lifeline headers and dashed lines
# ---------------------------------------------------------------------------
for name, x in participants:
    # Header rectangle
    rect = FancyBboxPatch(
        (x - HEADER_W / 2, HEADER_Y_BOT), HEADER_W, HEADER_H,
        boxstyle="round,pad=0.05",
        facecolor=HEADER_FILL, edgecolor=HEADER_EDGE, linewidth=1.4,
        zorder=5,
    )
    ax.add_patch(rect)
    ax.text(
        x, (HEADER_Y_TOP + HEADER_Y_BOT) / 2,
        name, fontsize=8.5, fontweight="bold", ha="center", va="center",
        fontfamily="monospace", color=HEADER_TXT, zorder=6,
    )
    # Dashed lifeline
    ax.plot(
        [x, x], [HEADER_Y_BOT, LIFELINE_BOTTOM],
        linestyle="--", linewidth=0.9, color="#90A4AE", zorder=1,
    )

# ---------------------------------------------------------------------------
# Helper: y-coordinate for message row (18 messages, evenly spaced)
# ---------------------------------------------------------------------------
MSG_Y_TOP = 17.8
MSG_Y_BOT = 1.3
NUM_MSGS  = 18

def msg_y(index):
    """Return y for message index (1-based)."""
    return MSG_Y_TOP - (index - 1) * (MSG_Y_TOP - MSG_Y_BOT) / (NUM_MSGS - 1)

# ---------------------------------------------------------------------------
# Activation bar helper
# ---------------------------------------------------------------------------
ACTIV_W = 0.28

def draw_activation(x, y_top, y_bot):
    """Draw an activation bar centred on lifeline *x*."""
    rect = FancyBboxPatch(
        (x - ACTIV_W / 2, y_bot), ACTIV_W, y_top - y_bot,
        boxstyle="square,pad=0",
        facecolor=ACTIV_FILL, edgecolor=ACTIV_EDGE, linewidth=0.9,
        zorder=3,
    )
    ax.add_patch(rect)

# ---------------------------------------------------------------------------
# Arrow drawing helpers
# ---------------------------------------------------------------------------
ARROW_KW_SYNC = dict(
    arrowstyle="-|>",
    color="#37474F",
    linewidth=1.3,
    mutation_scale=13,
    zorder=4,
    shrinkA=0, shrinkB=0,
)

ARROW_KW_REPLY = dict(
    arrowstyle="-|>",
    color="#546E7A",
    linewidth=1.1,
    mutation_scale=11,
    linestyle=(0, (5, 3)),
    zorder=4,
    shrinkA=0, shrinkB=0,
)

ARROW_KW_ASYNC = dict(
    arrowstyle="-|>",
    color="#37474F",
    linewidth=1.3,
    mutation_scale=13,
    linestyle="-",
    zorder=4,
    shrinkA=0, shrinkB=0,
)

LABEL_PROPS = dict(
    fontsize=7.5, fontfamily="sans-serif", color="#263238",
    va="bottom", zorder=7,
    bbox=dict(boxstyle="round,pad=0.15", facecolor="white",
              edgecolor="none", alpha=0.88),
)

def x_of(name):
    for n, x in participants:
        if n == name:
            return x
    raise KeyError(name)


def draw_msg(idx, src, dst, label, kind="sync"):
    """Draw a horizontal message arrow at row *idx* (1-based)."""
    y = msg_y(idx)
    x1 = x_of(src)
    x2 = x_of(dst)
    offset = ACTIV_W / 2
    if x2 > x1:
        x1 += offset
        x2 -= offset
    else:
        x1 -= offset
        x2 += offset

    if kind == "async":
        # Draw line then a half-arrowhead (upper half only) for async
        ax.plot([x1, x2], [y, y], color="#37474F", linewidth=1.3,
                zorder=4)
        # Half arrowhead: only upper arm
        head_len = 0.35
        head_h   = 0.15
        direction = 1 if x2 > x1 else -1
        # Upper arm of arrowhead
        ax.plot([x2, x2 - direction * head_len],
                [y, y + head_h],
                color="#37474F", linewidth=1.3, solid_capstyle="round", zorder=4)
    else:
        kw = ARROW_KW_SYNC if kind == "sync" else ARROW_KW_REPLY
        if kind == "reply":
            kw = dict(kw)  # copy
            kw["arrowstyle"] = "->"  # open arrowhead for replies

        arrow = FancyArrowPatch(
            (x1, y), (x2, y), connectionstyle="arc3,rad=0", **kw,
        )
        ax.add_patch(arrow)

    # Label
    mid_x = (x1 + x2) / 2
    ha = "center"
    ax.text(mid_x, y + 0.17, label, ha=ha, **LABEL_PROPS)


def draw_self_call(idx, name, label):
    """Draw a self-call (loop) arrow on the same lifeline."""
    y = msg_y(idx)
    x = x_of(name)
    loop_w = 1.1
    loop_h = 0.32

    x_start = x + ACTIV_W / 2
    x_right = x_start + loop_w
    y_top = y
    y_bot = y - loop_h

    # Three-segment path: right, down, left with arrow
    ax.plot(
        [x_start, x_right, x_right, x_start + 0.02],
        [y_top, y_top, y_bot, y_bot],
        color="#37474F", linewidth=1.3, solid_capstyle="round", zorder=4,
    )
    # Arrowhead
    ax.annotate(
        "", xy=(x_start, y_bot), xytext=(x_start + 0.25, y_bot),
        arrowprops=dict(arrowstyle="-|>", color="#37474F", lw=1.3,
                        mutation_scale=13),
        zorder=4,
    )
    # Label
    ax.text(
        x_right + 0.12, (y_top + y_bot) / 2, label,
        fontsize=7.0, fontfamily="sans-serif", color="#263238",
        va="center", ha="left", zorder=7,
        bbox=dict(boxstyle="round,pad=0.15", facecolor="white",
                  edgecolor="none", alpha=0.85),
    )

# ---------------------------------------------------------------------------
# Activation bars  (approximate spans)
# ---------------------------------------------------------------------------
# :ClaudeCode  -- active during msg 1
draw_activation(x_of(":ClaudeCode"), msg_y(1) + 0.25, msg_y(1) - 0.25)

# :PostToolUseHook -- active 2 to 17
draw_activation(x_of(":PostToolUseHook"), msg_y(2) + 0.25, msg_y(17) - 0.25)

# :StreamRAGDaemon -- active 2-18
draw_activation(x_of(":StreamRAGDaemon"), msg_y(2) + 0.05, msg_y(18) - 0.15)

# :DeltaGraphBridge -- active 3-16
draw_activation(x_of(":DeltaGraphBridge"), msg_y(3) + 0.05, msg_y(16) - 0.15)

# :ASTExtractor -- active for 5-6 and 7-8
draw_activation(x_of(":ASTExtractor"), msg_y(5) + 0.15, msg_y(6) - 0.15)
draw_activation(x_of(":ASTExtractor"), msg_y(7) + 0.15, msg_y(8) - 0.15)

# :LiquidGraph -- active for 10-15
draw_activation(x_of(":LiquidGraph"), msg_y(10) + 0.15, msg_y(15) - 0.15)

# :FileSystem -- active for 1 (brief) and 18
draw_activation(x_of(":FileSystem"), msg_y(1) + 0.15, msg_y(1) - 0.15)
draw_activation(x_of(":FileSystem"), msg_y(18) + 0.15, msg_y(18) - 0.25)

# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------
draw_msg(1,  ":ClaudeCode",       ":FileSystem",       "1: Edit / Write file",                        "sync")
draw_msg(2,  ":PostToolUseHook",  ":StreamRAGDaemon",  "2: process_change(file_path, content)",        "sync")
draw_msg(3,  ":StreamRAGDaemon",  ":DeltaGraphBridge", "3: process_change(CodeChange)",                "sync")
draw_self_call(4, ":DeltaGraphBridge",                  "4: is_semantic_change(old, new)")
draw_msg(5,  ":DeltaGraphBridge", ":ASTExtractor",     "5: extract(old_content, file_path)",           "sync")
draw_msg(6,  ":ASTExtractor",     ":DeltaGraphBridge", "6: List[ASTEntity] (old entities)",            "reply")
draw_msg(7,  ":DeltaGraphBridge", ":ASTExtractor",     "7: extract(new_content, file_path)",           "sync")
draw_msg(8,  ":ASTExtractor",     ":DeltaGraphBridge", "8: List[ASTEntity] (new entities)",            "reply")
draw_self_call(9, ":DeltaGraphBridge",                  "9: compute_delta(added, removed, modified)")
draw_msg(10, ":DeltaGraphBridge", ":LiquidGraph",      "10: remove_node(id) [for removed entities]",  "sync")
draw_msg(11, ":LiquidGraph",      ":DeltaGraphBridge", "11: edges cascade-deleted",                    "reply")
draw_msg(12, ":DeltaGraphBridge", ":LiquidGraph",      "12: add_node(GraphNode) [for added entities]", "sync")
draw_msg(13, ":LiquidGraph",      ":DeltaGraphBridge", "13: indexes updated",                          "reply")
draw_msg(14, ":DeltaGraphBridge", ":LiquidGraph",      "14: add_edge(GraphEdge) [two-pass resolution]","sync")
draw_msg(15, ":LiquidGraph",      ":DeltaGraphBridge", "15: cross-file edges linked",                  "reply")
draw_msg(16, ":DeltaGraphBridge", ":StreamRAGDaemon",  "16: List[GraphOperation]",                     "reply")
draw_msg(17, ":StreamRAGDaemon",  ":PostToolUseHook",  "17: {systemMessage: summary}",                 "reply")
draw_msg(18, ":StreamRAGDaemon",  ":FileSystem",       "18: save_project_state() [async, every 60s]",  "async")

# ---------------------------------------------------------------------------
# Legend
# ---------------------------------------------------------------------------
legend_x = 1.0
legend_y = 0.42

ax.text(legend_x, legend_y, "Legend:", fontsize=8, fontweight="bold",
        fontfamily="sans-serif", color="#37474F", va="center")

# Synchronous call
ax.annotate("", xy=(legend_x + 2.7, legend_y), xytext=(legend_x + 1.2, legend_y),
            arrowprops=dict(arrowstyle="-|>", color="#37474F", lw=1.3, mutation_scale=12))
ax.text(legend_x + 2.85, legend_y, "Synchronous call", fontsize=7,
        fontfamily="sans-serif", color="#546E7A", va="center")

# Reply
legend_y2 = legend_y - 0.28
ax.annotate("", xy=(legend_x + 2.7, legend_y2), xytext=(legend_x + 1.2, legend_y2),
            arrowprops=dict(arrowstyle="->", color="#546E7A", lw=1.1,
                            linestyle=(0, (5, 3)), mutation_scale=11))
ax.text(legend_x + 2.85, legend_y2, "Reply / return", fontsize=7,
        fontfamily="sans-serif", color="#546E7A", va="center")

# Async (half-arrowhead)
legend_y3 = legend_y2 - 0.28
lx1 = legend_x + 1.2
lx2 = legend_x + 2.7
ax.plot([lx1, lx2], [legend_y3, legend_y3], color="#37474F", linewidth=1.3, zorder=4)
ax.plot([lx2, lx2 - 0.2], [legend_y3, legend_y3 + 0.08],
        color="#37474F", linewidth=1.3, solid_capstyle="round", zorder=4)
ax.text(legend_x + 2.85, legend_y3, "Asynchronous call (half arrowhead)", fontsize=7,
        fontfamily="sans-serif", color="#546E7A", va="center")

# Self-call example
legend_y4 = legend_y3 - 0.28
seg_x = legend_x + 1.2
seg_w = 0.6
ax.plot([seg_x, seg_x + seg_w, seg_x + seg_w, seg_x + 0.02],
        [legend_y4, legend_y4, legend_y4 - 0.12, legend_y4 - 0.12],
        color="#37474F", linewidth=1.1, zorder=4)
ax.annotate("", xy=(seg_x, legend_y4 - 0.12), xytext=(seg_x + 0.15, legend_y4 - 0.12),
            arrowprops=dict(arrowstyle="-|>", color="#37474F", lw=1.1, mutation_scale=11))
ax.text(legend_x + 2.85, legend_y4 - 0.06, "Self-call", fontsize=7,
        fontfamily="sans-serif", color="#546E7A", va="center")

# Activation bar
act_legend_x = legend_x + 6.5
rect_legend = FancyBboxPatch(
    (act_legend_x, legend_y - 0.18), 0.22, 0.36,
    boxstyle="square,pad=0", facecolor=ACTIV_FILL, edgecolor=ACTIV_EDGE,
    linewidth=0.9, zorder=4,
)
ax.add_patch(rect_legend)
ax.text(act_legend_x + 0.4, legend_y, "Activation bar", fontsize=7,
        fontfamily="sans-serif", color="#546E7A", va="center")

# ---------------------------------------------------------------------------
# Save
# ---------------------------------------------------------------------------
out_path = "/Users/krrish/StreamRAG/diagram_exports/4_SequenceDiagram.png"
fig.savefig(out_path, dpi=150, bbox_inches="tight", pad_inches=0.3,
            facecolor="white", edgecolor="none")
plt.close(fig)
print(f"Saved: {out_path}")
