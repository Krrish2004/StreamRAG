#!/usr/bin/env python3
"""Generate comprehensive benchmark reports from existing results.

Reads results from a benchmark run directory and produces:
- 6 publication-quality PNG charts
- Enhanced markdown report with embedded charts
- Interactive HTML dashboard
- Historical trend analysis (if multiple runs exist)

Usage:
    # Generate from latest results
    python3 benchmarks/generate_report.py

    # Generate from specific results directory
    python3 benchmarks/generate_report.py --results-dir benchmarks/results/20260216_090137

    # Include historical trends from all runs
    python3 benchmarks/generate_report.py --historical

    # Custom output directory
    python3 benchmarks/generate_report.py --output-dir benchmarks/output
"""

import argparse
import os
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from analysis.stats import load_results, pair_results, compute_summary
from analysis.historical import discover_runs, load_historical_data
from visualization.charts import generate_all_charts
from visualization.markdown_report import generate_markdown_report
from visualization.html_dashboard import generate_html_dashboard

# ANSI colors
BOLD = "\033[1m"
GREEN = "\033[0;32m"
CYAN = "\033[0;36m"
NC = "\033[0m"


def find_latest_results(results_base: str) -> str:
    """Find the latest results directory."""
    latest_link = os.path.join(results_base, "latest")
    if os.path.islink(latest_link):
        return os.path.realpath(latest_link)

    runs = discover_runs(results_base)
    if runs:
        return runs[-1]

    raise FileNotFoundError(f"No results found in {results_base}")


def main():
    parser = argparse.ArgumentParser(
        description="Generate comprehensive benchmark reports with visualizations"
    )
    parser.add_argument(
        "--results-dir",
        help="Path to a specific results directory. Default: latest run."
    )
    parser.add_argument(
        "--output-dir",
        help="Output directory for generated reports. Default: alongside results."
    )
    parser.add_argument(
        "--historical", action="store_true",
        help="Include historical trend analysis from all runs"
    )
    parser.add_argument(
        "--project-dir", default="",
        help="Project directory label for the report"
    )
    args = parser.parse_args()

    # Resolve results directory
    results_base = os.path.join(SCRIPT_DIR, "results")
    if args.results_dir:
        results_dir = os.path.abspath(args.results_dir)
    else:
        results_dir = find_latest_results(results_base)

    if not os.path.isdir(results_dir):
        print(f"Error: results directory not found: {results_dir}")
        sys.exit(1)

    # Resolve output directory
    output_dir = args.output_dir or results_dir
    charts_dir = os.path.join(output_dir, "charts")
    os.makedirs(charts_dir, exist_ok=True)

    # Resolve project dir from config
    project_dir = args.project_dir
    if not project_dir:
        config_file = os.path.join(results_dir, "config.json")
        if os.path.isfile(config_file):
            import json
            with open(config_file) as f:
                project_dir = json.load(f).get("project_dir", "Unknown")

    print(f"\n{BOLD}{'=' * 70}{NC}")
    print(f"{BOLD}  StreamRAG Report Generator{NC}")
    print(f"{'=' * 70}")
    print(f"  Results:  {CYAN}{results_dir}{NC}")
    print(f"  Output:   {CYAN}{output_dir}{NC}")
    print(f"  Project:  {CYAN}{project_dir}{NC}")
    print(f"  Charts:   {CYAN}{charts_dir}{NC}")
    print(f"{'=' * 70}\n")

    start = time.perf_counter()

    # Load data
    print("  Loading results...", end="", flush=True)
    results = load_results(results_dir)
    if not results:
        print(f" ERROR: No results found in {results_dir}")
        sys.exit(1)
    pairs = pair_results(results)
    summary = compute_summary(pairs)
    print(f" {GREEN}{len(results)} results, {len(pairs)} test pairs{NC}")

    # Historical data
    historical = None
    if args.historical:
        print("  Loading historical data...", end="", flush=True)
        historical = load_historical_data(results_base)
        print(f" {GREEN}{len(historical)} runs found{NC}")

    # Generate charts
    print("  Generating charts...", end="", flush=True)
    chart_paths = generate_all_charts(pairs, summary, charts_dir, historical)
    print(f" {GREEN}{len(chart_paths)} charts generated{NC}")

    # Generate markdown report
    print("  Generating markdown report...", end="", flush=True)
    report_path = os.path.join(output_dir, "BENCHMARK_REPORT.md")
    generate_markdown_report(
        pairs, summary, chart_paths, project_dir, results_dir,
        historical_snapshots=historical,
        output_path=report_path,
    )
    print(f" {GREEN}done{NC}")

    # Also write to the benchmarks root for easy access
    root_report = os.path.join(SCRIPT_DIR, "BENCHMARK_REPORT.md")
    generate_markdown_report(
        pairs, summary, chart_paths, project_dir, results_dir,
        historical_snapshots=historical,
        output_path=root_report,
    )

    # Generate HTML dashboard
    print("  Generating HTML dashboard...", end="", flush=True)
    dashboard_path = os.path.join(output_dir, "dashboard.html")
    generate_html_dashboard(pairs, summary, project_dir, dashboard_path)
    print(f" {GREEN}done{NC}")

    elapsed = time.perf_counter() - start

    print(f"\n{BOLD}{'=' * 70}{NC}")
    print(f"  {GREEN}Report generation complete in {elapsed:.1f}s{NC}")
    print(f"  Report:     {report_path}")
    print(f"  Dashboard:  {dashboard_path}")
    print(f"  Charts:     {charts_dir}/")
    print(f"  Root copy:  {root_report}")
    print(f"{BOLD}{'=' * 70}{NC}\n")


if __name__ == "__main__":
    main()
