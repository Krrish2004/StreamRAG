# StreamRAG v2 Features Implementation Prompt

**Run this in a new Claude Code session from `/Users/krrish/StreamRAG/`**

---

## Context

You are implementing three features for StreamRAG, a Claude Code plugin that builds incremental code graphs. The codebase is at `/Users/krrish/StreamRAG/`. Read `CLAUDE.md` first for project conventions.

**Current benchmark results (v2 branch):**
- With StreamRAG: 88% accuracy, 649s total, 1.47M tokens, 69 turns
- Without StreamRAG: 95% accuracy, 567s total, 2.76M tokens, 85 turns
- StreamRAG saves 47% tokens but adds 14.5% time overhead and loses 7pp accuracy

**Goal:** Close the accuracy gap (88% -> 95%+) and eliminate the time overhead (14.5% -> 0%) while keeping the token savings.

---

## Feature 1: Native Parser Caching (Priority: HIGHEST)

### Problem
Every call to `NativeParserBridge.parse()` sends the full source over the Unix socket, even if the file hasn't changed. On a 50-file project, 95% of files are unchanged on any edit. This adds 14.5% wall-clock overhead.

### Architecture

**Cache location:** Inside `NativeParserBridge` (`streamrag/parsers/bridge.py`), NOT in the daemons. One cache covers all three daemons (TypeScript, Rust, Java).

**Cache key:** SHA256 hash of `source_bytes + file_path`. Do NOT use the existing `signature_hash` — that's per-entity, computed after parsing.

**Cache value:** The raw `List[Dict[str, Any]]` entity list from the daemon response.

**Cache invalidation:** Pure hash-based. If the hash matches, return cached result. If not, parse and update cache. No TTL needed.

### Implementation Plan

**File: `streamrag/parsers/bridge.py`**

1. Add `_cache: Dict[str, List[Dict[str, Any]]]` and `_cache_hashes: Dict[str, str]` to `NativeParserBridge.__init__()`.
   - `_cache` maps `file_path -> entities`
   - `_cache_hashes` maps `file_path -> content_hash`

2. In `parse()`, before calling `_send_request()`:
   ```python
   content_hash = hashlib.sha256(source + file_path.encode()).hexdigest()[:16]
   if self._cache_hashes.get(file_path) == content_hash:
       return self._cache[file_path]
   ```

3. After successful `_send_request()`, store the result:
   ```python
   self._cache[file_path] = entities
   self._cache_hashes[file_path] = content_hash
   ```

4. Add a `clear_cache(file_path: str = None)` method for testing and manual invalidation.

5. Add `cache_stats` property returning `{"hits": int, "misses": int, "size": int}`.

### Key constraints
- Cache must be per-bridge-instance (not global) so different socket connections don't share state
- Use `hashlib.sha256` (already imported in the module's neighbor files)
- Keep cache in memory only — no disk persistence
- Max cache size: 500 files (LRU eviction if exceeded — use `collections.OrderedDict`)

### Tests to write: `tests/test_parser_cache.py`
- `test_cache_hit_returns_same_result` — parse same source twice, second call should not hit daemon
- `test_cache_miss_on_changed_source` — modify source, verify re-parse
- `test_cache_miss_on_different_file_path` — same source, different path
- `test_cache_stats_tracking` — verify hit/miss counts
- `test_cache_lru_eviction` — add 501 files, verify oldest is evicted
- `test_clear_cache` — verify clear works per-file and globally

---

## Feature 2: LLM-Guided Edge Resolution (Priority: HIGH)

### Problem
`_find_target_node()` in `streamrag/bridge.py` resolves edges using 8 tiers of heuristics. When multiple candidates exist (tracked in `_resolution_stats["ambiguous"]`), it picks the best heuristic match. This causes 7pp accuracy loss — missed mentions like `chat_completion`, `llm/models.py`, `google_genai`.

### Architecture

**NOT a real-time LLM call.** StreamRAG runs as a file-watcher daemon — it cannot call Claude during graph updates. Instead:

1. **Collect ambiguous edges** during `_resolve_pending_edges()` into a queue
2. **Expose them via MCP tool** so Claude can resolve them when it runs a query
3. **Cache resolutions** so the same ambiguity is only asked once

### Implementation Plan

**File: `streamrag/bridge.py`**

1. Add `_ambiguous_edges: List[Dict]` to `DeltaGraphBridge.__init__()`. Each entry:
   ```python
   {
       "source_id": str,
       "source_name": str,
       "source_file": str,
       "target_name": str,        # the unresolved name
       "edge_type": str,          # "calls" | "inherits" | "uses"
       "candidates": [            # all candidates found
           {"node_id": str, "name": str, "file": str, "confidence": str}
       ],
       "resolved_id": str | None, # filled after LLM resolution
   }
   ```

2. In `_find_target_node()`, when `candidate_count > 1` (the ambiguous case), append to `_ambiguous_edges` instead of just incrementing `_resolution_stats["ambiguous"]`. Still pick the best heuristic match as the default, but mark it as `"needs_review": True`.

3. Add `get_ambiguous_edges() -> List[Dict]` method that returns unresolved ambiguous edges.

4. Add `resolve_ambiguous_edge(source_id: str, target_name: str, resolved_target_id: str)` method that:
   - Updates the graph edge to point to the resolved target
   - Removes the entry from `_ambiguous_edges`
   - Adds to `_resolution_cache: Dict[str, str]` mapping `(source_file, target_name) -> resolved_id`

5. In `_find_target_node()`, check `_resolution_cache` before heuristic resolution:
   ```python
   cache_key = f"{current_file}:{name}"
   if cache_key in self._resolution_cache:
       cached_id = self._resolution_cache[cache_key]
       node = self.graph.get_node(cached_id)
       if node:
           self._last_confidence = "high"
           return node
   ```

**File: `streamrag/skills/streamrag-context.py` (or equivalent MCP tool)**

6. Add a section to the context output that lists ambiguous edges when present:
   ```
   ## Ambiguous Edges (needs resolution)
   - `UserService.create_user` calls `validate` — candidates: utils.py:validate (high), models.py:BaseModel.validate (medium)
   ```

7. The LLM (Claude) sees this in context and can call a `resolve_edge` tool or the resolution happens implicitly when Claude reads the files and the answer becomes clear.

**File: `streamrag/smart_query.py` (or MCP tool handler)**

8. Add a `resolve_ambiguous` query type:
   ```python
   def handle_resolve_ambiguous(self, source_name: str, target_name: str, chosen_target: str):
       """Called by Claude to resolve an ambiguous edge."""
       # Find the edge, update it, cache the resolution
   ```

### Key constraints
- Never block graph updates waiting for LLM resolution
- The heuristic best-guess is still applied immediately — LLM resolution is a refinement
- Cache resolutions per `(source_file, target_name)` — they persist for the session
- Limit `_ambiguous_edges` queue to 100 entries (drop oldest if exceeded)
- Do NOT call any external API from the bridge — the bridge is a daemon component

### Tests to write: `tests/test_llm_resolution.py`
- `test_ambiguous_edges_collected` — create scenario with 2+ candidates, verify edge is queued
- `test_resolve_ambiguous_edge_updates_graph` — resolve an edge, verify graph is updated
- `test_resolution_cache_hit` — resolve once, verify same name uses cached resolution
- `test_heuristic_still_applied_when_ambiguous` — verify best-guess edge exists even before resolution
- `test_ambiguous_queue_size_limit` — add 101 entries, verify oldest dropped
- `test_resolve_nonexistent_edge_is_noop` — resolve an edge that doesn't exist

---

## Feature 3: Semantic Embeddings for Cross-File Matching (Priority: MEDIUM)

### Problem
`_path_similarity()` scores cross-file candidates by shared directory prefix only. This fails when related code lives in different directories (e.g., `api/utils/credits.py` called from `api/services/text.py` — shared prefix is only `api/`). Test 03 (refactor impact) scored 60% because of this.

### Architecture

**NOT neural embeddings.** Using an embedding model would add latency and dependencies. Instead, implement **structural similarity scoring** using code-level signals:

1. **Import affinity** — files that import from each other are strongly related
2. **Co-reference frequency** — files that reference the same entities are related
3. **Call graph proximity** — BFS distance in the call graph
4. **Naming similarity** — Levenshtein/Jaccard on entity names

### Implementation Plan

**File: `streamrag/similarity.py` (NEW)**

1. Create `EntitySimilarityScorer` class:
   ```python
   class EntitySimilarityScorer:
       def __init__(self, graph: LiquidGraph):
           self._graph = graph
           self._import_index: Dict[str, Set[str]] = {}  # file -> imported files
           self._coref_index: Dict[str, Set[str]] = {}   # entity_name -> files referencing it

       def build_indexes(self) -> None:
           """Build import and co-reference indexes from graph."""

       def score(self, source_file: str, candidate_node: GraphNode) -> float:
           """Score a candidate node for cross-file edge resolution.
           Returns 0.0-1.0 score combining multiple signals."""

       def _import_affinity(self, file_a: str, file_b: str) -> float:
           """1.0 if file_a imports from file_b, 0.5 if transitive, 0.0 otherwise."""

       def _coref_frequency(self, entity_name: str, file_a: str, file_b: str) -> float:
           """Score based on how many shared entity references exist between files."""

       def _graph_distance(self, file_a: str, file_b: str) -> float:
           """1.0 / (1 + BFS_distance) between files in call graph."""

       def _name_similarity(self, name_a: str, name_b: str) -> float:
           """Jaccard similarity on character trigrams of entity names."""
   ```

2. Scoring formula:
   ```python
   score = (
       0.4 * import_affinity +
       0.25 * coref_frequency +
       0.2 * graph_distance +
       0.1 * name_similarity +
       0.05 * path_similarity  # keep existing signal but downweight
   )
   ```

**File: `streamrag/bridge.py`**

3. In `DeltaGraphBridge.__init__()`, create `self._similarity_scorer = None`.

4. After graph is populated (end of `process_change()` when new files are added), rebuild scorer indexes:
   ```python
   if self._similarity_scorer is None:
       from streamrag.similarity import EntitySimilarityScorer
       self._similarity_scorer = EntitySimilarityScorer(self.graph)
   if new_entities_added:
       self._similarity_scorer.build_indexes()
   ```

5. In `_find_target_node()`, replace `_path_similarity()` usage in cross-file candidate scoring (tiers 4 and 7) with `self._similarity_scorer.score()` when available:
   ```python
   # OLD:
   best = max(candidates, key=lambda n: _path_similarity(current_file, n.file_path))

   # NEW:
   if self._similarity_scorer:
       best = max(candidates, key=lambda n: self._similarity_scorer.score(current_file, n))
   else:
       best = max(candidates, key=lambda n: _path_similarity(current_file, n.file_path))
   ```

### Key constraints
- No external dependencies (no numpy, no ML libraries)
- Index rebuild must be < 50ms for 500-node graphs
- Use lazy initialization — don't build indexes until first cross-file resolution
- Keep `_path_similarity()` as fallback when scorer is not initialized
- BFS distance capped at depth 5 to avoid expensive traversals
- All scores normalized to 0.0-1.0 range

### Tests to write: `tests/test_similarity.py`
- `test_import_affinity_direct` — file A imports from B, score should be 1.0
- `test_import_affinity_transitive` — A imports B, B imports C, A->C should be 0.5
- `test_import_affinity_none` — unrelated files, score should be 0.0
- `test_coref_frequency` — files sharing 3+ entity references score higher than files sharing 1
- `test_graph_distance_adjacent` — files with direct call edges score higher
- `test_graph_distance_far` — files 4 hops apart score near 0
- `test_name_similarity` — `validate_user` vs `validate_input` should score > 0.5
- `test_combined_score_prefers_imported` — import affinity should dominate over path similarity
- `test_scorer_with_empty_graph` — should return 0.0, not crash
- `test_index_rebuild_performance` — 500 nodes should rebuild in < 50ms

---

## Implementation Order

1. **Feature 1 (Caching)** first — it's isolated, low risk, and immediately measurable
2. **Feature 3 (Similarity)** second — improves edge resolution, which Feature 2 builds on
3. **Feature 2 (LLM Resolution)** third — depends on understanding which edges are truly ambiguous after better scoring

## Code Review Checkpoints

After completing each feature, run these verification steps:

### After Feature 1 (Caching):
```bash
# 1. Run all existing tests (must stay at 868+ passing)
python -m pytest tests/ -x -q

# 2. Run new cache tests
python -m pytest tests/test_parser_cache.py -v

# 3. Run synthetic benchmark to verify no regression
python3 benchmarks/compare_with_without.py

# 4. Verify cache is actually being used — add temporary logging
# Look for cache hit ratio in test output
```

**Review checklist:**
- [ ] Cache key includes both source content AND file_path
- [ ] LRU eviction works at 500 entries
- [ ] Cache is per-bridge-instance, not global
- [ ] No race conditions (bridge is single-threaded, but verify)
- [ ] `clear_cache()` works for both per-file and global
- [ ] Existing tests still pass with identical results (cache is transparent)

### After Feature 3 (Similarity):
```bash
# 1. Run all tests
python -m pytest tests/ -x -q

# 2. Run new similarity tests
python -m pytest tests/test_similarity.py -v

# 3. Run synthetic benchmark — accuracy should improve
python3 benchmarks/compare_with_without.py

# 4. Check edge resolution stats
python3 -c "
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange
b = DeltaGraphBridge()
# ... load test project and check _resolution_stats
"
```

**Review checklist:**
- [ ] No external dependencies added
- [ ] Index rebuild is lazy (only when needed)
- [ ] BFS distance capped at depth 5
- [ ] Handles empty graph without crashing
- [ ] `_path_similarity()` fallback still works when scorer is None
- [ ] Scorer is rebuilt when new files are added (not stale indexes)
- [ ] All scores normalized 0.0-1.0

### After Feature 2 (LLM Resolution):
```bash
# 1. Run all tests
python -m pytest tests/ -x -q

# 2. Run new resolution tests
python -m pytest tests/test_llm_resolution.py -v

# 3. Load a real project and check ambiguous edges
python3 -c "
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange
import os
b = DeltaGraphBridge()
# Load Incredible-API files
project = '/Users/krrish/Incredible/Incredible-API'
for root, dirs, files in os.walk(os.path.join(project, 'api')):
    for f in files:
        if f.endswith('.py'):
            path = os.path.join(root, f)
            rel = os.path.relpath(path, project)
            content = open(path).read()
            b.process_change(CodeChange(rel, '', content))
print(f'Ambiguous edges: {len(b.get_ambiguous_edges())}')
print(f'Resolution stats: {b._resolution_stats}')
for e in b.get_ambiguous_edges()[:5]:
    print(f'  {e[\"source_name\"]} -> {e[\"target_name\"]}: {len(e[\"candidates\"])} candidates')
"
```

**Review checklist:**
- [ ] Ambiguous edges are collected but don't block graph updates
- [ ] Heuristic best-guess is still applied immediately
- [ ] Resolution cache persists across `process_change()` calls
- [ ] Queue limited to 100 entries
- [ ] `resolve_ambiguous_edge()` actually updates the graph edge
- [ ] No LLM/API calls from the bridge module

### Final Integration Check:
```bash
# Deploy to plugin directory
rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' \
  /Users/krrish/StreamRAG/streamrag/ /Users/krrish/.claude/streamrag/StreamRAG/streamrag/

# Run full test suite one final time
python -m pytest tests/ -x -q

# Run real benchmark (takes ~20 min)
python3 benchmarks/benchmark_real.py --project-dir /Users/krrish/Incredible/Incredible-API
```

**Target metrics after all 3 features:**
- Accuracy: 95%+ (up from 88%)
- Time overhead: < 5% (down from 14.5%)
- Token savings: maintained at ~47%
- All 868+ tests passing

---

## Files Modified Summary

| File | Feature | Change |
|------|---------|--------|
| `streamrag/parsers/bridge.py` | 1 | Add cache to `NativeParserBridge.parse()` |
| `streamrag/bridge.py` | 2, 3 | Ambiguous edge collection, similarity scorer integration |
| `streamrag/similarity.py` | 3 | NEW — `EntitySimilarityScorer` class |
| `tests/test_parser_cache.py` | 1 | NEW — 6 cache tests |
| `tests/test_llm_resolution.py` | 2 | NEW — 6 resolution tests |
| `tests/test_similarity.py` | 3 | NEW — 10 similarity tests |

**Do NOT modify:** daemon source code (parsers/typescript/, parsers/rust/, parsers/java/), models.py, protocol.py, graph.py.
