# StreamRAG v2: Smart Gating + Semantic Embeddings

**Date:** 2026-02-21
**Goal:** Fix StreamRAG's benchmark regression (90% → 89% accuracy, +35% cost) by replacing string-matching relevance with semantic embeddings and adding intelligent gating.
**Target:** ~93% accuracy, ~15% cheaper than baseline, ~15% faster.

---

## Problem

StreamRAG currently hurts more than it helps:
- Injects context on every file read regardless of value → breaks prompt cache (test 02: +55s, +$0.75)
- String-matching relevance misses semantically related entities → "persistence" finds `persistSession` but misses `Tauri Store` (test 08)
- Fragmented entity injection confuses Claude into turn spirals → test 08: 2 turns → 30 turns, 100% → 83%
- No concept of "don't inject" → Format D (silence) doesn't exist

## Approach: Embeddings + Gating (No SLM)

Deterministic, no hallucination risk. Two changes:
1. Replace string matching with embedding-based semantic similarity
2. Add gating rules that decide when to inject vs stay silent

---

## 1. Embedding Model

**Model:** `jina-embeddings-v2-base-code` (161M params, 768 dims, 8192 token context)
**Runtime:** `fastembed` (ONNX-native, ~200MB install, no PyTorch)
**License:** Apache 2.0

### What gets embedded
Every `GraphNode` → one embedding per node.
Input format: `"{node.type} {node.name} in {filename}\n{signature}\n{calls_out}\n{called_by}"`

### Storage
- `~/.claude/streamrag/embeddings/{project_hash}.npz`
- 1000 nodes × 768 dims × 4 bytes = ~3MB per project
- Incremental: only re-embed nodes whose content hash changed

### Performance
- Batch embed on first index: ~30s for 1000 nodes (one-time, cached)
- Re-embed on file change: 1-5 nodes × 30ms = <150ms
- Cosine similarity lookup: <5ms for 1000 nodes

---

## 2. Smart Gating

### Rule 1: Confidence-based read injection

Score each file on read:
```
score = (cross_file_callers × 0.4) + (cross_file_callees × 0.3) + (affected_files × 0.3)
```

- `score >= 3.0` → Format A: full hub context (1000 chars)
- `score >= 1.0` → Mini context: signatures only (300 chars)
- `score < 1.0` → **silence** — file is a leaf, Claude reads it directly

### Rule 2: Query-type gating on user prompts

Classify user prompt by embedding similarity to query-type centroids:

| Query Type | Action | Format |
|---|---|---|
| Dependency/impact | Inject ranked entities | Format B |
| Architectural/taxonomy | Inject cluster summary | Format C |
| Simple/specific | **Don't inject** | Format D |
| Exploratory | Inject file-level overview | Format A |

Replaces 40+ regex patterns in `classify.py`.

### Rule 3: Feedback-based dampening

Track if Claude uses injected context:
- Claude references injected entity → context useful, maintain budget
- Claude ignores and greps instead → halve budget
- 3 consecutive ignores → stop injecting for session

Check: entity names from last injection appearing in Claude's next tool call args.

---

## 3. Semantic Relevance Scoring

Replace `_score_entity_relevance()` (string matching) with hybrid scoring:

```
query_embedding = embed(user_prompt)
top_15 = cosine_similarity(query_embedding, all_node_embeddings).argsort()[-15:]

final_score = (embedding_similarity × 0.5) + (graph_centrality × 0.3) + (lexical_match × 0.2)
```

- `embedding_similarity`: cosine sim (0.0–1.0)
- `graph_centrality`: normalized `(in_degree + out_degree) / max_degree`
- `lexical_match`: existing string matching (preserves exact name match priority)

### Subsystem detection

K-means clustering on node embeddings:
- `k = min(sqrt(n_nodes / 3), 20)`
- Label clusters by most central node's name + directory
- Used for Format C (taxonomy/architectural queries)

---

## 4. Context Formats

### Format A: Hub File Read (score >= 3.0)
```
[SR] bridge.py: 8fn 2cls | Hub: called from 6 files, affects 4
Key: DeltaGraphBridge.process_change L153, _extract L420
← daemon.py:handle_change, on_file_change.py:handle_change
→ graph.py, extractor.py, models.py
```
~300 chars.

### Format B: Dependency/Impact Query
```
[SR] Impact of changing processAudio:
Direct callers (3): App.tsx:useRecording L45, pipeline.ts:runPipeline L120, shortcuts.ts:onKeyDown L33
Indirect affected (5): state_machine.ts, voice_pipeline.ts, action_queue.ts, context_manager.ts, App.tsx
Risk: High — 3 direct callers across 3 files
```
~400 chars.

### Format C: Architectural/Taxonomy Query
```
[SR] Persistence subsystem (7 entities, 4 files):
  supabase.ts: initSupabase, persistSession, refreshToken
  LoginGate.tsx: LoginGate, useAuthState
  store.ts: usePersistence, TauriStore
Cross-deps: App.tsx ← LoginGate, ActivationGate ← useAuthState
Entry points: App.tsx:initApp L12
```
~500 chars.

### Format D: Silence
Nothing. Zero chars.

---

## 5. New Code Structure

```
streamrag/
├── embeddings/
│   ├── model.py          # Lazy-load jina-code-v2 via fastembed, singleton
│   ├── index.py          # EmbeddingIndex: numpy matrix + node ID mapping
│   ├── cluster.py        # K-means clustering, subsystem detection, labels
│   └── scorer.py         # Hybrid scoring: embedding sim + centrality + lexical
├── gating/
│   ├── injection_gate.py # Rules 1-3: should we inject? what format?
│   └── feedback.py       # Track if Claude used injected context
```

### Modified existing files

| File | Change |
|---|---|
| `hooks/scripts/pre_read_context.py` | Replace turn-dampening with `injection_gate.should_inject_on_read()` |
| `hooks/scripts/pre_user_prompt.py` | Replace regex + string scoring with `scorer.rank_entities()` + `injection_gate.classify_query()` |
| `streamrag/agent/context_builder.py` | Add Format A/B/C/D, query-type-aware formatting |
| `streamrag/daemon.py` | Add embedding index to daemon state, re-embed on file changes |
| `streamrag/bridge/processor.py` | After node add/update, queue re-embedding for changed nodes |

### Dependencies

- `fastembed` (~200MB, ONNX-native)
- `scikit-learn` (~50MB, for k-means)
- `numpy` (already present)

---

## 6. Projected Benchmark Results

| Test | Baseline | Current SR | Embeddings+Gating SR | Why |
|---|---|---|---|---|
| 01 state_machine_deps | 75% | 75% | **80-85%** | Embedding proximity hints, but graph edge still missing |
| 02 context_manager_chain | 100% | 100% (+55s) | **100% (-55s)** | Gating: silence on leaf files |
| 03 llm_refactor_impact | 80% | 100% | **100%** | Already works |
| 04 action_queue_impact | 100% | 100% | **100%** | Already works |
| 05 voice_pipeline_trace | 100% | 86% | **93-100%** | Embedding clusters shortcuts with voice pipeline |
| 06 context_stack_trace | 83% | 83% | **90-95%** | Embedding clusters slopeDecay with context scoring |
| 07 tauri_frontend_bridge | 83% | 83% (+54s) | **83-90% (-54s)** | Gating prevents slowdown; embeddings may cluster IPC commands |
| 08 auth_persistence | 100% | 83% (+151s) | **100% (-150s)** | Format C taxonomy + gating prevents turn spiral |

### Summary

| Metric | Baseline | Current SR | Projected |
|---|---|---|---|
| Accuracy | 90% | 89% | **~93%** |
| Total Time | 1163s | 1307s | **~950-1050s** |
| Total Tokens | 800K | 1.79M | **~750-850K** |
| Total Cost | $7.10 | $9.61 | **~$5.50-6.50** |
| Tests at 100% | 4/8 | 3/8 | **5-6/8** |

---

## Limitations

- **Test 01**: State-triggered edges don't exist in the graph. Embeddings hint but can't invent edges. Needs SLM or new "event dispatch" edge type.
- **Test 07**: Tauri IPC is string-dispatched across languages. Embeddings help with clustering but can't trace `invoke("inject")` → `fn inject()`. Existing `TauriEventResolver` may partially help.
- **Model download**: First run downloads ~200MB model. Cached after that.
- **Initial indexing**: ~30s for 1000 nodes on first project scan. Incremental after that.
