#!/usr/bin/env python3
"""
Generate a production-grade UML Use Case Diagram for the StreamRAG Code Graph Engine.
Uses matplotlib for rendering. Output: PNG at 150 DPI, 24x18 inches.
"""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch
import math

# ─── Configuration ───────────────────────────────────────────────────────────
FIG_W, FIG_H = 24, 18
DPI = 150
BG_COLOR = "#FAFCFF"
BOUNDARY_COLOR = "#2C3E50"
ELLIPSE_FACE = "#D6EAF8"
ELLIPSE_EDGE = "#2980B9"
ACTOR_COLOR = "#2C3E50"
ASSOC_COLOR = "#546E7A"
INCLUDE_COLOR = "#7B1FA2"
EXTEND_COLOR = "#E65100"
TITLE_COLOR = "#1A252F"

OUTPUT_PATH = "/Users/krrish/StreamRAG/diagram_exports/2_UseCase.png"


# ─── Helper: draw stick figure ──────────────────────────────────────────────
def draw_stick_figure(ax, cx, cy, label, scale=1.0):
    """Draw a UML stick figure actor at (cx, cy) with label below."""
    s = scale
    head_r = 0.14 * s
    body_len = 0.42 * s
    arm_span = 0.22 * s
    arm_y_off = 0.12 * s
    leg_span = 0.18 * s
    leg_len = 0.32 * s

    head_cy = cy + body_len + head_r
    # Head
    head = plt.Circle((cx, head_cy), head_r, fill=False,
                       edgecolor=ACTOR_COLOR, linewidth=2.0, zorder=10)
    ax.add_patch(head)
    # Body
    ax.plot([cx, cx], [head_cy - head_r, cy],
            color=ACTOR_COLOR, linewidth=2.0, zorder=10)
    # Arms
    arm_y = cy + body_len * 0.55
    ax.plot([cx - arm_span, cx + arm_span], [arm_y, arm_y],
            color=ACTOR_COLOR, linewidth=2.0, zorder=10)
    # Legs
    ax.plot([cx, cx - leg_span], [cy, cy - leg_len],
            color=ACTOR_COLOR, linewidth=2.0, zorder=10)
    ax.plot([cx, cx + leg_span], [cy, cy - leg_len],
            color=ACTOR_COLOR, linewidth=2.0, zorder=10)
    # Label
    ax.text(cx, cy - leg_len - 0.12 * s, label, ha="center", va="top",
            fontsize=10, fontweight="bold", color=ACTOR_COLOR, zorder=10,
            fontfamily="sans-serif")


# ─── Helper: draw use case ellipse ──────────────────────────────────────────
def draw_usecase(ax, cx, cy, text, w=2.6, h=0.55):
    """Draw a UML use case ellipse with centered text."""
    ellipse = mpatches.Ellipse((cx, cy), w, h, facecolor=ELLIPSE_FACE,
                                edgecolor=ELLIPSE_EDGE, linewidth=1.6, zorder=5)
    ax.add_patch(ellipse)
    fontsize = 8.2
    if len(text) <= 18:
        fontsize = 8.8
    elif len(text) > 28:
        fontsize = 7.6
    ax.text(cx, cy, text, ha="center", va="center", fontsize=fontsize,
            fontweight="medium", color="#1B2631", zorder=6, fontfamily="sans-serif")
    return (cx, cy, w, h)


# ─── Helper: compute ellipse edge point ─────────────────────────────────────
def ellipse_edge(cx, cy, w, h, angle_deg):
    """Return point on ellipse perimeter at given angle (degrees)."""
    rad = math.radians(angle_deg)
    a, b = w / 2, h / 2
    x = cx + a * math.cos(rad)
    y = cy + b * math.sin(rad)
    return x, y


def point_toward(cx, cy, w, h, tx, ty):
    """Get the point on ellipse (cx,cy,w,h) closest to target (tx,ty)."""
    angle = math.atan2(ty - cy, tx - cx)
    a, b = w / 2, h / 2
    # Parametric ellipse point
    denom = math.sqrt((b * math.cos(angle))**2 + (a * math.sin(angle))**2)
    if denom == 0:
        return cx, cy
    r = (a * b) / denom
    return cx + r * math.cos(angle), cy + r * math.sin(angle)


# ─── Helper: draw association line ───────────────────────────────────────────
def draw_association(ax, ax1, ay1, uc_data, side="left"):
    """Solid line from actor point to use case ellipse edge."""
    cx, cy, w, h = uc_data
    # Get point on ellipse toward actor
    ex, ey = point_toward(cx, cy, w, h, ax1, ay1)
    ax.plot([ax1, ex], [ay1, ey], color=ASSOC_COLOR, linewidth=1.0,
            solid_capstyle="round", zorder=3, alpha=0.6)


# ─── Helper: draw dashed dependency arrow ────────────────────────────────────
def draw_dependency(ax, uc1, uc2, label, color, label_offset=(0, 0)):
    """Dashed arrow from uc1 to uc2 with stereotype label."""
    cx1, cy1, w1, h1 = uc1
    cx2, cy2, w2, h2 = uc2
    # Edge points
    ex1, ey1 = point_toward(cx1, cy1, w1, h1, cx2, cy2)
    ex2, ey2 = point_toward(cx2, cy2, w2, h2, cx1, cy1)

    ax.annotate("",
                xy=(ex2, ey2), xytext=(ex1, ey1),
                arrowprops=dict(arrowstyle="-|>", color=color, linewidth=1.6,
                                linestyle=(0, (6, 4)), shrinkA=2, shrinkB=2),
                zorder=7)
    mx = (ex1 + ex2) / 2 + label_offset[0]
    my = (ey1 + ey2) / 2 + label_offset[1]
    ax.text(mx, my, label, ha="center", va="center", fontsize=7.5,
            fontstyle="italic", color=color, fontweight="bold", zorder=8,
            fontfamily="sans-serif",
            bbox=dict(boxstyle="round,pad=0.18", facecolor="white",
                      edgecolor=color, alpha=0.95, linewidth=0.9))


# ─── Main diagram ───────────────────────────────────────────────────────────
fig, ax = plt.subplots(1, 1, figsize=(FIG_W, FIG_H), dpi=DPI)
fig.patch.set_facecolor(BG_COLOR)
ax.set_facecolor(BG_COLOR)
ax.set_xlim(0, 24)
ax.set_ylim(0, 18)
ax.set_aspect("equal")
ax.axis("off")

# ─── Title ───────────────────────────────────────────────────────────────────
ax.text(12, 17.5, "Use Case Diagram \u2014 StreamRAG Code Graph Engine",
        ha="center", va="center", fontsize=20, fontweight="bold",
        color=TITLE_COLOR, fontfamily="sans-serif", zorder=20)
ax.plot([2.5, 21.5], [17.18, 17.18], color=BOUNDARY_COLOR, linewidth=1.0, alpha=0.35)

# ─── System boundary rectangle ───────────────────────────────────────────────
bnd_x, bnd_y = 5.3, 1.0
bnd_w, bnd_h = 13.4, 15.6
rect = FancyBboxPatch((bnd_x, bnd_y), bnd_w, bnd_h,
                        boxstyle="round,pad=0.35", facecolor="#F4F8FC",
                        edgecolor=BOUNDARY_COLOR, linewidth=2.5, linestyle="-",
                        zorder=1, alpha=0.80)
ax.add_patch(rect)
ax.text(bnd_x + bnd_w / 2, bnd_y + bnd_h - 0.28,
        "StreamRAG Code Graph Engine", ha="center", va="center",
        fontsize=13, fontweight="bold", color=BOUNDARY_COLOR,
        fontfamily="sans-serif", zorder=2,
        bbox=dict(boxstyle="round,pad=0.3", facecolor="white",
                  edgecolor=BOUNDARY_COLOR, linewidth=1.2, alpha=0.92))

# ═══════════════════════════════════════════════════════════════════════════════
# USE CASES
# Layout: 3 main columns for the top 14 use cases, bottom rows for processing/session
# ═══════════════════════════════════════════════════════════════════════════════
uc = {}

# Vertical spacing for main columns
top_y = 15.3
row_gap = 0.92

# --- Column 1: x=7.5 (Navigation/Query) ---
col1_x = 7.5
uc["Find Symbol"]              = draw_usecase(ax, col1_x, top_y,               "Find Symbol")
uc["Get Callers"]              = draw_usecase(ax, col1_x, top_y - row_gap,     "Get Callers")
uc["Get Callees"]              = draw_usecase(ax, col1_x, top_y - 2*row_gap,   "Get Callees")
uc["Get File Dependencies"]    = draw_usecase(ax, col1_x, top_y - 3*row_gap,   "Get File Dependencies", w=2.8)
uc["Get Reverse Dependencies"] = draw_usecase(ax, col1_x, top_y - 4*row_gap,   "Get Reverse Dependencies", w=3.0)

# --- Column 2: x=11.0 (Analysis) ---
col2_x = 11.0
uc["Analyze Impact"]             = draw_usecase(ax, col2_x, top_y,               "Analyze Impact")
uc["Find Dependency Path"]       = draw_usecase(ax, col2_x, top_y - row_gap,     "Find Dependency Path", w=2.8)
uc["Find Dead Code"]             = draw_usecase(ax, col2_x, top_y - 2*row_gap,   "Find Dead Code")
uc["Find Circular Dependencies"] = draw_usecase(ax, col2_x, top_y - 3*row_gap,   "Find Circular Dependencies", w=3.0)
uc["Get File Structure"]         = draw_usecase(ax, col2_x, top_y - 4*row_gap,   "Get File Structure")

# --- Column 3: x=14.8 (High-level / Output) ---
col3_x = 14.8
uc["Get Architecture Overview"]  = draw_usecase(ax, col3_x, top_y,               "Get Architecture Overview", w=3.0)
uc["Scope Task"]                 = draw_usecase(ax, col3_x, top_y - row_gap,     "Scope Task")
uc["Ask Graph"]                  = draw_usecase(ax, col3_x, top_y - 2*row_gap,   "Ask Graph")
uc["Visualize Dependencies"]     = draw_usecase(ax, col3_x, top_y - 3*row_gap,   "Visualize Dependencies", w=3.0)

# --- Bottom area: Processing row ---
proc_y = 9.2
uc["Process File Change"]   = draw_usecase(ax, 8.8, proc_y,     "Process File Change", w=2.7)
uc["Extract AST Entities"]  = draw_usecase(ax, 13.8, proc_y,    "Extract AST Entities", w=2.8)

# --- Session row ---
sess_y1 = 7.6
sess_y2 = 6.2
sess_y3 = 4.8
uc["Inject Context"]        = draw_usecase(ax, 8.8,  sess_y1,   "Inject Context")
uc["Manage Session"]         = draw_usecase(ax, 12.5, sess_y2,   "Manage Session")
uc["Track Session Changes"]  = draw_usecase(ax, 8.8,  sess_y3,   "Track Session Changes", w=2.8)

# ═══════════════════════════════════════════════════════════════════════════════
# ACTORS
# ═══════════════════════════════════════════════════════════════════════════════

# Left-side
dev_pos = (1.8, 14.0)   # Developer
cc_pos = (1.8, 8.5)     # Claude Code

draw_stick_figure(ax, dev_pos[0], dev_pos[1], "Developer", scale=0.95)
draw_stick_figure(ax, cc_pos[0], cc_pos[1], "Claude Code", scale=0.95)

# Right-side
fs_pos = (22.2, 12.5)   # File System
np_pos = (22.2, 7.0)    # Native Parser Daemons

draw_stick_figure(ax, fs_pos[0], fs_pos[1], "File System", scale=0.95)
draw_stick_figure(ax, np_pos[0], np_pos[1], "Native Parser\nDaemons", scale=0.95)

# ═══════════════════════════════════════════════════════════════════════════════
# ASSOCIATIONS (solid lines)
# ═══════════════════════════════════════════════════════════════════════════════

# Developer associations
dev_anchor = (dev_pos[0] + 0.3, dev_pos[1] + 0.15)
for name in ["Find Dead Code", "Find Circular Dependencies",
             "Visualize Dependencies", "Ask Graph"]:
    draw_association(ax, dev_anchor[0], dev_anchor[1], uc[name])

# Claude Code associations
cc_anchor = (cc_pos[0] + 0.3, cc_pos[1] + 0.15)
claude_use_cases = [
    "Find Symbol", "Get Callers", "Get Callees",
    "Get File Dependencies", "Get Reverse Dependencies",
    "Analyze Impact", "Find Dependency Path",
    "Get File Structure", "Get Architecture Overview",
    "Scope Task", "Ask Graph",
    "Process File Change", "Inject Context",
    "Manage Session", "Track Session Changes"
]
for name in claude_use_cases:
    draw_association(ax, cc_anchor[0], cc_anchor[1], uc[name])

# File System association
fs_anchor = (fs_pos[0] - 0.3, fs_pos[1] + 0.15)
draw_association(ax, fs_anchor[0], fs_anchor[1], uc["Process File Change"])

# Native Parser Daemons association
np_anchor = (np_pos[0] - 0.3, np_pos[1] + 0.15)
draw_association(ax, np_anchor[0], np_anchor[1], uc["Extract AST Entities"])

# ═══════════════════════════════════════════════════════════════════════════════
# INCLUDE RELATIONSHIPS (dashed arrows with <<include>>)
# ═══════════════════════════════════════════════════════════════════════════════

draw_dependency(ax, uc["Process File Change"], uc["Extract AST Entities"],
                "\u00ABinclude\u00BB", INCLUDE_COLOR, label_offset=(0, 0.35))

draw_dependency(ax, uc["Analyze Impact"], uc["Get Reverse Dependencies"],
                "\u00ABinclude\u00BB", INCLUDE_COLOR, label_offset=(0.15, 0.3))

draw_dependency(ax, uc["Scope Task"], uc["Get File Structure"],
                "\u00ABinclude\u00BB", INCLUDE_COLOR, label_offset=(0.15, 0.3))

draw_dependency(ax, uc["Ask Graph"], uc["Find Symbol"],
                "\u00ABinclude\u00BB", INCLUDE_COLOR, label_offset=(0.0, 0.32))

# ═══════════════════════════════════════════════════════════════════════════════
# EXTEND RELATIONSHIPS (dashed arrows with <<extend>>)
# ═══════════════════════════════════════════════════════════════════════════════

draw_dependency(ax, uc["Inject Context"], uc["Process File Change"],
                "\u00ABextend\u00BB", EXTEND_COLOR, label_offset=(0.6, 0.0))

draw_dependency(ax, uc["Visualize Dependencies"], uc["Get File Dependencies"],
                "\u00ABextend\u00BB", EXTEND_COLOR, label_offset=(0.0, 0.3))

# ═══════════════════════════════════════════════════════════════════════════════
# USE CASE NUMBER BADGES
# ═══════════════════════════════════════════════════════════════════════════════
uc_numbers = [
    ("Find Symbol", "1"), ("Get Callers", "2"), ("Get Callees", "3"),
    ("Get File Dependencies", "4"), ("Get Reverse Dependencies", "5"),
    ("Analyze Impact", "6"), ("Find Dependency Path", "7"),
    ("Find Dead Code", "8"), ("Find Circular Dependencies", "9"),
    ("Get File Structure", "10"), ("Get Architecture Overview", "11"),
    ("Scope Task", "12"), ("Ask Graph", "13"), ("Visualize Dependencies", "14"),
    ("Process File Change", "15"), ("Extract AST Entities", "16"),
    ("Inject Context", "17"), ("Manage Session", "18"),
    ("Track Session Changes", "19")
]
for uc_name, num in uc_numbers:
    cx, cy, w, h = uc[uc_name]
    bx = cx + w / 2 - 0.15
    by = cy + h / 2 - 0.02
    ax.text(bx, by, num, ha="center", va="center", fontsize=6,
            fontweight="bold", color="white", zorder=12,
            fontfamily="sans-serif",
            bbox=dict(boxstyle="circle,pad=0.15", facecolor="#2471A3",
                      edgecolor="#1A5276", linewidth=0.7))

# ═══════════════════════════════════════════════════════════════════════════════
# LEGEND
# ═══════════════════════════════════════════════════════════════════════════════
leg_x, leg_y = 17.0, 1.2
leg_w, leg_h = 4.5, 3.6
leg_rect = FancyBboxPatch((leg_x, leg_y), leg_w, leg_h,
                            boxstyle="round,pad=0.2", facecolor="white",
                            edgecolor="#7F8C8D", linewidth=1.2, zorder=15, alpha=0.95)
ax.add_patch(leg_rect)
ax.text(leg_x + leg_w / 2, leg_y + leg_h - 0.25, "Legend",
        ha="center", va="center", fontsize=11, fontweight="bold",
        color=BOUNDARY_COLOR, zorder=16, fontfamily="sans-serif")

ly = leg_y + leg_h - 0.7

# Actor
draw_stick_figure(ax, leg_x + 0.55, ly - 0.1, "", scale=0.45)
ax.text(leg_x + 1.3, ly + 0.05, "Actor", fontsize=9, va="center",
        color=ACTOR_COLOR, zorder=16, fontfamily="sans-serif")

# Use Case
ly -= 0.65
mini_uc = mpatches.Ellipse((leg_x + 0.7, ly), 1.0, 0.32,
                            facecolor=ELLIPSE_FACE, edgecolor=ELLIPSE_EDGE,
                            linewidth=1.2, zorder=16)
ax.add_patch(mini_uc)
ax.text(leg_x + 1.55, ly, "Use Case", fontsize=9, va="center",
        color=ACTOR_COLOR, zorder=16, fontfamily="sans-serif")

# Association
ly -= 0.55
ax.plot([leg_x + 0.2, leg_x + 1.15], [ly, ly],
        color=ASSOC_COLOR, linewidth=1.5, zorder=16)
ax.text(leg_x + 1.55, ly, "Association", fontsize=9, va="center",
        color=ACTOR_COLOR, zorder=16, fontfamily="sans-serif")

# Include
ly -= 0.5
ax.annotate("", xy=(leg_x + 1.15, ly), xytext=(leg_x + 0.2, ly),
            arrowprops=dict(arrowstyle="-|>", color=INCLUDE_COLOR,
                            linewidth=1.4, linestyle=(0, (5, 3))),
            zorder=16)
ax.text(leg_x + 1.55, ly, "\u00ABinclude\u00BB relationship", fontsize=8.5,
        va="center", color=INCLUDE_COLOR, fontweight="bold", zorder=16,
        fontfamily="sans-serif")

# Extend
ly -= 0.5
ax.annotate("", xy=(leg_x + 1.15, ly), xytext=(leg_x + 0.2, ly),
            arrowprops=dict(arrowstyle="-|>", color=EXTEND_COLOR,
                            linewidth=1.4, linestyle=(0, (5, 3))),
            zorder=16)
ax.text(leg_x + 1.55, ly, "\u00ABextend\u00BB relationship", fontsize=8.5,
        va="center", color=EXTEND_COLOR, fontweight="bold", zorder=16,
        fontfamily="sans-serif")

# System boundary
ly -= 0.55
mini_rect = FancyBboxPatch((leg_x + 0.15, ly - 0.13), 0.95, 0.26,
                            boxstyle="round,pad=0.05", facecolor="#F4F8FC",
                            edgecolor=BOUNDARY_COLOR, linewidth=1.4, zorder=16)
ax.add_patch(mini_rect)
ax.text(leg_x + 1.55, ly, "System boundary", fontsize=9, va="center",
        color=ACTOR_COLOR, zorder=16, fontfamily="sans-serif")

# ─── Footer ──────────────────────────────────────────────────────────────────
ax.text(12, 0.35, "StreamRAG \u2014 Real-Time Incremental Code Graph Engine for Claude Code",
        ha="center", va="center", fontsize=9, color="#95A5A6",
        fontstyle="italic", fontfamily="sans-serif", zorder=2)

# ─── Save ─────────────────────────────────────────────────────────────────────
plt.tight_layout(pad=0.5)
fig.savefig(OUTPUT_PATH, dpi=DPI, bbox_inches="tight", facecolor=fig.get_facecolor(),
            edgecolor="none", pad_inches=0.3)
plt.close(fig)
print(f"Diagram saved to {OUTPUT_PATH}")
print(f"Size: {FIG_W}x{FIG_H} inches at {DPI} DPI")
