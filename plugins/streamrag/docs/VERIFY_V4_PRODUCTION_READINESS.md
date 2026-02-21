# StreamRAG v4 Production Readiness Verification Prompt

> Copy-paste this entire document as a prompt into a fresh Claude Code session opened at `/Users/krrish/StreamRAG/`.

---

## Context

StreamRAG v4 is a complete redesign from push-based hook injection (v3) to pull-based MCP tools, plus a new embedding-based smart gating system. The work lives on branch `feat/v4-mcp-tools`. Your job is to verify production readiness by checking for logical bugs, wiring gaps, missing error handling, and integration issues.

## What Was Built

### MCP Server & Tools

**MCP Server** (`streamrag/mcp_server.py`):
- `StreamRAGMCPServer` class with lazy bridge loading, daemon socket communication, graph state persistence loading
- `create_mcp_app()` creates FastMCP instance, registers all tools
- `main()` entry point with argparse, stdio transport, stderr-only logging

**15 MCP Tools** across 7 modules in `streamrag/mcp_tools/`:

| Module | Tools | File |
|--------|-------|------|
| `navigation.py` | `find_symbol`, `get_callers`, `get_callees`, `get_file_deps`, `get_file_rdeps` | ~270 lines |
| `analysis.py` | `analyze_impact`, `find_path`, `find_dead_code`, `find_cycles` | ~200 lines |
| `overview.py` | `get_file_structure`, `get_architecture`, `scope_task` | ~320 lines |
| `smart.py` | `ask_graph` | ~100 lines |
| `tracking.py` | `session_changes` | ~40 lines |
| `visualization.py` | `visualize_deps` | ~120 lines |
| `formatting.py` | (13 LLM-optimized formatters used by all tools) | ~295 lines |

**Registry** (`streamrag/mcp_tools/__init__.py`): `register_all_tools()` imports and calls `register()` from each module.

### Embedding & Smart Gating System

**Embedding Model** (`streamrag/embeddings/model.py`):
- Lazy singleton for `jinaai/jina-embeddings-v2-base-code` (768 dims) via `fastembed` (ONNX runtime)
- `get_model()`, `embed_texts(texts) -> np.ndarray`, `node_to_embed_text(node) -> str`
- Model cached at `~/.cache/fastembed/` (~200MB on first download)

**Embedding Index** (`streamrag/embeddings/index.py`):
- `EmbeddingIndex` class with `_node_ids`, `_id_to_idx`, `embeddings` matrix
- `build_from_graph()`, `search()` (cosine similarity), `update_node()`, `remove_node()` (O(1) swap-with-last)
- Persistence: `save()`/`load()` via `.npz` files at `~/.claude/streamrag/embeddings/index_{project_hash}.npz`

**Hybrid Scorer** (`streamrag/embeddings/scorer.py`):
- `HybridScorer` combining 50% embedding similarity + 30% graph centrality + 20% lexical match
- Methods: `_embedding_scores()`, `_centrality_scores()` (cached), `_lexical_scores()`
- `rank_entities(query, top_k)` returns ranked `(node_id, score)` tuples

**Subsystem Clusterer** (`streamrag/embeddings/cluster.py`):
- `SubsystemClusterer` with `fit(index)` (k-means via scikit-learn), `find_clusters_for_query()`
- `Subsystem` dataclass with `format_summary(graph)` for cluster output
- Auto-determines optimal k from node count

**Injection Gate** (`streamrag/gating/injection_gate.py`):
- `GateDecision` dataclass: `should_inject`, `format_type` (hub/mini/impact/cluster/silence), `query_type`, `budget`
- Rule 1 — `should_inject_on_read(file_path)`: Scores cross-file connectivity. hub (>=3.0, 1000 chars), mini (>=1.0, 300 chars), silence (<1.0)
- Rule 2 — `classify_query(prompt)`: Embedding-based classification (cosine similarity to pre-computed centroids) with regex fallback
- Thresholds: `EMBEDDING_MIN_SIMILARITY=0.50`, `EMBEDDING_MIN_MARGIN=0.05`

**Feedback Tracker** (`streamrag/gating/feedback.py`):
- `FeedbackTracker` with `record_injection()`, `check_usage()`, `should_dampen()`, `budget_multiplier()`
- Note: `check_usage()` is a placeholder — dampening based on Claude's actual usage requires MCP feedback loop (not hook-compatible)

**Context Formatters** (`streamrag/agent/context_builder.py`):
- `format_hub_context(bridge, file_path, budget)` — Format A: full dependency summary for hub files
- `format_impact_context(bridge, node_ids, budget)` — Format B: impact analysis for dependency queries
- `format_cluster_context(bridge, clusters, budget)` — Format C: subsystem overview for architectural queries
- Format D: silence (no injection)

### Hook Integration

**Hooks** (`hooks/hooks.json`): Reduced from 5 to 2 hooks:
- Kept: `PostToolUse(Edit|Write|MultiEdit|NotebookEdit)` → silent graph update
- Kept: `Stop` → context survival (pre-compact)
- Removed: `PreToolUse(Read)`, `PreToolUse(Task|Grep)`, `UserPromptSubmit`

**Hook change** (`hooks/scripts/on_file_change.py`): Now returns `{}` (silent) by default; only returns `systemMessage` for breaking changes (removed entities with callers).

**MCP config** (`.mcp.json`): Points to `python3 -m streamrag.mcp_server`.

### Daemon Integration

**Daemon** (`streamrag/daemon.py`):
- `_embedding_index` and `_clusterer` — lazy-initialized via `_ensure_embedding_index()`
- `handle_get_read_context()` uses `InjectionGate.should_inject_on_read()` for gating
- `handle_classify_user_prompt()` uses `InjectionGate.classify_query()` for gating
- `handle_process_change()` incrementally re-embeds changed nodes
- Cache path: `~/.claude/streamrag/embeddings/index_{project_hash}.npz` where hash = `sha256(os.path.abspath(project_path))[:12]`

### Tests

- 1515 tests total (380+ MCP tool tests + 50+ embedding/gating tests + existing tests)
- MCP tests: `tests/test_mcp_tools/` (10 files)
- Embedding tests: `tests/test_embedding_*.py`, `tests/test_injection_gate.py`, `tests/test_feedback_tracker.py`, `tests/test_context_formats.py`
- Hook tests: `tests/test_gated_read_hook.py`, `tests/test_gated_prompt_hook.py`

---

## Verification Checklist

Please perform ALL of the following checks and report findings:

### 1. Run Full Test Suite
```bash
python -m pytest tests/ -x -q
```
All 1515 tests should pass (10 deselected are slow embedding integration tests requiring `pytest -m slow`).

### 2. Tool Registration Completeness
Read `streamrag/mcp_tools/__init__.py` and verify:
- All 7 modules are imported and their `register()` functions called
- Each module's `register()` function actually registers tools on the `mcp` instance
- All 15 tools end up in the FastMCP registry (check via `create_mcp_app` + inspecting `app._tool_manager._tools`)
- No tool name conflicts or duplicates

### 3. MCP Server Wiring
Read `streamrag/mcp_server.py` and verify:
- `StreamRAGMCPServer.__init__` properly initializes all fields
- `_query_daemon()` handles all failure modes (socket missing, connection refused, timeout, invalid JSON)
- `_get_bridge()` lazy-creates correctly and caches
- `_ensure_graph_loaded()` tries persisted state correctly, handles missing/corrupt files
- `create_mcp_app()` wires server → tools correctly
- `main()` handles argparse defaults correctly
- ALL logging goes to stderr (no stdout leaks — critical for JSON-RPC protocol)

### 4. Each Tool's Logic (Read All 7 Tool Modules)
For EACH tool, verify:
- **Input validation**: What happens with empty strings, None, nonexistent symbols/files?
- **Graph access**: Does it use `server._ensure_graph_loaded()` or `server._get_bridge()`? Should it always be `_ensure_graph_loaded()` to trigger lazy loading.
- **Error messages**: Are they helpful? Do they return strings (not exceptions)?
- **Formatter usage**: Does each tool use the correct formatter from `formatting.py`?
- **Edge cases**: Empty graph, file not in graph, symbol with no callers/callees, cycles in dependencies
- **Result truncation**: Large results should be capped (check `truncate_results()` usage)

### 5. Formatting Module
Read `streamrag/mcp_tools/formatting.py` and verify:
- `truncate_results()` works correctly and applies the right cap
- Type abbreviation map covers all node types in `streamrag/models.py`
- Formatters produce one-entity-per-line output (not prose)
- Arrow direction is correct: `←` for incoming (callers), `→` for outgoing (callees/deps)
- No f-string bugs or missing fields

### 6. scope_task Algorithm
Read `streamrag/mcp_tools/overview.py`, specifically `tool_scope_task` and helpers:
- `_extract_keywords()`: Does it correctly split camelCase and snake_case? Are stop words comprehensive?
- Scoring tiers (exact 1.0, contains 0.6, part 0.5, stem 0.4, file path 0.3): Are weights reasonable?
- `_fuzzy_stem_match()`: Does the 4-char prefix matching work correctly? Any false positives?
- Dependency expansion: Top 5 files boost callers 0.3x, callees 0.2x — is this wired correctly?
- Does it handle empty task descriptions, single-word tasks, very long descriptions?

### 7. ask_graph Smart Routing
Read `streamrag/mcp_tools/smart.py`:
- Does `smart_query.parse_query()` exist and route correctly?
- Fallback chain: parse fails → keyword extraction → scope_task → helpful message
- What happens if the imported `smart_query` module doesn't exist or fails?

### 8. Hook Cleanup Verification
- Read `hooks/hooks.json` — confirm only 2 hooks remain
- Read `hooks/scripts/on_file_change.py` — confirm it returns `{}` by default
- Check that backup files exist: `hooks/hooks.json.v3.bak`, `hooks/scripts/on_file_change.py.v3.bak`
- Verify no other hook scripts reference the removed hooks

### 9. Integration Gaps
Check for these specific wiring issues:
- Does `.mcp.json` correctly invoke the MCP server? Does the PYTHONPATH make `streamrag` importable?
- Does `tracking.py`'s `session_changes` tool actually have a way to get data? (It reads `server._session_changes` — is this attribute set anywhere?)
- Does `visualization.py` handle both file-level and entity-level correctly?
- Do navigation tools handle the case where `_find_target_node` returns None?
- Does `analyze_impact` work for both file paths and entity names?

### 10. Import Chain
Verify the full import chain works:
```
mcp_server.py → create_mcp_app() → register_all_tools()
  → navigation.register() → formatting.fmt_*
  → analysis.register() → formatting.fmt_*
  → overview.register() → formatting.fmt_*
  → smart.register() → smart_query (from streamrag/)
  → tracking.register()
  → visualization.register()
```
Check that all imports resolve. Check that `smart_query` module exists and has `parse_query()`.

### 11. Error Handling Gaps
Look for:
- Unhandled exceptions that could crash the MCP server
- Missing try/except around graph operations that could raise
- Any tool that could return None instead of a string
- Division by zero in scoring/ranking code

### 12. Performance Concerns
- Any tools doing O(n²) or worse on the full graph?
- Any tools that load the full graph when they only need a subset?
- Memory leaks (growing lists/dicts that never get cleared)?

### 13. Embedding Model & Index
Read `streamrag/embeddings/model.py` and `streamrag/embeddings/index.py`:
- `get_model()` singleton: Is it thread-safe? Does it handle import failures gracefully (fastembed not installed)?
- `embed_texts()`: Does it handle empty lists? Very long texts? Returns correct shape?
- `node_to_embed_text()`: Does it produce a meaningful text for all node types (`function`, `class`, `method`, `module`, `variable`)?
- `EmbeddingIndex.build_from_graph()`: Does it skip nodes that fail to embed? What if graph has 0 nodes?
- `EmbeddingIndex.search()`: Does it handle empty query? Zero-vector query? Index with 0 entries?
- `EmbeddingIndex.remove_node()`: Verify the swap-with-last logic is correct (updates `_id_to_idx` for swapped node)
- `save()`/`load()` round-trip: Verify node IDs are preserved correctly through `.npz` serialization

### 14. Hybrid Scorer
Read `streamrag/embeddings/scorer.py`:
- Weight constants: Do EMBEDDING_WEIGHT (0.5) + CENTRALITY_WEIGHT (0.3) + LEXICAL_WEIGHT (0.2) sum to 1.0?
- `_embedding_scores()`: Does it handle empty index? Normalize scores correctly?
- `_centrality_scores()`: Is the cache (`_centrality_cache`) invalidated when the graph changes?
- `_lexical_scores()`: Does the keyword extraction handle edge cases (empty query, special characters)?
- `rank_entities()`: Does it handle the case where all scores are 0? Does `top_k` exceed available entities?
- Division by zero: Any `max()` calls that could return 0 used as divisor?

### 15. Injection Gate Logic
Read `streamrag/gating/injection_gate.py`:
- `should_inject_on_read()`: Verify the scoring formula: `cross_callers * 0.4 + cross_callees * 0.3 + len(affected_files) * 0.3`
- Threshold values: HUB_THRESHOLD=3.0, MINI_THRESHOLD=1.0 — are these reasonable for typical projects?
- `classify_query()`: Verify the embedding → regex fallback chain works for:
  - Clear dependency query: "what calls this function" → should be `dependency`/`impact`
  - Clear architectural query: "describe the architecture" → should be `architectural`/`cluster`
  - Simple/unrelated: "fix the typo", "hello" → should be `simple`/`silence`
  - Ambiguous: "who depends on auth" → should fall to regex (margin too small)
- `EMBEDDING_MIN_SIMILARITY=0.50` and `EMBEDDING_MIN_MARGIN=0.05`: Verify these thresholds with the test data:
  ```python
  from streamrag.embeddings.model import embed_texts
  from streamrag.gating.injection_gate import _get_centroids
  import numpy as np
  # Test with: "hello how are you", "what calls this function", "describe the architecture"
  ```
- `_classify_by_regex()`: Order matters — simple checked first (most specific), then architectural, then dependency. Default is "simple". Verify no false matches on common prompts.
- Regex patterns: Confirm all common verb forms are covered (e.g., "affected" matches `affects?|affected`, "depends" matches `depends?`)

### 16. Subsystem Clustering
Read `streamrag/embeddings/cluster.py`:
- `SubsystemClusterer.fit()`: How is `k` determined? Is it reasonable for small graphs (< 10 nodes)?
- `find_clusters_for_query()`: Does it handle empty query? What if no clusters match?
- `Subsystem.format_summary()`: Does it handle nodes that were removed from graph after clustering?
- Memory: Does `fit()` keep a reference to the full embedding matrix?

### 17. Context Format Outputs
Read `streamrag/agent/context_builder.py`:
- `format_hub_context()`: Does it handle files with 0 callers? 0 callees? Does it respect budget?
- `format_impact_context()`: Does it handle node IDs that don't exist in the graph? Budget truncation?
- `format_cluster_context()`: Does it handle empty cluster list? Single cluster? Budget?
- All formatters: Do they produce output that fits within their budget (chars)? Is the budget applied consistently?

### 18. Daemon Embedding Integration
Read `streamrag/daemon.py`, focusing on embedding-related methods:
- `_ensure_embedding_index()`: Lazy init logic — does it build index only once? Does it handle build failure?
- `handle_get_read_context()`: Verify gate silence is respected (returns `{}` when gate says silence)
- `handle_classify_user_prompt()`: Verify the full chain: gate → classify_explore_prompt → impact/cluster → word-match fallback
- `handle_process_change()`: Verify incremental re-embedding works (updates changed nodes in index)
- Cache consistency: Both daemon and hook fallback use `index_{sha256(abspath)[:12]}.npz` — verify hash functions match
- `_try_impact_context()` and `_try_cluster_context()`: Both must call `_ensure_embedding_index()` (not access `_embedding_index` directly)

### 19. Hook Embedding Integration
Read `hooks/scripts/pre_user_prompt.py`:
- `_project_hash()`: Uses `sha256(os.path.abspath(project_dir))[:12]` — must match daemon's hash
- `_get_or_build_index()`: Does it handle missing cache gracefully? Does it build from graph if needed?
- First-use model download: fastembed downloads ~200MB on first use. The hook has a 2s SIGALRM timeout. Verify that the hook degrades gracefully (returns None) if model not yet cached, rather than crashing
- `_fallback_handle()`: Verify the flow: gate → classify_explore_prompt → impact scorer → cluster → None

Read `hooks/scripts/pre_read_context.py`:
- `InjectionGate.should_inject_on_read()` integration: Is it called correctly? Does silence return `{}` or exit early?
- Daemon fast-path: Does it bypass the local gating correctly (daemon handles its own gating)?

### 20. Graceful Degradation
Verify the system works when optional dependencies are missing:
- `fastembed` not installed: All embedding features should gracefully skip (check `HAS_EMBEDDINGS` flag in daemon)
- `scikit-learn` not installed: Clustering should gracefully skip
- `numpy` not installed: `InjectionGate` imports numpy at module level — verify this doesn't crash the daemon or hooks
- Empty embedding cache: First build should work without errors
- Corrupted `.npz` file: `EmbeddingIndex.load()` should handle and return None or rebuild

---

## Output Format

For each check, report:
- **PASS**: What you verified
- **ISSUE [severity]**: Description + exact file:line + suggested fix
  - Severity: CRITICAL (will crash/break), IMPORTANT (wrong behavior), MINOR (cosmetic/improvement)

End with a summary table of all issues found, sorted by severity.
