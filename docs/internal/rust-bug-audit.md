# StreamRAG Rust Bug Audit

**Date:** 2026-02-15
**Scope:** All 8 crates in the workspace
**Status:** 616 tests passing, 0 clippy warnings before this audit

---

## Summary

| Severity | Count | Status |
|----------|-------|--------|
| CRITICAL | 3 | To Fix |
| HIGH | 11 | To Fix |
| MEDIUM | 16 | To Fix |
| LOW | 10 | Defer |

---

## CRITICAL Bugs

### C1: `add_node` overwrites without cleaning stale index entries
- **Crate:** `streamrag-core` | **File:** `graph.rs:54-68`
- **Description:** `add_node` inserts into secondary indexes (`nodes_by_file`, `nodes_by_type`, `nodes_by_name`) without removing old entries when overwriting an existing node ID. Stale dangling references persist in all three indexes.
- **Impact:** Every index-based lookup can return incorrect results.
- **Fix:** Check for existing node and clean old index entries before inserting new ones.

### C2: `RemoveNode::apply()` loses incoming edges on rollback
- **Crate:** `streamrag-v2` | **File:** `operations.rs:100-105`
- **Description:** Only outgoing edges are captured before removal. `graph.remove_node()` cascade-deletes both directions, but the inverse `AddNode` only restores outgoing edges.
- **Impact:** Any rollback involving `RemoveNode` silently loses incoming edges.
- **Fix:** Also capture incoming edges before removal and restore them in the inverse.

### C3: `truncate_output` panics on multi-byte UTF-8 strings
- **Crate:** `streamrag-hooks` | **Files:** `pre_explore_redirect.rs:116`, `pre_user_prompt.rs:59`
- **Description:** `&output[..MAX_OUTPUT_CHARS]` slices at a byte index. Multi-byte UTF-8 characters cause a panic if the boundary falls mid-character.
- **Impact:** Runtime panic in hook code on any non-ASCII content.
- **Fix:** Use `is_char_boundary()` to find the nearest valid boundary.

---

## HIGH Bugs

### H1: `get_node_mut` allows corrupting indexes via direct mutation
- **Crate:** `streamrag-core` | **File:** `graph.rs:177-179`
- **Description:** Returns `&mut GraphNode`, allowing mutation of `name`/`file_path`/`node_type` without updating secondary indexes.
- **Fix:** Document restriction, or provide a dedicated `update_node` method that keeps indexes consistent.

### H2: `compute_delta` drops duplicate entity names
- **Crate:** `streamrag-core` | **File:** `bridge.rs:160-163`
- **Description:** `HashMap::collect()` silently keeps only the last entity when names collide (overloaded functions, same-name class+function).
- **Fix:** Use a `Vec`-based grouping or detect collisions.

### H3: Rename path loses all incoming edges permanently
- **Crate:** `streamrag-core` | **File:** `bridge.rs:334-347`
- **Description:** `remove_node` cascade-deletes all edges, but only outgoing edges are re-created by `resolve_pending_edges`.
- **Fix:** Capture incoming edges before removal and re-create them pointing to the new node ID.

### H4: `is_semantic_change` returns false on parse failure, caching broken content
- **Crate:** `streamrag-core` | **File:** `bridge.rs:132-135`
- **Description:** When extractor returns empty for non-empty content, the graph retains stale nodes while content cache updates to the broken content. Can create a stuck state.
- **Fix:** Keep old content in cache when new content fails to parse.

### H5: `RenameNode::inverse()` doesn't undo `renamed_from` property
- **Crate:** `streamrag-v2` | **File:** `operations.rs:247-269`
- **Description:** Forward adds `renamed_from` property; inverse just swaps names without removing it.
- **Fix:** Track and restore the previous state of `renamed_from` in the inverse.

### H6: `start_session()` TOCTOU race between version read and snapshot
- **Crate:** `streamrag-v2` | **File:** `versioned_graph.rs:418-419`
- **Description:** Version read and graph snapshot use different locks at different times. A concurrent mutation between them causes inconsistency.
- **Fix:** Acquire both locks atomically with consistent ordering.

### H7: `BoundedPropagator::find_affected_files()` uses wrong graph for edges
- **Crate:** `streamrag-v2` | **File:** `bounded_propagator.rs:235`
- **Description:** Uses `self.graph.get_incoming_edges()` instead of `g.get_incoming_edges()` when an external graph is passed.
- **Fix:** Change `self.graph` to `g` on that line.

### H8: `find_body_end` gives wrong `line_end` for Variable entities
- **Crate:** `streamrag-extract` | **File:** `regex_base.rs:47-65, 298`
- **Description:** For typedefs/defines without braces, `find_body_end` picks up unrelated braces later in the file. The `Variable` special-case only triggers when `line_end == line_start`.
- **Fix:** Always use match end line for `EntityType::Variable` (remove the `line_end == line_start` condition).

### H9: Daemon `Shutdown` handler does not stop the server
- **Crate:** `streamrag-daemon` | **File:** `server.rs:295-301`
- **Description:** Returns "shutdown acknowledged" but the accept loop continues. Daemon becomes unkillable through the API.
- **Fix:** Add a shutdown signal channel (e.g., `tokio::sync::watch`) and select on it in the accept loop.

### H10: `is_running()` wastes daemon connections, TOCTOU race
- **Crate:** `streamrag-daemon` | **File:** `client.rs:84-89` + all hooks + `main.rs`
- **Description:** Opens a connection without sending data (daemon waits 10s). Subsequent `send()` opens another connection. TOCTOU race between check and use.
- **Fix:** Remove `is_running()` checks; just call `send()` directly and handle connection errors.

### H11: CLI sends NL query as daemon command name
- **Crate:** `streamrag` (binary) | **File:** `main.rs:138`
- **Description:** `run_query` sends the natural language query string as a command name to the daemon, which only handles structured commands. Always fails, falls through to disk fallback.
- **Fix:** Classify the query client-side first using `classify_query()`, then send structured command to daemon.

---

## MEDIUM Bugs

### M1: `evict_file_cache` non-deterministic eviction order
- **Crate:** `streamrag-core` | **File:** `bridge.rs:1410-1418`
- **Description:** `HashMap` iteration order is random; may evict the just-cached entry.
- **Fix:** Use `IndexMap` or LRU cache.

### M2: `find_reverse_import_links` matches by bare name only
- **Crate:** `streamrag-core` | **File:** `bridge.rs:438-454`
- **Description:** Matches import nodes by `entity_name` without checking module context.
- **Fix:** Also verify the module path could plausibly refer to the entity's file.

### M3: `update_module_file_index` drops colliding suffix mappings
- **Crate:** `streamrag-core` | **File:** `bridge.rs:1445-1469`
- **Description:** Only keeps first file for each suffix. Collisions recorded but never used.
- **Fix:** Use `HashMap<String, Vec<String>>` for multi-file disambiguation.

### M4: `add_edge` allows duplicate and dangling edges
- **Crate:** `streamrag-core` | **File:** `graph.rs:124-133`
- **Description:** No duplicate check and no node existence validation.
- **Fix:** Add duplicate check in `add_edge` and validate node existence.

### M5: Modification path doesn't clear stale Import/Uses/Defines edges
- **Crate:** `streamrag-core` | **File:** `bridge.rs:358-381`
- **Description:** Only Calls, Inherits, UsesType, DecoratedBy edges are cleared on modification.
- **Fix:** Also clear Imports, Uses, and Defines edge types.

### M6: `update_dependency_index` never removes stale entries
- **Crate:** `streamrag-core` | **File:** `bridge.rs:1422-1442`
- **Description:** Dependency index grows monotonically, accumulating stale entries that degrade impact analysis precision.
- **Fix:** Remove all entries referencing the changed file before adding new ones.

### M7: `tier_triggers` counts before `force_flush` upgrade
- **Crate:** `streamrag-v2` | **File:** `debouncer.rs:177-181`
- **Description:** Stats map is incremented with pre-upgrade tier, but the returned tier may be different.
- **Fix:** Move `tier_triggers` increment after the `force_flush` upgrade.

### M8: `IncrementalShadowAST::update()` off-by-one in `affected_end`
- **Crate:** `streamrag-v2` | **File:** `shadow_ast.rs:248`
- **Description:** `affected_start` is converted to 1-indexed but `affected_end` is not.
- **Fix:** Apply consistent indexing conversion.

### M9: Stale cached regions when line counts change
- **Crate:** `streamrag-v2` | **File:** `shadow_ast.rs:255-263`
- **Description:** Cached regions past the change have stale line numbers after insertions/deletions.
- **Fix:** Shift line numbers of cached regions by the delta.

### M10: `graph_dir()` panics if HOME is not set
- **Crate:** `streamrag-storage` | **File:** `paths.rs:7`
- **Description:** `dirs::home_dir().expect(...)` panics in containers/CI without HOME.
- **Fix:** Return `Result<PathBuf, ...>` instead.

### M11: Session ID path traversal vulnerability
- **Crate:** `streamrag-storage` | **File:** `paths.rs:12-18`
- **Description:** Session ID with `../` can escape the intended directory.
- **Fix:** Sanitize session IDs to reject path separators and `..` components.

### M12: `on_file_change` always sends empty `old_content`
- **Crate:** `streamrag-hooks` | **File:** `on_file_change.rs:142-149`
- **Description:** Always passes `""` for old content. Bridge may treat every edit as a full file creation.
- **Fix:** Document that the daemon handles old content via its own cache.

### M13: `generate_dot` discards filtered files set
- **Crate:** `streamrag-query` | **File:** `visualize.rs:146-153`
- **Description:** Discards `_f` from `filter_to_target` result, unlike `generate_mermaid`.
- **Fix:** Apply the same pattern: `files = f; file_edges = e;`.

### M14: `pre_user_prompt` hook runs when `hook_event_name` is None
- **Crate:** `streamrag-hooks` | **File:** `pre_user_prompt.rs:103-108`
- **Description:** Missing event name allows the hook to execute when it should be a no-op.
- **Fix:** Default to no-op when event name is missing.

### M15: `resolve_name` regex fallback uses unescaped user input
- **Crate:** `streamrag-query` | **File:** `commands.rs:98`
- **Description:** User input like `".*"` matches everything in the graph.
- **Fix:** Use `regex::escape(name)` before passing to `query_regex`.

### M16: `extract_calls` in Python walks into nested functions
- **Crate:** `streamrag-extract` | **File:** `python.rs:761-827`
- **Description:** Calls from nested function definitions are attributed to the parent function.
- **Fix:** Skip traversal into `function_definition` and `class_definition` child nodes.

---

## LOW Bugs (Deferred)

### L1: O(N) full graph scan per entity reference (performance)
- `streamrag-core` | `bridge.rs:1123+`

### L2: `resolve_pending_edges` duplicates work from `create_first_pass_edges`
- `streamrag-core` | `bridge.rs:416-424`

### L3: Nested template literal stripping limitation
- `streamrag-extract` | `regex_base.rs:17-30`

### L4: `find_body_end` negative depth on unmatched `}`
- `streamrag-extract` | `regex_base.rs:47-65`

### L5: `apply_scoping` only uses Class as scope container
- `streamrag-extract` | `regex_base.rs:131-163`

### L6: `cleanup_stale()` unwrap on NaN comparison
- `streamrag-v2` | `versioned_graph.rs:519`

### L7: `UpdateNode`/`SetNodeProperty` inverse uses Null instead of delete
- `streamrag-v2` | `operations.rs:175-194, 531-542`

### L8: `detect_conflicts()` substring matching false positives
- `streamrag-v2` | `versioned_graph.rs:268-270`

### L9: `normalize_paths` returns relative path in `abs_file_path`
- `streamrag-hooks` | `on_file_change.rs:70-90`

### L10: `set_var`/`remove_var` thread-safety in hook tests
- `streamrag-hooks` | all hook test files
