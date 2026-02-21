# StreamRAG Benchmark Report

**Date:** 2026-02-21 22:33:29
**Project:** `/Users/krrish/Incredible/Incredible-Voice`
**Tests:** 10
**Results:** `/Users/krrish/StreamRAG/benchmarks/results/20260221_220331`

---

## Executive Summary

![Radar Summary](results/20260221_220331/charts/radar_summary.png)

| Metric | Without StreamRAG | With StreamRAG | Delta |
|--------|:-:|:-:|:-:|
| **Accuracy** | 73% | 78% | **+5.0pp** |
| **Total Time** | 966.3s | 821.4s | **+15.0% faster** |
| **Total Tokens** | 3,838,043 | 4,714,323 | **-22.8% more** |
| **Total Turns** | 113 | 138 | **-25** |
| **Total Cost** | $6.64 | $5.87 | **+11.6% saved** |
| **Tests at 100%** | 3/10 | 5/10 | **+2** |

### Key Findings

- StreamRAG **improved accuracy by 5.0pp** (73% → 78%)
- **145s faster** total (15.0% reduction)
- **$0.77 cheaper** (11.6% cost reduction)
- **5/10 tests at 100% accuracy** (vs 3/10 without)

---

## Performance Comparison

![Performance Comparison](results/20260221_220331/charts/performance_comparison.png)

| # | Test | Time (w/o) | Time (w/) | Tokens (w/o) | Tokens (w/) | Accuracy (w/o) | Accuracy (w/) | Cost (w/o) | Cost (w/) |
|---|------|--:|--:|--:|--:|:-:|:-:|--:|--:|
| 1 | 01_state_machine_deps | 28.4s | 31.2s | 180,723 | 189,331 | 60% | 60% | $0.3828 | $0.3210 |
| 2 | 02_context_manager_chain | 82.7s | 55.6s | 486,079 | 231,743 | 100% | 100% | $0.5497 | $0.4456 |
| 3 | 03_llm_refactor_impact | 62.1s | 87.8s | 337,666 | 602,990 | 60% | 80% | $0.4302 | $0.6117 |
| 4 | 04_action_queue_impact | 122.0s | 80.6s | 946,728 | 535,255 | 80% | 60% | $0.7899 | $0.5081 |
| 5 | 05_voice_pipeline_trace | 97.8s | 78.1s | 322,191 | 254,180 | 83% | 83% | $0.6827 | $0.6613 |
| 6 | 06_context_stack_trace | 76.4s | 102.7s | 136,226 | 423,934 | 100% | 100% | $0.5071 | $0.7850 |
| 7 | 07_tauri_frontend_bridge | 96.3s | 107.8s | 413,566 | 485,726 | 83% | 100% | $0.7026 | $0.7438 |
| 8 | 08_auth_persistence | 115.3s | 94.2s | 656,074 | 583,617 | 67% | 100% | $0.6836 | $0.6433 |
| 9 | 09_hot_spot_callers | 57.5s | 34.7s | 268,000 | 188,472 | 100% | 100% | $0.4204 | $0.2437 |
| 10 | 10_circular_deps | 227.8s | 148.8s | 90,790 | 1,219,075 | 0% | 0% | $1.4953 | $0.9081 |

---

## Accuracy by Category

![Accuracy by Category](results/20260221_220331/charts/accuracy_by_category.png)

### Dependency Analysis
- **Accuracy:** 65% (without) → 65% (with) (+0pp)
- **Avg Time:** 99.1s (without) → 67.6s (with)
- **Avg Tokens:** 256,398 (without) → 457,155 (with)

### Impact Analysis
- **Accuracy:** 70% (without) → 70% (with) (+0pp)
- **Avg Time:** 92.0s (without) → 84.2s (with)
- **Avg Tokens:** 642,197 (without) → 569,122 (with)

### Architecture Tracing
- **Accuracy:** 92% (without) → 92% (with) (+0pp)
- **Avg Time:** 87.1s (without) → 90.4s (with)
- **Avg Tokens:** 229,208 (without) → 339,057 (with)

### Cross-Module Understanding
- **Accuracy:** 75% (without) → 100% (with) (+25pp)
- **Avg Time:** 105.8s (without) → 101.0s (with)
- **Avg Tokens:** 534,820 (without) → 534,672 (with)

---

## Token Usage Breakdown

![Token Usage Breakdown](results/20260221_220331/charts/token_usage_breakdown.png)

| Test | Input (w/o) | Input (w/) | Output (w/o) | Output (w/) | Cache Read (w/o) | Cache Read (w/) |
|------|--:|--:|--:|--:|--:|--:|
| 01_state_machine_deps | 22 | 23 | 834 | 949 | 132,573 | 153,061 |
| 02_context_manager_chain | 44 | 24 | 2,996 | 2,183 | 442,514 | 181,510 |
| 03_llm_refactor_impact | 38 | 808 | 2,485 | 3,646 | 300,298 | 560,754 |
| 04_action_queue_impact | 98 | 53 | 4,054 | 2,432 | 904,986 | 501,461 |
| 05_voice_pipeline_trace | 24 | 17 | 3,542 | 3,063 | 243,023 | 171,264 |
| 06_context_stack_trace | 10 | 27 | 3,037 | 4,441 | 69,787 | 338,759 |
| 07_tauri_frontend_bridge | 38 | 460 | 4,525 | 5,580 | 342,081 | 416,705 |
| 08_auth_persistence | 1,576 | 323 | 4,537 | 3,796 | 608,863 | 534,885 |
| 09_hot_spot_callers | 24 | 21 | 2,011 | 1,414 | 224,951 | 167,090 |
| 10_circular_deps | 8 | 110 | 654 | 4,127 | 69,758 | 1,183,238 |

---

## Cost Analysis

![Cost Analysis](results/20260221_220331/charts/cost_analysis.png)

**Total cost without StreamRAG:** $6.64
**Total cost with StreamRAG:** $5.87
**Savings:** $0.77 (11.6%)

---

## Historical Trends

![Historical Trends](results/20260221_220331/charts/historical_trends.png)

Showing data from **11 benchmark runs**.

- **Accuracy trend (with SR):** 23% → 78% (+56pp)
- **Cost trend (with SR):** $0.34 → $5.87 (+5.53)

---

## Individual Test Details

### 1. 01_state_machine_deps [Dependency Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 60% | 60% | +0pp |
| Time | 28.4s | 31.2s | +2.7s |
| Tokens | 180,723 | 189,331 | +8,608 |
| Turns | 6 | 6 | +0 |
| Cost | $0.3828 | $0.3210 | $-0.0619 |

**Found:** App.tsx, useAppStateMachine, requestCommon
**Missed:** useActionQueue, MainApp

### 2. 02_context_manager_chain [Dependency Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 100% | 100% | +0pp |
| Time | 82.7s | 55.6s | -27.0s |
| Tokens | 486,079 | 231,743 | -254,336 |
| Turns | 14 | 13 | -1 |
| Cost | $0.5497 | $0.4456 | $-0.1040 |

**Found:** contextManager, messageBuilder, openrouter, fireworks, applySlopeDecay

### 3. 03_llm_refactor_impact [Impact Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 60% | 80% | +20pp |
| Time | 62.1s | 87.8s | +25.6s |
| Tokens | 337,666 | 602,990 | +265,324 |
| Turns | 14 | 25 | +11 |
| Cost | $0.4302 | $0.6117 | $+0.1815 |

**Found:** requestCommon, openrouter, callLLMStreaming, processAudio
**Missed:** generateSequenceStreaming

### 4. 04_action_queue_impact [Impact Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 80% | 60% | -20pp |
| Time | 122.0s | 80.6s | -41.4s |
| Tokens | 946,728 | 535,255 | -411,473 |
| Turns | 20 | 13 | -7 |
| Cost | $0.7899 | $0.5081 | $-0.2818 |

**Found:** useActionQueue, App.tsx, resolveAttachScreenshot
**Missed:** useAppStateMachine, ErrorBoundary

### 5. 05_voice_pipeline_trace [Architecture Tracing]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 83% | 83% | +0pp |
| Time | 97.8s | 78.1s | -19.7s |
| Tokens | 322,191 | 254,180 | -68,011 |
| Turns | 9 | 8 | -1 |
| Cost | $0.6827 | $0.6613 | $-0.0214 |

**Found:** recording, processAudio, transcription, callLLMStreaming, useActionQueue
**Missed:** messageBuilder

### 6. 06_context_stack_trace [Architecture Tracing]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 100% | 100% | +0pp |
| Time | 76.4s | 102.7s | +26.3s |
| Tokens | 136,226 | 423,934 | +287,708 |
| Turns | 6 | 10 | +4 |
| Cost | $0.5071 | $0.7850 | $+0.2779 |

**Found:** contextStack, appStore, contextManager, messageBuilder, applySlopeDecay, screenshot

### 7. 07_tauri_frontend_bridge [Cross-Module Understanding]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 83% | 100% | +17pp |
| Time | 96.3s | 107.8s | +11.5s |
| Tokens | 413,566 | 485,726 | +72,160 |
| Turns | 14 | 12 | -2 |
| Cost | $0.7026 | $0.7438 | $+0.0412 |

**Found:** invoke, commands, start_recording, screenshot, inject, execute_sequence

### 8. 08_auth_persistence [Cross-Module Understanding]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 67% | 100% | +33pp |
| Time | 115.3s | 94.2s | -21.1s |
| Tokens | 656,074 | 583,617 | -72,457 |
| Turns | 23 | 20 | -3 |
| Cost | $0.6836 | $0.6433 | $-0.0403 |

**Found:** supabase, LoginGate, ActivationGate, storage, usePersistence, appStore

### 9. 09_hot_spot_callers [Dependency Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 100% | 100% | +0pp |
| Time | 57.5s | 34.7s | -22.9s |
| Tokens | 268,000 | 188,472 | -79,528 |
| Turns | 5 | 4 | -1 |
| Cost | $0.4204 | $0.2437 | $-0.1767 |

**Found:** log_rust, audio, analytics, commands, platform, inject

### 10. 10_circular_deps [Dependency Analysis]

| Metric | Without | With | Delta |
|--------|--:|--:|--:|
| Accuracy | 0% | 0% | +0pp |
| Time | 227.8s | 148.8s | -79.0s |
| Tokens | 90,790 | 1,219,075 | +1,128,285 |
| Turns | 2 | 27 | +25 |
| Cost | $1.4953 | $0.9081 | $-0.5872 |

**Missed:** useActionQueue, useAppStateMachine, processAudio, promptUtils, requestCommon

---

*Report generated on 2026-02-21 22:33:29 by StreamRAG Benchmark Suite*
