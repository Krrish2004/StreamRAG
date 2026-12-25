# Saved state (id: storage) — notes

Repo: <repo>. Read only; nothing changed. All references are file:line as read on branch docs/architecture.

## 1. What the module is

`streamrag/storage/memory.py` (259 lines; `storage/__init__.py` is 1 line). Module docstring still says "In-memory graph serialization for hook state persistence" (memory.py:1), which no longer describes it: it is the daemon's on-disk cache.

### Functions
- `serialize_graph(bridge) -> dict` memory.py:20-65. Reads bridge privates directly: `graph._nodes` (:23), `graph._outgoing_edges` (:35), `_tracked_files` (:48), `_file_contents` (:52), `_content_hashes` (:53), `_dependency_index` (:54), `_module_file_index` (:55, by reference, not copied), `_module_file_collisions` (:56), `_resolution_stats` (:57, by reference), and if `_versioned`: `version`, `_version_vector` (:61-63). Node `properties` dicts also by reference (:31, :41).
- `deserialize_graph(data) -> DeltaGraphBridge` memory.py:68-145. Rejects `format_version > 3` with ValueError (:73-78). Default version when missing is 1 (:73). Rebuilds `LiquidGraph` through `add_node`/`add_edge` (:81-98), so graph indexes are rebuilt, and `add_edge` does a linear duplicate scan per edge (graph.py:164-170). Builds `DeltaGraphBridge(graph=graph)` with no registry (:100). Three shapes for file contents decided by key presence, not by version number (:102-110). Restores `_content_hashes` (:112), calls `note_local_package` per tracked file and rebuilds `_file_dep_names` from `dependency_index` (:113-121). `_module_file_index` assigned by reference from input (:123). Resolution stats restored key by key (:126-133). Versioned graph recreated only if `graph_version` present (:136-143).
- `save_state(bridge, session_id)` / `load_state(session_id)` memory.py:148-185: per-session file `~/.claude/streamrag_graph_{session_id}.json`; session id is interpolated into the path unsanitised (:152, :169).
- `_get_project_id` memory.py:191-193: sha256(abspath)[:12]. `_get_project_state_path` :196-200: `~/.claude/streamrag/graph_{id}.json`.
- `save_project_state` memory.py:203-221: serialize, add `project_path` and `saved_at` (:209-210), `mkstemp` in same dir, `json.dump`, `os.replace` (:212-216); on `Exception` unlink tmp and re-raise (:217-219). No fsync. No lock.
- `load_project_state` memory.py:224-244: None if missing; on JSONDecodeError/KeyError/TypeError/ValueError/IOError logs and **deletes the file** (:235-243).
- `is_state_stale(project_path, max_age_hours=24.0)` memory.py:247-259: file mtime only.
- `CURRENT_FORMAT_VERSION = 3` memory.py:17.

## 2. Callers (complete list from grep)

Production:
- daemon.py:39-45 imports all five. 
  - Load: `_load_or_create_base_bridge` daemon.py:303-316 — `is_state_stale` then `load_project_state`; if None a fresh bridge; sets `_registry` and `project_root` afterwards (:313-315).
  - Save: `_save_if_dirty` daemon.py:661-668 — synchronous, catches Exception and logs a warning, leaves `_dirty` True on failure. Called from: after background index (daemon.py:563), periodic loop every `min(SAVE_INTERVAL_S, idle_limit)` (:670-678; SAVE_INTERVAL_SECONDS = 60.0 at :84, alias :108), `handle_shutdown` (:802), `_shutdown` (:1891), `_cleanup` (:1914).
  - `_dirty` set at daemon.py:550 (`_mark_changed`), :612, :1541, :1664.
  - Snapshot: `handle_get_graph_snapshot` daemon.py:780-784 — `serialize_graph` then blanks `file_contents`; registered as command at :1737.
  - Restart validation: `_index_steps` removes tracked files no longer discovered (daemon.py:486-488) and `_index_file` skips a file whose stored hash equals the hash of the content on disk (:508-520). Hashes are written only in `_apply_content` (:545). `bridge.process_change` itself never writes `_content_hashes` (verified: indexing 85 files through a bare bridge gave 0 hash entries).
- mcp_server.py:179-221 `_ensure_graph_loaded`: asks daemon for `get_graph_snapshot` and `deserialize_graph`s it (:191-199); otherwise stats the state file and `load_project_state` (:204-221) with **no staleness check**. Reached only when `call_in_daemon` returns None (mcp_server.py:260-262), i.e. daemon unreachable. Inside the daemon the tools get the live bridge through `ToolHost._ensure_graph_loaded` (mcp_tools/host.py:35-36), so the snapshot command is only used by an MCP process whose `call_tool` failed but whose ping succeeded.
- mcp_server.py:61-67 `_get_state_path` re-implements the path formula instead of importing `_get_project_state_path`.
- hooks/scripts/on_file_change.py:28-124 `_fallback_process_change` (runs when the daemon cannot be started or does not answer in 8 s, :183-204): `is_state_stale` + `load_project_state` (:43-44), then `load_state(session_id)` (:46), then a fresh bridge; auto-init capped at `STREAMRAG_MAX_FILES` default 200, max 2000, 7 s (:71-104); `save_project_state` with errors swallowed (:118-121).
- hooks/scripts/pre_compact.py:18, :29-31: `load_project_state` then `load_state`, no staleness check.
- hooks/scripts/pre_explore_redirect.py:29/42, pre_read_context.py:91/94, pre_user_prompt.py:35/83: same pattern; these three are not registered (hooks/hooks.json registers only on_file_change.py and pre_compact.py).
- scripts/init_graph.py:19, :52-56: writes both `save_state(bridge, session_id)` and `save_project_state` from a full unbounded walk with a bare bridge (no hashes).
- scripts/dump_graph.py:15/22/77 and scripts/query_graph.py:39-52: read project state then session state.

Tests: tests/test_storage.py (11 tests), tests/test_storage_memory.py (about 46 tests), tests/test_bridge.py:464-494, 698-720, tests/test_daemon.py:295, 327, 501-521, tests/test_graph_accuracy.py:185, tests/test_live_mcp_integration.py:19/98, tests/test_mcp_tools/test_mcp_server.py:260-305, tests/test_hooks.py:81-89 (patches).

## 3. Measurement (read-only, in memory, this repo's `streamrag/` package)

85 Python files -> 2,080 nodes, 2,084 edges, 2,538,152 bytes of JSON. Share: nodes 1,181,292; file_contents 1,002,339; edges 277,417; dependency_index 62,751; module_file_index 11,312. serialize+dumps 0.023 s; loads+deserialize 0.121 s. So source text is about 39% of the file, and load costs about five times save. Not measured on the 1,002-file project; do not extrapolate a number.

## 4. Problems

P1 (high) A newer-format file is deleted, not left alone. `deserialize_graph` raises ValueError for a newer version (memory.py:74-78); `load_project_state` catches ValueError and removes the file (:235-243). tests/test_storage_memory.py:561-570 asserts the deletion. Three agents can run different installs; any older reader (MCP fallback at mcp_server.py:215, a hook, a script) destroys the newer daemon's cache. Same for `IOError`, which includes permission and transient errors.

P2 (high) Readers delete. Every reader path (`load_project_state`, `load_state`) has a destructive side effect, and readers include thin clients and scripts that do not own the file (mcp_server.py:215, pre_compact.py:29, scripts/query_graph.py:45, scripts/dump_graph.py:22).

P3 (high) Several writers, no lock, different quality. Daemon (daemon.py:665), hook fallback (on_file_change.py:119), scripts/init_graph.py:54 all `os.replace` the same file. The hook fallback fires when the daemon merely fails to answer within 8 s (on_file_change.py:186-200), so it can overwrite a live daemon's full graph with one built from the saved file plus one change, or with a 200-file auto-init (on_file_change.py:72-74), without content hashes. The daemon holds a flock for the socket (daemon.py:1880) but the state file is outside it. It converges on next daemon start because missing hashes force a re-parse, at the cost of a full re-index.

P4 (medium) The 24-hour rule discards valid state and is the only thing that ever invalidates extractor output. `is_state_stale` uses mtime (memory.py:256-257); the file is rewritten only when dirty (daemon.py:663). A project untouched for a day is re-indexed from nothing (daemon.py:309-312) although per-file hashes (daemon.py:517) already prove which files are current. Conversely the saved file records no StreamRAG version, parser identity or extraction settings, so within 24 h an upgraded extractor, or a native parser that has become available after a regex fallback indexed the file, never re-parses unchanged files.

P5 (medium) Staleness is answered two ways. Daemon and hook fallback check it (daemon.py:309, on_file_change.py:43); MCP fallback, pre_compact and the scripts do not (mcp_server.py:215, pre_compact.py:29, query_graph.py:45, dump_graph.py:22). The MCP fallback serves a graph of any age with no notice: `status_notice` (mcp_server.py:165-177) reads only the last ping.

P6 (medium) Save and load run on the daemon's event loop. `_periodic_save_loop` calls `_save_if_dirty` directly (daemon.py:670-675), which serialises and `json.dump`s the whole graph synchronously (memory.py:208-216). Load at startup is also synchronous (daemon.py:310). Requests wait for it.

P7 (medium) Full source text is persisted and its need is contradicted in the code. memory.py:49-52 says contents are kept for correct diffs; memory.py:101 says "new format stores only keys"; the bridge caps the cache at 500 files (bridge/_original.py:32, 487-491, 722-727, 859-860) and already handles a missing previous version by diffing against the graph (`_forgotten_entities`, bridge/_original.py:476-479, 801-813). So beyond 500 files correctness already does not depend on stored contents, yet up to 500 files of up to 1 MB each (daemon.py:76) are copied into `~/.claude/streamrag/`. Source code, including anything secret in it, is duplicated outside the project.

P8 (medium) Three spellings of "which files are indexed": `file_contents_keys`/`_tracked_files`, keys of `file_contents`, keys of `content_hashes` (memory.py:48-53, 102-112). Callers paper over it with `bridge._tracked_files or set(bridge._file_contents.keys())` (daemon.py:604, on_file_change.py:71).

P9 (medium) Path identity is computed in four places: memory.py:193, daemon.py:191, mcp_server.py:56-58 and :64-66, daemon.py:392 (embeddings cache). All use `abspath`, none `realpath`, so a project reached through a symlink gets a second state file and a second daemon. The 12-hex-digit prefix is not checked against the stored `project_path`.

P10 (low) `project_path` and `saved_at` are written (memory.py:209-210) and never read anywhere (grep of streamrag/, hooks/, scripts/ finds no reader). A hash collision or a moved file would load another project's graph unnoticed.

P11 (low) Session-level files are legacy with no owner. `save_state` is called only by scripts/init_graph.py:52; `load_state` is a second-chance read in hooks and scripts (on_file_change.py:46, pre_compact.py:31, query_graph.py:49, dump_graph.py:24). Nothing deletes `~/.claude/streamrag_graph_*.json`. `session_id` from hook input goes into the filename unsanitised (memory.py:152, 169; on_file_change.py:37).

P12 (low) Temp files leak and durability is partial. `except Exception` (memory.py:217) does not cover a kill or KeyboardInterrupt, and nothing sweeps `*.tmp` in the state directory. No fsync before `os.replace` (memory.py:214-216); a crash can leave a truncated file, which the loader then deletes.

P13 (low) A persistently unserialisable graph is retried forever. On any exception `_save_if_dirty` logs a warning and keeps `_dirty` (daemon.py:664-668), so it fails once a minute with no surfaced status.

P14 (low) Format versioning is nominal. `CURRENT_FORMAT_VERSION = 3` (memory.py:17) but no code branches on the number; older shapes are detected by which keys exist (memory.py:102-110). There is no record of what versions 1, 2, 3 mean.

P15 (low) Private-attribute coupling. The module reads and writes 10 underscore attributes of the bridge and 2 of the graph and 2 of VersionedGraph (memory.py:23, 35, 48-63, 103-143). A new piece of bridge state is silently not saved; nothing tests that the saved field list is complete. `serialize_graph` returns live references to `properties`, `_module_file_index`, `_resolution_stats` (memory.py:31, 41, 55, 57), and `deserialize_graph` aliases the input's `module_file_index` (:123).

P16 (low) A loaded bridge has no registry (memory.py:100). The daemon patches it (daemon.py:313-314); the hook fallback, pre_compact and scripts do not, so their bridge processes with whatever the bare default supports.

P17 (low) Load does a duplicate scan per edge (graph.py:166-168) although a saved graph has no duplicates. Load measured about 5x save on the sample.

P18 (low) No size limit on what is read: `json.load` of the whole file (memory.py:233) with no cap.

Untested that matters: concurrent writers; a newer-format file surviving; load of a state without hashes followed by daemon restart; completeness of the saved field list; behaviour on symlinked project paths.

## 5. Contracts others rely on
See report `interfaces`.

## 6. Ambiguities
See report `ambiguities` (10 items): single writer; reader deletion; staleness rule; store source text or not; session-level files; snapshot wire format vs disk format; format versioning and extractor fingerprint; path identity; sync vs threaded save; one tracked-file set.
