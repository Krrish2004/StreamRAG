"""
Generate UML State Machine Diagram - StreamRAG Daemon Lifecycle
Production-grade diagram using matplotlib.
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
fig, ax = plt.subplots(figsize=(22, 18), dpi=150)
ax.set_xlim(-2.0, 22.0)
ax.set_ylim(-1.8, 17.8)
ax.set_aspect("equal")
ax.axis("off")
fig.patch.set_facecolor("white")

# ---------------------------------------------------------------------------
# Style constants
# ---------------------------------------------------------------------------
STATE_FC    = "#FFF3E0"
STATE_EC    = "#E65100"
STATE_LW    = 1.8
HEADER_FC   = "#FFE0B2"
FONT_STATE  = 9.5
FONT_ENTRY  = 7.5
FONT_TRANS  = 8.0
ARROW_COLOR = "#37474F"
ARROW_LW    = 1.3
LABEL_COLOR = "#1B5E20"
TITLE_FONT  = 14

# ---------------------------------------------------------------------------
# Helper: draw a UML state box
# ---------------------------------------------------------------------------
def draw_state(ax, x, y, w, h, name, actions=None, header_ratio=0.35):
    body = FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0.15",
        facecolor=STATE_FC, edgecolor=STATE_EC, linewidth=STATE_LW, zorder=2)
    ax.add_patch(body)

    hdr_h = h * header_ratio
    hdr = FancyBboxPatch(
        (x, y + h - hdr_h), w, hdr_h, boxstyle="round,pad=0.15",
        facecolor=HEADER_FC, edgecolor="none", linewidth=0, zorder=3)
    ax.add_patch(hdr)

    clip = plt.Rectangle(
        (x + 0.06, y + 0.06), w - 0.12, h - hdr_h,
        facecolor=STATE_FC, edgecolor="none", zorder=3)
    ax.add_patch(clip)

    ax.plot([x + 0.12, x + w - 0.12], [y + h - hdr_h, y + h - hdr_h],
            color=STATE_EC, linewidth=0.9, zorder=4)

    ax.text(x + w / 2, y + h - hdr_h / 2, name,
            ha="center", va="center", fontsize=FONT_STATE,
            fontweight="bold", color="#BF360C", zorder=5)

    if actions:
        top = y + h - hdr_h - 0.15
        for i, act in enumerate(actions):
            ax.text(x + 0.22, top - i * 0.28, act,
                    ha="left", va="top", fontsize=FONT_ENTRY,
                    fontfamily="monospace", color="#4E342E", zorder=5)

    cx, cy = x + w / 2, y + h / 2
    return dict(
        cx=cx, cy=cy,
        top=(cx, y + h), bot=(cx, y),
        left=(x, cy), right=(x + w, cy),
        tl=(x, y + h), tr=(x + w, y + h),
        bl=(x, y), br=(x + w, y),
        top_l=(x + w * 0.3, y + h), top_r=(x + w * 0.7, y + h),
        bot_l=(x + w * 0.3, y), bot_r=(x + w * 0.7, y),
        left_t=(x, y + h * 0.75), left_b=(x, y + h * 0.25),
        right_t=(x + w, y + h * 0.75), right_b=(x + w, y + h * 0.25),
    )


def arrow(ax, a, b, label="", cs="arc3,rad=0.15",
          lpos=None, loff=(0, 0), ha="center", va="bottom",
          sA=6, sB=6, lc=LABEL_COLOR, ec=ARROW_COLOR, ls="-", fs=FONT_TRANS):
    ap = FancyArrowPatch(
        a, b, connectionstyle=cs, arrowstyle="-|>", mutation_scale=14,
        linewidth=ARROW_LW, edgecolor=ec, facecolor=ec,
        shrinkA=sA, shrinkB=sB, zorder=6, linestyle=ls)
    ax.add_patch(ap)
    if label:
        mx = lpos[0] if lpos else (a[0] + b[0]) / 2 + loff[0]
        my = lpos[1] if lpos else (a[1] + b[1]) / 2 + loff[1]
        ax.text(mx, my, label, ha=ha, va=va, fontsize=fs, color=lc,
                style="italic", zorder=7,
                bbox=dict(boxstyle="round,pad=0.12", facecolor="white",
                          edgecolor="#BDBDBD", alpha=0.92, linewidth=0.4))


def draw_initial(ax, x, y):
    ax.add_patch(plt.Circle((x, y), 0.22, fc="#212121", ec="#212121", lw=1.5, zorder=5))
    return (x, y)


def draw_final(ax, x, y):
    ax.add_patch(plt.Circle((x, y), 0.30, fc="white", ec="#212121", lw=2.2, zorder=5))
    ax.add_patch(plt.Circle((x, y), 0.17, fc="#212121", ec="#212121", lw=1.0, zorder=6))
    return (x, y)


# ===================================================================
# STATE POSITIONS
# ===================================================================

init = draw_initial(ax, 10, 16.3)

S = {}  # state anchor dict

S["stopped"] = draw_state(ax, 8.0, 14.4, 4.0, 1.0,
    "Stopped", ["Daemon not running, no socket"], header_ratio=0.42)

S["starting"] = draw_state(ax, 7.5, 12.1, 5.0, 1.5,
    "Starting", ["entry/ create_unix_socket()", "entry/ write_pid_file()"], header_ratio=0.30)

S["uninit"] = draw_state(ax, 7.5, 9.7, 5.0, 1.5,
    "Uninitialized", ["do/ listen_for_rpc()", "Running but graph empty"], header_ratio=0.30)

S["autoinit"] = draw_state(ax, 7.0, 7.1, 6.0, 1.7,
    "Auto-Initializing",
    ["entry/ start_parser_daemons()", "do/ process_files_batched()",
     "Walking project, batch processing"], header_ratio=0.28)

S["ready"] = draw_state(ax, 6.5, 3.6, 7.0, 2.5,
    "Ready",
    ["do/ listen_for_rpc()", "do/ periodic_save_loop()",
     "do/ file_watch_loop()", "do/ debounce_flush_loop()",
     "Graph populated, serving queries"], header_ratio=0.24)

S["proc"] = draw_state(ax, 15.2, 8.0, 5.8, 1.8,
    "Processing Change",
    ["do/ process_change()", "do/ resolve_edges_two_pass()",
     "semantic gating -> delta -> mutations"], header_ratio=0.30)

S["prop"] = draw_state(ax, 15.5, 4.6, 5.2, 1.5,
    "Propagating", ["do/ bounded_propagation()", "Re-parsing dependent files"],
    header_ratio=0.32)

S["query"] = draw_state(ax, -1.2, 6.8, 5.4, 1.5,
    "Serving Query", ["do/ dispatch_tool_query()", "Handling MCP tool query"],
    header_ratio=0.32)

S["save"] = draw_state(ax, -1.2, 4.2, 5.4, 1.5,
    "Saving State", ["do/ save_project_state()", "Persisting graph to disk"],
    header_ratio=0.32)

S["shut"] = draw_state(ax, 6.5, 0.3, 7.0, 2.3,
    "Shutting Down",
    ["entry/ stop_background_tasks()", "do/ save_if_dirty()",
     "exit/ stop_parser_daemons()", "exit/ remove_socket()"], header_ratio=0.25)

final = draw_final(ax, 10, -1.0)


# ===================================================================
# TRANSITIONS (vertical spine)
# ===================================================================

# Initial -> Stopped
arrow(ax, init, S["stopped"]["top"], cs="arc3,rad=0", sA=8, sB=4)

# Stopped -> Starting
arrow(ax, S["stopped"]["bot"], S["starting"]["top"],
      'streamrag daemon --project-path <path>',
      cs="arc3,rad=0", lpos=(14.8, 13.5), ha="left", sA=4, sB=4)

# Starting -> Uninitialized
arrow(ax, S["starting"]["bot"], S["uninit"]["top"],
      "socket created / start background tasks",
      cs="arc3,rad=0", lpos=(14.8, 11.4), ha="left", sA=4, sB=4)

# Uninitialized -> Auto-Initializing
arrow(ax, S["uninit"]["bot"], S["autoinit"]["top"],
      "first process_change received /\n_maybe_auto_init()",
      cs="arc3,rad=0", lpos=(15.0, 9.1), ha="left", sA=4, sB=4)

# Auto-Initializing -> Ready
arrow(ax, S["autoinit"]["bot"], S["ready"]["top"],
      "init complete [files < 200 or timeout 7s]",
      cs="arc3,rad=0", lpos=(15.0, 6.9), ha="left", sA=4, sB=4)


# ===================================================================
# TRANSITIONS (Ready <-> Processing Change)
# ===================================================================

arrow(ax, S["ready"]["right_t"], S["proc"]["left_b"],
      "process_change\nRPC received",
      cs="arc3,rad=-0.18", lpos=(14.5, 7.5), ha="center", sA=6, sB=6)

arrow(ax, S["proc"]["left"], (13.5, 5.5),
      "change processed /\nreturn systemMessage",
      cs="arc3,rad=-0.18", lpos=(15.0, 6.3), ha="left", sA=6, sB=6)


# ===================================================================
# Processing Change -> Propagating -> Ready
# ===================================================================

arrow(ax, S["proc"]["right_b"], S["prop"]["right_t"],
      "dependent files detected /\nschedule_propagation()",
      cs="arc3,rad=-0.20", lpos=(21.5, 7.2), ha="right", sA=6, sB=6)

arrow(ax, S["prop"]["left"], S["ready"]["right"],
      "propagation complete",
      cs="arc3,rad=0.15", loff=(0, -0.45), sA=6, sB=6)


# ===================================================================
# Ready <-> Serving Query
# ===================================================================

arrow(ax, S["ready"]["left_t"], S["query"]["right_b"],
      "MCP tool call received",
      cs="arc3,rad=0.18", lpos=(3.0, 7.5), ha="center", sA=6, sB=6)

arrow(ax, S["query"]["right"], (6.5, 5.3),
      "query result returned",
      cs="arc3,rad=0.18", lpos=(3.0, 6.0), ha="center", sA=6, sB=6)


# ===================================================================
# Ready <-> Saving State
# ===================================================================

arrow(ax, S["ready"]["left_b"], S["save"]["right_t"],
      '_dirty == true [every 60s]',
      cs="arc3,rad=0.22", lpos=(2.8, 5.0), ha="center", sA=6, sB=6)

arrow(ax, S["save"]["right_b"], (6.5, 4.3),
      "state saved / _dirty = false",
      cs="arc3,rad=0.22", lpos=(2.8, 3.8), ha="center", sA=6, sB=6)


# ===================================================================
# Shutdown transitions
# ===================================================================

# Ready -> Shutting Down
arrow(ax, S["ready"]["bot"], S["shut"]["top"],
      "SIGTERM / shutdown RPC",
      cs="arc3,rad=0", lpos=(14.5, 3.0), ha="left", sA=4, sB=4)

# Uninitialized -> Shutting Down (dashed, left arc)
arrow(ax, S["uninit"]["left"], S["shut"]["left_t"],
      "SIGTERM /\nshutdown RPC",
      cs="arc3,rad=0.35", lpos=(3.8, 6.0), ha="center",
      sA=6, sB=6, ls="--")

# Processing Change -> Shutting Down (dashed, red)
arrow(ax, S["proc"]["bot_r"], S["shut"]["right_t"],
      "SIGTERM\n[deferred]",
      cs="arc3,rad=-0.25", lpos=(16.5, 3.8), ha="left",
      sA=6, sB=6, ls="--", ec="#C62828", lc="#C62828")

# Shutting Down -> Stopped (big left arc)
arrow(ax, S["shut"]["left_t"], S["stopped"]["left_b"],
      "cleanup complete / dispose()",
      cs="arc3,rad=0.50", lpos=(2.0, 8.5), ha="center",
      sA=6, sB=6)

# Shutting Down -> Final
arrow(ax, S["shut"]["bot"], final, cs="arc3,rad=0", sA=4, sB=10)


# ===================================================================
# LEGEND
# ===================================================================

lx, ly = -1.0, -0.5

ax.text(lx, ly + 1.1, "Legend", fontsize=9.5, fontweight="bold",
        color="#37474F", zorder=10)

sm = FancyBboxPatch(
    (lx, ly + 0.5), 1.3, 0.45, boxstyle="round,pad=0.08",
    facecolor=STATE_FC, edgecolor=STATE_EC, linewidth=1.2, zorder=10)
ax.add_patch(sm)
ax.text(lx + 0.65, ly + 0.72, "State", ha="center", va="center",
        fontsize=7.5, fontweight="bold", color="#BF360C", zorder=11)
ax.text(lx + 1.5, ly + 0.72, "= State", fontsize=7.5,
        color="#37474F", va="center", zorder=11)

ax.add_patch(plt.Circle((lx + 0.15, ly + 0.22), 0.11,
             fc="#212121", ec="#212121", lw=1.2, zorder=10))
ax.text(lx + 0.45, ly + 0.22, "= Initial pseudo-state", fontsize=7,
        color="#37474F", va="center", zorder=11)

ax.add_patch(plt.Circle((lx + 2.7, ly + 0.22), 0.13,
             fc="white", ec="#212121", lw=1.8, zorder=10))
ax.add_patch(plt.Circle((lx + 2.7, ly + 0.22), 0.08,
             fc="#212121", ec="#212121", lw=1.0, zorder=11))
ax.text(lx + 3.0, ly + 0.22, "= Final pseudo-state", fontsize=7,
        color="#37474F", va="center", zorder=11)

ax.annotate("", xy=(lx + 1.0, ly - 0.05), xytext=(lx, ly - 0.05),
            arrowprops=dict(arrowstyle="-|>", color=ARROW_COLOR, lw=1.2), zorder=10)
ax.text(lx + 1.2, ly - 0.05, "= Transition", fontsize=7,
        color="#37474F", va="center", zorder=11)

ax.annotate("", xy=(lx + 3.5, ly - 0.05), xytext=(lx + 2.5, ly - 0.05),
            arrowprops=dict(arrowstyle="-|>", color=ARROW_COLOR, lw=1.2, linestyle="--"),
            zorder=10)
ax.text(lx + 3.7, ly - 0.05, "= Deferred / emergency transition", fontsize=7,
        color="#37474F", va="center", zorder=11)


# ===================================================================
# TITLE
# ===================================================================

ax.text(10, 17.15,
        "State Machine Diagram \u2014 StreamRAG Daemon Lifecycle",
        ha="center", va="center", fontsize=TITLE_FONT, fontweight="bold",
        color="#212121",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#E3F2FD",
                  edgecolor="#1565C0", linewidth=1.8),
        zorder=10)

ax.text(10, 16.65,
        "UML State Machine  |  StreamRAGDaemon process states and transitions",
        ha="center", va="center", fontsize=8.5, color="#546E7A",
        style="italic", zorder=10)


# ===================================================================
# SAVE
# ===================================================================

plt.tight_layout(pad=0.5)
out = "/Users/krrish/StreamRAG/diagram_exports/5_StateMachine.png"
fig.savefig(out, dpi=150, bbox_inches="tight", facecolor="white", edgecolor="none")
plt.close(fig)
print(f"Saved to {out}")
