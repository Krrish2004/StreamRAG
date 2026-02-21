#!/usr/bin/env python3
"""
UML Activity Diagram - MCP Tool Query Processing
StreamRAG System
Production-grade rendering with matplotlib.
"""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from matplotlib.path import Path as MPath
import numpy as np

# ── constants ──────────────────────────────────────────────────────────
FIG_W, FIG_H = 20, 28
DPI = 150

GREEN_FILL     = "#E8F5E9"
GREEN_BORDER   = "#2E7D32"
DIAMOND_FILL   = "#FFFFFF"
DIAMOND_BORDER = "#1565C0"
BAR_COLOR      = "#263238"
GUARD_COLOR    = "#1565C0"
ARROW_COLOR    = "#37474F"
TITLE_BG       = "#ECEFF1"
BG_COLOR       = "#FAFAFA"
NODE_BLACK     = "#212121"
ERR_FILL       = "#FFEBEE"
ERR_BORDER     = "#C62828"
ERR_TEXT       = "#B71C1C"

# ── helpers ────────────────────────────────────────────────────────────

def rr(ax, cx, cy, w, h, text, fill=GREEN_FILL, border=GREEN_BORDER,
       fs=8.5, bold=False, tc="#1B5E20", lw=1.8):
    """Rounded-rectangle action node."""
    ax.add_patch(FancyBboxPatch(
        (cx-w/2, cy-h/2), w, h,
        boxstyle="round,pad=0,rounding_size=0.16",
        facecolor=fill, edgecolor=border, linewidth=lw, zorder=3))
    ax.text(cx, cy, text, ha="center", va="center", fontsize=fs,
            fontfamily="sans-serif", fontweight="bold" if bold else "normal",
            color=tc, zorder=4)

def dm(ax, cx, cy, s=0.38, label="?"):
    """Diamond decision/merge node."""
    verts = [(cx,cy+s),(cx+s*1.3,cy),(cx,cy-s),(cx-s*1.3,cy),(cx,cy+s)]
    codes = [MPath.MOVETO]+[MPath.LINETO]*3+[MPath.CLOSEPOLY]
    ax.add_patch(mpatches.PathPatch(MPath(verts,codes),
        fc=DIAMOND_FILL, ec=DIAMOND_BORDER, lw=2, zorder=3))
    if label:
        ax.text(cx, cy, label, ha="center", va="center", fontsize=9,
                fontweight="bold", color=DIAMOND_BORDER, zorder=5)

def bar(ax, cx, cy, w=2.0, note=""):
    """Fork/join bar."""
    ax.add_patch(FancyBboxPatch(
        (cx-w/2, cy-0.045), w, 0.09,
        boxstyle="round,pad=0,rounding_size=0.04",
        facecolor=BAR_COLOR, edgecolor=BAR_COLOR, lw=1, zorder=3))
    if note:
        ax.text(cx, cy+0.25, note, ha="center", va="center",
                fontsize=7, color="#546E7F", fontstyle="italic", zorder=5)

def initial(ax, cx, cy):
    ax.add_patch(plt.Circle((cx,cy), 0.20, fc=NODE_BLACK, ec=NODE_BLACK, lw=2, zorder=4))

def final(ax, cx, cy):
    ax.add_patch(plt.Circle((cx,cy), 0.26, fc="white", ec=NODE_BLACK, lw=3, zorder=4))
    ax.add_patch(plt.Circle((cx,cy), 0.15, fc=NODE_BLACK, ec=NODE_BLACK, lw=1, zorder=5))

def a(ax, x1, y1, x2, y2, cs="arc3,rad=0", lw=1.5):
    """Arrow."""
    ax.add_patch(FancyArrowPatch(
        (x1,y1),(x2,y2), arrowstyle="-|>", mutation_scale=13,
        connectionstyle=cs, color=ARROW_COLOR, linewidth=lw, zorder=2))

def aa(ax, x1, y1, x2, y2, cs="arc3,rad=0", lw=1.5):
    """Arrow via annotate."""
    ax.annotate("", xy=(x2,y2), xytext=(x1,y1),
        arrowprops=dict(arrowstyle="-|>", color=ARROW_COLOR, lw=lw,
                        connectionstyle=cs), zorder=2)

def g(ax, x, y, text, fs=7.5, ha="center"):
    """Guard label."""
    ax.text(x, y, text, ha=ha, va="center", fontsize=fs,
            fontstyle="italic", color=GUARD_COLOR, fontfamily="sans-serif",
            zorder=5, bbox=dict(boxstyle="round,pad=0.1", fc="white",
                                ec="none", alpha=0.92))

def lane_bg(ax, cx, y_top, y_bot, w, color="#E8F5E9", alpha=0.12):
    """Faint lane background."""
    ax.add_patch(FancyBboxPatch(
        (cx-w/2, y_bot-0.2), w, y_top-y_bot+0.4,
        boxstyle="round,pad=0,rounding_size=0.25",
        facecolor=color, edgecolor=color, linewidth=0, zorder=0, alpha=alpha))


# ── figure ─────────────────────────────────────────────────────────────
fig, ax = plt.subplots(figsize=(FIG_W, FIG_H), dpi=DPI)
fig.patch.set_facecolor(BG_COLOR)
ax.set_facecolor(BG_COLOR)
ax.set_xlim(-9, 9)
ax.set_ylim(-1.5, 28)
ax.set_aspect("equal")
ax.axis("off")

# ── Title ──────────────────────────────────────────────────────────────
ax.add_patch(FancyBboxPatch((-8.5, 26.5), 17.0, 1.15,
    boxstyle="round,pad=0,rounding_size=0.18",
    facecolor=TITLE_BG, edgecolor="#78909C", linewidth=2, zorder=2))
ax.text(0, 27.1, "Activity Diagram \u2014 MCP Tool Query Processing",
        ha="center", va="center", fontsize=18, fontweight="bold",
        fontfamily="sans-serif", color="#263238", zorder=3)
ax.text(0, 26.68, "StreamRAG  |  Claude \u2192 MCP Server \u2192 Daemon / Disk \u2192 LiquidGraph \u2192 Results",
        ha="center", va="center", fontsize=10, fontfamily="sans-serif",
        color="#546E7F", zorder=3)

# ══════════════════════════════════════════════════════════════════════
# COORDINATES
# ══════════════════════════════════════════════════════════════════════
NW = 2.9; NH = 0.56; NWs = 2.3

# Top spine
Y0  = 26.0  # initial
Y1  = 25.0  # claude calls
Y2  = 24.0  # mcp recv
Y3  = 23.0  # decision ask_graph
Y4  = 22.0  # parse NL
Y5  = 20.9  # route
Y6  = 19.8  # decision type

# Three branches
X_N = -5.5   # navigation
X_A =  0.0   # analysis
X_S =  5.5   # search

# Navigation column
YN0 = 18.5  # try daemon
YN1 = 17.5  # daemon decision
YN2 = 16.5  # connect
YN3 = 15.6  # send json
YN4 = 14.7  # dispatch
YN5 = 13.7  # execute graph

# Nav disk fallback
XND = -7.8
YND0 = 16.5  # load
YND1 = 15.6  # ensure
YND2 = 14.7  # populated?

# Analysis column
YA0 = 18.5
YA1 = 17.5
YA2 = 16.5
YA3 = 15.6
YA4 = 14.7
YA5 = 13.7  # execute
YA6 = 12.7  # bfs

XAD = -2.3
YAD0 = 16.5
YAD1 = 15.6
YAD2 = 14.7

# Search column
YS0 = 18.5   # fork
YS1 = 17.2   # idx / build
YS2 = 16.1   # vec search
YS3 = 14.9   # join

# Results
Y_MG  = 11.2   # merge
Y_DR  = 10.1   # results decision
Y_FM  = 8.9    # format
Y_ROK = 7.8    # return ok
Y_ERR = 9.8    # error node
X_ERR = 5.5
Y_MF  = 6.6    # final merge
Y_FIN = 5.5    # final

# ── Lane backgrounds ──
lane_bg(ax, X_N, YN0+0.8, YN5-0.5, 5.0, "#C8E6C9", 0.18)
lane_bg(ax, X_A, YA0+0.8, YA6-0.5, 5.0, "#BBDEFB", 0.12)
lane_bg(ax, X_S, YS0+0.8, YS3-0.5, 5.0, "#FFF9C4", 0.15)

# ══════════════════════════════════════════════════════════════════════
# DRAW NODES
# ══════════════════════════════════════════════════════════════════════

# --- Top spine ---
initial(ax, 0, Y0)
rr(ax, 0, Y1, NW, NH, "Claude Calls MCP Tool", bold=True)
rr(ax, 0, Y2, NW, NH, "MCP Server Receives Request")
dm(ax, 0, Y3, 0.40)
rr(ax, -3.2, Y4, 2.6, NH, "Parse Natural Language Query\n(for ask_graph)", fs=8)
rr(ax, 0, Y5, NW, NH, "Route to Appropriate Tool", bold=True)
dm(ax, 0, Y6, 0.40)

# --- NAV ---
rr(ax, X_N, YN0, NWs, NH, "Try Daemon Socket Query", fs=8)
dm(ax, X_N, YN1, 0.35)
rr(ax, X_N, YN2, NWs, NH, "Connect to Unix Socket", fs=8)
rr(ax, X_N, YN3, NWs, NH, "Send JSON-RPC Request", fs=8)
rr(ax, X_N, YN4, NWs, NH, "Daemon Dispatches to Handler", fs=8)
rr(ax, X_N, YN5, NWs, NH, "Execute Graph Query\n(LiquidGraph)", fs=8, bold=True)

rr(ax, XND, YND0, 2.0, NH, "Load Graph\nfrom Disk", fs=7.5)
rr(ax, XND, YND1, 2.0, NH, "Ensure Graph\nLoaded", fs=7.5)
dm(ax, XND, YND2, 0.28)

# --- ANALYSIS ---
rr(ax, X_A, YA0, NWs, NH, "Try Daemon Socket Query", fs=8)
dm(ax, X_A, YA1, 0.35)
rr(ax, X_A, YA2, NWs, NH, "Connect to Unix Socket", fs=8)
rr(ax, X_A, YA3, NWs, NH, "Send JSON-RPC Request", fs=8)
rr(ax, X_A, YA4, NWs, NH, "Daemon Dispatches to Handler", fs=8)
rr(ax, X_A, YA5, NWs, NH, "Execute Graph Query\n(LiquidGraph)", fs=8, bold=True)
rr(ax, X_A, YA6, NWs, NH, "BFS / DFS Traversal", fs=8.5, bold=True)

rr(ax, XAD, YAD0, 2.0, NH, "Load Graph\nfrom Disk", fs=7.5)
rr(ax, XAD, YAD1, 2.0, NH, "Ensure Graph\nLoaded", fs=7.5)
dm(ax, XAD, YAD2, 0.28)

# --- SEARCH ---
bar(ax, X_S, YS0, w=2.2, note="fork")
rr(ax, X_S-1.4, YS1, 2.0, NH, "Indexed Lookup\n(name/file/type)", fs=7.8)
rr(ax, X_S+1.4, YS1, 2.0, NH, "Build Embedding\nIndex", fs=7.8)
rr(ax, X_S+1.4, YS2, 2.0, NH, "Vector Similarity\nSearch", fs=7.8)
bar(ax, X_S, YS3, w=2.2)
ax.text(X_S, YS3-0.25, "join", ha="center", va="center",
        fontsize=7, color="#546E7F", fontstyle="italic", zorder=5)

# --- RESULTS ---
dm(ax, 0, Y_MG, 0.35, label="")
ax.text(1.0, Y_MG+0.32, "merge", ha="center", va="center",
        fontsize=7.5, color="#546E7F", fontstyle="italic", zorder=5)

dm(ax, 0, Y_DR, 0.40)

rr(ax, 0, Y_FM, NW, NH, "Format Results (token-efficient)", bold=True, fs=8.5)
rr(ax, 0, Y_ROK, NW, NH, "Return Formatted String to Claude", fs=8.5)

rr(ax, X_ERR, Y_ERR, 2.4, NH, "Return Error Message",
   fill=ERR_FILL, border=ERR_BORDER, tc=ERR_TEXT, fs=8.5)

dm(ax, 0, Y_MF, 0.30, label="")
final(ax, 0, Y_FIN)

# ══════════════════════════════════════════════════════════════════════
# ARROWS
# ══════════════════════════════════════════════════════════════════════

# Top spine
a(ax, 0, Y0-0.20, 0, Y1+NH/2)
a(ax, 0, Y1-NH/2, 0, Y2+NH/2)
a(ax, 0, Y2-NH/2, 0, Y3+0.40)

# ask_graph decision
a(ax, -0.40*1.3, Y3, -3.2, Y4+NH/2, cs="arc3,rad=0.15")
g(ax, -2.2, Y3+0.25, "[ask_graph]")

a(ax, 0.40*1.3, Y3, 1.1, Y5+NH/2, cs="arc3,rad=-0.2")
g(ax, 1.5, Y3+0.25, "[direct tool]")

a(ax, -3.2, Y4-NH/2, -0.9, Y5+NH/2, cs="arc3,rad=0.2")

a(ax, 0, Y5-NH/2, 0, Y6+0.40)

# tool type -> 3 branches
a(ax, -0.40*1.3, Y6, X_N, YN0+NH/2, cs="arc3,rad=0.15")
g(ax, -3.3, Y6+0.30, "[navigation]", fs=7.8)

a(ax, 0, Y6-0.40, X_A, YA0+NH/2)
g(ax, 0.8, Y6-0.65, "[analysis]", ha="left", fs=7.8)

a(ax, 0.40*1.3, Y6, X_S, YS0+0.045, cs="arc3,rad=-0.15")
g(ax, 3.3, Y6+0.30, "[search]", fs=7.8)

# ── NAV ──
a(ax, X_N, YN0-NH/2, X_N, YN1+0.35)

a(ax, X_N, YN1-0.35, X_N, YN2+NH/2)
g(ax, X_N+0.9, YN1-0.2, "[available]", fs=6.8, ha="left")

a(ax, X_N, YN2-NH/2, X_N, YN3+NH/2)
a(ax, X_N, YN3-NH/2, X_N, YN4+NH/2)
a(ax, X_N, YN4-NH/2, X_N, YN5+NH/2)

# daemon unavail
a(ax, X_N-0.35*1.3, YN1, XND, YND0+NH/2, cs="arc3,rad=0.2")
g(ax, X_N-1.6, YN1+0.28, "[unavailable]", fs=6.5)

a(ax, XND, YND0-NH/2, XND, YND1+NH/2)
a(ax, XND, YND1-NH/2, XND, YND2+0.28)

# populated -> exec
a(ax, XND+0.28*1.3, YND2, X_N-NWs/2, YN5, cs="arc3,rad=-0.15")
g(ax, XND+1.1, YND2+0.22, "[populated]", fs=6.5)

# empty -> error  (route down around the bottom)
# Draw a segmented path: down from diamond, then sweep right to error
ax.plot([XND, XND], [YND2-0.28, YND2-0.7], color=ARROW_COLOR, lw=1.4, zorder=2)
g(ax, XND-0.5, YND2-0.45, "[empty]", fs=6.5, ha="right")
aa(ax, XND, YND2-0.7, X_ERR-1.2, Y_ERR, cs="arc3,rad=-0.5", lw=1.4)

# nav exec -> merge
a(ax, X_N, YN5-NH/2, -0.35*1.3, Y_MG, cs="arc3,rad=0.35")

# ── ANALYSIS ──
a(ax, X_A, YA0-NH/2, X_A, YA1+0.35)

a(ax, X_A, YA1-0.35, X_A, YA2+NH/2)
g(ax, X_A+0.9, YA1-0.2, "[available]", fs=6.8, ha="left")

a(ax, X_A, YA2-NH/2, X_A, YA3+NH/2)
a(ax, X_A, YA3-NH/2, X_A, YA4+NH/2)
a(ax, X_A, YA4-NH/2, X_A, YA5+NH/2)
a(ax, X_A, YA5-NH/2, X_A, YA6+NH/2)

# analysis daemon unavail
a(ax, X_A-0.35*1.3, YA1, XAD, YAD0+NH/2, cs="arc3,rad=0.2")
g(ax, X_A-1.6, YA1+0.28, "[unavailable]", fs=6.5)

a(ax, XAD, YAD0-NH/2, XAD, YAD1+NH/2)
a(ax, XAD, YAD1-NH/2, XAD, YAD2+0.28)

a(ax, XAD+0.28*1.3, YAD2, X_A-NWs/2, YA5, cs="arc3,rad=-0.15")
g(ax, XAD+1.0, YAD2+0.22, "[populated]", fs=6.5)

ax.plot([XAD, XAD], [YAD2-0.28, YAD2-0.7], color=ARROW_COLOR, lw=1.4, zorder=2)
g(ax, XAD-0.5, YAD2-0.45, "[empty]", fs=6.5, ha="right")
aa(ax, XAD, YAD2-0.7, X_ERR-1.2, Y_ERR+0.15, cs="arc3,rad=-0.4", lw=1.4)

# BFS -> merge
a(ax, X_A, YA6-NH/2, 0, Y_MG+0.35)

# ── SEARCH ──
a(ax, X_S-1.0, YS0-0.045, X_S-1.4, YS1+NH/2)
a(ax, X_S+1.0, YS0-0.045, X_S+1.4, YS1+NH/2)

a(ax, X_S-1.4, YS1-NH/2, X_S-1.0, YS3+0.045)
a(ax, X_S+1.4, YS1-NH/2, X_S+1.4, YS2+NH/2)
a(ax, X_S+1.4, YS2-NH/2, X_S+1.0, YS3+0.045)

# join -> merge
a(ax, X_S, YS3-0.045, 0.35*1.3, Y_MG, cs="arc3,rad=-0.35")

# ── Results ──
a(ax, 0, Y_MG-0.35, 0, Y_DR+0.40)

a(ax, 0, Y_DR-0.40, 0, Y_FM+NH/2)
g(ax, -1.2, Y_DR-0.25, "[results found]", fs=7.5, ha="right")

a(ax, 0.40*1.3, Y_DR, X_ERR-1.2, Y_ERR, cs="arc3,rad=-0.15")
g(ax, 2.5, Y_DR+0.28, "[no results]", fs=7.5)

a(ax, 0, Y_FM-NH/2, 0, Y_ROK+NH/2)
a(ax, 0, Y_ROK-NH/2, 0, Y_MF+0.30)

# error -> final merge
a(ax, X_ERR, Y_ERR-NH/2, 0.30*1.3, Y_MF, cs="arc3,rad=-0.25")

a(ax, 0, Y_MF-0.30, 0, Y_FIN+0.26)

# ══════════════════════════════════════════════════════════════════════
# BRANCH HEADERS
# ══════════════════════════════════════════════════════════════════════
for bx, label, sub in [
    (X_N, "Navigation Tools",
     "get_callers, find_symbol,\nget_file_symbols ..."),
    (X_A, "Analysis Tools",
     "analyze_impact, find_path,\nfind_cycles"),
    (X_S, "Search Tools",
     "scope_task\n(graph + embeddings)"),
]:
    ax.text(bx, YN0+0.65, label, ha="center", va="center",
            fontsize=9.5, fontweight="bold", color="#388E3C", alpha=0.7,
            fontfamily="sans-serif", zorder=1)
    ax.text(bx, YN0+0.35, sub, ha="center", va="center",
            fontsize=6.8, color="#66BB6A", alpha=0.8,
            fontfamily="sans-serif", zorder=1)

# ══════════════════════════════════════════════════════════════════════
# LEGEND
# ══════════════════════════════════════════════════════════════════════
leg_x = -8.2
leg_y = 4.8
leg_w = 4.5

ax.add_patch(FancyBboxPatch(
    (leg_x-0.2, leg_y-4.7), leg_w+0.4, 5.0,
    boxstyle="round,pad=0,rounding_size=0.18",
    facecolor="white", edgecolor="#B0BEC5", linewidth=1.4, zorder=6, alpha=0.96))

ax.text(leg_x+leg_w/2, leg_y, "Legend", ha="center", va="center",
        fontsize=11, fontweight="bold", color="#263238", zorder=7)

items = [
    ("action",   "Action Node (rounded rectangle)"),
    ("decision", "Decision / Merge Node (diamond)"),
    ("bar",      "Fork / Join Synchronisation Bar"),
    ("initial",  "Initial Node"),
    ("final",    "Final Node (bullseye)"),
    ("guard",    "Guard Condition"),
    ("error",    "Error Path Node"),
]

ly = leg_y - 0.55
for tp, lb in items:
    ix = leg_x + 0.2
    if tp == "action":
        ax.add_patch(FancyBboxPatch((ix, ly-0.16), 0.8, 0.32,
            boxstyle="round,pad=0,rounding_size=0.08",
            facecolor=GREEN_FILL, edgecolor=GREEN_BORDER, lw=1.3, zorder=7))
    elif tp == "decision":
        s2 = 0.16
        vv = [(ix+0.4,ly+s2),(ix+0.4+s2*1.3,ly),(ix+0.4,ly-s2),(ix+0.4-s2*1.3,ly),(ix+0.4,ly+s2)]
        cc = [MPath.MOVETO]+[MPath.LINETO]*3+[MPath.CLOSEPOLY]
        ax.add_patch(mpatches.PathPatch(MPath(vv,cc),
            fc=DIAMOND_FILL, ec=DIAMOND_BORDER, lw=1.3, zorder=7))
    elif tp == "bar":
        ax.add_patch(FancyBboxPatch((ix, ly-0.04), 0.8, 0.08,
            boxstyle="round,pad=0,rounding_size=0.03",
            facecolor=BAR_COLOR, edgecolor=BAR_COLOR, lw=1, zorder=7))
    elif tp == "initial":
        ax.add_patch(plt.Circle((ix+0.4, ly), 0.12, fc=NODE_BLACK,
                                ec=NODE_BLACK, lw=1.5, zorder=7))
    elif tp == "final":
        ax.add_patch(plt.Circle((ix+0.4, ly), 0.14, fc="white",
                                ec=NODE_BLACK, lw=2, zorder=7))
        ax.add_patch(plt.Circle((ix+0.4, ly), 0.08, fc=NODE_BLACK,
                                ec=NODE_BLACK, lw=1, zorder=8))
    elif tp == "guard":
        ax.text(ix+0.4, ly, "[guard]", ha="center", va="center", fontsize=7.5,
                fontstyle="italic", color=GUARD_COLOR, zorder=7)
    elif tp == "error":
        ax.add_patch(FancyBboxPatch((ix, ly-0.16), 0.8, 0.32,
            boxstyle="round,pad=0,rounding_size=0.08",
            facecolor=ERR_FILL, edgecolor=ERR_BORDER, lw=1.3, zorder=7))
    ax.text(ix+1.1, ly, lb, va="center", fontsize=8.5,
            fontfamily="sans-serif", color="#263238", zorder=7)
    ly -= 0.6

# ── Border ─────────────────────────────────────────────────────────────
ax.add_patch(FancyBboxPatch((-8.8, -1.2), 17.6, 28.9,
    boxstyle="round,pad=0,rounding_size=0.22",
    facecolor="none", edgecolor="#90A4AE", linewidth=2.5, zorder=0))

# ── Save ───────────────────────────────────────────────────────────────
out = "/Users/krrish/StreamRAG/diagram_exports/6_ActivityDiagram.png"
fig.savefig(out, dpi=DPI, bbox_inches="tight", facecolor=fig.get_facecolor(),
            pad_inches=0.3)
plt.close(fig)
print(f"Saved to {out}")
