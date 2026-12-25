# v2-engine: versioning, zones, propagation, debouncing — notes

Scope: streamrag/v2/{versioned_graph,hierarchical_graph,bounded_propagator,debouncer,context_stabilizer,operations}.py
and their call sites in streamrag/daemon.py, streamrag/bridge/_original.py, streamrag/storage/memory.py,
hooks/scripts/on_file_change.py, streamrag/daemon_client.py. Read-only review; nothing in the repo was changed.
All paths relative to <repo>. "Probe" = a read-only in-memory Python snippet I ran
(HOME pointed at a temporary folder, no daemon, no disk state).

## 1. What each piece is

### versioned_graph.py (330 lines)
- VersionedGraph(graph, max_log_size=1000): lock, `_version` int, `_version_vector` {file: version},
  `_operation_log` list of (version, time, GraphOperation), trimmed to 1000 (65-104).
- record_operation bumps the version once PER OPERATION, not per change (89-104).
- get_operations_since, get_file_version (106-117): no caller outside v2 and tests.
- detect_conflicts(base_version, proposed) (119-190): DELETION (error), RENAME (warning), CONCURRENT_EDIT (warning),
  matched by node_id; second loop matches renamed_from against proposed.properties["calls"] (172-188).
- resolve_rename_conflicts / resolve_deletion_conflicts (192-228): no caller outside tests.
- AISessionManager (231-330): start_session takes base version and a FULL graph snapshot (265-270);
  complete_session drops the snapshot, computes drift = version - base (285-287), runs detect_conflicts only when
  proposed_changes is given (292-300); unknown id returns SessionResult(status="error") (282-283).
  Limits: max_age 300 s, max_active 10, enforced only inside start_session (316-330).

### hierarchical_graph.py (191 lines)
- Zone HOT/WARM/COLD; config max_hot_files=10, max_warm_files=50, warm_delay_ms, cold_stale_seconds (20-26).
  max_warm_files, warm_delay_ms, cold_stale_seconds are never read anywhere in the file.
- open_file: is_open=True, promote to HOT, promote cross-file dependency files COLD->WARM, then evict (88-106).
- close_file -> WARM (108-112). access_file only stamps last_access (114-117).
- _evict_hot_if_needed only evicts files that are NOT open (166-178).
- get_update_priority (124-139), get_zone, get_files_by_zone, get_stats: no production caller.

### bounded_propagator.py (232 lines)
- Config: max_sync_updates 5, max_async_updates 50, max_depth 3, sync_timeout_ms 50 (12-22).
- find_affected_files: BFS over incoming edges of every node of the file, depth <= 3 (110-136).
- compute_priority (89-108): depth*20, -100 if in _open_files, -50 if edited < 300 s ago, +30 if "test" in path,
  +50 if "generated" or "build" in path (substring tests).
- propagate (138-203): sort, call update_fn on up to 5 files or until 50 ms elapsed (checked between items only),
  push next 50 on a heap `_async_queue`, list the rest as "deferred" (they are dropped, not stored).
- process_async_queue pops N (205-219). No dedupe, no cap on the heap.
- set_open_files (81-83) has no caller, so open_file_boost never applies. `_recent_edits` (79, 85-87) never pruned.
- `idx` at 175 unused.

### debouncer.py (187 lines)
- DebounceTier IntEnum BUFFER_ONLY=-1, CHARACTER=0 ("Unused", line 11), TOKEN=1, STATEMENT=2, SEMANTIC=3.
- AdaptiveDebouncer: per-keystroke classifier, 9 rules (105-140), char buffer deque(maxlen=1000) (52).
  String tracking has no escape, triple-quote or comment handling (70-76).
- Only the enum is imported by production code (daemon.py:625, 897). AdaptiveDebouncer has no production caller.

### context_stabilizer.py (203 lines)
- ContextStabilizer.get_context: within stability window returns cached StableContext, else calls stable_builder
  (108-149). ONE cache slot, not keyed by file (104, 120-131). assess_token_confidence heuristics (50-87).
- AdaptiveContextStabilizer: window 100..500 ms interpolated from keystroke gaps (157-203); record_keystroke has
  no production caller, so the window stays at min_window_ms = 100 ms (180).

### operations.py (441 lines)
- GraphOp ABC + AddNode, RemoveNode, UpdateNode, RenameNode, MoveNode, AddEdge, RemoveEdge, RetargetEdge,
  SetNodeProperty, OperationBatch (apply all or roll back via inverses, 411-441).
- Production constructs only AddNode, RemoveNode, UpdateNode, OperationBatch (_original.py:513, 560, 631-632, 661, 745).
- RenameNode/MoveNode write graph private indexes directly (173-179, 232-238) and keep the node id, although ids
  are derived from (file, type, name) by _generate_node_id (_original.py:502, 534, 591-594).
- RenameNode stores undeclared attributes _prev_renamed_from / _restore_renamed_from on a dataclass (180-188, 199-200).
- RemoveNode captures only outgoing edges (87): inverse loses incoming edges.
- UpdateNode writes node.properties without touching graph indexes (129-131).

## 2. How it is wired

### Construction / ownership
- Bridge fields default to None/False: _op_log, _last_batch, _op_log_mark, _versioned, _hierarchical, _propagator,
  _propagating (_original.py:130-143). `versioned=True` ctor arg builds VersionedGraph (136-138).
- Daemon assigns them from outside: _enable_v2_features (daemon.py:318-326), _enable_versioned_graph (328-335),
  _enable_hierarchical_graph (337-349), _enable_context_stabilizer (351-357), _enable_session_manager (359-366).
- storage/memory.py also creates VersionedGraph when a saved graph has graph_version (135-143) and writes
  `_version` / `_version_vector` directly; saves version + vector (60-63). Operation log is not saved.
- hooks/scripts/on_file_change.py fallback (daemon unavailable) builds the same three objects in a one-shot process
  (50-67); zone and propagator state die with the process.
- processor.py wrapper forwards attribute get/set to _original (processor.py:183-230), so the assignments land.
- All daemon work runs on the asyncio loop thread: dispatch is called inline (daemon.py:1797), indexing is a
  generator stepped on the loop (474-506), only directory scan and parser start use an executor (557, 770, 1559).
  The two threading.Lock objects (versioned_graph.py:73, 256) therefore guard nothing today.

### In process_change (bridge/_original.py:460-782)
1. Semantic gate early return (482-492): no version bump, no propagation, no zone update.
2. Removals: graph.remove_node first (509), then RemoveNodeOp appended to _op_log (511-515); had_callers captured (504-518).
3. Bulk loading returns through _bulk_add (526-527, 832-863): steps below are all skipped, and any RemoveNodeOp
   already appended stays in _op_log until the next non-bulk call.
4. Additions: AddNodeOp(node) logged after graph.add_node (555-562).
5. Renames: remove old node + add new node, logged as RemoveNodeOp + AddNodeOp (628-634); the GraphOperation is
   update_node with the NEW id and renamed_from (694-704). Body change: UpdateNodeOp with only signature_hash (658-666).
6. _relink_dependents re-resolves other files' references to touched names (731-735, 865-885). This is the step
   that actually keeps dependents correct.
7. OperationBatch built from _op_log, stored in _last_batch, log cleared (737-750). _last_batch has no reader
   outside tests (tests/test_bridge_op_batch.py, tests/test_operations_integration.py:16-18).
8. VersionedGraph.record_operation per GraphOperation (752-755).
9. Propagation, guarded by _propagating (757-776): record_edit, propagate(update_fn=_re_parse_file); for each
   sync-processed file append a fake GraphOperation(node_id="", node_type="propagation") (767-774). try/finally
   only, no except.
10. _hierarchical.open_file(file_path) (778-780). Nothing ever calls close_file.
- _re_parse_file (935-946): reads the file from disk; returns [] if content equals the cached content or hash
  (943-944, comment: "Its links were already refreshed by _relink_dependents"); otherwise recursive process_change.
- remove_file (2174-2202): no version record, no zone or propagator cleanup, no had_callers.

### In the daemon
- Debounce: handle_process_change -> _should_debounce_change (daemon.py:830-832, 890-913) -> _classify_change_tier
  (615-659), a diff-size classifier that only borrows the enum. tier < STATEMENT is stored in _debounce_buffers and
  the handler returns {} (831-832). _debounce_flush_loop every 0.5 s flushes entries older than 0.5 s (1716-1731)
  through _flush_buffered_change (1706-1714) -> _apply_content (533-547). Buffer fields old_content, new_content,
  project_path (903-909) are never read by the flush.
- Propagation loop every 0.2 s: process_async_queue(max_items=5, update_fn=bridge._re_parse_file), then sets
  _dirty and increments _graph_revision unconditionally (1531-1544).
- Sessions: HANDLERS start_session / complete_session (1747-1748); handle_start_session (1493-1501);
  handle_complete_session (1503-1529) calls complete_session(session_id) WITHOUT proposed_changes (1511), although
  daemon_client.complete_session sends them (daemon_client.py:159-169). `result is None` branch (1514) unreachable.
  No caller of daemon_client.start_session/complete_session outside tests.
- Stabilizer: handle_get_read_context (986-1042) -> _try_get_cached_context (1061-1080) calls get_context with
  line=0, column=0, current_token="" and uses only is_within_stability_window; the StableContext built by
  _build_stable_context (1126-1152) is discarded. Cache is one dict _last_read_context (283, 1041).
  invalidate() after a hook change (861-863). get_read_context is reached only from the unregistered
  pre_read_context hook (hooks/hooks.json registers only on_file_change.py and pre_compact.py).
- Zones: access_file from handle_get_read_context (1005-1007) and hooks/scripts/pre_read_context.py:113-114.
- Two counters: daemon._graph_revision (258, 549-551, 613, 715, 784, 1542, 1665) is what ping and snapshot report;
  VersionedGraph.version is exposed as bridge.version (_original.py:167-170) and only persisted.
- _session_changes (293, 855-859, 1456-1458): unrelated to AI sessions despite the name; appended only on the
  immediate hook path; never trimmed.

## 3. Probe results (in-memory, no daemon)
1. 16 files processed with zones on: get_stats -> hot_files 16, warm 0, cold 0, with max_hot_files 10.
2. 16 file adds -> bridge.version 31 (per-op counting).
3. Two edits of a file with 15 dependents: async queue 0 -> 10 -> 20 (same files queued twice); "propagation" ops
   were reported for m0.py, m1.py although project_root did not exist and _re_parse_file returned [].
4. _last_batch for a body edit = [UpdateNode(updates={'signature_hash': ...})].
5. start_session, bridge.remove_file("m0.py"), complete_session -> version unchanged (33 -> 33), status "clean", drift 0.
   complete_session("nope") -> SessionResult(status='error', can_apply=False).
6. _classify_change_tier("def foo():\n    pass\n", "def bar():\n    pass\n") -> 1 (TOKEN, i.e. debounced);
   "x=1\n" -> "x=12\n" -> 1.
7. Rename foo->bar with an outside caller: ops = [update_node, new id, renamed_from='foo', no had_callers].
   Then deleting bar: remove_node with no had_callers (the caller was never relinked to bar).

## 4. Problems (evidence in sections above)
P1 Debounce drops feedback and bookkeeping. Hook edits classed TOKEN/BUFFER_ONLY return {} (daemon.py:831-832);
   the flush path (1706-1714 -> 533-547) skips change summary/BREAKING (848-849), _session_changes (855-859),
   embedding update (840-846) and stabilizer invalidation (862-863). Same-length one-line edits, including a
   rename, are TOKEN (615-659; probe 6). Agent edits are discrete saves, not keystrokes.
P2 Propagation is a costly no-op with misleading output. _re_parse_file returns [] when the dependent is unchanged
   on disk (_original.py:943-944); real relinking is _relink_dependents (735). Yet every semantic change runs the BFS
   (bounded_propagator.py:110-136), up to 5 file reads inline, pushes up to 50 heap entries with no dedupe/cap
   (192-196; probe 3), reports sync_processed regardless (184-186; _original.py:767-774), and the drain loop marks
   the graph dirty and bumps the revision without any change (daemon.py:1541-1542).
P3 An exception inside propagation escapes process_change after the graph was mutated (_original.py:757-776 has no
   except). On the hook path (daemon.py:924-927) _content_hashes, _mark_changed and _record_edit are then skipped and
   dispatch returns {"error"} (1779-1783); on the watcher path _apply_content logs "leaving it out" and returns []
   (542-544) although the file's own nodes were updated.
P4 Zones never demote. open_file on every change (_original.py:779-780), no close_file caller, eviction skips open
   files (hierarchical_graph.py:166-178) -> HOT grows without bound (probe 1). remove_file never clears file state
   (2174-2202). Nothing reads zones or priorities; three config fields unused (24-26). Two different priority
   formulas (hierarchical_graph.py:124-139 vs bounded_propagator.py:89-108).
P5 Version is not a change counter. Not bumped by remove_file (2174-2202; probe 5), bulk index (526-527), gate-only
   changes (482-492); bumped per op (89-104; probe 2); log not persisted while version is (memory.py:60-63, 135-143);
   a second counter _graph_revision is the one clients see (daemon.py:715, 784).
P6 AI sessions cannot detect conflicts as wired. Daemon ignores proposed_changes (1511 vs daemon_client.py:167-168);
   snapshot is a full graph copy that nothing reads (versioned_graph.py:265-270, 286); unknown id yields status
   "error" not an error reply (282-283 vs daemon.py:1514-1515); cleanup only on start (316-330); no client.
P7 Operation batch is inert. Ops are logged after the graph was already mutated directly (509-513, 555-560), so
   OperationBatch._applied is empty and rollback is a no-op (operations.py:423-441); UpdateNode carries only
   signature_hash (661-664) while the real edit rewrites 9 properties (640-657); _last_batch has no reader; bulk path
   leaks RemoveNode ops into the next batch (513 then 526-527). 6 of 9 op classes are never constructed in production.
   RenameNode/MoveNode contradict id derivation and bypass indexes.
P8 Rename and whole-file deletion give no BREAKING note. Rename: update_node, no had_callers (694-704; probe 7);
   _collect_breaking_changes only looks at remove_node (daemon.py:951-963). remove_file builds remove_node ops with
   only name (2180-2185) and its callers ignore the ops (daemon.py:487, 611, 1663).
P9 Dead keystroke machinery. AdaptiveDebouncer (debouncer.py:31-187) and assess_token_confidence /
   AdaptiveContextStabilizer.record_keystroke have no production caller; the stabilizer is a 100 ms single-slot
   timer on an unregistered hook path (daemon.py:1061-1080).
P10 Ownership by private-attribute injection from three places (daemon.py:328-366, on_file_change.py:50-67,
   memory.py:135-143), each helper holding its own graph reference; locks without threads; ImportError guards around
   in-package imports (_original.py:511-515, 558-562, 629-634, 659-666, 738-750; daemon.py:331-335, 339-349, 624-627,
   896-899) that cannot fail in an installed package.
Tests: docs/internal/BUG_AUDIT.md:182-194 already records tautological assertions in tests/v2/test_bounded_propagator.py;
   tests/test_daemon_propagation.py:46 and tests/test_daemon_sessions.py:41, 78, 92 are existence checks. No test
   covers debounced-edit feedback, HOT eviction under process_change, version on deletion, or propagation failure.

## 5. Ambiguities and recommendations
A1 Dependents: propagator re-parse vs _relink_dependents. Recommend _relink_dependents is the only update path;
   delete re-parse propagation; keep a pure `affected_files(file, depth)` query for impact answers.
A2 One revision or two; what counts as a change; survives restart? Recommend one bridge-owned revision, +1 per
   applied change (edit, delete, index batch), persisted with the graph; drop per-op version and version vector
   unless the change journal (A3) needs per-file last revision.
A3 AI sessions: finish or remove. Recommend remove AISessionManager, conflicts, snapshot; replace with a bounded
   change journal and a `changes_since(revision)` query (also replaces _session_changes).
A4 GraphOp/OperationBatch: make transactional or remove. Recommend remove; GraphOperation is the single change record.
A5 Zones: finish (define open/close/demotion and a consumer) or remove. Recommend remove; if recency is wanted keep
   a small LRU of recently edited/read files owned by the daemon.
A6 Debounce hook edits at all? Recommend no: process every hook edit immediately; coalescing is the watcher's poll.
A7 Which entry point is canonical and what side effects each owes (hook, watcher, flush, rescan). Recommend one
   daemon function `apply_change(path, content, source)` that always does hash, revision, journal, embeddings, and
   returns the summary; only the hook returns it to the agent.
A8 Failure inside dependent refresh. Recommend: the edited file's update commits first; dependent refresh errors
   are logged and recorded in the journal, never raised.
A9 Context stabilizer: depends on the fate of read-context injection. Recommend remove with it; if kept, cache by
   (file, revision) instead of a time window.
A10 Rename / file-deletion signalling. Recommend an explicit rename record (old id, new id, callers) and
   had_callers on remove_file, both surfaced as BREAKING.
Also settled by the above: concurrency model = single event-loop thread, so the locks go; V2 wiring = constructor
of the bridge, not external attribute assignment; the fallback hook path runs the bridge without extras.
