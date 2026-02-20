# StreamRAG Benchmark Report

**Date:** 2026-02-21 00:16:49
**Project:** `/Users/krrish/Incredible/Incredible-Voice`
**Tests:** 8
**Results:** `/Users/krrish/StreamRAG/benchmarks/results/20260220_233528`

---

## Executive Summary

![Radar Summary](results/20260220_233528/charts/radar_summary.png)

| Metric | Without StreamRAG | With StreamRAG | Delta |
|--------|:-:|:-:|:-:|
| **Accuracy** | 90% | 89% | **-1.4pp** |
| **Total Time** | 1162.6s | 1306.5s | **-12.4% slower** |
| **Total Tokens** | 800,114 | 1,793,646 | **-124.2% more** |
| **Total Turns** | 21 | 57 | **-36** |
| **Total Cost** | $7.10 | $9.61 | **-35.3% more** |
| **Tests at 100%** | 4/8 | 3/8 | **-1** |

### Key Findings

- StreamRAG decreased accuracy by 1.4pp
- 144s slower total (12.4% increase)
- $2.51 more expensive

---

## Performance Comparison

![Performance Comparison](results/20260220_233528/charts/performance_comparison.png)

| # | Test | Time (w/o) | Time (w/) | Tokens (w/o) | Tokens (w/) | Accuracy (w/o) | Accuracy (w/) | Cost (w/o) | Cost (w/) |
|---|------|--:|--:|--:|--:|:-:|:-:|--:|--:|
| 1 | 01_state_machine_deps | 17.8s | 18.3s | 88,994 | 89,252 | 75% | 75% | $0.1607 | $0.1607 |
| 2 | 02_context_manager_chain | 78.7s | 134.2s | 92,761 | 92,627 | 100% | 100% | $0.3568 | $1.1126 |
| 3 | 03_llm_refactor_impact | 39.0s | 39.2s | 137,176 | 137,954 | 80% | 100% | $0.2248 | $0.2261 |
| 4 | 04_action_queue_impact | 156.4s | 69.7s | 93,169 | 315,709 | 100% | 100% | $0.5164 | $0.4181 |
| 5 | 05_voice_pipeline_trace | 212.2s | 208.1s | 98,285 | 97,160 | 100% | 86% | $1.7089 | $1.7183 |
| 6 | 06_context_stack_trace | 252.1s | 225.8s | 97,686 | 97,736 | 83% | 83% | $1.9116 | $1.7086 |
| 7 | 07_tauri_frontend_bridge | 186.9s | 240.7s | 96,779 | 99,926 | 83% | 83% | $0.9652 | $1.4326 |
| 8 | 08_auth_persistence | 219.4s | 370.6s | 95,264 | 863,282 | 100% | 83% | $1.2575 | $2.8336 |

---

## Accuracy by Category

![Accuracy by Category](results/20260220_233528/charts/accuracy_by_category.png)

### Dependency Analysis
- **Accuracy:** 88% (without) → 88% (with) (+0pp)
- **Avg Time:** 48.3s (without) → 76.2s (with)
- **Avg Tokens:** 90,878 (without) → 90,940 (with)

### Impact Analysis
- **Accuracy:** 90% (without) → 100% (with) (+10pp)
- **Avg Time:** 97.7s (without) → 54.4s (with)
- **Avg Tokens:** 115,172 (without) → 226,832 (with)

### Architecture Tracing
- **Accuracy:** 92% (without) → 84% (with) (-7pp)
- **Avg Time:** 232.2s (without) → 216.9s (with)
- **Avg Tokens:** 97,986 (without) → 97,448 (with)

### Cross-Module Understanding
- **Accuracy:** 92% (without) → 83% (with) (-8pp)
- **Avg Time:** 203.2s (without) → 305.6s (with)
- **Avg Tokens:** 96,022 (without) → 481,604 (with)

---

## Token Usage Breakdown

![Token Usage Breakdown](results/20260220_233528/charts/token_usage_breakdown.png)

| Test | Input (w/o) | Input (w/) | Output (w/o) | Output (w/) | Cache Read (w/o) | Cache Read (w/) |
|------|--:|--:|--:|--:|--:|--:|
| 01_state_machine_deps | 4 | 4 | 286 | 248 | 69,719 | 69,867 |
| 02_context_manager_chain | 4 | 4 | 1,191 | 1,347 | 69,726 | 69,874 |
| 03_llm_refactor_impact | 5 | 5 | 1,559 | 1,542 | 115,088 | 115,664 |
| 04_action_queue_impact | 4 | 10 | 1,252 | 2,054 | 69,722 | 279,214 |
| 05_voice_pipeline_trace | 4 | 4 | 2,529 | 2,429 | 69,719 | 69,867 |
| 06_context_stack_trace | 4 | 4 | 3,092 | 2,440 | 69,728 | 69,876 |
| 07_tauri_frontend_bridge | 4 | 4 | 2,061 | 2,126 | 69,719 | 69,867 |
| 08_auth_persistence | 4 | 67 | 2,530 | 5,130 | 69,718 | 780,035 |

---

## Cost Analysis

![Cost Analysis](results/20260220_233528/charts/cost_analysis.png)

**Total cost without StreamRAG:** $7.10
**Total cost with StreamRAG:** $9.61
**Additional cost:** $2.51 (35.3%)

---

## Historical Trends

![Historical Trends](results/20260220_233528/charts/historical_trends.png)

Showing data from **8 benchmark runs**.

- **Accuracy trend (with SR):** 23% → 89% (+66pp)
- **Cost trend (with SR):** $0.34 → $9.61 (+9.27)

---

## Individual Test Details

### 1. 01_state_machine_deps [Dependency Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 75% | 75% | +0pp |
| Time | 17.8s | 18.3s | +0.5s |
| Tokens | 88,994 | 89,252 | +258 |
| Turns | 2 | 2 | +0 |
| Cost | $0.1607 | $0.1607 | $+0.0000 |

**Found:** App.tsx, useAppStateMachine, useEventListeners
**Missed:** processAudio

### 2. 02_context_manager_chain [Dependency Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 100% | 100% | +0pp |
| Time | 78.7s | 134.2s | +55.5s |
| Tokens | 92,761 | 92,627 | -134 |
| Turns | 2 | 2 | +0 |
| Cost | $0.3568 | $1.1126 | $+0.7558 |

**Found:** contextManager, messageBuilder, appStore, applySlopeDecay, slope

### 3. 03_llm_refactor_impact [Impact Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 80% | 100% | +20pp |
| Time | 39.0s | 39.2s | +0.2s |
| Tokens | 137,176 | 137,954 | +778 |
| Turns | 7 | 7 | +0 |
| Cost | $0.2248 | $0.2261 | $+0.0012 |

**Found:** requestCommon, openrouter, callLLMStreaming, processAudio, route

### 4. 04_action_queue_impact [Impact Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 100% | 100% | +0pp |
| Time | 156.4s | 69.7s | -86.7s |
| Tokens | 93,169 | 315,709 | +222,540 |
| Turns | 2 | 10 | +8 |
| Cost | $0.5164 | $0.4181 | $-0.0982 |

**Found:** useActionQueue, App.tsx, processAudio, execute_sequence, resolveAttachScreenshot

### 5. 05_voice_pipeline_trace [Architecture Tracing]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 100% | 86% | -14pp |
| Time | 212.2s | 208.1s | -4.1s |
| Tokens | 98,285 | 97,160 | -1,125 |
| Turns | 2 | 2 | +0 |
| Cost | $1.7089 | $1.7183 | $+0.0094 |

**Found:** recording, processAudio, transcription, callLLMStreaming, messageBuilder, useActionQueue
**Missed:** shortcuts

### 6. 06_context_stack_trace [Architecture Tracing]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 83% | 83% | +0pp |
| Time | 252.1s | 225.8s | -26.4s |
| Tokens | 97,686 | 97,736 | +50 |
| Turns | 2 | 2 | +0 |
| Cost | $1.9116 | $1.7086 | $-0.2031 |

**Found:** contextStack, appStore, contextManager, messageBuilder, screenshot
**Missed:** slopeDecay

### 7. 07_tauri_frontend_bridge [Cross-Module Understanding]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 83% | 83% | +0pp |
| Time | 186.9s | 240.7s | +53.8s |
| Tokens | 96,779 | 99,926 | +3,147 |
| Turns | 2 | 2 | +0 |
| Cost | $0.9652 | $1.4326 | $+0.4674 |

**Found:** invoke, commands, start_recording, screenshot, execute_sequence
**Missed:** inject

### 8. 08_auth_persistence [Cross-Module Understanding]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 100% | 83% | -17pp |
| Time | 219.4s | 370.6s | +151.1s |
| Tokens | 95,264 | 863,282 | +768,018 |
| Turns | 2 | 30 | +28 |
| Cost | $1.2575 | $2.8336 | $+1.5761 |

**Found:** supabase, LoginGate, ActivationGate, storage, Store
**Missed:** usePersistence

---

*Report generated on 2026-02-21 00:16:49 by StreamRAG Benchmark Suite*
