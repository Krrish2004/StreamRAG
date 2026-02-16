# StreamRAG Comprehensive Benchmark Report

**Date**: 2026-02-16
**Branch**: v2
**Project Under Test**: Incredible-API

---

## Executive Summary

This report compares three configurations across 8 real-world code understanding tasks run through the Claude CLI:

| Configuration | Description |
|---|---|
| **Without StreamRAG** | Plain Claude Code, no plugin |
| **With StreamRAG v1** | StreamRAG v1 (main branch, run 2026-02-15) |
| **With StreamRAG v2** | StreamRAG v2 (current branch, run 2026-02-16) |

Plus a synthetic engine benchmark comparing StreamRAG's incremental graph engine vs a naive full-reparse baseline.

---

## 1. Real-World Benchmark Results (Claude CLI)

### Overall Comparison

| Metric | Without StreamRAG | StreamRAG v1 | StreamRAG v2 |
|--------|:-:|:-:|:-:|
| **Avg Accuracy** | **95%** | 72% | 88% |
| **Total Time** | 566.9s | 1489.5s | 649.4s |
| **Total Tokens** | 2,760,808 | 3,102,868 | **1,470,835** |
| **Total Turns** | 85 | 105 | **69** |
| **Total Cost** | **$3.46** | $3.93 | $4.00 |
| **Tests Passed (100%)** | **6/8** | 4/8 | 5/8 |

### Key Takeaways

**v2 vs v1 improvements:**
- Accuracy: **88% vs 72%** (+16pp improvement)
- Time: **649s vs 1490s** (2.3x faster)
- Tokens: **1.47M vs 3.10M** (53% fewer tokens)
- Turns: **69 vs 105** (34% fewer turns)
- Tests at 100%: **5/8 vs 4/8**

**v2 vs Without StreamRAG:**
- Tokens: **1.47M vs 2.76M** (46.7% reduction - huge savings)
- Turns: **69 vs 85** (19% fewer turns)
- Accuracy: 88% vs 95% (-7pp, slight tradeoff)
- Time: 649s vs 567s (14.5% slower due to plugin overhead)

### Per-Test Comparison

| # | Test | Without SR | v1 | v2 |
|---|------|:-:|:-:|:-:|
| 1 | dependency_callers | 100% | 0%* | **100%** |
| 2 | dependency_chain | 100% | 100% | **100%** |
| 3 | refactor_impact | 80% | 60% | 60% |
| 4 | models_dict_impact | 100% | 75% | 75% |
| 5 | chat_completion_trace | 83% | 83% | **83%** |
| 6 | integration_registry_trace | 100% | 100% | **100%** |
| 7 | auth_credit_relationship | 100% | 60% | **100%** |
| 8 | llm_providers | 100% | 100% | 83% |

*v1 test 01 timed out (600s)

### Per-Test Time Comparison (seconds)

| # | Test | Without SR | v1 | v2 |
|---|------|--:|--:|--:|
| 1 | dependency_callers | 21.3 | 600.0* | **24.8** |
| 2 | dependency_chain | 42.5 | 49.2 | 45.7 |
| 3 | refactor_impact | 32.9 | 43.6 | 40.1 |
| 4 | models_dict_impact | 66.0 | 53.3 | **37.9** |
| 5 | chat_completion_trace | 114.6 | 143.4 | **105.1** |
| 6 | integration_registry_trace | 136.1 | 446.6 | 229.3 |
| 7 | auth_credit_relationship | 86.6 | 93.2 | 100.1 |
| 8 | llm_providers | 67.0 | 60.2 | **66.6** |

### Per-Test Token Usage Comparison

| # | Test | Without SR | v1 | v2 |
|---|------|--:|--:|--:|
| 1 | dependency_callers | 88,361 | 0* | 119,240 |
| 2 | dependency_chain | 130,143 | 167,821 | 166,140 |
| 3 | refactor_impact | 90,166 | 91,571 | 154,512 |
| 4 | models_dict_impact | 59,863 | 91,527 | 108,876 |
| 5 | chat_completion_trace | 769,540 | 568,905 | **667,811** |
| 6 | integration_registry_trace | 1,465,572 | 1,875,165 | **64,653** |
| 7 | auth_credit_relationship | 66,226 | 64,882 | 68,332 |
| 8 | llm_providers | 90,937 | 242,997 | 121,271 |

### Per-Test Turns Comparison

| # | Test | Without SR | v1 | v2 |
|---|------|--:|--:|--:|
| 1 | dependency_callers | 3 | 0* | 4 |
| 2 | dependency_chain | 5 | 12 | 12 |
| 3 | refactor_impact | 6 | 6 | 10 |
| 4 | models_dict_impact | 2 | 7 | 7 |
| 5 | chat_completion_trace | 32 | 34 | **25** |
| 6 | integration_registry_trace | 28 | 27 | **2** |
| 7 | auth_credit_relationship | 4 | 3 | 4 |
| 8 | llm_providers | 5 | 16 | **5** |

---

## 2. Per-Category Analysis

### Dependency Analysis (Tests 1-2)
| Metric | Without SR | v1 | v2 |
|--------|:-:|:-:|:-:|
| Avg Accuracy | 100% | 50% | **100%** |
| Avg Time | 31.9s | 324.6s | **35.2s** |
| Avg Turns | 4.0 | 6.0 | 8.0 |

**Analysis**: v2 matches baseline accuracy (100%) while v1 had a critical timeout on test 01. v2 time is nearly identical to baseline.

### Impact Analysis (Tests 3-4)
| Metric | Without SR | v1 | v2 |
|--------|:-:|:-:|:-:|
| Avg Accuracy | **90%** | 68% | 68% |
| Avg Time | 49.4s | 48.4s | **39.0s** |
| Avg Turns | 4.0 | 6.5 | 8.5 |

**Analysis**: Both v1 and v2 miss the same expected mentions. v2 is fastest at 39s average. The accuracy gap is due to specific mentions like `chat_completion` and `llm/models.py` not being referenced explicitly.

### Architecture Tracing (Tests 5-6)
| Metric | Without SR | v1 | v2 |
|--------|:-:|:-:|:-:|
| Avg Accuracy | 92% | 92% | **92%** |
| Avg Time | 125.3s | 295.0s | 167.2s |
| Avg Tokens | 1,117,556 | 1,222,035 | **366,232** |
| Avg Turns | 30.0 | 30.5 | **13.5** |

**Analysis**: This is StreamRAG v2's strongest category. Equal accuracy to all others, but with **67% fewer tokens** and **55% fewer turns** than baseline. Test 06 (integration registry) is the standout: v2 answered in just 2 turns with 65K tokens vs 28 turns and 1.47M tokens without StreamRAG.

### Cross-Module Understanding (Tests 7-8)
| Metric | Without SR | v1 | v2 |
|--------|:-:|:-:|:-:|
| Avg Accuracy | **100%** | 80% | 92% |
| Avg Time | 76.8s | 76.7s | 83.3s |
| Avg Turns | 4.5 | 9.5 | **4.5** |

**Analysis**: v2 improved significantly over v1 (92% vs 80%), matching baseline turn count. Test 07 went from 60% (v1) to 100% (v2).

---

## 3. Synthetic Engine Benchmark

StreamRAG's internal graph engine vs a Naive full-reparse baseline (20 Python files, ~1,055 lines).

| Scenario | StreamRAG | Naive | Speedup | Ops Saved |
|----------|-----------|-------|---------|-----------|
| Cold Start (full project) | 44.18ms | 58.17ms | 1.3x | - |
| Single function body edit | 6.08ms | 3.45ms | 0.6x | 42 |
| Whitespace/comment change | **0.78ms** | 3.40ms | **4.4x** | 44 |
| Function rename | 1.52ms | 3.47ms | 2.3x | 43 |
| Add new file | 1.38ms | 3.78ms | 2.7x | 44 |
| Keystroke storm (50 edits) | 155.89ms | 189.36ms | 1.2x | 50 |
| **TOTAL** | **209.83ms** | **261.62ms** | **1.2x** | **223** |

### Engine Key Insights
- **Semantic Gate**: 0 ops for whitespace/comment changes vs 44 ops (naive). StreamRAG skips the entire rebuild.
- **Rename Detection**: Detected with 1 op. Naive loses all edges and rebuilds from scratch.
- **Keystroke Storm**: 100% of non-semantic edits correctly skipped.
- **Cross-file Dependencies**: 36 cross-file edges tracked, enabling precise impact analysis.

### What StreamRAG Provides (that Naive doesn't)
- Entity-level change tracking (function/class/variable granularity)
- Cross-file dependency graph with call edges
- Rename detection via structure hash matching
- Semantic gating (skip whitespace/comment-only changes)
- Affected file propagation via BFS on dependency index
- Incremental updates (only changed entities rebuilt)

---

## 4. Standout Results

### Best v2 Result: Integration Registry Trace (Test 06)

| Metric | Without SR | v1 | v2 |
|--------|--:|--:|--:|
| Accuracy | 100% | 100% | **100%** |
| Time | 136s | 447s | 229s |
| Tokens | 1,465,572 | 1,875,165 | **64,653** |
| Turns | 28 | 27 | **2** |

StreamRAG v2 answered this complex architecture question in **2 turns** with **96% fewer tokens** than baseline. The code graph provided the dependency information directly, eliminating 26 turns of file exploration.

### Biggest v2 Improvement vs v1: Dependency Callers (Test 01)

| Metric | v1 | v2 |
|--------|--:|--:|
| Accuracy | 0% (timeout) | **100%** |
| Time | 600s (timeout) | **24.75s** |

v1 completely failed this test (timed out after 600s). v2 answered correctly in 25 seconds.

### Best Cost Efficiency: Chat Completion Trace (Test 05)

| Metric | Without SR | v2 |
|--------|--:|--:|
| Tokens | 769,540 | 667,811 |
| Turns | 32 | **25** |
| Cost | $0.72 | **$0.63** |
| Accuracy | 83% | 83% |

Same accuracy, 13% fewer tokens, 22% fewer turns, 12% cheaper.

---

## 5. Summary & Conclusions

### v2 vs v1 Improvement Summary

| Metric | Improvement |
|--------|:-:|
| Accuracy | +16 percentage points (72% -> 88%) |
| Speed | 2.3x faster (1490s -> 649s) |
| Token Usage | 53% reduction (3.1M -> 1.5M) |
| Turns | 34% reduction (105 -> 69) |
| Tests at 100% | +1 (4/8 -> 5/8) |

### v2 vs No StreamRAG Tradeoffs

| Wins | Losses |
|------|--------|
| 47% fewer tokens | 7pp lower accuracy |
| 19% fewer turns | 14.5% slower (plugin overhead) |
| Massive savings on complex traces | Slightly higher cost (+$0.54) |
| 2-turn answers for graph queries | Some detail mentions missed |

### When StreamRAG v2 Excels
1. **Architecture tracing** - Questions about call chains and module interactions
2. **Integration/registry discovery** - Cross-file dependency mapping
3. **Complex multi-file analysis** - Where baseline needs 20-30+ turns of exploration

### When StreamRAG v2 Needs Improvement
1. **Impact analysis** - Misses some specific function/path mentions
2. **Plugin latency** - Adds overhead for simpler queries
3. **Cost** - Higher per-token costs from cache patterns with plugin

---

*Report generated from benchmark runs on 2026-02-15 (v1) and 2026-02-16 (v2) against the Incredible-API codebase.*
