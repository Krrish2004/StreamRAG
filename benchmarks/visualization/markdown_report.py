"""Enhanced markdown report generator with embedded charts.

Produces a comprehensive, publication-ready benchmark report with:
- Executive summary with radar chart
- Performance comparison with charts
- Per-category analysis
- Token usage breakdown
- Cost analysis
- Historical trends
- Individual test details
"""

import os
from datetime import datetime
from typing import Dict, List, Optional

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from analysis.stats import (
    BenchmarkSummary, PairedResult, compute_category_summaries,
)
from analysis.historical import RunSnapshot


def _delta_str(val: float, fmt: str = "+.1f", suffix: str = "") -> str:
    """Format a delta value with + or - prefix."""
    return f"{val:{fmt}}{suffix}"


def _pct_str(val: float) -> str:
    """Format a percentage delta."""
    if val > 0:
        return f"+{val:.1f}%"
    elif val < 0:
        return f"{val:.1f}%"
    return "0%"


def _improvement_badge(delta: float, lower_is_better: bool = False) -> str:
    """Return a text badge indicating improvement or regression."""
    if lower_is_better:
        delta = -delta
    if delta > 0.01:
        return "improved"
    elif delta < -0.01:
        return "regressed"
    return "same"


def generate_markdown_report(
    pairs: List[PairedResult],
    summary: BenchmarkSummary,
    chart_paths: Dict[str, str],
    project_dir: str,
    results_dir: str,
    historical_snapshots: Optional[List[RunSnapshot]] = None,
    output_path: Optional[str] = None,
) -> str:
    """Generate the full markdown report with embedded charts."""
    lines = []
    now = datetime.now()

    # Make chart paths relative to the report file location
    report_dir = os.path.dirname(output_path) if output_path else results_dir
    def rel_chart(name: str) -> str:
        if name in chart_paths:
            return os.path.relpath(chart_paths[name], report_dir)
        return ""

    # ===== HEADER =====
    lines.append("# StreamRAG Benchmark Report")
    lines.append("")
    lines.append(f"**Date:** {now.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"**Project:** `{project_dir}`")
    lines.append(f"**Tests:** {summary.test_count}")
    lines.append(f"**Results:** `{results_dir}`")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== EXECUTIVE SUMMARY =====
    lines.append("## Executive Summary")
    lines.append("")

    if "radar_summary" in chart_paths:
        lines.append(f"![Radar Summary]({rel_chart('radar_summary')})")
        lines.append("")

    # Key metrics table
    lines.append("| Metric | Without StreamRAG | With StreamRAG | Delta |")
    lines.append("|--------|:-:|:-:|:-:|")

    lines.append(
        f"| **Accuracy** | {summary.avg_accuracy_without:.0%} | "
        f"{summary.avg_accuracy_with:.0%} | "
        f"**{_delta_str(summary.accuracy_delta_pp, '+.1f', 'pp')}** |"
    )
    lines.append(
        f"| **Total Time** | {summary.total_time_without:.1f}s | "
        f"{summary.total_time_with:.1f}s | "
        f"**{_pct_str(summary.time_saved_pct)} {'faster' if summary.time_saved_pct > 0 else 'slower'}** |"
    )
    lines.append(
        f"| **Total Tokens** | {summary.total_tokens_without:,} | "
        f"{summary.total_tokens_with:,} | "
        f"**{_pct_str(summary.token_saved_pct)} {'fewer' if summary.token_saved_pct > 0 else 'more'}** |"
    )
    lines.append(
        f"| **Total Turns** | {summary.total_turns_without} | "
        f"{summary.total_turns_with} | "
        f"**{summary.total_turns_without - summary.total_turns_with:+d}** |"
    )
    lines.append(
        f"| **Total Cost** | ${summary.total_cost_without:.2f} | "
        f"${summary.total_cost_with:.2f} | "
        f"**{_pct_str(summary.cost_saved_pct)} {'saved' if summary.cost_saved_pct > 0 else 'more'}** |"
    )
    lines.append(
        f"| **Tests at 100%** | {summary.tests_at_100_without}/{summary.test_count} | "
        f"{summary.tests_at_100_with}/{summary.test_count} | "
        f"**{summary.tests_at_100_with - summary.tests_at_100_without:+d}** |"
    )
    lines.append("")

    # Key findings
    lines.append("### Key Findings")
    lines.append("")
    if summary.accuracy_delta_pp > 0:
        lines.append(f"- StreamRAG **improved accuracy by {summary.accuracy_delta_pp:.1f}pp** "
                     f"({summary.avg_accuracy_without:.0%} → {summary.avg_accuracy_with:.0%})")
    elif summary.accuracy_delta_pp < 0:
        lines.append(f"- StreamRAG decreased accuracy by {abs(summary.accuracy_delta_pp):.1f}pp")
    else:
        lines.append("- Accuracy was identical with and without StreamRAG")

    if summary.time_saved_pct > 0:
        time_saved = summary.total_time_without - summary.total_time_with
        lines.append(f"- **{time_saved:.0f}s faster** total ({summary.time_saved_pct:.1f}% reduction)")
    elif summary.time_saved_pct < 0:
        time_added = summary.total_time_with - summary.total_time_without
        lines.append(f"- {time_added:.0f}s slower total ({abs(summary.time_saved_pct):.1f}% increase)")

    if summary.cost_saved_pct > 0:
        cost_saved = summary.total_cost_without - summary.total_cost_with
        lines.append(f"- **${cost_saved:.2f} cheaper** ({summary.cost_saved_pct:.1f}% cost reduction)")
    elif summary.cost_saved_pct < 0:
        lines.append(f"- ${abs(summary.total_cost_with - summary.total_cost_without):.2f} more expensive")

    if summary.tests_at_100_with > summary.tests_at_100_without:
        lines.append(f"- **{summary.tests_at_100_with}/{summary.test_count} tests at 100% accuracy** "
                     f"(vs {summary.tests_at_100_without}/{summary.test_count} without)")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== PERFORMANCE COMPARISON =====
    lines.append("## Performance Comparison")
    lines.append("")

    if "performance_comparison" in chart_paths:
        lines.append(f"![Performance Comparison]({rel_chart('performance_comparison')})")
        lines.append("")

    # Per-test results table
    lines.append("| # | Test | Time (w/o) | Time (w/) | Tokens (w/o) | Tokens (w/) | "
                 "Accuracy (w/o) | Accuracy (w/) | Cost (w/o) | Cost (w/) |")
    lines.append("|---|------|--:|--:|--:|--:|:-:|:-:|--:|--:|")

    for i, p in enumerate(pairs):
        wo = p.without
        wi = p.with_sr
        if not wo or not wi:
            continue
        lines.append(
            f"| {i+1} | {p.test_id} | "
            f"{wo.wall_time_s:.1f}s | {wi.wall_time_s:.1f}s | "
            f"{wo.total_tokens:,} | {wi.total_tokens:,} | "
            f"{wo.accuracy_score:.0%} | {wi.accuracy_score:.0%} | "
            f"${wo.cost_usd:.4f} | ${wi.cost_usd:.4f} |"
        )

    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== ACCURACY BY CATEGORY =====
    lines.append("## Accuracy by Category")
    lines.append("")

    if "accuracy_by_category" in chart_paths:
        lines.append(f"![Accuracy by Category]({rel_chart('accuracy_by_category')})")
        lines.append("")

    cat_summaries = compute_category_summaries(pairs)
    for cat, cs in cat_summaries.items():
        acc_delta = (cs.avg_accuracy_with - cs.avg_accuracy_without) * 100
        lines.append(f"### {cat}")
        lines.append(f"- **Accuracy:** {cs.avg_accuracy_without:.0%} (without) → "
                     f"{cs.avg_accuracy_with:.0%} (with) ({acc_delta:+.0f}pp)")
        time_wo = cs.total_time_without / max(cs.test_count, 1)
        time_wi = cs.total_time_with / max(cs.test_count, 1)
        lines.append(f"- **Avg Time:** {time_wo:.1f}s (without) → {time_wi:.1f}s (with)")
        tok_wo = cs.total_tokens_without / max(cs.test_count, 1)
        tok_wi = cs.total_tokens_with / max(cs.test_count, 1)
        lines.append(f"- **Avg Tokens:** {tok_wo:,.0f} (without) → {tok_wi:,.0f} (with)")
        lines.append("")

    lines.append("---")
    lines.append("")

    # ===== TOKEN USAGE =====
    lines.append("## Token Usage Breakdown")
    lines.append("")

    if "token_breakdown" in chart_paths:
        lines.append(f"![Token Usage Breakdown]({rel_chart('token_breakdown')})")
        lines.append("")

    lines.append("| Test | Input (w/o) | Input (w/) | Output (w/o) | Output (w/) | "
                 "Cache Read (w/o) | Cache Read (w/) |")
    lines.append("|------|--:|--:|--:|--:|--:|--:|")

    for p in pairs:
        wo = p.without
        wi = p.with_sr
        if not wo or not wi:
            continue
        lines.append(
            f"| {p.test_id} | {wo.input_tokens:,} | {wi.input_tokens:,} | "
            f"{wo.output_tokens:,} | {wi.output_tokens:,} | "
            f"{wo.cache_read_tokens:,} | {wi.cache_read_tokens:,} |"
        )
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== COST ANALYSIS =====
    lines.append("## Cost Analysis")
    lines.append("")

    if "cost_analysis" in chart_paths:
        lines.append(f"![Cost Analysis]({rel_chart('cost_analysis')})")
        lines.append("")

    lines.append(f"**Total cost without StreamRAG:** ${summary.total_cost_without:.2f}")
    lines.append(f"**Total cost with StreamRAG:** ${summary.total_cost_with:.2f}")
    savings = summary.total_cost_without - summary.total_cost_with
    if savings > 0:
        lines.append(f"**Savings:** ${savings:.2f} ({summary.cost_saved_pct:.1f}%)")
    elif savings < 0:
        lines.append(f"**Additional cost:** ${abs(savings):.2f} ({abs(summary.cost_saved_pct):.1f}%)")
    else:
        lines.append("**Cost difference:** None")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== HISTORICAL TRENDS =====
    if historical_snapshots and len(historical_snapshots) >= 2:
        lines.append("## Historical Trends")
        lines.append("")

        if "historical_trends" in chart_paths:
            lines.append(f"![Historical Trends]({rel_chart('historical_trends')})")
            lines.append("")

        lines.append(f"Showing data from **{len(historical_snapshots)} benchmark runs**.")
        lines.append("")

        latest = historical_snapshots[-1]
        first = historical_snapshots[0]
        acc_trend = latest.avg_accuracy_with - first.avg_accuracy_with
        cost_trend = latest.total_cost_with - first.total_cost_with

        lines.append(f"- **Accuracy trend (with SR):** {first.avg_accuracy_with:.0%} → "
                     f"{latest.avg_accuracy_with:.0%} ({acc_trend*100:+.0f}pp)")
        lines.append(f"- **Cost trend (with SR):** ${first.total_cost_with:.2f} → "
                     f"${latest.total_cost_with:.2f} ({cost_trend:+.2f})")
        lines.append("")
        lines.append("---")
        lines.append("")

    # ===== INDIVIDUAL TEST DETAILS =====
    lines.append("## Individual Test Details")
    lines.append("")

    for i, p in enumerate(pairs):
        wo = p.without
        wi = p.with_sr
        if not wo or not wi:
            continue

        lines.append(f"### {i+1}. {p.test_id} [{p.category}]")
        lines.append("")
        lines.append(f"| Metric | Without | With | Delta |")
        lines.append(f"|--------|--:|--:|--:|")
        lines.append(f"| Accuracy | {wo.accuracy_score:.0%} | {wi.accuracy_score:.0%} | "
                     f"{(wi.accuracy_score - wo.accuracy_score)*100:+.0f}pp |")
        lines.append(f"| Time | {wo.wall_time_s:.1f}s | {wi.wall_time_s:.1f}s | "
                     f"{wi.wall_time_s - wo.wall_time_s:+.1f}s |")
        lines.append(f"| Tokens | {wo.total_tokens:,} | {wi.total_tokens:,} | "
                     f"{wi.total_tokens - wo.total_tokens:+,} |")
        lines.append(f"| Turns | {wo.num_turns} | {wi.num_turns} | "
                     f"{wi.num_turns - wo.num_turns:+d} |")
        lines.append(f"| Cost | ${wo.cost_usd:.4f} | ${wi.cost_usd:.4f} | "
                     f"${wi.cost_usd - wo.cost_usd:+.4f} |")
        lines.append("")

        if wi.mentions_found:
            lines.append(f"**Found:** {', '.join(wi.mentions_found)}")
        if wi.mentions_missed:
            lines.append(f"**Missed:** {', '.join(wi.mentions_missed)}")
        lines.append("")

    # ===== FOOTER =====
    lines.append("---")
    lines.append("")
    lines.append(f"*Report generated on {now.strftime('%Y-%m-%d %H:%M:%S')} by StreamRAG Benchmark Suite*")
    lines.append("")

    report = "\n".join(lines)

    if output_path:
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, "w") as f:
            f.write(report)

    return report
