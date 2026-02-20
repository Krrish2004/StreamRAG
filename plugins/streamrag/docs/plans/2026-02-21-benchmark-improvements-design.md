# StreamRAG Benchmark Improvements — Full Context Intelligence

**Date:** 2026-02-21
**Approach:** 3 (Full Context Intelligence)
**Target:** Fix 4 failing benchmarks (01, 05, 07, 08) and reduce overhead on 02

---

## Root Causes

| Test | Root Cause |
|------|-----------|
| 08_auth_persistence | Hook feedback loop: every Read triggers context → model reads more → more hooks. 30 turns, 863K tokens. Also `usePersistence` not connected. |
| 05_voice_pipeline_trace | Shortcut/keybinding handlers don't create edges. Graph only has direct call chain, not event entry points. |
| 07_tauri_frontend_bridge | `invoke`, `dispatch`, `emit`, `listen` in COMMON_ATTR_METHODS (models.py:139) — Tauri IPC silently filtered. |
| 01_state_machine_deps | `processAudio` connects through indirect dispatch, not direct imports. |
| 02_context_manager_chain | 3x cost, no accuracy gain — unnecessary context overhead. |

---

## Design

### Stream 1: Graph Edge Quality

#### 1A. Remove IPC methods from common_attr_methods
- Remove `invoke`, `dispatch`, `emit`, `listen` from `COMMON_ATTR_METHODS` in `models.py`
- Remove `emit`, `on`, `once`, `off` from `TS_COMMON_METHODS` in `languages/builtins.py`
- Make filtering context-aware: only filter when no matching node exists in graph

#### 1B. String literal IPC edge detection
- In TS/JS extractors: when encountering `invoke("cmd_name")`, extract `cmd_name` as a call reference
- Create edges: TS `invoke("start_recording")` → Rust `start_recording` function node
- Same for `emit("event_name")` and `listen("event_name")`

#### 1C. Event handler / registration edge capture
- Track `addEventListener("event", handler)` → create edge to handler function
- Track React `useEffect` cleanup patterns and `useCallback` references
- Track shortcut/keybinding registrations as entry point edges

#### 1D. Full event propagation tracing
- Model event → handler → callback chains as connected edge paths
- When a function is passed as argument to an event registration, create `dispatches` edge type

### Stream 2: Context Pipeline Intelligence

#### 2A. Turn dampening (fixes 08)
- Track session turn count in hook state
- After 5 turns: reduce pre_read_context budget by 50%
- After 10 turns: skip pre_read_context entirely (model already has context)
- Reset counter on new user prompt

#### 2B. Query-type-aware budgets
- Dependency queries: 500 chars (simple, focused)
- Impact analysis: 1500 chars (needs downstream chain)
- Architecture traces: 2500 chars (needs full path)
- Cross-module: 2000 chars (needs cross-language context)
- Classify query type from EXPLORE_PATTERNS match

#### 2C. Entity deduplication across turns
- Track entities already injected in session (set of node IDs)
- On subsequent hook calls, skip entities already surfaced
- Only inject NEW relationships discovered since last injection

#### 2D. Relevance scoring
- Score graph nodes by keyword overlap with user prompt
- Weight: exact name match (1.0), file path match (0.7), caller/callee of matched entity (0.5)
- Only inject top-scoring entities within budget

#### 2E. Session-aware context history
- Track what context was injected per turn
- On subsequent turns, inject delta (new entities, changed relationships)
- Progressively narrow context as model explores

### Stream 3: Better Query Classification

#### 3A. Architecture trace patterns
- Add patterns for "trace X through Y to Z", "call chain from X", "how does X flow to Y"
- Add `trace` command support in classify.py

#### 3B. Cross-module detection
- Add patterns for "relationship between X and Y", "IPC bridge", "which X calls which Y"
- Route to multi-entity graph traversal

---

## Files Changed

| File | Changes |
|------|---------|
| `streamrag/models.py` | Remove IPC names from COMMON_ATTR_METHODS |
| `streamrag/languages/builtins.py` | Remove event names from TS_COMMON_METHODS |
| `streamrag/bridge/external_detector.py` | Context-aware filtering (check graph before filtering) |
| `streamrag/languages/javascript.py` | String literal extraction for invoke/emit |
| `streamrag/languages/typescript.py` | String literal extraction for invoke/emit |
| `streamrag/languages/react.py` | Event handler registration edge capture |
| `streamrag/languages/react_ast.py` | Event handler registration edge capture (AST) |
| `streamrag/classify.py` | New architecture trace + cross-module patterns |
| `hooks/scripts/pre_user_prompt.py` | Query-type budgets, relevance scoring |
| `hooks/scripts/pre_read_context.py` | Turn dampening, deduplication, session history |
| `streamrag/agent/context_builder.py` | Relevance-scored formatting |
| `streamrag/daemon.py` | Session state tracking for turn dampening + dedup |

---

## Success Criteria

| Test | Current (w/ SR) | Target |
|------|:-:|:-:|
| 01_state_machine_deps | 75% | 100% |
| 05_voice_pipeline_trace | 86% | 100% |
| 07_tauri_frontend_bridge | 83% | 100% |
| 08_auth_persistence | 83% | 100% |
| 02_context_manager_chain | 100% (3x cost) | 100% (≤1.5x cost) |
| Overall accuracy | 89% | ≥95% |
| Overall cost | $9.61 | ≤$8.00 |
