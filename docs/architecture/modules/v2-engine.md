# Versioning, zones, propagation and debouncing

This module is six files in `streamrag/v2/`. They count graph versions, sort files into zones, re-parse files that
depend on an edited file, classify edits for debouncing, cache read context, and describe graph changes as objects.
The bridge (`streamrag/bridge/_original.py`), the daemon (`streamrag/daemon.py`), storage (`streamrag/storage/memory.py`)
and the edit hook (`hooks/scripts/on_file_change.py`) import them. In the target design the whole package is deleted (D-22).

| File | Lines | What it holds |
|---|---|---|
| `streamrag/v2/versioned_graph.py` | 330 | `VersionedGraph`: a version counter, a version per file and an operation log. `AISessionManager`: sessions that compare a start version with an end version |
| `streamrag/v2/hierarchical_graph.py` | 191 | `HierarchicalGraph`: files sorted into three zones, HOT, WARM and COLD |
| `streamrag/v2/bounded_propagator.py` | 232 | `BoundedPropagator`: finds files that link to an edited file and calls a function on some of them |
| `streamrag/v2/debouncer.py` | 187 | `DebounceTier`, an enum of five levels, and `AdaptiveDebouncer`, a classifier of single keystrokes |
| `streamrag/v2/context_stabilizer.py` | 203 | `ContextStabilizer` and `AdaptiveContextStabilizer`: a time window in which a cached context is reused |
| `streamrag/v2/operations.py` | 441 | Nine `GraphOp` classes with `apply` and `inverse`, and `OperationBatch`, which applies a list or rolls it back |

The package also contains `shadow_ast.py` and `semantic_path.py` (`streamrag/v2/__init__.py:8-9`). They belong to
Python extraction and are described in [python-extraction.md](python-extraction.md).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-v2-engine-dark.webp">
  <img alt="The target design, not built. Five boxes stand for the deleted parts of streamrag/v2. Arrows lead from four of them to what takes over: versions and AI sessions to the revision and the journal, the propagator to relinking, the debouncer to ingest, the operation batch to ChangeSet. The fifth box, zones and the stabilizer, has no arrow: nothing new takes its place." src="../figures/m-v2-engine-light.webp">
</picture>

## Today

### How the parts are attached

1. The bridge declares the fields `_op_log`, `_last_batch`, `_op_log_mark`, `_versioned`, `_hierarchical`,
   `_propagator` and `_propagating` (`streamrag/bridge/_original.py:130-143`). All start empty, with one exception:
   the constructor argument `versioned` makes the bridge build its own `VersionedGraph` (`streamrag/bridge/_original.py:136-138`).
   The daemon does not pass it (`streamrag/daemon.py:312`).
2. When the daemon loads or creates a bridge it calls `_enable_v2_features` (`streamrag/daemon.py:297-301`). That
   assigns a `VersionedGraph` to `bridge._versioned` (`streamrag/daemon.py:328-335`), a `HierarchicalGraph` and a
   `BoundedPropagator` to `bridge._hierarchical` and `bridge._propagator` (`streamrag/daemon.py:337-349`), an
   `AdaptiveContextStabilizer` to the daemon (`streamrag/daemon.py:351-357`) and an `AISessionManager` to the daemon
   (`streamrag/daemon.py:359-366`).
3. Storage builds a `VersionedGraph` itself when a saved graph contains `graph_version`, and writes the private
   fields `_version` and `_version_vector` (`streamrag/storage/memory.py:135-143`). It saves the version and the
   per-file versions, but not the operation log (`streamrag/storage/memory.py:60-63`).
4. The edit hook, when it runs without a daemon, builds three of these objects in its own short process: a
   `VersionedGraph`, a `HierarchicalGraph` and a `BoundedPropagator` (`hooks/scripts/on_file_change.py:50-67`).
5. Most imports of these six files from the bridge and the daemon sit in `try ... except ImportError`
   (`streamrag/bridge/_original.py:511-515, 558-562, 629-634, 659-666, 738-750`; `streamrag/daemon.py:331-335, 339-349, 353-357, 362-366,
   624-627, 896-899`). Three imports have no guard: `streamrag/bridge/_original.py:137`, `streamrag/daemon.py:1144` and `streamrag/storage/memory.py:139`.

### One edit through the bridge

`DeltaGraphBridge.process_change` (`streamrag/bridge/_original.py:460-782`) touches this module in the following order.

1. **Early return.** When the edit changes no entity, the function returns an empty list
   (`streamrag/bridge/_original.py:482-492`). No version is recorded, no propagation runs and no zone changes.
2. **Removals.** The node is removed from the graph first (`streamrag/bridge/_original.py:509`). A `RemoveNode` object is then appended
   to `_op_log` (`streamrag/bridge/_original.py:511-513`).
3. **Bulk loading.** During the first index the function returns through `_bulk_add` (`streamrag/bridge/_original.py:526-527`). Steps 4
   to 9 below are skipped. The first index sets this flag (`streamrag/daemon.py:492-503`).
4. **Additions and changes.** An `AddNode` object is logged after `graph.add_node` (`streamrag/bridge/_original.py:555-560`). A rename is
   logged as `RemoveNode` plus `AddNode` (`streamrag/bridge/_original.py:628-632`). A body change rewrites eleven fields of the node in
   place, two line numbers and nine properties (`streamrag/bridge/_original.py:640-656`), and logs an `UpdateNode` that carries only
   `signature_hash` (`streamrag/bridge/_original.py:661-664`).
5. **Relinking.** `_relink_dependents` resolves again the references that other files hold to the touched names
   (`streamrag/bridge/_original.py:731-735, 865-885`). This step, not propagation, is what refreshes the links of dependent files.
6. **Operation batch.** The logged objects are wrapped in an `OperationBatch`, stored in `_last_batch`, and the log
   is cleared (`streamrag/bridge/_original.py:737-748`). The batch is never applied, and nothing reads `_last_batch`: the name occurs
   only where it is declared and assigned (`streamrag/bridge/_original.py:131, 745`).
7. **Version.** `VersionedGraph.record_operation` is called once per `GraphOperation` collected so far
   (`streamrag/bridge/_original.py:752-755`). The `propagation` entries of step 8 are appended later and are not counted. Each call adds 1 to the version, stores the version under the file's path and appends to a
   log capped at 1,000 entries (`streamrag/v2/versioned_graph.py:65, 89-104`).
8. **Propagation.** `BoundedPropagator.propagate` runs with `_re_parse_file` as its update function
   (`streamrag/bridge/_original.py:757-766`). It walks incoming links breadth-first to a depth of 3 (`streamrag/v2/bounded_propagator.py:17, 110-136`),
   sorts the files by a priority formula (`streamrag/v2/bounded_propagator.py:89-108, 161-170`), calls the update function on at most
   5 files or until 50 ms have passed (`streamrag/v2/bounded_propagator.py:15, 18, 177-187`), pushes the next 50 on a heap
   (`streamrag/v2/bounded_propagator.py:16, 193-196`) and lists the rest as deferred without storing them
   (`streamrag/v2/bounded_propagator.py:199-201`). For each file in the first group the bridge appends an operation with
   `node_type="propagation"` and an empty `node_id` to its result (`streamrag/bridge/_original.py:768-774`). The daemon filters these
   out again (`streamrag/daemon.py:743, 935`).
9. **What the update function does.** `_re_parse_file` reads the dependent file from disk. It returns an empty list
   when the file cannot be read, or when its content or its hash equals what the bridge already holds
   (`streamrag/bridge/_original.py:937-944`). The comment on line 944 says the links "were already refreshed by
   _relink_dependents". Only a dependent whose content on disk differs goes through `process_change` again
   (`streamrag/bridge/_original.py:945-946`).
10. **Zone.** `HierarchicalGraph.open_file` marks the file open and moves it to HOT, moves files it depends on from
    COLD to WARM, then evicts (`streamrag/bridge/_original.py:778-780`; `streamrag/v2/hierarchical_graph.py:88-106`). Eviction skips open files
    (`streamrag/v2/hierarchical_graph.py:166-178`). `close_file` (`streamrag/v2/hierarchical_graph.py:108-112`) has no caller outside tests.

`remove_file` removes a file's nodes and the bridge's caches for it (`streamrag/bridge/_original.py:2174-2202`). It records no version
and clears no zone or propagator state.

### In the daemon

1. **Debouncing.** `handle_process_change` serves the edit hook. It calls `_should_debounce_change`
   (`streamrag/daemon.py:830-832, 890-913`), which uses `_classify_change_tier` (`streamrag/daemon.py:615-659`). That function compares
   line counts and text length. It borrows only the `DebounceTier` enum (`streamrag/daemon.py:625`). A change of one line whose
   length differs by at most one character is `TOKEN` (`streamrag/daemon.py:654-657`). A tier below `STATEMENT` is stored in
   `_debounce_buffers` and the handler returns `{}` (`streamrag/daemon.py:901-910, 831-832`).
2. **Flush.** `_debounce_flush_loop` wakes every 0.5 s and flushes entries older than 0.5 s (`streamrag/daemon.py:85,
   1716-1731`). `_flush_buffered_change` reads the file again and calls `_apply_content` (`streamrag/daemon.py:1706-1714`).
   The flush does not build the change summary, does not append to `_session_changes` and does not invalidate the
   stabilizer. Those happen only on the immediate path (`streamrag/daemon.py:848-863`).
3. **Propagation queue.** `_periodic_propagation_loop` wakes every 0.2 s. When the heap is not empty it processes up
   to 5 entries with `_re_parse_file`, then sets the dirty flag and adds 1 to `_graph_revision` whether or not
   anything changed (`streamrag/daemon.py:86, 1531-1544`).
4. **Two counters.** `daemon._graph_revision` is what `ping` and the snapshot report (`streamrag/daemon.py:258, 715, 784`).
   `VersionedGraph.version` is read only by storage (`streamrag/storage/memory.py:62`) and by sessions
   (`streamrag/v2/versioned_graph.py:267, 287`). The bridge also exposes it as the property `bridge.version`
   (`streamrag/bridge/_original.py:167-170`), which no shipped code reads.
5. **Sessions.** The commands `start_session` and `complete_session` are registered (`streamrag/daemon.py:1747-1748`).
   `start_session` stores the current version and a full copy of the graph (`streamrag/v2/versioned_graph.py:258-272`).
   `handle_complete_session` calls `complete_session(session_id)` without proposed changes (`streamrag/daemon.py:1511`), so
   `detect_conflicts` (`streamrag/v2/versioned_graph.py:119-190`) is never reached from the daemon (`streamrag/v2/versioned_graph.py:292-293`).
   `streamrag/daemon_client.py:154-169` holds the only senders of these commands, and nothing in `streamrag/`,
   `hooks/` or `scripts/` calls them.
6. **Stabilizer.** `_try_get_cached_context` calls `get_context` with line 0, column 0 and an empty token and reads
   only `is_within_stability_window` (`streamrag/daemon.py:1061-1080`). The stabilizer has one cache slot, not one per file
   (`streamrag/v2/context_stabilizer.py:104, 120-131`). Its window is 100 ms, because `record_keystroke`
   (`streamrag/v2/context_stabilizer.py:187-193`) has no caller and the window starts at its minimum
   (`streamrag/v2/context_stabilizer.py:167, 180`). The only path to this code is the command `get_read_context`
   (`streamrag/daemon.py:1742`). Its sender is `hooks/scripts/pre_read_context.py:210`, a hook that is not registered
   (`hooks/hooks.json:4-26`).
7. **Zone access.** `access_file` is called from `handle_get_read_context` (`streamrag/daemon.py:1005-1007`) and from the
   same unregistered hook (`hooks/scripts/pre_read_context.py:113-114`). It only stamps a time
   (`streamrag/v2/hierarchical_graph.py:114-117`).

### Parts with no caller in shipped code

- `AdaptiveDebouncer` (`streamrag/v2/debouncer.py:31-187`). Code outside the package imports only the enum
  (`streamrag/daemon.py:625, 897`).
- `get_operations_since`, `get_file_version`, `resolve_rename_conflicts`, `resolve_deletion_conflicts`
  (`streamrag/v2/versioned_graph.py:106-117, 192-228`).
- `get_zone`, `get_update_priority`, `get_files_by_zone`, `get_stats` (`streamrag/v2/hierarchical_graph.py:119-147, 180-191`), and
  the settings `max_warm_files`, `warm_delay_ms`, `cold_stale_seconds` (`streamrag/v2/hierarchical_graph.py:24-26`).
- `set_open_files` (`streamrag/v2/bounded_propagator.py:81-83`), so the open-file term of the priority formula
  (`streamrag/v2/bounded_propagator.py:93-94`) never applies. `clear_async_queue` (`streamrag/v2/bounded_propagator.py:230-232`).
- `record_keystroke` (`streamrag/v2/context_stabilizer.py:187-193`) and the property `bridge.version` (`streamrag/bridge/_original.py:167-170`).
- `RenameNode`, `MoveNode`, `AddEdge`, `RemoveEdge`, `RetargetEdge`, `SetNodeProperty`
  (`streamrag/v2/operations.py:150, 205, 261, 291, 330, 374`). The bridge builds only `AddNode`, `RemoveNode`, `UpdateNode` and
  `OperationBatch` (`streamrag/bridge/_original.py:512, 559, 630, 660, 739`).

## Contracts

What other modules rely on today.

| Contract | Who relies on it | Where |
|---|---|---|
| `process_change` returns a list of `GraphOperation`. The list can end with entries of `node_type="propagation"` and `node_id=""` | The daemon, which filters them before counting and summarising | `streamrag/bridge/_original.py:768-774`; `streamrag/daemon.py:743, 935` |
| `bridge._versioned`, `bridge._hierarchical` and `bridge._propagator` are either `None` or an object. Callers test for truth or for `None` before use | Bridge, daemon, storage, hook | `streamrag/bridge/_original.py:753, 758, 779`; `streamrag/daemon.py:1006, 1536`; `streamrag/storage/memory.py:61`; `hooks/scripts/on_file_change.py:51, 62, 64` |
| The saved graph has the optional keys `graph_version` and `version_vector`. Storage reads them from `bridge._versioned` directly | Storage, on save and on load | `streamrag/storage/memory.py:60-63, 135-143` |
| `DebounceTier` is an `IntEnum`; a tier below `STATEMENT` (2) means "buffer" | Daemon | `streamrag/v2/debouncer.py:8-14`; `streamrag/daemon.py:901` |
| `BoundedPropagator.async_queue_size` and `process_async_queue(max_items, update_fn)` | Daemon loop | `streamrag/v2/bounded_propagator.py:205-228`; `streamrag/daemon.py:1537-1540` |
| `start_session` replies `{session_id, base_version}`; `complete_session` replies `{status, drift, can_apply, conflicts}` | `daemon_client.py` helpers | `streamrag/daemon.py:1498-1501, 1516-1529`; `streamrag/daemon_client.py:154-169` |
| `ContextStabilizer.get_context(...).is_within_stability_window` and `invalidate()` | Daemon | `streamrag/v2/context_stabilizer.py:108-154`; `streamrag/daemon.py:862-863, 1069-1073` |
| A node's id is derived from file, kind and name, and a rename makes a new id | Everything that stores ids. `RenameNode` and `MoveNode` break this: they keep the id and edit the graph's private indexes | `streamrag/bridge/_original.py:591-594`; `streamrag/v2/operations.py:173-179, 232-238` |

Invariants this module does not hold today, although its names suggest them:

- The version is not a count of changes. It grows per operation (`streamrag/bridge/_original.py:754-755`), and not at all for a file
  removal (`streamrag/bridge/_original.py:2174-2202`), for the first index (`streamrag/bridge/_original.py:526-527`) or for an edit that changes no
  entity (`streamrag/bridge/_original.py:482-492`).
- The operation log does not survive a restart, while the version does (`streamrag/storage/memory.py:60-63, 135-143`).
- An `OperationBatch` in `_last_batch` cannot be rolled back. Its `_applied` list is filled only by `apply`
  (`streamrag/v2/operations.py:423-432`), which the bridge never calls.
- The two `threading.Lock` objects (`streamrag/v2/versioned_graph.py:73, 256`) protect against no second thread. The daemon calls
  `dispatch` inline in its connection handler on the event loop (`streamrag/daemon.py:1797`).

## Failure behaviour

| Situation | Today | Target design |
|---|---|---|
| The update function raises while a dependent file is processed | The exception leaves `process_change` after the graph was changed; the block has `try ... finally` and no `except` (`streamrag/bridge/_original.py:757-776`). On the hook path the hash is then not recorded and the request ends as `{"error": ...}` (`streamrag/daemon.py:924-925, 1779-1783`). On the first-index, watcher and flush paths, which all go through `_apply_content`, the error is logged as "leaving it out", the operations are dropped and the hash is stored (`streamrag/daemon.py:519, 542-545, 1648, 1713`) | There is no propagation. The edited file's own nodes commit first. An error while relinking one dependent is caught for that node, logged with its traceback, added to `ChangeSet.warnings`, and the node goes on the relink queue. Nothing is raised. After `MAX_RELINK_ATTEMPTS = 3` failed attempts (design constant) the node leaves the queue and is listed by `link_failures()` (D-30) |
| A dependent file is unchanged on disk, or unreadable | `_re_parse_file` returns an empty list (`streamrag/bridge/_original.py:940-944`). The file is still reported as processed (`streamrag/v2/bounded_propagator.py:184-186`; `streamrag/bridge/_original.py:768-774`) | Dependents are kept correct only by relinking stored references through `link_node`. A dependent that changed on disk is the watcher's job (D-22, D-31) |
| More than 55 files depend on the edited file | 5 are processed, 50 are queued, the rest are listed as deferred and forgotten (`streamrag/v2/bounded_propagator.py:15-16, 193-201`) | At most `RELINK_BUDGET = 500` nodes (design constant) are relinked inside one `apply`. The rest goes on the bridge's relink queue, and `ChangeSet.deferred` holds the count. The daemon drains it between requests with `relink_pending(RELINK_SLICE)`, 200 nodes a call (existing value). Answers carry a `relink_pending` notice with the count until the queue is empty (D-31) |
| The same file is edited twice while its dependents are queued | Each edit pushes the dependents again; the heap has no check for duplicates and no size limit (`streamrag/v2/bounded_propagator.py:77, 193-196`) | The propagator and its queue are deleted (D-22) |
| A hook edit changes one line by at most one character | The edit is buffered and the hook gets `{}` (`streamrag/daemon.py:654-657, 831-832`). The later flush applies it with no summary and no `BREAKING` note (`streamrag/daemon.py:1706-1714`) | Hook-path debouncing is deleted (D-18). Every `notify_change` calls `ingest` at once. The reply's `note` is built from the breaking items of the journal entry that `ingest` appended. When the watcher or the catch-up applied the edit first, the note comes from the newest journal entry for that file, when that entry is at most 5 s old (design constant) (D-23) |
| The flush of a buffered edit raises | The entry was already removed from the buffer; a warning is logged (`streamrag/daemon.py:1726-1731`). The edit is applied only when the file scan or the catch-up before a tool call sees the file (`streamrag/daemon.py:1636-1648, 1796`) | There is no buffer. `ingest` is the only path (D-18) |
| `complete_session` names an unknown session | A normal reply with `status: "error"` (`streamrag/v2/versioned_graph.py:282-283`; `streamrag/daemon.py:1516-1519`). The `result is None` branch is never taken (`streamrag/daemon.py:1514-1515`) | The commands are deleted. The command table is exactly `ping`, `shutdown`, `call_tool`, `dashboard`, `notify_change`, or four names without `notify_change` when the ship gate of D-23 fails (D-22). An unknown command gets the error code `unknown_command` (D-06) |
| A client sends proposed changes with `complete_session` | The daemon ignores them (`streamrag/daemon.py:1511`), so no conflict is reported | Sessions are deleted (D-22). "What changed while I worked" is `session_changes(since_revision)`, read from the journal (D-18) |
| A file is deleted | Its nodes go, the version stays the same, and zone state for the file stays (`streamrag/bridge/_original.py:2174-2202`) | `ingest` calls `bridge.remove`. The bridge adds 1 to the revision, and `ingest` appends a journal entry (D-18). Callers of its definitions are listed as breaking with reason `file_removed` (D-24) |
| More than 10 files have been edited | Every edited file is marked open and nothing closes one, so eviction finds no candidate and HOT grows past `max_hot_files` (`streamrag/v2/hierarchical_graph.py:23, 91, 166-175`; `streamrag/bridge/_original.py:779-780`) | Zones are deleted (D-22) |
| The daemon restarts | The version is restored and the operation log starts empty (`streamrag/storage/memory.py:135-143`; `streamrag/v2/versioned_graph.py:76`) | Revision, epoch and journal are saved in one record. After a restart made through the shutdown path the record has `final: true`, and all three are loaded again. After a crash the record is not final: graph, hashes and revision are loaded, the bridge takes a new epoch and the journal starts empty (D-18, D-39) |
| A `v2` module fails to import | Where the import is guarded, the feature is switched off without a log line (for example `streamrag/daemon.py:334-335, 626-627`). The three unguarded imports raise (`streamrag/bridge/_original.py:137`; `streamrag/daemon.py:1144`; `streamrag/storage/memory.py:139`) | The package and its guards are deleted (D-22) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| Debouncing drops the edit note. A small hook edit returns `{}`, and the flush path skips the summary, `_session_changes` and the stabilizer reset. A one-line rename of equal length is classed `TOKEN` | `streamrag/daemon.py:654-657, 831-832, 848-863, 1706-1714` | High | D-18, D-23 |
| Propagation does work that changes nothing. It walks the graph and reads up to 5 files inline per edit, and the file is skipped when unchanged on disk | `streamrag/v2/bounded_propagator.py:110-136, 177-187`; `streamrag/bridge/_original.py:943-944` | Medium | D-22 |
| Propagation reports work it did not do. Files are listed as processed whatever the update function returned, and the drain loop bumps the revision and marks the graph dirty without a change | `streamrag/v2/bounded_propagator.py:184-186`; `streamrag/bridge/_original.py:768-774`; `streamrag/daemon.py:1541-1542` | Medium | D-22 |
| The propagation heap has no duplicate check and no size limit | `streamrag/v2/bounded_propagator.py:77, 193-196` | Low | D-22 |
| An exception during propagation escapes after the graph was changed. The two daemon paths then disagree on whether the hash is stored | `streamrag/bridge/_original.py:757-776`; `streamrag/daemon.py:542-545, 924-925` | High | D-30 |
| Zones never demote. Every edit opens a file, nothing closes one, eviction skips open files, and `remove_file` leaves the state | `streamrag/bridge/_original.py:779-780, 2174-2202`; `streamrag/v2/hierarchical_graph.py:166-178` | Medium | D-22 |
| Nothing reads zones or priorities, and three settings are unused. Two different priority formulas exist | `streamrag/v2/hierarchical_graph.py:24-26, 124-139`; `streamrag/v2/bounded_propagator.py:89-108` | Low | D-22 |
| The version is not a change counter: per operation, no bump on file removal, first index or gate-only edits | `streamrag/bridge/_original.py:482-492, 526-527, 752-755, 2174-2202`; `streamrag/v2/versioned_graph.py:89-104` | High | D-18 |
| Two counters. Clients see `_graph_revision`; the saved one is `VersionedGraph.version` | `streamrag/daemon.py:258, 715, 784`; `streamrag/storage/memory.py:60-63` | Medium | D-18 |
| The version is saved and the operation log is not, so `get_operations_since` is empty after a restart | `streamrag/storage/memory.py:60-63, 135-143`; `streamrag/v2/versioned_graph.py:106-112` | Medium | D-18, D-39 |
| Sessions cannot detect conflicts as wired. The daemon drops proposed changes, the graph copy is taken and never read, stale sessions are cleaned only when a new one starts, and no client exists | `streamrag/daemon.py:1511`; `streamrag/v2/versioned_graph.py:265-270, 286, 316-330`; `streamrag/daemon_client.py:154-169` | Medium | D-22 |
| The operation batch is inert. Objects are logged after the graph was already changed, `UpdateNode` carries one of eleven changed fields, and `_last_batch` has no reader | `streamrag/bridge/_original.py:509-513, 555-560, 640-664, 745`; `streamrag/v2/operations.py:423-441` | Medium | D-22, D-30 |
| The bulk path leaves `RemoveNode` objects in `_op_log`; they join the batch of the next edit | `streamrag/bridge/_original.py:513, 526-527, 740-747` | Low | D-22 |
| `RenameNode` and `MoveNode` keep the node id and write the graph's private indexes, against the rule that ids derive from file, kind and name. `RemoveNode` records only outgoing links, so its inverse loses incoming ones | `streamrag/v2/operations.py:87, 173-179, 232-238`; `streamrag/bridge/_original.py:591-594` | Low | D-22, D-34 |
| Two change vocabularies describe one edit: `GraphOperation` records and `GraphOp` objects | `streamrag/bridge/_original.py:513-524, 560, 695-704` | Medium | D-22, D-27 |
| A rename gives no `BREAKING` note and a removed file records no callers. A rename is an `update_node` with no `had_callers`; the daemon looks only at `remove_node` | `streamrag/bridge/_original.py:694-704, 2180-2185`; `streamrag/daemon.py:951-963` | High | D-24 |
| Keystroke machinery with no keystrokes. `AdaptiveDebouncer` and `record_keystroke` have no caller, and `assess_token_confidence` is only ever given an empty token (`streamrag/daemon.py:1070`); the stabilizer is a 100 ms timer with one slot on an unregistered hook path | `streamrag/v2/debouncer.py:31-187`; `streamrag/v2/context_stabilizer.py:50-87, 104, 167, 180, 187-193`; `streamrag/daemon.py:1061-1080`; `hooks/hooks.json:4-26` | Low | D-22 |
| The parts are attached by assigning private fields from three places, each object holding its own graph reference | `streamrag/daemon.py:328-366`; `hooks/scripts/on_file_change.py:50-67`; `streamrag/storage/memory.py:135-143` | Medium | D-22, D-27 |
| Locks with no second thread, and `ImportError` guards around imports from the same package | `streamrag/v2/versioned_graph.py:73, 256`; `streamrag/daemon.py:1797`; `streamrag/bridge/_original.py:511-515`; `streamrag/daemon.py:331-335` | Low | D-10, D-22 |

## Target design

Nothing on this list is built.

**Files.** The module has none. All of `streamrag/v2/` is deleted with its tests: `operations.py`,
`versioned_graph.py`, `hierarchical_graph.py`, `bounded_propagator.py`, `debouncer.py`, `context_stabilizer.py`,
`shadow_ast.py` and `semantic_path.py` (D-22). None is finished and none is kept behind a setting (D-22).
D-22 owns removing the files. D-18 owns removing the readers of `debouncer.py` and `VersionedGraph`. D-29 and D-31
own removing the readers of `shadow_ast.py` and `semantic_path.py` (D-22).

**Order.** The directory is in part 1 of D-22. Part 1 is phase 2 of "Order of work" in
[decisions.md](../decisions.md) and changes no behaviour, except three groups that live code reads; each group
leaves with its reader (D-22):

| Leaves in | What | Reader's decision |
|---|---|---|
| Phase 2 | `operations.py`, `hierarchical_graph.py`, `bounded_propagator.py`, `context_stabilizer.py` | D-22 |
| Phase 7 | `shadow_ast.py` | D-29 |
| Phase 8 | `semantic_path.py` and the node property `renamed_from` | D-31, D-24 |
| Phase 9 | `debouncer.py`, `versioned_graph.py`, the bridge member `_versioned` and the `version` property, in the same phase as `process_change` and `get_session_changes` | D-18 |

After phase 2 the directory holds `__init__.py` and the four files of the last three rows. The check
`ls streamrag/v2` is due at the end of phase 9 (D-22). A test of kept code that asserts a deleted path exists is
edited in the same change as the deletion (D-22).

**What takes over, one thing each.**

| Job today | Target | Decision |
|---|---|---|
| Keeping dependent files correct (`BoundedPropagator`, `_re_parse_file`) | Relinking stored references through `link.link_node(node)` in the new file `streamrag/bridge/link.py`, the only code that creates links. A dependent that changed on disk is the watcher's job | D-22, D-31 |
| Finding the files an edit affects | `bridge.affected_files(rel_path, depth=3, entity=None) -> {"direct": [...], "transitive": [...]}`, a pure query over links. Its one caller is the tool `analyze_impact`, with default depth 3 and maximum 10 (existing values) | D-22, D-27 |
| The graph's version (`VersionedGraph`, `daemon._graph_revision`) | One revision. The bridge owns it and is the only code that changes it. Beside it stands the `epoch`, which names one build from nothing | D-18, D-27 |
| "What changed while I worked" (AI sessions, `_session_changes`) | The journal in the new file `streamrag/daemon/journal.py`, read by the tool `session_changes` | D-18, D-22 |
| The change record (`GraphOp`, `OperationBatch`, `GraphOperation`) | One frozen dataclass in `streamrag/models.py`: `ChangeSet(file, revision, status, reason, added, changed, removed, breaking, warnings, deferred)` | D-22, D-27 |
| Rollback (`OperationBatch.rollback`) | None. `apply` computes the complete plan first and touches the graph only when the plan is complete. No rollback code exists | D-30 |
| Recency (zones) | Recency for the dashboard comes from the journal | D-22 |
| Debouncing hook edits | None. `ingest(rel_path)` in the new file `streamrag/daemon/ingest.py` is the only way a file enters or leaves the graph. The first index, the watcher, the catch-up before a question and the `notify_change` command all call it | D-18 |
| Cached read context (stabilizer) | None. `get_read_context` and `pre_read_context.py` are deleted | D-22 |

**Public surface that replaces this module.** On the bridge (D-27): `content_hash(data: bytes)`,
`extract(rel_path, text)`, `apply(rel_path, content_hash, result) -> ChangeSet`, `reconcile(rel_path, text) -> ChangeSet`
for tests only, `remove(rel_path) -> ChangeSet`, `bulk()`, `relink_pending(max_nodes) -> int`, `pending_relinks`,
`link_failures()`, `affected_files(rel_path, depth=3, entity=None)`, `revision` and `epoch`. In the daemon:
`ingest(rel_path)`, which returns `IngestResult(status, change_set)` with status `applied`, `current`, `removed`,
`not_admitted` or `failed` (D-18). The new file `streamrag/daemon/journal.py` holds the journal, `dropped_through`,
the dashboard feed, the hook reply text for breaking entries and the count behind the `broken_callers` notice (D-21).

**Revision.** The bridge adds 1 in each call of `apply`, `remove` or `relink_pending`, and at each exit of `bulk()`,
that changed a stored node, span or link. A call that changed nothing leaves it. `ChangeSet.revision` is the revision
after the call. `ingest` never changes the revision. The term "index batch" is not used (D-18, D-27). An edit that
only moves lines changes spans, so it raises the revision and returns a `ChangeSet` with empty lists (D-28).

**Epoch.** `epoch` is 12 random hexadecimal characters (design constant). The bridge takes one each time it is
created empty, which is each build from nothing. It is in the saved record and in every reply beside `revision`.
Revisions of two epochs are never compared (D-18).

**Journal.** A ring of 500 entries (design constant) `{revision, time, file, added, changed, removed, breaking,
warnings}`. `ingest` appends one entry for each `ChangeSet` in which `added`, `changed`, `removed`, `breaking` or
`warnings` is not empty, so journal revisions have gaps. While the graph is built from nothing, inside
`bridge.bulk()`, `ingest` appends nothing to the journal and nothing to the feed. The journal keeps
`dropped_through`, the revision of the newest entry the ring has dropped, 0 when none. An entry carries no mark of
what a hook received (D-18).

**Session.** `session_changes` takes one optional argument `since_revision`. It returns the journal entries with a
greater revision, merged per file, and lists their breaking items with each caller's file and line. The default is
`ToolContext.base_revision`, the revision in the first reply the proxy receives. The proxy pings once when it starts,
in the background (D-44), so that reply precedes the agent's first edit. "Session" means the life of the agent's
proxy (D-18). `base_revision` changes only when the epoch changes (D-25).

**State.** The bridge owns the revision and the epoch. The journal lives in `streamrag/daemon/journal.py`, and the
bridge holds no journal (D-18). `streamrag/daemon/save.py` composes the saved record from `bridge.export_state()`
(nodes, links, per-file hash and tier, revision, epoch) and `journal.export_state()` (entries, `dropped_through`)
(D-21, D-39). The record holds no version vector (D-39). `export_state()` raises `RuntimeError` while
`pending_relinks` is above 0, so no record is saved with a half-linked graph (D-27). The epoch and the journal
survive only a record with `final: true`, the mark of a save made by the shutdown path (D-39). The bridge holds no
scratch state on the instance (D-27).

**Limits.**

| Limit | Value | Kind | Decision |
|---|---|---|---|
| Journal entries | 500 | design constant | D-18 |
| Epoch length | 12 hexadecimal characters | design constant | D-18 |
| Nodes relinked inside one `apply` (`RELINK_BUDGET`) | 500 | design constant | D-31 |
| Nodes linked by one drain call (`RELINK_SLICE`, today `RESOLVE_BATCH_NODES`) | 200 | existing value | D-27, D-31 |
| Failed link attempts before a node leaves the queue (`MAX_RELINK_ATTEMPTS`) | 3 | design constant | D-30 |
| Dashboard feed events | 100 | existing value | D-18 |

The three relink constants live in `streamrag/bridge/constants.py` (D-27). The feed is kept in memory and is not
saved (D-18). `session_changes` carries a `journal_truncated` notice when `since_revision` is lower than
`dropped_through`, or when the request's epoch differs from the daemon's (D-18, D-26). The notice is built in
`streamrag/daemon/notices.py` (D-08).

**Failure rules.** A `failed` extraction leaves graph, hash and revision untouched and returns a `ChangeSet` with
status `failed`. An exception while planning does the same with reason `internal`. Once the edited file's own nodes
are applied the change is committed: the bridge records the hash and adds 1 to the revision, and `ingest` appends the
journal entry in the same loop turn. An error while linking one node or relinking one dependent is caught for that
node, logged with its traceback and added to `ChangeSet.warnings`. It is never raised. The node goes on the relink
queue with an attempt count. After `MAX_RELINK_ATTEMPTS = 3` failed attempts (design constant) it leaves the queue
and is listed by `link_failures()`. The `relink_pending` notice counts queued and failed nodes (D-30).

**Fan-out.** At most `RELINK_BUDGET = 500` nodes (design constant) are relinked inside one `apply`. The rest goes on
the bridge's relink queue and `ChangeSet.deferred` holds the count. The daemon drains the queue between requests
with `bridge.relink_pending(RELINK_SLICE)`, 200 nodes a call (existing value). Answers carry a `relink_pending`
notice until the queue is empty (D-31).

**Breaking changes.** Deleting an entity, renaming it and removing its file are treated alike. The `ChangeSet`
carries `breaking: [{name, kind, reason: removed|renamed|file_removed, new_name, file, callers: [{name, file, line}],
importers}]`, with import nodes listed apart from callers. Rename detection applies to functions and classes only.
It needs exactly one candidate with an equal `structure_hash` in the same parent scope, with candidates visited in
sorted order. Anything else is a delete plus an add. A rename is a remove plus an add, and the id stays
`hash(file, kind, name)`. The node property `renamed_from` and the operation property `had_callers` are deleted.
`bridge.remove(file)` is `reconcile(file, no entities)` plus dropping per-file state, so it collects callers the
same way (D-24).

**Deleted outside the package.**

- Bridge members `_versioned`, `_hierarchical`, `_propagator`, `_propagating`, `_op_log`, `_op_log_mark`,
  `_last_batch`, `_re_parse_file`, the `version` property, the `propagation` pseudo-operations and the node property
  `renamed_from` (D-22).
- `process_change`, `remove_file`, `get_affected_files`, `GraphOperation` and `CodeChange` (D-27).
- Daemon members `_enable_v2_features` and the four `_enable_*` helpers, `_context_stabilizer`, `_session_manager`,
  `_periodic_propagation_loop`, `_propagation_task` and `PROPAGATION_LOOP_INTERVAL` (D-22).
- `daemon._graph_revision`, `_mark_changed`, `_session_changes`, `handle_get_session_changes`, `VersionedGraph`, and
  all hook-path debouncing: `_classify_change_tier`, `_should_debounce_change`, `_debounce_buffers`,
  `_flush_buffered_change`, `_debounce_flush_loop` and `DEBOUNCE_DELAY_SECONDS` (D-18).
- The daemon commands `get_read_context`, `start_session` and `complete_session`, and the client helpers
  `start_session` and `complete_session` (D-22, part 1). The commands `process_change` and `get_session_changes`
  (D-22, part 2): `notify_change` and the journal replace them.
- The command table is exactly `ping`, `shutdown`, `call_tool`, `dashboard`, `notify_change`. When the ship gate of
  D-23 fails, `notify_change` is deleted too and the table has four names (D-22).
- The hook's fallback that builds these objects without a daemon: the hook never loads or saves a graph and has no
  fallback (D-23).
- The saved keys `graph_version` and `version_vector` (D-39).
- The locks: the event loop stays the single reader and writer of the live graph, so no lock exists (D-10).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| v2-engine-A1 | Are dependent files updated by the propagator's re-parse or by relinking? | By relinking stored references only (D-31). The propagator is deleted, and `bridge.affected_files(file, depth)` replaces `get_affected_files` as a pure graph query | D-22 |
| v2-engine-A2 | What is the graph's version, what counts as a change, and does it survive a restart? | One revision owned by the bridge. It adds 1 in each call of `apply`, `remove` or `relink_pending`, and at each exit of `bulk()`, that changed a stored node, span or link. It is saved with the graph beside an `epoch`. A new epoch means the revision restarted at 0 or the journal restarted empty | D-18 |
| v2-engine-A3 | Are AI sessions finished or removed? | Removed with their daemon commands and client helpers. The journal answers "what changed while I worked" | D-22 |
| v2-engine-A4 | Which of the two change vocabularies stays, and is there rollback? | Neither stays. The one change record is the `ChangeSet`, and `GraphOperation` and `CodeChange` are deleted (D-27). `streamrag/v2/operations.py` goes with the package (D-22). Nothing is applied before the plan is complete, so no rollback code exists (D-30) | D-27, D-30 |
| v2-engine-A5 | Are zones finished or removed? | Removed. Recency for the dashboard comes from the journal | D-22 |
| v2-engine-A6 | Are hook edits debounced? | No. All hook-path debouncing is deleted, because hook edits are whole saves and the debounce is what drops the note | D-18 |
| v2-engine-A7 | Which path applies a change, and what does each source owe? | `ingest(rel_path)` in `streamrag/daemon/ingest.py` (new) is the only path. The first index, the watcher, the catch-up and `notify_change` call it with the same rules. The bridge changes the revision, and `ingest` appends the journal entry when a list of the `ChangeSet` is not empty | D-18 |
| v2-engine-A8 | What happens when refreshing a dependent fails? | The edited file stays committed. The error is caught for that node, logged, added to `ChangeSet.warnings`, and the node goes on the relink queue. After `MAX_RELINK_ATTEMPTS = 3` failed attempts (design constant) it is listed by `link_failures()` | D-30 |
| v2-engine-A9 | Does the context stabilizer stay? | No. It is deleted with `streamrag/v2/` and with the `get_read_context` command it served | D-22 |
| v2-engine-A10 | How are a rename and a file removal signalled? | Both are breaking, with reason `renamed` or `file_removed`. `ChangeSet.breaking` lists the callers with file and line, and the import nodes apart under `importers` | D-24 |

## How to check

Run these after the decisions are built. Each comes from the "Done when" of the decision named.

Removal (D-22):

- `ls streamrag/v2` fails at the end of phase 9. At the end of phase 2, `ls streamrag/v2/*.py` prints `__init__.py`,
  `debouncer.py`, `semantic_path.py`, `shadow_ast.py` and `versioned_graph.py`.
- `grep -rnE "_propagat|\"propagation\"|_op_log|_last_batch|_versioned|_hierarchical|_re_parse_file|renamed_from|_context_stabilizer|_session_manager|_enable_v2|_embedding_index|_is_process_alive|MAX_BATCH_SIZE|LARGE_GRAPH_" streamrag`
  is empty at the end of phase 9. At the end of phase 2 it prints only lines that match `_versioned` or
  `renamed_from`.
- `grep -rn "streamrag\.v2\|streamrag\.gating\|streamrag\.embeddings" streamrag hooks scripts tests` is empty at
  the end of phase 9. At the end of phase 2 every line it prints names one of the four files that are still there.
- At the end of phase 2, a test asserts every name in the command table except `shutdown` has a sender under
  `streamrag`, `hooks` or `scripts`. The only sender of `shutdown` today is `scripts/query_graph.py:1040`, which
  D-12 deletes in phase 2; `ipc.ensure_daemon` sends it from phase 4 on (D-06). At the end of phase 4 the same test
  runs with no exemption.
- At the end of phase 10, a test asserts the command table equals the five names `ping`, `shutdown`, `call_tool`,
  `dashboard`, `notify_change` when `benchmarks/results/hook_note.json` holds `passed: true`, and the four names
  without `notify_change` otherwise.

Revision, epoch, journal and debouncing (D-18):

- `grep -rnE "_apply_content|_process_file_change|_graph_revision|\._session_changes|get_session_changes|DebounceTier|_debounce_" streamrag`
  is empty.
- One edit delivered by watcher, catch-up and hook in each of the six orders gives one journal entry and raises the
  revision by 1.
- An edit applied by the watcher appears in `session_changes` for a client with no hook.
- A file removal raises the revision by 1 and writes one entry.
- A docstring-only edit that moves lines raises the revision and writes no entry. Rewriting a file with the same
  bytes changes neither.
- The first index of a six-file fixture leaves the journal and the feed empty.
- Revision, epoch and journal are equal before and after a daemon restart made with `shutdown`.
- 600 journaled edits leave 500 entries, and a query with `since_revision=0` carries `journal_truncated`. Three
  journaled edits and `since_revision=0` carry no such notice.
- After `reindex` the epoch differs and the journal is empty.

Failure while refreshing dependents (D-30):

- An extractor that raises leaves `graph.compute_hash()`, `revision` and `is_current` unchanged, and `apply` returns
  status `failed`.
- A planner patched to raise returns status `failed` with reason `internal` and leaves the same three unchanged.
- A `link_node` patched to raise once for one dependent still commits the edited file, adds 1 to the revision, puts a
  warning in the journal entry, and the next `relink_pending` call links the dependent. The graph then equals a
  fresh bulk build.
- A `link_node` patched to raise every time for one node leaves `pending_relinks == 0` after three drains, lists the
  node in `link_failures()`, and tool answers carry `relink_pending`.
- `check_invariants()` passes after each case.

Rename and file removal (D-24):

- With `pkg/a.py` defining `foo`, `zzz/other.py` defining another `foo`, and `pkg/c.py` holding
  `from pkg.a import foo` and a call: renaming `foo` to `bar` in `pkg/a.py` gives one breaking entry with reason
  `renamed`, `new_name` equal to `bar`, the caller with file and line, and the import node under `importers`.
  Afterwards the import node and the caller in `pkg/c.py` have no outgoing link.
- Removing the file of a called function gives reason `file_removed`.
- Two candidates of the same shape give a delete plus an add, identically in 20 runs with different
  `PYTHONHASHSEED`. A variable rename gives no rename record.
- `grep -rn "renamed_from\|had_callers" streamrag hooks` is empty.

Change record (D-27):

- `grep -rn "get_affected_files\|get_module_exports\|note_local_package\|process_change\|resolve_all_edges" streamrag benchmarks`
  is empty.
- `export_state()` raises `RuntimeError` inside a test that leaves one node on the queue.

State file (D-39):

- A round-trip test asserts `from_state(export_state(b))` has equal nodes, links, hashes, tiers, revision and epoch,
  and `Journal.from_state(j.export_state())` has equal entries and `dropped_through`.
- A daemon killed with SIGKILL after an edit starts again with a different epoch and an empty journal. A daemon
  stopped with `shutdown` starts again with the same epoch and its journal.

Fan-out (D-31):

- With 2,000 referrers of one name, adding a second definition of it relinks at most 500 inline, sets
  `ChangeSet.deferred` to the rest, shows a `relink_pending` notice, and the graph equals the bulk build once
  `relink_pending` returns 0.
