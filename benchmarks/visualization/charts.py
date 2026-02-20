"""Chart generators for StreamRAG benchmark reports.

Generates 6 publication-quality matplotlib charts:
1. Performance comparison (grouped horizontal bar)
2. Accuracy by category (grouped bar)
3. Token usage breakdown (stacked bar)
4. Cost analysis (horizontal bar)
5. Historical trends (multi-line)
6. Radar summary (spider chart)
"""

import math
import os
from typing import Dict, List, Optional

import matplotlib
matplotlib.use("Agg")  # Non-interactive backend
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
from matplotlib.patches import FancyBboxPatch

# -- Color Scheme ------------------------------------------------------------

COLORS = {
    "with": "#2563EB",       # Blue - StreamRAG
    "without": "#6B7280",    # Gray - Baseline
    "improvement": "#10B981", # Green - Better
    "regression": "#EF4444",  # Red - Worse
    "neutral": "#F59E0B",     # Amber - Same
    "bg": "#FAFAFA",          # Light background
    "grid": "#E5E7EB",        # Grid lines
    "text": "#111827",        # Dark text
    "text_light": "#6B7280",  # Light text
    "accent": "#8B5CF6",      # Purple accent
    "input_tok": "#3B82F6",   # Blue - input tokens
    "output_tok": "#F97316",  # Orange - output tokens
    "cache_read": "#10B981",  # Green - cache read
    "cache_write": "#8B5CF6", # Purple - cache write
}

CATEGORY_COLORS = {
    "Dependency Analysis": "#3B82F6",
    "Impact Analysis": "#F97316",
    "Architecture Tracing": "#8B5CF6",
    "Cross-Module Understanding": "#10B981",
}

# Import from analysis
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from analysis.stats import (
    BenchmarkSummary, PairedResult, TestResult,
    compute_category_summaries, compute_summary,
)
from analysis.historical import RunSnapshot


def _setup_style():
    """Apply consistent style to all charts."""
    plt.rcParams.update({
        "figure.facecolor": COLORS["bg"],
        "axes.facecolor": "#FFFFFF",
        "axes.edgecolor": COLORS["grid"],
        "axes.labelcolor": COLORS["text"],
        "axes.grid": True,
        "grid.color": COLORS["grid"],
        "grid.alpha": 0.5,
        "grid.linewidth": 0.5,
        "xtick.color": COLORS["text_light"],
        "ytick.color": COLORS["text_light"],
        "text.color": COLORS["text"],
        "font.family": "sans-serif",
        "font.size": 11,
        "axes.titlesize": 14,
        "axes.titleweight": "bold",
        "figure.titlesize": 16,
        "figure.titleweight": "bold",
        "legend.framealpha": 0.9,
        "legend.edgecolor": COLORS["grid"],
    })


def _short_id(test_id: str) -> str:
    """Shorten test ID for chart labels."""
    parts = test_id.split("_", 1)
    if len(parts) == 2:
        return parts[1].replace("_", " ").title()
    return test_id


# -- Chart 1: Performance Comparison ----------------------------------------

def chart_performance_comparison(
    pairs: List[PairedResult],
    output_path: str,
) -> str:
    """Grouped horizontal bar chart: wall time for each test, WITH vs WITHOUT."""
    _setup_style()

    labels = [_short_id(p.test_id) for p in pairs]
    times_without = [p.without.wall_time_s if p.without else 0 for p in pairs]
    times_with = [p.with_sr.wall_time_s if p.with_sr else 0 for p in pairs]

    y = np.arange(len(labels))
    bar_height = 0.35

    fig, ax = plt.subplots(figsize=(12, max(6, len(labels) * 0.9)))

    bars_without = ax.barh(y + bar_height / 2, times_without, bar_height,
                           label="Without StreamRAG", color=COLORS["without"],
                           edgecolor="white", linewidth=0.5)
    bars_with = ax.barh(y - bar_height / 2, times_with, bar_height,
                        label="With StreamRAG", color=COLORS["with"],
                        edgecolor="white", linewidth=0.5)

    # Add time labels on bars
    for bar, val in zip(bars_without, times_without):
        if val > 0:
            ax.text(val + 1, bar.get_y() + bar.get_height() / 2,
                    f"{val:.1f}s", va="center", fontsize=9, color=COLORS["text_light"])
    for bar, val in zip(bars_with, times_with):
        if val > 0:
            ax.text(val + 1, bar.get_y() + bar.get_height() / 2,
                    f"{val:.1f}s", va="center", fontsize=9, color=COLORS["with"])

    ax.set_yticks(y)
    ax.set_yticklabels(labels)
    ax.set_xlabel("Wall Time (seconds)")
    ax.set_title("Performance Comparison: Wall Time per Test")
    ax.legend(loc="lower right")
    ax.invert_yaxis()

    plt.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return output_path


# -- Chart 2: Accuracy by Category ------------------------------------------

def chart_accuracy_by_category(
    pairs: List[PairedResult],
    output_path: str,
) -> str:
    """Grouped bar chart: average accuracy per category."""
    _setup_style()

    cat_summaries = compute_category_summaries(pairs)
    categories = list(cat_summaries.keys())
    acc_without = [cat_summaries[c].avg_accuracy_without * 100 for c in categories]
    acc_with = [cat_summaries[c].avg_accuracy_with * 100 for c in categories]

    x = np.arange(len(categories))
    bar_width = 0.35

    fig, ax = plt.subplots(figsize=(12, 6))

    bars_wo = ax.bar(x - bar_width / 2, acc_without, bar_width,
                     label="Without StreamRAG", color=COLORS["without"],
                     edgecolor="white", linewidth=0.5)
    bars_wi = ax.bar(x + bar_width / 2, acc_with, bar_width,
                     label="With StreamRAG", color=COLORS["with"],
                     edgecolor="white", linewidth=0.5)

    # Add percentage labels
    for bar, val in zip(bars_wo, acc_without):
        ax.text(bar.get_x() + bar.get_width() / 2, val + 1,
                f"{val:.0f}%", ha="center", va="bottom", fontsize=10,
                fontweight="bold", color=COLORS["without"])
    for bar, val in zip(bars_wi, acc_with):
        ax.text(bar.get_x() + bar.get_width() / 2, val + 1,
                f"{val:.0f}%", ha="center", va="bottom", fontsize=10,
                fontweight="bold", color=COLORS["with"])

    ax.set_xticks(x)
    ax.set_xticklabels(categories, fontsize=10)
    ax.set_ylabel("Accuracy (%)")
    ax.set_ylim(0, 115)
    ax.set_title("Accuracy by Category")
    ax.legend()

    plt.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return output_path


# -- Chart 3: Token Usage Breakdown ------------------------------------------

def chart_token_breakdown(
    pairs: List[PairedResult],
    output_path: str,
) -> str:
    """Stacked bar chart: token breakdown per test (input, output, cache read, cache write)."""
    _setup_style()

    labels = []
    input_wo, output_wo, cache_r_wo, cache_w_wo = [], [], [], []
    input_wi, output_wi, cache_r_wi, cache_w_wi = [], [], [], []

    for p in pairs:
        labels.append(_short_id(p.test_id))
        if p.without:
            input_wo.append(p.without.input_tokens / 1000)
            output_wo.append(p.without.output_tokens / 1000)
            cache_r_wo.append(p.without.cache_read_tokens / 1000)
            cache_w_wo.append(p.without.cache_creation_tokens / 1000)
        else:
            input_wo.append(0); output_wo.append(0)
            cache_r_wo.append(0); cache_w_wo.append(0)
        if p.with_sr:
            input_wi.append(p.with_sr.input_tokens / 1000)
            output_wi.append(p.with_sr.output_tokens / 1000)
            cache_r_wi.append(p.with_sr.cache_read_tokens / 1000)
            cache_w_wi.append(p.with_sr.cache_creation_tokens / 1000)
        else:
            input_wi.append(0); output_wi.append(0)
            cache_r_wi.append(0); cache_w_wi.append(0)

    x = np.arange(len(labels))
    bar_width = 0.35

    fig, ax = plt.subplots(figsize=(14, 7))

    # Without StreamRAG (left bars)
    b1 = ax.bar(x - bar_width / 2, input_wo, bar_width,
                label="Input", color=COLORS["input_tok"], alpha=0.6)
    b2 = ax.bar(x - bar_width / 2, output_wo, bar_width, bottom=input_wo,
                label="Output", color=COLORS["output_tok"], alpha=0.6)
    bottom2_wo = [i + o for i, o in zip(input_wo, output_wo)]
    b3 = ax.bar(x - bar_width / 2, cache_r_wo, bar_width, bottom=bottom2_wo,
                label="Cache Read", color=COLORS["cache_read"], alpha=0.6)
    bottom3_wo = [b + c for b, c in zip(bottom2_wo, cache_r_wo)]
    b4 = ax.bar(x - bar_width / 2, cache_w_wo, bar_width, bottom=bottom3_wo,
                label="Cache Write", color=COLORS["cache_write"], alpha=0.6)

    # With StreamRAG (right bars)
    ax.bar(x + bar_width / 2, input_wi, bar_width,
           color=COLORS["input_tok"], edgecolor=COLORS["with"], linewidth=1.5)
    ax.bar(x + bar_width / 2, output_wi, bar_width, bottom=input_wi,
           color=COLORS["output_tok"], edgecolor=COLORS["with"], linewidth=1.5)
    bottom2_wi = [i + o for i, o in zip(input_wi, output_wi)]
    ax.bar(x + bar_width / 2, cache_r_wi, bar_width, bottom=bottom2_wi,
           color=COLORS["cache_read"], edgecolor=COLORS["with"], linewidth=1.5)
    bottom3_wi = [b + c for b, c in zip(bottom2_wi, cache_r_wi)]
    ax.bar(x + bar_width / 2, cache_w_wi, bar_width, bottom=bottom3_wi,
           color=COLORS["cache_write"], edgecolor=COLORS["with"], linewidth=1.5)

    # Add "W/O" and "WITH" labels
    ax.text(-0.6, ax.get_ylim()[1] * 0.95, "Left = Without  |  Right = With StreamRAG",
            fontsize=9, color=COLORS["text_light"], style="italic")

    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=30, ha="right", fontsize=9)
    ax.set_ylabel("Tokens (thousands)")
    ax.set_title("Token Usage Breakdown per Test")
    ax.legend(loc="upper right", ncol=4)

    plt.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return output_path


# -- Chart 4: Cost Analysis -------------------------------------------------

def chart_cost_analysis(
    pairs: List[PairedResult],
    summary: BenchmarkSummary,
    output_path: str,
) -> str:
    """Horizontal bar chart: cost per test for WITH vs WITHOUT."""
    _setup_style()

    labels = [_short_id(p.test_id) for p in pairs]
    cost_without = [p.without.cost_usd if p.without else 0 for p in pairs]
    cost_with = [p.with_sr.cost_usd if p.with_sr else 0 for p in pairs]

    y = np.arange(len(labels))
    bar_height = 0.35

    fig, ax = plt.subplots(figsize=(12, max(6, len(labels) * 0.9)))

    bars_wo = ax.barh(y + bar_height / 2, cost_without, bar_height,
                      label="Without StreamRAG", color=COLORS["without"],
                      edgecolor="white", linewidth=0.5)
    bars_wi = ax.barh(y - bar_height / 2, cost_with, bar_height,
                      label="With StreamRAG", color=COLORS["with"],
                      edgecolor="white", linewidth=0.5)

    # Add cost labels
    for bar, val in zip(bars_wo, cost_without):
        if val > 0:
            ax.text(val + 0.01, bar.get_y() + bar.get_height() / 2,
                    f"${val:.4f}", va="center", fontsize=9, color=COLORS["text_light"])
    for bar, val in zip(bars_wi, cost_with):
        if val > 0:
            ax.text(val + 0.01, bar.get_y() + bar.get_height() / 2,
                    f"${val:.4f}", va="center", fontsize=9, color=COLORS["with"])

    ax.set_yticks(y)
    ax.set_yticklabels(labels)
    ax.set_xlabel("Cost (USD)")
    ax.set_title("Cost Analysis per Test")
    ax.legend(loc="lower right")
    ax.invert_yaxis()

    # Total cost annotation
    savings_pct = summary.cost_saved_pct
    savings_label = f"saved {abs(savings_pct):.1f}%" if savings_pct > 0 else f"increased {abs(savings_pct):.1f}%"
    ax.annotate(
        f"Total: ${summary.total_cost_without:.2f} → ${summary.total_cost_with:.2f} ({savings_label})",
        xy=(0.98, 0.02), xycoords="axes fraction", ha="right", va="bottom",
        fontsize=10, fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.4", facecolor=COLORS["bg"], edgecolor=COLORS["grid"]),
    )

    plt.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return output_path


# -- Chart 5: Historical Trends ---------------------------------------------

def chart_historical_trends(
    snapshots: List[RunSnapshot],
    output_path: str,
) -> str:
    """Multi-line chart showing metric trends across runs."""
    _setup_style()

    if len(snapshots) < 2:
        # Need at least 2 data points for a trend
        fig, ax = plt.subplots(figsize=(12, 6))
        ax.text(0.5, 0.5, "Insufficient historical data\n(need 2+ runs)",
                ha="center", va="center", fontsize=14, color=COLORS["text_light"],
                transform=ax.transAxes)
        ax.set_title("Historical Trends")
        fig.savefig(output_path, dpi=150, bbox_inches="tight")
        plt.close(fig)
        return output_path

    timestamps = [s.timestamp for s in snapshots]
    # Shorten timestamp labels
    labels = []
    for t in timestamps:
        if len(t) >= 13:
            labels.append(f"{t[:4]}-{t[4:6]}-{t[6:8]} {t[9:11]}:{t[11:13]}")
        else:
            labels.append(t)

    acc_with = [s.avg_accuracy_with * 100 for s in snapshots]
    acc_without = [s.avg_accuracy_without * 100 for s in snapshots]
    cost_with = [s.total_cost_with for s in snapshots]
    cost_without = [s.total_cost_without for s in snapshots]

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 10), sharex=True)

    # Top: Accuracy trends
    x = np.arange(len(labels))
    ax1.plot(x, acc_with, "o-", color=COLORS["with"], linewidth=2,
             markersize=8, label="With StreamRAG", zorder=5)
    ax1.plot(x, acc_without, "s--", color=COLORS["without"], linewidth=2,
             markersize=8, label="Without StreamRAG", zorder=5)
    ax1.fill_between(x, acc_without, acc_with, alpha=0.1,
                     color=COLORS["with"], where=[w >= wo for w, wo in zip(acc_with, acc_without)])
    ax1.set_ylabel("Accuracy (%)")
    ax1.set_ylim(0, 105)
    ax1.set_title("Accuracy Trend Across Runs")
    ax1.legend()

    # Bottom: Cost trends
    ax2.plot(x, cost_with, "o-", color=COLORS["with"], linewidth=2,
             markersize=8, label="With StreamRAG", zorder=5)
    ax2.plot(x, cost_without, "s--", color=COLORS["without"], linewidth=2,
             markersize=8, label="Without StreamRAG", zorder=5)
    ax2.fill_between(x, cost_with, cost_without, alpha=0.1,
                     color=COLORS["improvement"],
                     where=[w <= wo for w, wo in zip(cost_with, cost_without)])
    ax2.set_ylabel("Total Cost (USD)")
    ax2.set_title("Cost Trend Across Runs")
    ax2.legend()

    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, rotation=45, ha="right", fontsize=9)

    plt.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return output_path


# -- Chart 6: Radar Summary -------------------------------------------------

def chart_radar_summary(
    summary: BenchmarkSummary,
    output_path: str,
) -> str:
    """Radar/spider chart comparing 5 dimensions: Accuracy, Speed, Token Efficiency, Cost Efficiency, Turn Efficiency."""
    _setup_style()

    categories = ["Accuracy", "Speed", "Token\nEfficiency", "Cost\nEfficiency", "Turn\nEfficiency"]
    n = len(categories)

    # Normalize to 0-1 scale where 1 = best
    # For accuracy: raw value (already 0-1)
    acc_wo = summary.avg_accuracy_without
    acc_wi = summary.avg_accuracy_with

    # For speed: lower is better, normalize relative to max
    max_time = max(summary.total_time_without, summary.total_time_with, 1)
    speed_wo = 1 - (summary.total_time_without / max_time)
    speed_wi = 1 - (summary.total_time_with / max_time)

    # For token efficiency: lower is better
    max_tok = max(summary.total_tokens_without, summary.total_tokens_with, 1)
    tok_wo = 1 - (summary.total_tokens_without / max_tok)
    tok_wi = 1 - (summary.total_tokens_with / max_tok)

    # For cost efficiency: lower is better
    max_cost = max(summary.total_cost_without, summary.total_cost_with, 0.01)
    cost_wo = 1 - (summary.total_cost_without / max_cost)
    cost_wi = 1 - (summary.total_cost_with / max_cost)

    # For turn efficiency: lower is better
    max_turns = max(summary.total_turns_without, summary.total_turns_with, 1)
    turns_wo = 1 - (summary.total_turns_without / max_turns)
    turns_wi = 1 - (summary.total_turns_with / max_turns)

    # Shift values so minimum is 0.3 (visible on radar)
    def shift(v):
        return 0.3 + v * 0.7

    values_wo = [shift(acc_wo), shift(speed_wo), shift(tok_wo), shift(cost_wo), shift(turns_wo)]
    values_wi = [shift(acc_wi), shift(speed_wi), shift(tok_wi), shift(cost_wi), shift(turns_wi)]

    # Close the radar polygon
    angles = [i / n * 2 * math.pi for i in range(n)]
    angles += angles[:1]
    values_wo += values_wo[:1]
    values_wi += values_wi[:1]

    fig, ax = plt.subplots(figsize=(8, 8), subplot_kw=dict(polar=True))

    ax.fill(angles, values_wo, alpha=0.15, color=COLORS["without"])
    ax.plot(angles, values_wo, "o-", color=COLORS["without"], linewidth=2,
            markersize=6, label="Without StreamRAG")

    ax.fill(angles, values_wi, alpha=0.15, color=COLORS["with"])
    ax.plot(angles, values_wi, "o-", color=COLORS["with"], linewidth=2,
            markersize=6, label="With StreamRAG")

    ax.set_xticks(angles[:-1])
    ax.set_xticklabels(categories, fontsize=11, fontweight="bold")
    ax.set_ylim(0, 1.1)
    ax.set_yticklabels([])
    ax.set_title("StreamRAG Performance Summary", pad=20, fontsize=14, fontweight="bold")
    ax.legend(loc="upper right", bbox_to_anchor=(1.3, 1.1))

    plt.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return output_path


# -- Generate All Charts -----------------------------------------------------

def generate_all_charts(
    pairs: List[PairedResult],
    summary: BenchmarkSummary,
    charts_dir: str,
    historical_snapshots: Optional[List[RunSnapshot]] = None,
) -> Dict[str, str]:
    """Generate all 6 charts, return dict of name → file path."""
    os.makedirs(charts_dir, exist_ok=True)

    paths = {}

    paths["performance_comparison"] = chart_performance_comparison(
        pairs, os.path.join(charts_dir, "performance_comparison.png"))

    paths["accuracy_by_category"] = chart_accuracy_by_category(
        pairs, os.path.join(charts_dir, "accuracy_by_category.png"))

    paths["token_breakdown"] = chart_token_breakdown(
        pairs, os.path.join(charts_dir, "token_usage_breakdown.png"))

    paths["cost_analysis"] = chart_cost_analysis(
        pairs, summary, os.path.join(charts_dir, "cost_analysis.png"))

    if historical_snapshots:
        paths["historical_trends"] = chart_historical_trends(
            historical_snapshots, os.path.join(charts_dir, "historical_trends.png"))

    paths["radar_summary"] = chart_radar_summary(
        summary, os.path.join(charts_dir, "radar_summary.png"))

    return paths
