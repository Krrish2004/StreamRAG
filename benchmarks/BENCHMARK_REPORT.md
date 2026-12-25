# StreamRAG Benchmark Report

> Made in February 2026 with an older version. Ten tasks, one run each: treat it as an anecdote. The current,
> reproducible measurements are in the [README](../README.md#benchmarks).

**Date:** 2026-02-22 22:41:24
**Project:** `/Users/krrish/Incredible/Incredible-Voice`
**Tests:** 10
**Results:** `/Users/krrish/StreamRAG/benchmarks/results/20260222_215206`

---

## Executive Summary

![Radar Summary](results/20260222_215206/charts/radar_summary.png)

| Metric | Without StreamRAG | With StreamRAG | Delta |
|--------|:-:|:-:|:-:|
| **Accuracy** | 68% | 77% | **+9.0pp** |
| **Total Time** | 1449.2s | 1504.5s | **-3.8% slower** |
| **Total Tokens** | 1,446,961 | 2,102,496 | **-45.3% more** |
| **Total Turns** | 43 | 67 | **-24** |
| **Total Cost** | $6.72 | $7.48 | **-11.3% more** |
| **Tests at 100%** | 3/10 | 4/10 | **+1** |

### Key Findings

- StreamRAG **improved accuracy by 9.0pp** (68% → 77%)
- 55s slower total (3.8% increase)
- $0.76 more expensive
- **4/10 tests at 100% accuracy** (vs 3/10 without)

---

## Performance Comparison

![Performance Comparison](results/20260222_215206/charts/performance_comparison.png)

| # | Test | Time (w/o) | Time (w/) | Tokens (w/o) | Tokens (w/) | Accuracy (w/o) | Accuracy (w/) | Cost (w/o) | Cost (w/) |
|---|------|--:|--:|--:|--:|:-:|:-:|--:|--:|
| 1 | 01_state_machine_deps | 48.0s | 52.0s | 89,080 | 186,796 | 60% | 60% | $0.3091 | $0.2941 |
| 2 | 02_context_manager_chain | 110.5s | 107.0s | 441,039 | 402,263 | 100% | 100% | $0.4447 | $0.4870 |
| 3 | 03_llm_refactor_impact | 151.4s | 101.5s | 91,545 | 291,710 | 40% | 80% | $0.8522 | $0.3307 |
| 4 | 04_action_queue_impact | 75.6s | 95.8s | 259,526 | 394,314 | 60% | 60% | $0.3901 | $0.4209 |
| 5 | 05_voice_pipeline_trace | 149.4s | 204.0s | 94,753 | 192,848 | 100% | 100% | $0.4414 | $0.5222 |
| 6 | 06_context_stack_trace | 245.9s | 315.5s | 96,574 | 103,538 | 100% | 100% | $1.3196 | $1.6952 |
| 7 | 07_tauri_frontend_bridge | 232.2s | 185.2s | 97,705 | 101,432 | 67% | 83% | $0.9405 | $1.4621 |
| 8 | 08_auth_persistence | 196.7s | 288.6s | 95,521 | 101,871 | 67% | 83% | $0.5019 | $1.5585 |
| 9 | 09_hot_spot_callers | 26.5s | 32.0s | 89,495 | 140,462 | 83% | 100% | $0.1734 | $0.2026 |
| 10 | 10_circular_deps | 212.9s | 122.9s | 91,723 | 187,262 | 0% | 0% | $1.3495 | $0.5071 |

---

## Accuracy by Category

![Accuracy by Category](results/20260222_215206/charts/accuracy_by_category.png)

### Dependency Analysis
- **Accuracy:** 61% (without) → 65% (with) (+4pp)
- **Avg Time:** 99.5s (without) → 78.5s (with)
- **Avg Tokens:** 177,834 (without) → 229,196 (with)

### Impact Analysis
- **Accuracy:** 50% (without) → 70% (with) (+20pp)
- **Avg Time:** 113.5s (without) → 98.6s (with)
- **Avg Tokens:** 175,536 (without) → 343,012 (with)

### Architecture Tracing
- **Accuracy:** 100% (without) → 100% (with) (+0pp)
- **Avg Time:** 197.7s (without) → 259.8s (with)
- **Avg Tokens:** 95,664 (without) → 148,193 (with)

### Cross-Module Understanding
- **Accuracy:** 67% (without) → 83% (with) (+17pp)
- **Avg Time:** 214.5s (without) → 236.9s (with)
- **Avg Tokens:** 96,613 (without) → 101,652 (with)

---

## Token Usage Breakdown

![Token Usage Breakdown](results/20260222_215206/charts/token_usage_breakdown.png)

| Test | Input (w/o) | Input (w/) | Output (w/o) | Output (w/) | Cache Read (w/o) | Cache Read (w/) |
|------|--:|--:|--:|--:|--:|--:|
| 01_state_machine_deps | 4 | 6 | 284 | 510 | 43,988 | 153,552 |
| 02_context_manager_chain | 13 | 9 | 2,922 | 2,705 | 412,872 | 361,364 |
| 03_llm_refactor_impact | 4 | 8 | 1,076 | 2,086 | 69,763 | 266,362 |
| 04_action_queue_impact | 9 | 10 | 2,061 | 2,145 | 222,386 | 362,401 |
| 05_voice_pipeline_trace | 4 | 6 | 2,239 | 1,863 | 69,763 | 167,182 |
| 06_context_stack_trace | 4 | 4 | 2,156 | 2,897 | 69,772 | 74,018 |
| 07_tauri_frontend_bridge | 4 | 4 | 2,137 | 2,666 | 69,763 | 60,370 |
| 08_auth_persistence | 4 | 4 | 2,204 | 2,048 | 69,762 | 74,008 |
| 09_hot_spot_callers | 4 | 5 | 811 | 901 | 69,771 | 120,374 |
| 10_circular_deps | 4 | 6 | 682 | 776 | 69,743 | 166,639 |

---

## Cost Analysis

![Cost Analysis](results/20260222_215206/charts/cost_analysis.png)

**Total cost without StreamRAG:** $6.72
**Total cost with StreamRAG:** $7.48
**Additional cost:** $0.76 (11.3%)

---

## Historical Trends

![Historical Trends](results/20260222_215206/charts/historical_trends.png)

Showing data from **13 benchmark runs**.

- **Accuracy trend (with SR):** 23% → 77% (+54pp)
- **Cost trend (with SR):** $0.34 → $7.48 (+7.14)

---

## Individual Test Details

### 1. 01_state_machine_deps [Dependency Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 60% | 60% | +0pp |
| Time | 48.0s | 52.0s | +3.9s |
| Tokens | 89,080 | 186,796 | +97,716 |
| Turns | 2 | 5 | +3 |
| Cost | $0.3091 | $0.2941 | $-0.0150 |

**Found:** App.tsx, useAppStateMachine, requestCommon
**Missed:** useActionQueue, MainApp

### 2. 02_context_manager_chain [Dependency Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 100% | 100% | +0pp |
| Time | 110.5s | 107.0s | -3.5s |
| Tokens | 441,039 | 402,263 | -38,776 |
| Turns | 17 | 15 | -2 |
| Cost | $0.4447 | $0.4870 | $+0.0423 |

**Found:** contextManager, messageBuilder, openrouter, fireworks, applySlopeDecay

### 3. 03_llm_refactor_impact [Impact Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 40% | 80% | +40pp |
| Time | 151.4s | 101.5s | -49.9s |
| Tokens | 91,545 | 291,710 | +200,165 |
| Turns | 2 | 15 | +13 |
| Cost | $0.8522 | $0.3307 | $-0.5215 |

**Found:** requestCommon, openrouter, callLLMStreaming, processAudio
**Missed:** generateSequenceStreaming

### 4. 04_action_queue_impact [Impact Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 60% | 60% | +0pp |
| Time | 75.6s | 95.8s | +20.2s |
| Tokens | 259,526 | 394,314 | +134,788 |
| Turns | 10 | 14 | +4 |
| Cost | $0.3901 | $0.4209 | $+0.0308 |

**Found:** useActionQueue, App.tsx, resolveAttachScreenshot
**Missed:** useAppStateMachine, ErrorBoundary

### 5. 05_voice_pipeline_trace [Architecture Tracing]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 100% | 100% | +0pp |
| Time | 149.4s | 204.0s | +54.6s |
| Tokens | 94,753 | 192,848 | +98,095 |
| Turns | 2 | 5 | +3 |
| Cost | $0.4414 | $0.5222 | $+0.0808 |

**Found:** recording, processAudio, transcription, callLLMStreaming, messageBuilder, useActionQueue

### 6. 06_context_stack_trace [Architecture Tracing]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 100% | 100% | +0pp |
| Time | 245.9s | 315.5s | +69.6s |
| Tokens | 96,574 | 103,538 | +6,964 |
| Turns | 2 | 2 | +0 |
| Cost | $1.3196 | $1.6952 | $+0.3756 |

**Found:** contextStack, appStore, contextManager, messageBuilder, applySlopeDecay, screenshot

### 7. 07_tauri_frontend_bridge [Cross-Module Understanding]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 67% | 83% | +17pp |
| Time | 232.2s | 185.2s | -47.0s |
| Tokens | 97,705 | 101,432 | +3,727 |
| Turns | 2 | 2 | +0 |
| Cost | $0.9405 | $1.4621 | $+0.5215 |

**Found:** invoke, commands, start_recording, screenshot, execute_sequence
**Missed:** inject

### 8. 08_auth_persistence [Cross-Module Understanding]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 67% | 83% | +17pp |
| Time | 196.7s | 288.6s | +91.9s |
| Tokens | 95,521 | 101,871 | +6,350 |
| Turns | 2 | 2 | +0 |
| Cost | $0.5019 | $1.5585 | $+1.0566 |

**Found:** supabase, LoginGate, ActivationGate, storage, usePersistence
**Missed:** appStore

### 9. 09_hot_spot_callers [Dependency Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 83% | 100% | +17pp |
| Time | 26.5s | 32.0s | +5.6s |
| Tokens | 89,495 | 140,462 | +50,967 |
| Turns | 2 | 3 | +1 |
| Cost | $0.1734 | $0.2026 | $+0.0293 |

**Found:** log_rust, audio, analytics, commands, platform, inject

### 10. 10_circular_deps [Dependency Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 0% | 0% | +0pp |
| Time | 212.9s | 122.9s | -90.0s |
| Tokens | 91,723 | 187,262 | +95,539 |
| Turns | 2 | 4 | +2 |
| Cost | $1.3495 | $0.5071 | $-0.8425 |

**Missed:** useActionQueue, useAppStateMachine, processAudio, promptUtils, requestCommon

---

*Report generated on 2026-02-22 22:41:24 by StreamRAG Benchmark Suite*
