"""Historical trend analysis across benchmark runs."""

import json
import os
from dataclasses import dataclass
from typing import Dict, List, Optional

from .stats import BenchmarkSummary, TestResult, compute_summary, load_results, pair_results


@dataclass
class RunSnapshot:
    """Summary of a single benchmark run."""
    timestamp: str
    results_dir: str
    project_dir: str = ""
    avg_accuracy_without: float = 0.0
    avg_accuracy_with: float = 0.0
    total_time_without: float = 0.0
    total_time_with: float = 0.0
    total_tokens_without: int = 0
    total_tokens_with: int = 0
    total_cost_without: float = 0.0
    total_cost_with: float = 0.0
    test_count: int = 0


def discover_runs(results_base_dir: str) -> List[str]:
    """Discover all timestamped run directories in results/."""
    if not os.path.isdir(results_base_dir):
        return []

    runs = []
    for entry in sorted(os.listdir(results_base_dir)):
        full_path = os.path.join(results_base_dir, entry)
        if os.path.isdir(full_path) and not os.path.islink(full_path):
            results_file = os.path.join(full_path, "results.json")
            if os.path.isfile(results_file):
                runs.append(full_path)
    return runs


def load_run_snapshot(run_dir: str) -> Optional[RunSnapshot]:
    """Load a summary snapshot from a run directory."""
    results = load_results(run_dir)
    if not results:
        return None

    pairs = pair_results(results)
    summary = compute_summary(pairs)
    timestamp = os.path.basename(run_dir)

    # Try loading config for project_dir
    project_dir = ""
    config_file = os.path.join(run_dir, "config.json")
    if os.path.isfile(config_file):
        with open(config_file) as f:
            config = json.load(f)
            project_dir = config.get("project_dir", "")

    return RunSnapshot(
        timestamp=timestamp,
        results_dir=run_dir,
        project_dir=project_dir,
        avg_accuracy_without=summary.avg_accuracy_without,
        avg_accuracy_with=summary.avg_accuracy_with,
        total_time_without=summary.total_time_without,
        total_time_with=summary.total_time_with,
        total_tokens_without=summary.total_tokens_without,
        total_tokens_with=summary.total_tokens_with,
        total_cost_without=summary.total_cost_without,
        total_cost_with=summary.total_cost_with,
        test_count=summary.test_count,
    )


def load_historical_data(results_base_dir: str) -> List[RunSnapshot]:
    """Load all historical run snapshots."""
    run_dirs = discover_runs(results_base_dir)
    snapshots = []
    for run_dir in run_dirs:
        snapshot = load_run_snapshot(run_dir)
        if snapshot:
            snapshots.append(snapshot)
    return snapshots
