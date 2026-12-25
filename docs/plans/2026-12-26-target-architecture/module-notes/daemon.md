# Notes: Daemon and its client (id: daemon)

Files: `streamrag/daemon.py` (1,950 lines), `streamrag/daemon_client.py` (169 lines). Read in full.
Paths below are relative to `<repo>`. "d:" = `streamrag/daemon.py`, "c:" = `streamrag/daemon_client.py`.
Four claims marked PROBE were also run in-process (no daemon started, `HOME` pointed at a temporary folder, real `~/.claude` untouched): script at `a temporary script that was not kept`.

## 1. How it works today

### Identity and files
- State folder `~/.claude/streamrag`, created on every call: d:155-171.
- Project hash = first 12 hex of sha256 of `os.path.abspath(project_path)`: d:174-191. Not `realpath`.
- Socket `daemon_<hash>.sock` d:194-210; pid file `daemon_<hash>.pid` d:213-231; lock `daemon_<hash>.pid.lock` d:1828; log `daemon_<hash>.log` c:69; graph `graph_<hash>.json` storage/memory.py:191-200.
- The same hash is recomputed in three more places: d:392 (embedding cache), mcp_server.py:53-67, storage/memory.py:191-193.

### Start (d:1821-1866, c:59-104)
1. Client: `ensure_daemon` checks that the socket accepts a connection (c:33-50, 99-104). If not, `_start_daemon` spawns `python -m streamrag.daemon --project-path P` detached, cwd = repo root, PYTHONPATH = repo root first, stdout/stderr to the log opened with mode "w" (c:66-81). Interpreter: `~/.claude/streamrag/venv/bin/python` if executable, else `sys.executable` (c:53-56). It waits up to 15 s for a live socket, polling every 20 ms (c:30, 87-96). `STREAMRAG_DISABLE_DAEMON` makes it return False (c:61-62).
2. Daemon: takes `flock` on the lock file; if busy and the socket is live, or after 15 s, it exits (d:73, 1868-1887, 1828-1831).
3. Unlinks an old socket, writes the pid file (d:1833-1836).
4. Loads the bridge synchronously before listening (d:1838): saved graph unless older than 24 h (d:303-316; storage/memory.py:246-258), then attaches v2 objects: VersionedGraph, HierarchicalGraph, BoundedPropagator, AdaptiveContextStabilizer, AISessionManager (d:318-366).
5. Sets `_indexing = True`, starts the Unix server, chmods the socket to 0600 after bind (d:1841-1843).
6. Starts five tasks: background index, save loop, propagation loop, debounce loop, file watch loop (d:1844-1848).
7. SIGTERM/SIGINT call `_shutdown` (d:1856-1858).

### First index (d:468-506, 553-565)
- Native parsers for the languages present are started in a thread (d:557, 567-580), each tried once per daemon life (d:574-576).
- `_discover_files`: `git ls-files -co --exclude-standard -z -- .` with a 20 s timeout (d:140-152); filtered by registry, `GIT_SKIP_DIRS` and dot-folders (d:452-459). If git fails for any reason: `os.walk` with `SKIP_DIRS` (d:460-466). Home folder or `/` gives nothing (d:444-451).
- Cap: `STREAMRAG_MAX_FILES`, default 20,000; list is sorted and cut (d:72, 478-483). Files tracked but no longer listed are removed (d:486-487).
- Each file: stat, read (skip > 1 MB or not UTF-8, d:522-531), skip if content hash equals the saved one (d:517), else `bridge.process_change` under `_bulk_loading` (d:492-497, 533-547). One global resolve at the end (d:498-501). Yields to the event loop every 20 ms (d:74, 558-562). Then saves (d:563).

### Requests (d:1787-1819, 1735-1783)
- One connection = one JSON line in, one JSON line out, then close. Read timeout 10 s (d:103, 1790).
- Any request refreshes `_last_request` (d:1794).
- Only `call_tool` first runs `_catch_up_with_disk` (d:1796): lists and stats all files in a thread, then applies changes 20 files per pass until none pending or 10 s passed (d:761-778, 91, 116). If files remain, the answer is prefixed with a notice (d:1798-1800). Skipped while indexing or before the first index finished (d:767).
- `dispatch` is synchronous on the event loop; exceptions become `{"error": str(e)}` (d:1752-1783).
- 14 commands (d:1735-1750).

| Command | Handler | Callers outside tests |
|---|---|---|
| ping | d:693-722 | mcp_server.py:134,143,152; scripts/query_graph.py:1021,1070; scripts/init_graph.py:70; benchmarks/scale.py:36 |
| call_tool | d:724-736 | mcp_server.py:161; tui/app.py:108; benchmarks/scale.py:42 |
| dashboard | d:749-759 | tui/app.py:91; cli.py:56 |
| get_graph_snapshot | d:780-784 | mcp_server.py:191 (fallback path only) |
| shutdown | d:786-806 | scripts/query_graph.py:1040; benchmarks/scale.py:60,64 |
| process_change | d:808-865 | hooks/scripts/on_file_change.py:188 (registered, hooks/hooks.json) |
| get_session_changes | d:1456-1458 | mcp_tools/tracking.py:32 (in-daemon via mcp_tools/host.py:38) |
| get_compact_summary | d:1416-1454 | hooks/scripts/pre_compact.py:83 (registered, output discarded by Claude Code) |
| rescan | d:1683-1704 | scripts/init_graph.py:66; scripts/query_graph.py:1003 |
| get_read_context | d:986-1042 | hooks/scripts/pre_read_context.py:210 (not registered) |
| classify_query | d:1109-1124 | hooks/scripts/pre_explore_redirect.py:163 (not registered) |
| classify_user_prompt | d:1204-1248 | hooks/scripts/pre_user_prompt.py:307 (not registered) |
| start_session | d:1493-1501 | c:154-156 wrapper; wrapper has no caller except tests/test_daemon_client.py |
| complete_session | d:1503-1529 | c:159-169 wrapper; same |

hooks/hooks.json registers only `on_file_change.py` (PostToolUse) and `pre_compact.py` (PreCompact).

### Tool calls
- `handle_call_tool` builds a `ToolHost` once (d:724-728; mcp_tools/host.py:23-42), runs the tool in-process, logs an activity entry unless `source == "dashboard"` (d:732-735).
- MCP side: ping (5 s timeout), start the daemon if needed, wait up to 20 s for indexing, then `call_tool` with a 60 s timeout (mcp_server.py:30-33, 132-163). A `None` result means "run the tool locally on the saved graph" (mcp_server.py:260-262), which itself pings again and may pull a whole snapshot (mcp_server.py:179-199).

### Changes after the first index: three sources
1. Catch-up before each tool call (above).
2. Watcher: every 2 s or 50x the last scan cost, backoff to 60 s on errors (d:87, 92, 1546-1565); 20 changed and 20 deleted files per pass, newest first (d:1613-1634); skips unchanged content by hash (d:1646).
3. Hook `process_change` (d:808-865): normalises the path, `_maybe_auto_init`, `_cleanup_deleted_files` on calls 1, 11, 21... (d:597-613, 106), reads the file with no size limit (d:878-888), buffers one-character or identical edits for 0.5 s (d:615-659, 890-913, 85, 1706-1731), else `bridge.process_change`, appends to `_session_changes`, returns `{"systemMessage": "StreamRAG: N ops | BREAKING: ..."}` (d:930-963). The hook prints the reply only if it contains "BREAKING" (hooks/scripts/on_file_change.py:194-199).

### Save, idle, stop
- Save loop: every `min(60, idle_limit)` s, save if dirty, then shut down if no request for `STREAMRAG_IDLE_SECONDS` (default 3,600) using wall-clock time (d:75, 84, 290, 661-678).
- Save is synchronous on the loop: `save_project_state` writes temp file then `os.replace` (storage/memory.py:203-221). It includes cached sources (storage/memory.py:52); the bridge caches at most 500 (bridge/_original.py:32, 487-491).
- `_shutdown` and `handle_shutdown` are the same three steps (d:802-806, 1889-1894): save, stop shared parsers unless another `daemon_*.sock` is live (d:680-689), close server.
- `_cleanup` cancels tasks, saves again, removes socket and pid file only if the pid file still names this process (d:1896-1927).

### Dashboard
- `handle_dashboard` returns ping + activity (last 100, d:260) and the summary only when the client's revision differs and indexing is over; summary cached per revision (d:749-759).

## 2. Contracts others rely on
- `ensure_daemon(path) -> bool`, `send_request(path, request, timeout=2.0, connect_timeout=0.5) -> dict | None` (c:99-151). Importers: cli.py:13, tui/app.py:18, mcp_server.py:139, hooks/scripts/on_file_change.py:185, pre_compact.py:80, pre_read_context.py:207, pre_explore_redirect.py:160, pre_user_prompt.py:304, scripts/init_graph.py:63, scripts/query_graph.py:999-1054, benchmarks/scale.py:29.
- `_is_daemon_alive` (private name, imported by pre_compact.py:80, init_graph.py:63, query_graph.py:999,1036,1054); `is_socket_live` (used by d:682, 1875).
- `get_socket_path`, `get_pid_path` (query_graph.py:1053; c:16).
- Ping fields: alive, nodes, edges, revision, instance (pid), indexing, indexed, total, skipped_by_cap, too_broad (d:711-722). mcp_server.py:146-153, 165-177, 187-196 depends on instance, indexing, indexed, total, too_broad, skipped_by_cap, revision.
- `call_tool` request `{tool, arguments, source?}` -> `{"result": str}` or `{"error": str}` (d:724-736, 1783).
- `dashboard` request `{revision?}` -> `{status, activity, summary?}` (d:749-759); cli.py:52-60 waits up to 120 s (cli.py:17) for `summary`.
- `ToolHost` reaches into the daemon: `daemon.project_path`, `daemon._ensure_bridge()`, `daemon.dispatch()` (mcp_tools/host.py:30-39).
- `tui/data.summarize(graph, project_path)` is imported by the daemon (d:755-757): the daemon depends on a dashboard module.
- `scripts/query_graph.COMMANDS` imported into the daemon (d:1460-1491).
- Bridge private state used directly: `_registry` d:313, `_versioned`/`_hierarchical`/`_propagator` d:330-347, `_tracked_files` d:486, 604, `_bulk_loading` d:492, 503, `_content_hashes` d:517, 545, 925, 1646, 1697, 1711, `_file_contents` d:539, 604, 825, `_re_parse_file` d:1539, `graph._nodes_by_file` d:1054, 1381.

## 3. Problems

P1 (high, PROBE). The file cap is undone after the first index. The cap is applied only in `_index_steps` (d:478-483). The watcher and catch-up list files with `_discover_files()` uncapped (d:1605), and a file with no recorded mtime counts as changed (d:1619-1622). Probe with cap 3 and 6 files: after index 3 tracked; after one `_catch_up_with_disk` 6 tracked, while ping still said `skipped_by_cap: 3`. These files are added 20 per pass outside bulk loading, each tool call can spend up to 10 s on them (d:771-778), and the next start removes them again (d:486-487).

P2 (high). Everything runs synchronously on the one event loop (d:1797, 1780): a tool, a save (d:675), `rescan`, summarize (d:757), snapshot serialisation (d:782), parser start (d:535 -> parsers/manager.py:118-126, up to 10 s). While it runs, another agent's ping times out after 5 s (mcp_server.py:30, 134), `ensure_daemon` reports alive because the kernel still accepts the connection (c:33-41), `call_in_daemon` returns None (mcp_server.py:159-163) and the tool silently runs on the saved graph (mcp_server.py:260-262), up to a minute old, with no notice. A tool that raises is treated the same way, because `{"error"}` has no `result` (d:1783; mcp_server.py:163). A 60 s tool timeout does not cancel work in the daemon.

P3 (medium, PROBE). If the background index raises, it is only logged (d:564-565). `_initialized` stays False (d:505-506 not reached), ping says `indexing: False`, catch-up and the watcher do nothing (d:767, 1555), so answers come from a partial graph without notice. The next `process_change`, `get_read_context` or classify call then runs the full index blocking the loop (d:433-442, 821, 993, 1115, 1211).

P4 (medium, PROBE). File listings are taken in a thread and applied later (d:770, 1559-1561), and one listing is reused for up to 10 s (d:771-778). Applying an older listing after a newer one treats a file created in between as deleted (d:1633, 1661-1666). Probe: `new.py` indexed, then gone after the older listing was applied. The default executor has several threads, so order is not guaranteed.

P5 (medium). BREAKING notes depend on a race and on which path saw the change. They are built only in `handle_process_change` (d:849, 939-941). If the watcher or a catch-up applied the edit first, old and new content are equal, the tier is BUFFER_ONLY (d:629-630) and the reply is `{}` (d:831-832). Watcher, catch-up and debounce flush discard the operations (d:1648, 1713). Codex and Antigravity have no hook, so they never get one.

P6 (medium). Two ingestion paths with different rules: `_process_file_change` (d:915-928) vs `_apply_content` (d:533-547). Hook path: no 1 MB limit (d:878-888 vs 522-531), no git-ignore or skip-folder check (d:814 vs 452-459), no path-inside-project check in the daemon (d:867-876), exceptions not contained per file, mtime not recorded. `_session_changes` is appended only there (d:855), never trimmed or cleared (d:293), and spans the daemon's life, not a session; the `session_changes` tool therefore shows nothing for watcher-detected edits. `_cleanup_deleted_files` (d:597-613) duplicates the watcher's deletion check.

P7 (medium). About 600 lines serve callers that do not exist: d:986-1414 (read context, classify, prompt matching), d:374-431 and 582-595 (embeddings), d:1416-1454 (compact summary, discarded), d:1460-1491 (`_execute_command`), d:1493-1529 (sessions; `proposed_changes` sent by c:167-168 is never read). Also `_context_stabilizer`/`_last_read_context` (d:270-283, 1061-1080). Unused: `MAX_BATCH_SIZE` d:90, `LARGE_GRAPH_NODE_COUNT` d:95, `LARGE_GRAPH_EDGE_COUNT` d:96, `Counter` d:21, `deserialize_graph` d:44, `_is_process_alive` c:21-27, `get_pid_path` import c:16. `_index_task` is not declared in `__init__` (d:1844, 1905).

P8 (medium, PROBE). `rescan` does not reparse. It clears hashes and mtimes (d:1696-1697) and feeds the same content back; the bridge returns early when old equals new (bridge/_original.py:479-492). Probe: 6 files, reply `files_updated: 6`, `compute_delta` called 0 times. Only files evicted from the 500-file content cache are really diffed. It also blocks the loop, relists the project once per 20 files (d:1699-1703), and is not guarded against running during the first index.

P9 (medium). Identity and trust are inconsistent. The client says `CLAUDE_PLUGIN_ROOT` is not trusted (c:64-66) but passes the whole environment on (c:68), and the daemon uses that variable for `sys.path`, the parser manager root and the scripts folder (d:26-34, 266, 1462). The project is keyed by `abspath` of whatever the caller had: cwd for the MCP server (mcp_server.py:318-320; `.mcp.json` passes no path), `CLAUDE_PROJECT_DIR` for the hook (on_file_change.py:168-169). A symlink or a subfolder start gives a second daemon and graph. `mcp_server.py:53-117` is a copy of `get_socket_path` and `send_request`.

P10 (medium). Lifecycle gaps.
- No version or protocol field in ping (d:711-722): after an upgrade the old daemon keeps serving while requests arrive.
- Every start attempt opens the log with "w" (c:72), including one that loses the lock, so it truncates the running daemon's log. Default level is WARNING (d:1936) and the client passes no level (c:74), so start/stop lines (d:1830, 1850, 1927, all INFO) are never written.
- Parsers are tried once (d:574-576); if one dies or another project's daemon stops it, this daemon keeps using the fallback. Two daemons stopping together each see the other live and neither stops the parsers; each probe blocks up to 0.5 s (d:680-689).
- Any git failure, including the 20 s timeout, silently switches to the `os.walk` rules with a different skip list (d:145-151, 460-466), which the watcher would then read as mass deletions and additions.
- Listing runs `git` and stats every file on every tool call and watcher tick (d:770, 1559, 1599-1611); there is no throttle.
- Request line limit is asyncio's default (d:1842, no `limit=`); no cap on connections.
- No test names these: `_acquire_instance_lock`, `_stop_parsers_if_unused`, `_periodic_save_loop`/idle exit, `skipped_by_cap`/`STREAMRAG_MAX_FILES`, `handle_dashboard`, `handle_call_tool`, `_git_files`, `is_socket_live`, `_too_broad` (grep over tests/; `call_tool` appears in test_auto_init.py, test_end_to_end.py, test_mcp_tools/test_overview.py).

Smaller: socket is world-default between bind and chmod (d:1842-1843); state folder created without a mode (d:169-170); log file is created with default permissions (c:72); idle uses wall-clock time (d:290, 676); propagation loop wakes 5 times a second and debounce loop twice a second for the daemon's whole life (d:86, 85, 1531-1544, 1716-1731); submodule contents are not listed by `git ls-files` as invoked (d:147); `handle_call_tool` reports an unknown tool as a bare KeyError text (d:731; host.py:40-42); `dashboard` never returns a summary while indexing, so `streamrag status` on a project that takes over 120 s says "did not start" (d:753; cli.py:17, 52-69).

## 4. Ambiguities

A1. What is a project, and where does its state live? Today: abspath of cwd or `CLAUDE_PROJECT_DIR`; state under `~/.claude` even for Codex and Antigravity. Options: keep; realpath only; realpath + nearest git root with an explicit override. Recommend the last, computed in one function that every client imports.

A2. Which of the three change sources is the real one, and where do BREAKING notes and `session_changes` come from? Options: keep three paths; hook authoritative; disk authoritative. Recommend disk: one ingestion function; the hook only asks "look at this file now" and receives the notes that ingestion produced; every change goes to a bounded journal that feeds `session_changes`, the dashboard and the next tool answer. Remove debounce and `_cleanup_deleted_files`.

A3. Unused commands: finish or remove? `get_read_context`, `classify_query`, `classify_user_prompt`, `start_session`, `complete_session`, `get_compact_summary`, embeddings, context stabilizer, `rescan`. Recommend removing them from the daemon (the benchmark showed agents do not use pushed context; the product is a live map). Keep one honest `reindex` that drops the graph and indexes again in the background.

A4. Is the file cap a hard limit? Options: hard everywhere; first index only. Recommend hard: apply it inside `_discover_files` with a stable order so index, watcher and catch-up agree, and ping reports it truthfully.

A5. What happens when the first index fails? Options: stay partial silently (today); retry; exit. Recommend an explicit state in ping (`loading`, `indexing`, `ready`, `degraded` with reason), retry with backoff, and never index inside a request.

A6. Who may block the event loop? Options: keep single-threaded and make clients tell "busy" from "gone"; run tools and saves in a worker with a lock; answer ping from a separate thread. Recommend: graph changes stay on the loop; saves serialise on the loop but write in a thread; tools get a time budget; clients treat "connected but no reply" as busy and wait or say so.

A7. What does the MCP server do when the daemon does not answer or returns an error? Options: silent saved-graph fallback (today); error; fallback with notice. Recommend: daemon errors are returned as tool errors; saved-graph fallback only when the daemon cannot be started, with a notice giving the snapshot's age; drop `get_graph_snapshot`.

A8. Protocol and upgrades. One line per connection, no version, errors as bare strings, `None` for every client failure. Options: keep; add version and typed errors. Recommend ping returns package and protocol version; a client that sees a different version asks the daemon to stop and starts its own; replies use `{ok, result | error: {code, message}}`; `mcp_server` uses `daemon_client`.

A9. Is a saved graph older than 24 h trusted? Each file is already checked by content hash (d:517). Options: keep the 24 h rule; always reuse. Recommend always reuse, and invalidate by a schema/version stamp in the file instead of age.

A10. Who owns the shared native parsers? Today the last daemon to leave stops them and each daemon tries once. Options: keep; parsers exit by themselves when idle; leases. Recommend parsers own their idle exit, daemons never stop them, and a daemon retries a missing parser with backoff and reports the fallback in ping.

Also open, smaller: idle exit uses wall-clock time (use monotonic); whether the dashboard's polling should keep the daemon alive (it does, d:1794; keep); whether pings count as activity (they do).

## 5. Upgrades
1. Split `daemon.py`: lifecycle + server, ingestion (index, watcher, catch-up), handlers. Delete dead handlers first. Medium.
2. One ingestion path with a hard cap and numbered listings so an older listing is never applied after a newer one. Medium.
3. Protocol v1 with version handshake, typed errors, busy vs gone, one shared client. Small to medium.
4. Daemon state machine reported in ping; retry failed index. Small.
5. Keep blocking work off the loop: threaded save write, tool time budget, parser start never on the loop. Medium.
6. Change journal (bounded) with breaking notes from every source. Small to medium.
7. Cheaper change detection: reuse a listing for a short time, list with git only when `.git/index` or folder mtimes changed, optional OS file events. Medium.
8. Lifecycle tests (lock, idle exit, cap, failed index, crash recovery) and an appended, rotated log at INFO. Small.
