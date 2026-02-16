# StreamRAG V2 Full Integration Design

## Summary

Wire all 6 disconnected V2 modules into the daemon and bridge: AdaptiveDebouncer, ContextStabilizer, async propagation queue, AISessionManager, OperationBatch, and SemanticPath/ScopeAwareExtractor.

## Phase 1: Wire Disconnected V2 Into Daemon

### 1A. Diff-Based Debouncer in daemon.py

Add `_file_debouncers: Dict[str, Tuple[AdaptiveDebouncer, float]]` to `StreamRAGDaemon.__init__()`.

In `handle_process_change()`:
- Compute diff between old content (`bridge._file_contents.get(file_path)`) and new content
- Map diff to tier: 1-char -> TOKEN (50ms), multi-char single-line -> STATEMENT (200ms), multi-line or save -> SEMANTIC (immediate)
- If tier < STATEMENT, buffer the change, return `{}`
- If tier >= STATEMENT, flush buffer and call `bridge.process_change()`
- Add `_debounce_flush_task()` that flushes stale buffers after 500ms inactivity

### 1B. AdaptiveContextStabilizer in daemon.py

Add `_context_stabilizer: AdaptiveContextStabilizer` to `__init__()`.

In `handle_get_read_context()`:
- Use `stabilizer.get_context(file_path, line=0, column=0, current_token="", stable_builder=_build_context)`
- Within stability window (100-500ms adaptive), return cached context
- In `handle_process_change()`, call `stabilizer.invalidate()` after processing

### 1C. Async Propagation Queue Drain

In `run()`, add `self._propagation_task = asyncio.create_task(self._periodic_propagation_loop())`.

Loop every 200ms: if `bridge._propagator.async_queue_size > 0`, call `bridge._propagator.process_async_queue(max_items=5, update_fn=bridge._re_parse_file)`.

### 1D. AISessionManager + RPC Handlers

In `_load_or_create_bridge()`, create `AISessionManager(bridge._versioned)` stored as `self._session_manager`.

New HANDLERS entries:
- `"start_session"` -> returns `{session_id, base_version}`
- `"complete_session"` -> accepts `session_id` + `proposed_changes`, returns SessionResult

New client methods in `daemon_client.py`: `start_session()`, `complete_session()`.

## Phase 2: OperationBatch in Bridge

### 2A. Generate V2 GraphOps in process_change()

In step 3 (removals): create `RemoveNode(node_id=...)`, append to `_op_log`.
In step 4 (additions): create `AddNode(node=..., edges=...)`, append to `_op_log`.
In step 5 (modifications): create `UpdateNode(node_id=..., updates=...)`, append to `_op_log`.

### 2B. Wrap in OperationBatch

Wrap all ops from a single `process_change()` in `OperationBatch(ops)`. Call `batch.apply(graph)`. If fail, `batch.rollback(graph)`. Store as `_last_batch`.

## Phase 3: SemanticPath Integration

### 3A. Dual Extraction

In `bridge._extract()`, for Python files, also run `ScopeAwareExtractor(file_path).extract(source, file_path)`. Store in `_semantic_paths: Dict[str, List[SemanticPath]]`.

### 3B. Enhanced Name Resolution

In `bridge._find_target_node()`, when scope chain available, call `resolve_name()` before heuristic fallback.

## Files Modified

| File | Changes |
|------|---------|
| `streamrag/daemon.py` | Debouncer, context stabilizer, propagation loop, session manager, 2 RPC handlers |
| `streamrag/bridge.py` | V2 GraphOps in _op_log, OperationBatch wrapping, _semantic_paths, dual extraction, enhanced resolution |
| `streamrag/daemon_client.py` | start_session(), complete_session() |

## Testing

- All 715 existing tests must pass
- New integration tests: debouncer tier classification, context stability caching, async queue drain, session conflict detection, OperationBatch rollback
