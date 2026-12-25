# update-pipeline: notes (file change to graph change)

Scope: `streamrag/bridge/_original.py` minus name resolution, `bridge/processor.py`, `bridge/constants.py`,
`bridge/edge_creator.py`, `v2/operations.py` as used here. Read-only review. Paths are relative to
`<repo>`. "EXP" = reproduced with an in-memory bridge in
`../probes/exp_update.py` (no daemon, HOME redirected, repo untouched).

## 1. How it works today

### Classes and entry points
- Public class: `bridge/__init__.py:7` exports `processor.DeltaGraphBridge`. It builds an `_original.DeltaGraphBridge`
  (`processor.py:60-66`), forwards 5 methods explicitly (`processor.py:81-152`), everything else through
  `__getattr__` (`processor.py:183-202`) and `__setattr__` (`processor.py:204-237`).
- It also builds `ExternalDetector`, `NodeFinder`, `EdgeCreator`, `EdgeResolver` "for future use"
  (`processor.py:74-78`); nothing calls them.
- Importers of the public class: `daemon.py:36`, `mcp_server.py:127`, `storage/memory.py:11`,
  `agent/context_builder.py:6`, `streamrag/__init__.py:8`, `hooks/scripts/on_file_change.py:29`,
  `scripts/init_graph.py:17`, `benchmarks/accuracy/run.py:80`, `benchmarks/compare_with_without.py:29`.
  `daemon.py:37` and `bridge/js_modules.py:14` import from `_original` directly.

### State held by the bridge (`_original.py:95-159`)
- `graph` (95); `_file_contents` path -> last text (96), capped at `MAX_FILE_CONTENTS = 500` (33);
  `_tracked_files` (97); `_dependency_index` called name -> files (98); `_file_dep_names` (112);
  `_module_file_index` + `_module_file_collisions` (99-100); `_latest_entities` (101); `_last_extraction`
  (created lazily at 377, read with getattr at 396); `_content_hashes` (118); `_local_packages` (121);
  `_bulk_loading` (116); `project_root` (114); `_op_log`, `_last_batch`, `_op_log_mark` (130-132);
  `_versioned` (135), `_hierarchical`, `_propagator`, `_propagating` (141-143); `_semantic_paths` (145);
  `_imported_files_cache` (146); `_similarity_scorer` (149); resolution state (152-159).
- `_memory_limit_mb`, `_batch_size` (124, 127).

### process_change (`_original.py:460-782`)
0. `note_local_package` (472, def 784-793). If `old_content` is empty, `_forgotten_entities` diffs the graph's
   nodes for the file against a fresh extraction of the new text (479, def 801-813); returns [] if the new text
   yields no entities but is non-blank (808-809).
1. Gate (482): `is_semantic_change` (364-386) extracts old and new, caches them in `_last_extraction` (377),
   returns False when new is non-blank, has zero entities and old had some (381-382), else compares
   `{(name, signature_hash)}` sets (384-386). If not semantic: `_refresh_line_numbers`, store new text in
   `_file_contents`, mark tracked, FIFO-evict, return [] (483-492).
2. `compute_delta` (388-458): reuses the cached extraction only if old/new are the identical objects (397-401);
   keys entities by `(name, entity_type)` (409-414); rename = same type + `_positions_overlap` (2249-2253) +
   equal `structure_hash`, greedy first match over set iteration (424-440); modified = same key, different
   `signature_hash` (449-452); renames are appended to `modified` with `old_name` set (455).
3. Removals first (500-524): collects names of cross-file sources of incoming edges as `had_callers` (504-508),
   `graph.remove_node`, appends v2 `RemoveNode` to `_op_log`, emits `GraphOperation("remove_node")`.
4. If `_bulk_loading`: `_bulk_add` (526-527, def 832-863) adds/replaces nodes, no linking, updates caches,
   dependency and module indexes.
5. Additions (529-585): sort imports first (531); phase 1 add all nodes (533-562); phase 2 first-pass edges
   (566) + reverse import sweep (569-578); emit `add_node` op (579-585).
6. Modifications (587-704): rename = remove old node (592), add new node with `renamed_from` (594-614),
   first-pass edges (616), reverse sweep (618-626), v2 ops Remove+Add (628-634). Body change = mutate node in
   place (639-656), touch `graph._callers_of` directly (646-650), clear outgoing calls/inherits/uses_type/
   decorated_by edges (668-670). Missing node = add (671-692). Emit `update_node` op (694-704).
7. Similarity scorer invalidated (706-711). Second pass `_resolve_pending_edges` for added+modified (713-717).
8. Caches (719-729): `_file_contents`, `_tracked_files`, FIFO eviction, `_update_dependency_index` (2027-2042),
   `_update_module_file_index` (2044-2067).
9. `_refresh_line_numbers` (732, def 815-826), `_relink_dependents(file, touched names)` (733-735, def 865-885):
   uses `graph.get_referrers(name)` (`graph.py:77-89`), relinks importers via `_link_import` (887-902), clears all
   outgoing edges of other referrers and relinks them via `_link_references` (911-933).
10. v2 batch: wrap `_op_log` in `OperationBatch`, store in `_last_batch`, clear (737-750).
11. `_versioned.record_operation` per op (753-755). `_propagator.propagate(update_fn=self._re_parse_file)`
    guarded by `_propagating` (758-775); appends pseudo-ops `node_type="propagation"` (769-773).
    `_hierarchical.open_file` (779-780).

### Bulk path
- Daemon: `_index_steps` (`daemon.py:468-506`) removes vanished files (486-488), notes local packages (489-490),
  sets `_bulk_loading = True` (492), calls `_index_file` -> `_apply_content` -> `process_change` (508-547),
  then if anything changed iterates `resolve_steps` (498-501); `finally` clears the flag (503).
- `resolve_steps` (`_original.py:1151-1240`): snapshot of all nodes sorted (1169); clears every edge by reaching
  into `graph._outgoing_edges/_incoming_edges` (1172-1173); rebuilds module index from sorted paths (1176-1179);
  links imports by module (1182-1184); reverse sweep choosing the closest same-named definition only when the
  import has no edge yet (1190-1215); invalidates similarity (1218-1222); sets `_bulk_loading = False` (1224);
  yields; then inherits, then calls/type_refs/decorators in batches of `RESOLVE_BATCH_NODES = 200` (67, 1228-1240),
  skipping nodes replaced meanwhile (1236).
- `resolve_all_edges` = sum of the generator (1147-1149); used by `benchmarks/accuracy/run.py:86`.

### Other entry points
- `remove_file` (2174-2202): removes nodes, cleans `_file_contents`, `_tracked_files`, `_file_dep_names`,
  `_content_hashes`, `_semantic_paths`, dependency index, module index. Callers `daemon.py:487, 611, 1663`.
- `_re_parse_file` (935-946): reads from `project_root`, returns [] if content equals cache or hash matches.
  Callers: propagator (764) and `daemon.py:1539`.
- `process_file_addition` (217-237), `process_files_batched` (239-280), `process_directory` (282-313):
  only tests call them (`tests/test_bridge_processor.py`, `tests/test_bridge_batching.py`).
- `_extract` (315-346): registry extractor, pushes `_local_packages` into the Python extractor (326-328),
  optional ShadowAST fallback (330-331, 343-345, def 348-362), also runs `ScopeAwareExtractor` and stores
  `_semantic_paths[file]` (333-340) with `except (ImportError, Exception): pass` (339-340).
- `snapshot` (2230-2246): copies some state; no production caller.
- `get_affected_files(_structured)` (2077-2172): callers `daemon.py:1349, 1401`, `agent/context_builder.py:46`,
  `mcp_tools/analysis.py:107, 132`, `scripts/query_graph.py:297, 448-470`.
- `check_new_cycles`, `check_new_dead_code` (2216-2228): `daemon.py:973, 977` behind `STREAMRAG_PROACTIVE`
  (`daemon.py:942`).

### Drivers
- Daemon `_apply_content` (`daemon.py:534-547`): old text from `bridge._file_contents`, catches any exception,
  then sets `bridge._content_hashes[rel]` regardless (545).
- Daemon `_process_file_change` (`daemon.py:919-928`) for the hook request; no try/except here.
- Hook fallback `hooks/scripts/on_file_change.py:50-140`: builds/enables its own bridge, calls `process_change`,
  saves state, formats BREAKING from `had_callers` (129-132).
- Persistence `storage/memory.py:44-58, 99-124`: saves `_tracked_files`, full `_file_contents`,
  `_content_hashes`, dependency index, module index, collisions; rebuilds `_file_dep_names` and local packages.

## 2. Verified findings re-checked
- Processor forwards everything: `processor.py:60-66, 81-202`. Confirmed.
- Delete with callers gives `had_callers`; rename does not: 504-518 vs 589-634. EXP 6 confirmed: rename op is
  `update_node {renamed_from}` with no caller info. Summary built at `daemon.py:951-963`.
- Unparseable Python keeps last good nodes; never-parsed contributes nothing: gate 381-382, `_forgotten_entities`
  808-809. EXP 1 and 3 confirmed.

## 3. Problems (with evidence)

P1 HIGH. Stale nodes after "broken then fixed". The gate stores the unparseable text as the file's previous
version (`_original.py:484`). On the next good save `old_content` is the broken text, so its extraction is empty,
`forgotten` is skipped because `old_content` is non-empty (479), and nothing is ever removed. EXP 1: v1 `f,g`,
v2 syntax error, v3 `f` only -> `g` still in graph. `storage/memory.py:52` also persists the broken text. The
existing test only covers one step (`tests/test_bridge.py:98`).

P2 HIGH. A file that legitimately has no entities any more keeps all its old nodes. The gate treats "non-blank
text, zero entities, had entities" as a syntax error (381-382). EXP 2: replacing a module by a comment or a
docstring leaves `f` and `g`; only a blank file removes them.

P3 HIGH. Incremental and bulk linking disagree on import edges. The per-file reverse sweep links every import
node with the same name in other files to a new definition, without looking at the module (569-578, 618-626,
1104-1114); the bulk sweep only does so when the import has no edge and picks one closest (1190-1215).
EXP 5: `pkg/c.py: from pkg.b import foo`; adding an unrelated `other/a.py: def foo` adds a second `imports`
edge to it; `resolve_all_edges()` removes it again. So answers depend on whether a file arrived by first index
or by edit.

P4 MEDIUM. `add_node` operations carry the wrong properties. `properties=node.properties` at 583 uses the loop
variable left over from the phase-1 loop (538-554), so every op gets the last added node's dict, aliased to the
live node, and without a `name` key. EXP 4. Consequence: `daemon.py:980` builds `new_adds` from
`op.properties.get("name")`, so the "New unused" warning can never match in the incremental path; the bulk path
does set `name` (854-855).

P5 MEDIUM. Rename detection is loose and order-dependent. Same type + overlapping lines + same `structure_hash`
(431-435), first match in set order (424-426), so with several candidates the pairing depends on hash seed.
A delete plus an unrelated add of the same shape is reported as a rename and loses the BREAKING note
(589-634 never collects callers).

P6 MEDIUM. Module index is wrong after a file is removed. `remove_file` deletes keys that point to the removed
file and clears their collision flag (2197-2201) but (a) if the removed file was the losing side the collision
flag stays and `_get_module_file` keeps returning None (161-165), (b) if it was the winner the key is deleted and
the survivor is not re-registered. EXP 7 both. "First file wins" (2071-2075) is also order-dependent in the
incremental path, while `resolve_steps` rebuilds in sorted order (1176-1179).

P7 MEDIUM. `remove_file` is a second, poorer deletion path: no `had_callers` (2178-2185, EXP 9), no
`_relink_dependents`, no similarity invalidation, no versioned record, no propagator, and it leaves
`_local_packages`, `_resolution_cache`, `_ambiguous_edges` alone (2186-2201). Deleting a file that others call
gives no BREAKING note; deleting the function inside it does.

P8 MEDIUM. No atomicity. `process_change` mutates the graph step by step; an exception after step 3 leaves
removed nodes gone and caches stale. `daemon.py:542-545` then records the new content hash anyway, so the file
is not retried until it changes again. `daemon.py:919-928` has no handler at this level.

P9 MEDIUM. Three implementations of "link one node's references": `_create_first_pass_edges` (948-1040),
`_resolve_pending_edges` (1042-1145), `_link_references` + `_link_import` (887-933); four copies of the reverse
import sweep (569-578, 618-626, 1104-1114, 1190-1215) with different rules and different edge properties
(none / none / `confidence: high` / none). Added entities are resolved twice (566 then 714-717) although all
same-file nodes already exist after phase 1 (533-562). Node construction is written five times
(538-554, 595-614, 673-691, 841-852, plus in-place update 639-656). Cache eviction three times
(487-491, 722-727, 859-860).

P10 MEDIUM. `_relink_dependents` has no bound. It relinks every node whose references end in a touched name
(868-885; last-segment match at `graph.py:83`). Touching a method called `get` or `run` relinks every mention
in the project inside the edit request. `get_referrers` only drops ids of deleted nodes (`graph.py:84`), so
entries for nodes that no longer mention the name stay and are relinked too.

P11 MEDIUM. Dead write-only machinery. `_op_log`/`_last_batch`/`_op_log_mark` are written (513, 560, 631-632,
661, 737-750) and read nowhere (grep: only `_original.py`). `v2.operations` classes are therefore constructed
and discarded; `RenameNode`, `MoveNode`, edge ops are never used by the bridge. The imports sit inside loops
behind `except ImportError` (511-515, 558-562, 629-634, 659-666) although the module is in the same package.
In the bulk path and after early return the log is not flushed (return at 527 precedes 737).

P12 MEDIUM. Propagation is close to a no-op inside the pipeline but still runs. `_re_parse_file` returns []
when the dependent's content is unchanged (943-944, with the comment that `_relink_dependents` already did the
work), yet `propagate` computes affected files and appends `propagation` pseudo-ops (758-775) that every
consumer then filters out (`daemon.py:743, 938`). Three overlapping "who depends on this" mechanisms exist:
`graph._referrers` (relink), `_dependency_index` (`get_affected_files`, 2093), `BoundedPropagator`.

P13 MEDIUM. Wrapper hazards in `processor.py`. `graph` is stored on both objects (69, 227); assigning
`bridge.graph` later would change only the wrapper. `_memory_limit_mb`/`_batch_size` are duplicated (70-71).
`_is_near_memory_limit` is reimplemented (100-110). `'_process'` in `wrapper_attrs` names nothing (229).
`language` only feeds an unused `ExternalDetector` (72-75). `snapshot()` returns the inner class, not the
wrapper (`_original.py:2232`). Docstring says "1738-line file" (30); the file has 2253 lines. Each bridge
allocates four unused helpers (75-78).

P14 LOW. `constants.py`: `MAX_FUNCTION_COMPLEXITY`, `MAX_NESTING_DEPTH`, `MAX_PENDING_EDGE_RETRIES`,
`BATCH_SIZE_GC_TRIGGER` have no reader (grep: definition and one import at `processor.py:18` only).
`_original.py` hardcodes its own 2048 / 100 / 0.9 / 500 / 200 (84-85, 205, 33, 67) instead of importing.

P15 LOW. `edge_creator.py` is unreachable and does not fit the data: it expects references as dicts with
`name`/`line` (71-73) while entities carry lists of names (`_original.py:546-552`); `_pending_edges` grows with
no cap (104); edges it creates carry no confidence (87-91).

P16 LOW. "Memory limit" is not a limit. `get_memory_usage` returns 0.0 without psutil (201-203); the only
reaction is `gc.collect()` in `process_files_batched` (259-263), which production never calls.
`process_directory` has its own skip list (300-304) and passes absolute paths, which yield different node ids
from the daemon's relative paths (id = hash of path, 61-64) and are ignored by `note_local_package` (786).

P17 LOW. Extraction cost and hidden coupling. The old text is parsed again on every change (373) although the
graph already stores each node's `signature_hash`/`structure_hash`/lines (543-545). With no cached old text the
new text is parsed in `_forgotten_entities` (806) and again in `is_semantic_change` or `compute_delta`
(374, 404). Each Python extract also runs `ScopeAwareExtractor` (333-338), including for the old text.
`_latest_entities`, `_last_extraction`, `_resolve_context`, `_last_confidence` are instance-level scratch
values that are only correct because everything runs on one thread in a fixed order.

P18 LOW. ShadowAST fallback cannot be reached from `process_change`: both situations in which the primary
extraction is empty for non-blank Python are stopped by the gate (381-386) before `compute_delta` (400, 403-404).
Only tests call `_extract(..., shadow_fallback=True)` (`tests/test_shadow_integration.py:17, 39`).

P19 LOW. Evicted or never-cached previous text makes a small edit look like a full re-add: with
`old_content == ""` every entity is "added" (409-446), each node is rebuilt and every name in the file is
relinked (733-735); the summary counts them all (`daemon.py:938-939, 854-857`). `_file_contents` eviction is by
first insertion, not by recency (489, 725, 860), and can hold 500 files of up to 1 MB each (`daemon.py` size cap).

P20 LOW. `had_callers` contains import nodes' names, so the note reads "used by old_name, use" (506-508; EXP 6
second case). Duplicate definitions of one name and kind collapse to the last (409-414; EXP 8).

P21 LOW. Bridge reaches into graph internals: `_callers_of` (646-650), `_nodes` (1169), `_outgoing_edges`,
`_incoming_edges` (1172-1173). Daemon and storage reach into bridge internals: `_versioned`, `_propagator`,
`_hierarchical`, `_bulk_loading`, `_content_hashes`, `_tracked_files`, `_file_contents`, `_registry`,
`_re_parse_file` (`daemon.py:312, 330-347, 486, 492, 503, 517, 539, 545, 604, 825, 925, 1539, 1697`;
`storage/memory.py:48-56, 104-143`).

## 4. Ambiguities (each needs a decision)

A1. Which class is the bridge: wrapper or `_original`? Finish the split, or fold back.
A2. What is the "previous version" of a file: caller-supplied text, bridge cache, or the graph itself?
A3. What does "parse failed" mean, and how is it told apart from "file has no entities"?
A4. What is stored as previous version / content hash when a parse fails?
A5. One linking routine or three; which reverse-import rule is the real one.
A6. Should incremental results equal a full relink (the invariant), and how is it checked?
A7. Rename: emit BREAKING? keep node identity? how strict is detection?
A8. File deletion: same consequences as entity deletion?
A9. Failure inside `process_change`: roll back, or mark file dirty and retry?
A10. Who owns `_content_hashes` and `_bulk_loading`: daemon or bridge?
A11. Operation record: `models.GraphOperation` vs `v2.operations.GraphOp`; keep the op log?
A12. Propagator and hierarchical hooks inside the pipeline: keep, move out, remove?
A13. Bound for dependent relinking.
A14. Module index policy on collisions and removals.
A15. Batch helpers, memory limit, constants: keep or remove.
A16. ShadowAST: wire in (partial nodes for broken files) or remove from the pipeline.
A17. Restart with a few changed files: full relink or incremental.
A18. Path form accepted by the bridge (relative only?).
A19. Duplicate names of one kind in one file.
A20. Concurrency contract (single thread, re-entrancy through the propagator).

Recommendations are in the structured report.

## 5. Upgrade sketch

Target shape: `reconcile(file, text) -> ChangeSet`.
1. Extract new text once -> `ParseResult(status=ok|failed|unsupported, entities)`.
2. If failed: keep nodes, mark file `stale`, do not advance the stored hash/previous version. Return.
3. Diff entities against the graph's nodes for that file (keys and hashes are already on the nodes).
   No old text, no `_file_contents`, no `_forgotten_entities`, no second parse.
4. Apply node changes through graph methods only; collect callers for removals and renames.
5. Link through one `link_node(node)` used by edits, dependents and full relink.
6. Relink dependents of touched names, with a budget; overflow goes to a queue drained by the daemon.
7. Return an immutable `ChangeSet` (added, removed, renamed, modified, broken_callers, relinked, deferred).
Bulk load = steps 1-4 for all files, then `link_node` for all nodes. Full relink stays as the reference that a
property test compares incremental results against.
