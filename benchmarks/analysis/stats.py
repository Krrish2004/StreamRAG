"""Statistical analysis helpers for benchmark results."""

import json
import math
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class TestResult:
    """Parsed result for a single test run."""
    test_id: str
    mode: str  # "with_streamrag" or "without_streamrag"
    wall_time_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    total_tokens: int = 0
    num_turns: int = 0
    cost_usd: float = 0.0
    accuracy_score: float = 0.0
    files_referenced: int = 0
    response_length: int = 0
    run_index: int = 0
    mentions_found: List[str] = field(default_factory=list)
    mentions_missed: List[str] = field(default_factory=list)
    error: str = ""


@dataclass
class PairedResult:
    """A test case with both WITH and WITHOUT results."""
    test_id: str
    category: str
    without: Optional[TestResult] = None
    with_sr: Optional[TestResult] = None

    @property
    def time_delta(self) -> float:
        if self.without and self.with_sr:
            return self.with_sr.wall_time_s - self.without.wall_time_s
        return 0.0

    @property
    def token_delta(self) -> int:
        if self.without and self.with_sr:
            return self.with_sr.total_tokens - self.without.total_tokens
        return 0

    @property
    def accuracy_delta(self) -> float:
        if self.without and self.with_sr:
            return self.with_sr.accuracy_score - self.without.accuracy_score
        return 0.0

    @property
    def cost_delta(self) -> float:
        if self.without and self.with_sr:
            return self.with_sr.cost_usd - self.without.cost_usd
        return 0.0

    @property
    def turns_delta(self) -> int:
        if self.without and self.with_sr:
            return self.with_sr.num_turns - self.without.num_turns
        return 0


@dataclass
class BenchmarkSummary:
    """Aggregated summary across all tests."""
    total_time_without: float = 0.0
    total_time_with: float = 0.0
    total_tokens_without: int = 0
    total_tokens_with: int = 0
    total_cost_without: float = 0.0
    total_cost_with: float = 0.0
    total_turns_without: int = 0
    total_turns_with: int = 0
    avg_accuracy_without: float = 0.0
    avg_accuracy_with: float = 0.0
    test_count: int = 0
    tests_at_100_without: int = 0
    tests_at_100_with: int = 0

    @property
    def time_saved_pct(self) -> float:
        if self.total_time_without == 0:
            return 0.0
        return (self.total_time_without - self.total_time_with) / self.total_time_without * 100

    @property
    def token_saved_pct(self) -> float:
        if self.total_tokens_without == 0:
            return 0.0
        return (self.total_tokens_without - self.total_tokens_with) / self.total_tokens_without * 100

    @property
    def cost_saved_pct(self) -> float:
        if self.total_cost_without == 0:
            return 0.0
        return (self.total_cost_without - self.total_cost_with) / self.total_cost_without * 100

    @property
    def accuracy_delta_pp(self) -> float:
        return (self.avg_accuracy_with - self.avg_accuracy_without) * 100


# Test ID to category mapping (defaults for built-in Incredible-API tests)
TEST_CATEGORIES = {
    "01_dependency_callers": "Dependency Analysis",
    "02_dependency_chain": "Dependency Analysis",
    "03_refactor_impact": "Impact Analysis",
    "04_models_dict_impact": "Impact Analysis",
    "05_chat_completion_trace": "Architecture Tracing",
    "06_integration_registry_trace": "Architecture Tracing",
    "07_auth_credit_relationship": "Cross-Module Understanding",
    "08_llm_providers": "Cross-Module Understanding",
    # Incredible-Voice tests
    "01_state_machine_deps": "Dependency Analysis",
    "02_context_manager_chain": "Dependency Analysis",
    "03_llm_refactor_impact": "Impact Analysis",
    "04_action_queue_impact": "Impact Analysis",
    "05_voice_pipeline_trace": "Architecture Tracing",
    "06_context_stack_trace": "Architecture Tracing",
    "07_tauri_frontend_bridge": "Cross-Module Understanding",
    "08_auth_persistence": "Cross-Module Understanding",
}


def infer_category(test_id: str) -> str:
    """Infer category from test ID if not in mapping."""
    if test_id in TEST_CATEGORIES:
        return TEST_CATEGORIES[test_id]
    # Heuristic: infer from common keywords in test ID
    lower = test_id.lower()
    if "dep" in lower or "chain" in lower or "caller" in lower:
        return "Dependency Analysis"
    if "impact" in lower or "refactor" in lower or "affect" in lower:
        return "Impact Analysis"
    if "trace" in lower or "pipeline" in lower or "flow" in lower:
        return "Architecture Tracing"
    return "Cross-Module Understanding"


def std_dev(values: List[float]) -> float:
    """Population standard deviation."""
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(variance)


def load_results(results_dir: str) -> List[TestResult]:
    """Load results from a results directory's results.json."""
    results_file = os.path.join(results_dir, "results.json")
    if not os.path.isfile(results_file):
        return []

    with open(results_file) as f:
        data = json.load(f)

    results = []
    for item in data:
        results.append(TestResult(
            test_id=item.get("test_id", ""),
            mode=item.get("mode", ""),
            wall_time_s=item.get("wall_time_s", 0.0),
            input_tokens=item.get("input_tokens", 0),
            output_tokens=item.get("output_tokens", 0),
            cache_read_tokens=item.get("cache_read_tokens", 0),
            cache_creation_tokens=item.get("cache_creation_tokens", 0),
            total_tokens=item.get("total_tokens", 0),
            num_turns=item.get("num_turns", 0),
            cost_usd=item.get("cost_usd", 0.0),
            accuracy_score=item.get("accuracy_score", 0.0),
            files_referenced=item.get("files_referenced", 0),
            response_length=item.get("response_length", 0),
            run_index=item.get("run_index", 0),
            mentions_found=item.get("mentions_found", []),
            mentions_missed=item.get("mentions_missed", []),
            error=item.get("error", ""),
        ))
    return results


def pair_results(results: List[TestResult], category_map: Optional[Dict[str, str]] = None) -> List[PairedResult]:
    """Pair WITH and WITHOUT results for each test."""
    grouped: Dict[str, Dict[str, TestResult]] = {}
    for r in results:
        grouped.setdefault(r.test_id, {})[r.mode] = r

    pairs = []
    for test_id in sorted(grouped.keys()):
        modes = grouped[test_id]
        pair = PairedResult(
            test_id=test_id,
            category=(category_map or {}).get(test_id, infer_category(test_id)),
            without=modes.get("without_streamrag"),
            with_sr=modes.get("with_streamrag"),
        )
        pairs.append(pair)
    return pairs


def compute_summary(pairs: List[PairedResult]) -> BenchmarkSummary:
    """Compute aggregated summary from paired results."""
    summary = BenchmarkSummary()
    count = 0

    for p in pairs:
        if not p.without or not p.with_sr:
            continue
        count += 1
        summary.total_time_without += p.without.wall_time_s
        summary.total_time_with += p.with_sr.wall_time_s
        summary.total_tokens_without += p.without.total_tokens
        summary.total_tokens_with += p.with_sr.total_tokens
        summary.total_cost_without += p.without.cost_usd
        summary.total_cost_with += p.with_sr.cost_usd
        summary.total_turns_without += p.without.num_turns
        summary.total_turns_with += p.with_sr.num_turns
        summary.avg_accuracy_without += p.without.accuracy_score
        summary.avg_accuracy_with += p.with_sr.accuracy_score
        if p.without.accuracy_score >= 1.0:
            summary.tests_at_100_without += 1
        if p.with_sr.accuracy_score >= 1.0:
            summary.tests_at_100_with += 1

    summary.test_count = count
    if count > 0:
        summary.avg_accuracy_without /= count
        summary.avg_accuracy_with /= count

    return summary


def compute_category_summaries(pairs: List[PairedResult]) -> Dict[str, BenchmarkSummary]:
    """Compute per-category summaries."""
    by_category: Dict[str, List[PairedResult]] = {}
    for p in pairs:
        by_category.setdefault(p.category, []).append(p)

    return {cat: compute_summary(cat_pairs) for cat, cat_pairs in by_category.items()}
