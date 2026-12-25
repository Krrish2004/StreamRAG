# Daemon and its client

The daemon is the one background process per project that holds the code graph in memory, follows file changes and
runs the tools. Its client is the small module other processes use to start it and to send it one request. The MCP
server, the edit hook, the dashboard, `streamrag status`, two scripts and the scale benchmark all depend on these two
files.

"Today" on this page means version 3.0.0 at commit `43eb0841`. "Target" means the design in
[decisions.md](../decisions.md); none of it is built.

| File | Lines | What it holds today |
|---|---|---|
| `streamrag/daemon.py` | 1,950 | Paths and project hash, the `StreamRAGDaemon` class, first index, watcher, catch-up, 14 command handlers, save loop, start and stop |
| `streamrag/daemon_client.py` | 169 | `ensure_daemon`, `send_request`, the code that starts a daemon, two session helpers |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-daemon-dark.webp">
  <img alt="Target design. Four change sources, the first index, the watcher, the catch-up before a question and the edit hook, all pass through one function, ingest. It updates one graph with one revision, and each change is appended to one journal of 500 entries." src="../figures/m-daemon-light.webp">
</picture>

The figure shows the target. Today the four sources reach the graph through two different functions with different
rules, as the next section describes.

## Today

Terms used below. The **event loop** is the single asyncio thread on which the daemon does all its work. The **bridge**
is the `DeltaGraphBridge` object that turns a file's text into graph changes. The **project hash** is 12 hexadecimal
characters that name a project's files in the state folder.

### Names and files

1. The state folder is `~/.claude/streamrag`. It is created on every call that asks for a path
   (`streamrag/daemon.py:155-171`).
2. The project hash is the first 12 characters of the SHA-256 of `os.path.abspath(project_path)`
   (`streamrag/daemon.py:191`). Symbolic links are not resolved.
3. The socket is `daemon_<hash>.sock` (`streamrag/daemon.py:210`). The PID file is `daemon_<hash>.pid`
   (`streamrag/daemon.py:231`). The lock file is the PID path plus `.lock` (`streamrag/daemon.py:1828`). The log is the
   socket path with `.log` in place of `.sock` (`streamrag/daemon_client.py:69`).
4. The same hash rule is written again in four places: `streamrag/daemon.py:392`, `streamrag/mcp_server.py:56-58`,
   `streamrag/mcp_server.py:64-66` and `streamrag/storage/memory.py:191-193`.

### Start

1. A client calls `ensure_daemon`. It returns `True` when the socket accepts a connection
   (`streamrag/daemon_client.py:33-50,99-104`).
2. Otherwise `_start_daemon` runs `python -m streamrag.daemon --project-path P` as a detached process. The working
   directory is the repository root, and that root is put first on `PYTHONPATH`. Output goes to the log, which is opened
   with mode `"w"` (`streamrag/daemon_client.py:66-81`).
3. The interpreter is `~/.claude/streamrag/venv/bin/python` when that file is executable, else the client's own
   interpreter (`streamrag/daemon_client.py:53-56`).
4. The client then waits up to 15 seconds for a live socket and checks every 20 ms
   (`streamrag/daemon_client.py:30,87-96`). `STREAMRAG_DISABLE_DAEMON` makes the start return `False`
   (`streamrag/daemon_client.py:61-62`).
5. The new daemon takes an exclusive `flock` on the lock file. When the lock is busy and the socket is live, or after
   15 seconds, it exits (`streamrag/daemon.py:73,1869-1887,1828-1831`).
6. It removes an old socket file and writes the PID file (`streamrag/daemon.py:1833-1836`).
7. It loads the bridge before it listens (`streamrag/daemon.py:1838`). The saved graph is used unless the state file
   is more than 24 hours old (`streamrag/daemon.py:309-312`; `streamrag/storage/memory.py:247-259`). Three version-2
   objects are then attached to the bridge (a `VersionedGraph`, a `HierarchicalGraph` and a `BoundedPropagator`) and
   two to the daemon (an `AdaptiveContextStabilizer` and an `AISessionManager`) (`streamrag/daemon.py:318-366`).
8. It sets `_indexing`, opens the Unix socket, and sets the socket's mode to `0600` after the bind
   (`streamrag/daemon.py:1841-1843`).
9. It starts five tasks: the first index, the save loop, the propagation loop, the debounce loop and the watcher
   (`streamrag/daemon.py:1844-1848`).
10. `SIGTERM` and `SIGINT` call `_shutdown` (`streamrag/daemon.py:1856-1858`).

### First index

1. Native parsers for the file extensions present are started in a worker thread (`streamrag/daemon.py:557,567-569`).
   Each parser is tried once in the daemon's life (`streamrag/daemon.py:574-580`).
2. `_discover_files` runs `git ls-files -co --exclude-standard -z -- .` with a 20-second timeout
   (`streamrag/daemon.py:146-149`). It keeps files the registry can handle and drops five folder names and every
   dot-folder (`streamrag/daemon.py:115,452-459`). When git fails for any reason it walks the tree with a different
   skip list (`streamrag/daemon.py:109-113,150-151,460-466`). The home folder and `/` give an empty list
   (`streamrag/daemon.py:444-451`).
3. The cap is `STREAMRAG_MAX_FILES`, default 20,000. The sorted list is cut to the cap and the number left out is kept
   for ping (`streamrag/daemon.py:72,478-482`).
4. Tracked files that are no longer listed are removed (`streamrag/daemon.py:486-487`).
5. Each file is read. A file over 1 MB or one that is not UTF-8 is skipped (`streamrag/daemon.py:76,522-531`). A file
   whose content hash equals the saved hash is skipped (`streamrag/daemon.py:517`). The rest go through
   `_apply_content`, which calls `bridge.process_change` (`streamrag/daemon.py:533-547`).
6. The files are applied with the bridge's `_bulk_loading` flag set. When any file changed, one linking pass over
   the whole graph follows and the revision grows by 1 (`streamrag/daemon.py:492-503`).
7. The index gives the event loop back between two files once 20 ms have passed, then saves
   (`streamrag/daemon.py:74,558-563`).

### One request

1. A connection carries one JSON line in and one JSON line out. The daemon waits up to 10 seconds for the line
   (`streamrag/daemon.py:103,1790`).
2. Every request, of any kind, resets the idle timer (`streamrag/daemon.py:1794`).
3. For `call_tool` only, the daemon first runs `_catch_up_with_disk` (`streamrag/daemon.py:1796`). It lists and stats
   every file in a worker thread, then applies changes 20 files per pass until none is pending or 10 seconds have
   passed (`streamrag/daemon.py:91,116,761-778`). It does nothing while the first index runs or before it has finished
   (`streamrag/daemon.py:767`).
4. `dispatch` looks the command up in a table of 14 names and calls the handler on the event loop. An exception becomes
   `{"error": "<text>"}` (`streamrag/daemon.py:1735-1750,1774-1783`).
5. When files are still pending after the catch-up, the result text gets a first line that says how many
   (`streamrag/daemon.py:1798-1800`).

### A tool call

1. `handle_call_tool` builds a `ToolHost` on the first call and runs the tool in the daemon process
   (`streamrag/daemon.py:724-731`; `streamrag/mcp_tools/host.py:23-43`).
2. It adds an entry to the activity list unless the request says `source: "dashboard"`
   (`streamrag/daemon.py:732-735`). The activity list keeps the last 100 entries (`streamrag/daemon.py:260`).
3. On the other side, the MCP server pings with a 5-second timeout, starts the daemon when the ping fails, waits up to
   20 seconds for indexing, and then sends `call_tool` with a 60-second timeout
   (`streamrag/mcp_server.py:30-33,132-163`).
4. When that returns no result, the MCP server runs the tool itself on a graph it loads
   (`streamrag/mcp_server.py:260-262`).

### Changes after the first index

Three sources report a change, through two different functions.

1. **Catch-up**, before each tool call, as described above. It uses `_apply_content`.
2. **Watcher.** It looks every 2 seconds, or every 50 times the cost of its last listing when that is longer, and
   backs off to 60 seconds after errors (`streamrag/daemon.py:87,92,1553-1554`). Each pass handles at most 20 changed
   files, newest first, and at most 20 deleted files (`streamrag/daemon.py:1613-1634`). A file whose content hash is
   unchanged is skipped (`streamrag/daemon.py:1646`). It uses `_apply_content` (`streamrag/daemon.py:1648`).
3. **Hook.** The command `process_change` (`streamrag/daemon.py:808-865`) takes a different path:
   - It runs the whole index inside the request when the index has not finished and is not running
     (`streamrag/daemon.py:433-442,821`).
   - On calls 1, 11, 21 and so on it checks every tracked file for deletion (`streamrag/daemon.py:106,597-613`).
   - It reads the file with no size limit (`streamrag/daemon.py:878-888`).
   - Two kinds of change are held back: content equal to the cached content, and an edit on one line that changes
     the file's length by at most one character (`streamrag/daemon.py:629-630,652-657,900-910`). In a probe,
     `x = foo` changed to `x = bar` was held back. The reply is then empty (`streamrag/daemon.py:831-832`).
   - A held change waits at least 0.5 seconds. Then the file is read again from disk and applied through
     `_apply_content`, and nobody receives a reply (`streamrag/daemon.py:85,1706-1731`).
   - Otherwise `_process_file_change` calls `bridge.process_change` (`streamrag/daemon.py:915-928`).
   - The change is appended to `_session_changes` (`streamrag/daemon.py:855-859`).
   - The reply is `{"systemMessage": "StreamRAG: N ops | BREAKING: ..."}` (`streamrag/daemon.py:865,936-941`). A
     BREAKING part is built only for a removed node that had callers (`streamrag/daemon.py:957-962`).
   - The hook prints the reply only when it contains the word BREAKING (`hooks/scripts/on_file_change.py:194-200`).

### Dashboard

`handle_dashboard` returns the ping fields and the activity list. It adds the summary only when the client's revision
differs from the daemon's and the first index is over. The summary is built by `streamrag.tui.data.summarize` and kept
per revision (`streamrag/daemon.py:749-759`).

### Save, idle exit and stop

1. The save loop wakes every 60 seconds, or sooner when the idle limit is shorter. It saves when the graph changed
   (`streamrag/daemon.py:84,661-675`).
2. The save runs on the event loop. It writes a temporary file and moves it into place with `os.replace`
   (`streamrag/storage/memory.py:203-221`).
3. After the save, the loop shuts the daemon down when no request arrived for `STREAMRAG_IDLE_SECONDS`, default 3,600.
   The comparison uses wall-clock time (`streamrag/daemon.py:75,290,672-678`).
4. `_shutdown` and the `shutdown` command do the same three things: save, stop the shared native parsers unless
   another `daemon_*.sock` is live, and close the server (`streamrag/daemon.py:680-689,802-806,1889-1894`).
5. `_cleanup` cancels the tasks, saves once more, and removes the socket and the PID file only when the PID file still
   names this process (`streamrag/daemon.py:1896-1925`).

## Contracts

What other modules rely on today.

**Client functions.**

| Function | Behaviour | Evidence |
|---|---|---|
| `ensure_daemon(project_path) -> bool` | `True` when the socket accepts a connection, after starting a daemon when needed | `streamrag/daemon_client.py:99-104` |
| `send_request(project_path, request, timeout=2.0, connect_timeout=0.5) -> dict or None` | `None` for a missing socket, a refused connection, a timeout, an empty reply and invalid JSON alike | `streamrag/daemon_client.py:107-151` |
| `is_socket_live(sock_path, timeout=0.5)` | Used by the daemon itself for the lock and for parser shutdown | `streamrag/daemon_client.py:33-41`; `streamrag/daemon.py:682-687,1875-1884` |
| `_is_daemon_alive` | A private name that three other files import | `hooks/scripts/pre_compact.py:80`; `scripts/init_graph.py:63`; `scripts/query_graph.py:999` |
| `get_socket_path`, `get_pid_path` | Defined in the daemon, imported by the client and one script | `streamrag/daemon_client.py:16`; `scripts/query_graph.py:1053` |

Importers of the client: `streamrag/cli.py:13`, `streamrag/tui/app.py:18`, `streamrag/mcp_server.py:139`,
`hooks/scripts/on_file_change.py:185`, `hooks/scripts/pre_compact.py:80`, `hooks/scripts/pre_read_context.py:207`,
`hooks/scripts/pre_explore_redirect.py:160`, `hooks/scripts/pre_user_prompt.py:304`, `scripts/init_graph.py:63`,
`scripts/query_graph.py:999`, `benchmarks/scale.py:29`.

**Wire format.** One JSON object ending in a newline each way, then the connection closes
(`streamrag/daemon.py:1790-1803`). A request has a `cmd` key (`streamrag/daemon.py:1774`). There is no version field
and no success flag. An error is `{"error": "<text>"}` (`streamrag/daemon.py:1777,1783`).

**Ping reply.** `alive`, `nodes`, `edges`, `revision`, `instance` (the daemon's process id), `indexing`, `indexed`,
`total`, `skipped_by_cap`, `too_broad` (`streamrag/daemon.py:711-722`). The MCP server reads `alive`, `instance`,
`indexing`, `indexed`, `total`, `too_broad`, `skipped_by_cap` and `revision`
(`streamrag/mcp_server.py:146-153,165-177,187-196`).

**Commands with a sender that runs today.**

| Command | Request and reply | Callers |
|---|---|---|
| `ping` | `{}` to the ping reply | `streamrag/mcp_server.py:134,143,152`; `benchmarks/scale.py:36`; `scripts/query_graph.py:1021,1070`; `scripts/init_graph.py:70` |
| `call_tool` | `{tool, arguments, source?}` to `{"result": text}` (`streamrag/daemon.py:724-736`) | `streamrag/mcp_server.py:160-162`; `streamrag/tui/app.py:107-109`; `benchmarks/scale.py:42` |
| `dashboard` | `{revision?}` to `{status, activity, summary?}` (`streamrag/daemon.py:749-759`) | `streamrag/tui/app.py:91`; `streamrag/cli.py:56` |
| `process_change` | `{file_path, abs_file_path, project_path}` to `{}` or `{"systemMessage": text}` (`streamrag/daemon.py:808-865`) | `hooks/scripts/on_file_change.py:187-193` |
| `get_graph_snapshot` | `{}` to `{revision, graph}` (`streamrag/daemon.py:780-784`) | `streamrag/mcp_server.py:191` |
| `get_session_changes` | `{}` to `{changes}` (`streamrag/daemon.py:1456-1458`) | `streamrag/mcp_tools/tracking.py:32` |
| `shutdown` | `{}` to `{"ok": true}` (`streamrag/daemon.py:786-806`) | `benchmarks/scale.py:60,64`; `scripts/query_graph.py:1040` |
| `rescan` | `{}` to `{files_updated}` (`streamrag/daemon.py:1683-1704`) | `scripts/init_graph.py:66`; `scripts/query_graph.py:1003` |
| `get_compact_summary` | `{}` to `{}` or `{"systemMessage": text}` (`streamrag/daemon.py:1416-1454`) | `hooks/scripts/pre_compact.py:82-84` |

The other five commands have no sender that runs. `get_read_context`, `classify_query` and `classify_user_prompt` are
sent only by three hook scripts (`hooks/scripts/pre_read_context.py:210`, `hooks/scripts/pre_explore_redirect.py:163`,
`hooks/scripts/pre_user_prompt.py:307`) that `hooks/hooks.json:4-26` does not register. `start_session` and
`complete_session` are sent only by two client helpers that only tests call (`streamrag/daemon_client.py:154-169`).

**Invariants.**

- One daemon per project hash. The `flock` is released by the operating system when the process ends
  (`streamrag/daemon.py:1826-1831,1877-1887`).
- The socket's mode is `0600` (`streamrag/daemon.py:1843`).
- Only the event loop reads or changes the graph. Worker threads list and stat files and start parsers
  (`streamrag/daemon.py:557,770,1559`).
- A daemon removes only its own socket and PID file (`streamrag/daemon.py:1916-1925`).

**What the daemon reaches into.**

- `ToolHost` uses `daemon.project_path`, `daemon._ensure_bridge()` and `daemon.dispatch()`
  (`streamrag/mcp_tools/host.py:30-39`).
- The daemon imports the dashboard's `summarize` (`streamrag/daemon.py:755`).
- The daemon reads and writes private fields of the bridge: `_registry` (`streamrag/daemon.py:313-314`), `_versioned`,
  `_hierarchical`, `_propagator` (`streamrag/daemon.py:330-347`), `_tracked_files` (`streamrag/daemon.py:486,604`),
  `_bulk_loading` (`streamrag/daemon.py:492,503`), `_content_hashes` (`streamrag/daemon.py:517,545,925,1646,1697,1711`),
  `_file_contents` (`streamrag/daemon.py:539,604,825`) and `_re_parse_file` (`streamrag/daemon.py:1539`).
  `_hierarchical` and `_propagator` are read again at `streamrag/daemon.py:1006-1007,1536-1538`.

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| No daemon runs when a client asks | `ensure_daemon` starts one and waits up to 15 s (`streamrag/daemon_client.py:30,99-104`). When that fails the MCP server runs the tool itself (`streamrag/mcp_server.py:260-262`) | The proxy starts the daemon once inside the call's deadline, retries once, then returns an MCP error that names `streamrag doctor` and the log path. No tool runs outside the daemon (D-07) |
| Two daemons start at the same moment | The `flock` lets one through; the other exits (`streamrag/daemon.py:1877-1887`) | The same lock, in the new file `streamrag/daemon/server.py` (D-21), with a named contract test (D-42) |
| The event loop is busy for longer than the client's timeout | `send_request` returns `None` (`streamrag/daemon_client.py:148-149`), and so does the MCP server's own copy (`streamrag/mcp_server.py:108-115`). The MCP server then runs the tool itself and does not say so (`streamrag/mcp_server.py:158-163,260-262`) | The client reports `timeout` with "daemon busy", never "not running" (D-10). The call is not sent again (D-07) |
| A tool raises | `{"error": text}` (`streamrag/daemon.py:1781-1783`). The reply has no `result`, so the MCP server runs the tool itself (`streamrag/mcp_server.py:163,260-262`) | `{ok: false, error: {code: tool_error, message}}`, shown as an MCP `isError` result (D-06, D-07, D-11) |
| Unknown tool name | A `KeyError` text in `{"error"}` (`streamrag/mcp_tools/host.py:41-43`; `streamrag/daemon.py:1783`) | Error code `unknown_tool`; the proxy applies the version rule, then reports (D-06, D-07) |
| Unknown command or a line that is not JSON | `{"error": text}` (`streamrag/daemon.py:1777,1806-1811`) | Error codes `unknown_command` and `bad_request` (D-06) |
| The first index raises | Logged only (`streamrag/daemon.py:564-565`). Ping says `indexing: false` (`streamrag/daemon.py:504`). Catch-up and watcher do nothing because `_initialized` stays false (`streamrag/daemon.py:767,1555`) | State `degraded` with reason `index_failed`, a `degraded` notice on every answer, retries after 5 s, 30 s and 120 s (D-20) |
| A tool call arrives during the first index | The MCP server waits up to 20 s, then adds its own notice after the answer (`streamrag/mcp_server.py:33,149-152,263-264`) | No wait. The daemon answers from the partial graph with an `indexing` notice placed first, or with error `not_indexed` when nothing is indexed (D-08, D-09, D-20) |
| More files than the cap | The first index stops at the cap (`streamrag/daemon.py:478-482`). The watcher and the catch-up list files with no cap (`streamrag/daemon.py:1605`) and add the rest | A hard limit inside the one discovery function; `skipped_by_cap` is exact (D-19) |
| `git ls-files` fails or times out | The daemon walks the tree with other skip rules, without a log line (`streamrag/daemon.py:150-151,460-466`) | The previous listing is kept, state becomes `degraded` with `listing_failed`, and the listing is retried (D-19). Each git failure is logged (D-21) |
| A file over 1 MB | Skipped by the index and the watcher (`streamrag/daemon.py:526-527`); read whole by the hook path (`streamrag/daemon.py:883-886`) | One rule for every source in `ingest` (D-18); the limit is enforced by the extraction guard (D-29) |
| A file makes the bridge raise | Logged; the new hash is stored anyway, so the file is not tried again until its content changes (`streamrag/daemon.py:542-545`) | The graph is untouched and the hash is not recorded, so the file is tried again on its next change or at restart (D-30). A file whose extraction failed is listed in `failed_files` (D-29) |
| A mass change takes more than 10 s to read | The answer starts with a line that gives the number of pending files (`streamrag/daemon.py:771-777,1798-1800`) | A `catch_up_pending` notice (D-08). The catch-up takes at most 10 s and never more than what remains of the deadline (D-09) |
| An older listing is applied after a newer one | A file created in between is removed from the graph (`streamrag/daemon.py:1633,1661-1666`) | Listings are numbered; an older one is dropped (D-19) |
| A save fails | A warning in the log; the next loop tries again (`streamrag/daemon.py:664-668`) | Ping carries `last_save_error`; three failures in a row set `degraded` with `save_failing` (D-39) |
| The state file is more than 24 hours old | Ignored; the project is indexed from nothing (`streamrag/daemon.py:309-312`) | No age rule. The file is used when its stamp matches; content hashes decide what is parsed (D-39) |
| A native parser does not start or dies | Tried once per daemon life (`streamrag/daemon.py:574-580`) | Restart after 1 s, 5 s and 30 s; after 3 failures in a row the fallback is used and ping reports it (D-37) |
| Client and daemon come from different versions | Not detected: ping has no version (`streamrag/daemon.py:711-722`) | The version rule of `ipc.ensure_daemon` (D-06) |
| The hook runs with no daemon | The hook starts a daemon, and when that fails it indexes in its own process (`hooks/scripts/on_file_change.py:186,206`) | The hook exits 0 with empty output and starts nothing (D-23) |
| No request for the idle limit | The daemon saves and exits (`streamrag/daemon.py:672-678`) | Idle exit stays, in the new file `streamrag/daemon/server.py` (D-21). Every client request counts as activity, polls included (D-40) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| The file cap is undone after the first index. The watcher and the catch-up list files with no cap, and a file with no recorded modification time counts as changed. Ping keeps reporting the old `skipped_by_cap` | `streamrag/daemon.py:478-482,1605,1619-1622,720` | High | D-19 |
| A busy loop, a tool error and a missing daemon look the same to the MCP server, which then runs the tool itself on other data | `streamrag/daemon.py:1780-1783,1797`; `streamrag/mcp_server.py:108-115,163,260-262` | High | D-06, D-07, D-10 |
| Blocking work runs on the event loop: the save, the summary, the snapshot, and the start of a native parser from `_apply_content` | `streamrag/daemon.py:535,675,757,782`; `streamrag/parsers/manager.py:119-126` | High | D-10, D-39, D-37 |
| A failed first index is only logged. The daemon then serves a partial graph with no notice | `streamrag/daemon.py:502-506,564-565,767,1555` | Medium | D-20 |
| A request handler runs the whole index on the event loop | `streamrag/daemon.py:433-442,821,993,1115,1211` | Medium | D-20, D-22 |
| A file listing is taken in a worker thread and applied later, and one listing is reused for up to 10 s. An older listing removes a file a newer one added | `streamrag/daemon.py:770-778,1559-1561,1633,1661-1666` | Medium | D-19 |
| Two ingestion functions with different rules. The hook path has no size limit, no ignore check, stores no modification time and does not contain an exception per file | `streamrag/daemon.py:533-547,814,878-888,915-928` | Medium | D-18 |
| BREAKING notes exist only on the hook path. When the watcher or the catch-up applied the edit first, the hook's reply is empty. Agents with no hook never get a note | `streamrag/daemon.py:629-630,831-832,849,1648,1713`; `hooks/hooks.json:4-14` | Medium | D-18, D-23, D-26 |
| `_session_changes` is filled only by the hook path, is never trimmed, and covers the daemon's life, not an agent's session | `streamrag/daemon.py:293,855-859,1456-1458` | Medium | D-18 |
| The revision counter lives in the daemon, is bumped in four places and is not saved with the graph. It starts at 0 in every new daemon | `streamrag/daemon.py:258,551,613,1542,1665` | Medium | D-18 |
| A bridge error still stores the new content hash, so a half-applied file is not tried again | `streamrag/daemon.py:542-545` | Medium | D-30 |
| Three handlers whose only senders are unregistered hook scripts fill 429 lines with their helpers. Beside them stand the embedding code, `_execute_command`, the two session handlers and their client helpers, and the compact summary, whose output Claude Code discards | `streamrag/daemon.py:986-1414,374-431,582-595,1460-1529,1416-1454`; `streamrag/daemon_client.py:154-169`; `hooks/hooks.json:4-26`; `docs/architecture/README.md:186` | Medium | D-22, D-25 |
| `rescan` clears hashes and modification times and feeds the same content back. It runs on the event loop and lists the project twice per pass | `streamrag/daemon.py:1574,1683-1704` | Medium | D-22, D-04 |
| The project is named by `abspath` of whatever folder the caller had, and the rule is written five times in three files. A symlink or a subfolder start gives a second daemon | `streamrag/daemon.py:191,392`; `streamrag/mcp_server.py:56-58,64-66`; `streamrag/storage/memory.py:191-193`; `streamrag/mcp_server.py:318`; `streamrag/cli.py:20-22` | Medium | D-02 |
| The daemon takes its code root from `CLAUDE_PLUGIN_ROOT`, which the client's own comment calls untrusted and still passes on | `streamrag/daemon.py:26-34,266,1462`; `streamrag/daemon_client.py:64-68` | Medium | D-21 |
| Ping has no version or protocol field. An old daemon keeps serving after an upgrade | `streamrag/daemon.py:711-722` | Medium | D-06 |
| Every start attempt opens the log with mode `"w"`, also one that loses the lock, so it empties the running daemon's log. The default level is WARNING, so the start and stop lines at INFO are never written | `streamrag/daemon_client.py:72-74`; `streamrag/daemon.py:1830,1850,1927,1936` | Medium | D-21 |
| Native parsers are shared by all daemons, tried once each, and stopped by the last daemon that sees no other live socket | `streamrag/daemon.py:574-580,680-689` | Medium | D-37 |
| A git failure switches to the tree walk and its other skip list without a log line | `streamrag/daemon.py:109-115,150-151,460-466` | Medium | D-19, D-21 |
| A saved graph older than 24 hours is thrown away although each file is checked by hash | `streamrag/daemon.py:309-312,517` | Medium | D-39 |
| The client module imports the whole daemon module to get two path functions, so every importer loads the bridge and the gating code | `streamrag/daemon_client.py:16`; `streamrag/daemon.py:36-51` | Medium | D-06, D-02 |
| The MCP server holds a second copy of the socket path and of `send_request` | `streamrag/mcp_server.py:53-117` | Medium | D-06 |
| The fixed interpreter path `~/.claude/streamrag/venv/bin/python` is used for every daemon | `streamrag/daemon_client.py:53-56` | Medium | D-03 |
| `status` waits 120 s for a summary that is withheld while indexing, then says the daemon did not start | `streamrag/daemon.py:753`; `streamrag/cli.py:17,54-69` | Medium | D-05 |
| The daemon imports the dashboard package to build the summary | `streamrag/daemon.py:755` | Low | D-40 |
| The daemon reads and writes nine private fields of the bridge | `streamrag/daemon.py:313,330-347,486,492,503,517,539,545,604,825,925,1006-1007,1536-1539,1646,1697,1711` | Medium | D-27 |
| An unknown tool is reported as the text of a `KeyError` | `streamrag/mcp_tools/host.py:41-43`; `streamrag/daemon.py:1783` | Low | D-06, D-11 |
| Two loops wake five times and twice a second for the daemon's whole life, for a queue and a buffer that D-22 and D-18 remove | `streamrag/daemon.py:85-86,1531-1544,1716-1731` | Low | D-18, D-22 |
| No test names the instance lock, the idle exit, the cap, `handle_dashboard` or `_too_broad` | a search of `tests/` for `_acquire_instance_lock`, `_periodic_save_loop`, `skipped_by_cap`, `STREAMRAG_MAX_FILES`, `handle_dashboard`, `_too_broad` finds no file | Medium | D-42 |
| One file of 1,950 lines. Nothing reads `MAX_BATCH_SIZE`, `LARGE_GRAPH_NODE_COUNT` or `LARGE_GRAPH_EDGE_COUNT`, and only a test calls `_is_process_alive` | `streamrag/daemon.py:90,95-96`; `streamrag/daemon_client.py:21-27`; `tests/test_daemon.py:341-345` | Low | D-21, D-22 |

## Target design

Nothing in this section is built.

### Files

Every file in this table is new. None of them exists today.

| New file | Holds | Decision |
|---|---|---|
| `streamrag/daemon/server.py` | Instance lock, socket, the table of five commands, idle exit, the state machine | D-21 |
| `streamrag/daemon/ingest.py` | Discovery, the cap, numbered listings, `ingest`, the watcher, the catch-up, the relink queue | D-21 |
| `streamrag/daemon/journal.py` | The journal, the dashboard feed, lookup of breaking entries | D-21 |
| `streamrag/daemon/save.py` | The dirty flag and the write in a worker thread | D-21 |
| `streamrag/ipc.py` | The one client: framing, timeouts, typed outcomes, `ensure_daemon`. It replaces `daemon_client.py` | D-06 |
| `streamrag/paths.py` | `resolve_project`, the project id, the state folder and the names of the socket, lock, log and state file | D-02 |

`streamrag/daemon.py` becomes the new package `streamrag/daemon/`. The split happens after the deletions of D-22, and no
file in the package is over 800 lines (D-21). `ipc.py` and `paths.py` use the standard library only (D-02, D-06).

### Public surface

- **Five commands, and no others:** `ping`, `shutdown`, `call_tool`, `dashboard`, `notify_change` (D-22).
- **Wire protocol 1.** One newline-ended JSON request and one reply per connection. A request carries `protocol: 1`.
  A reply is `{ok: true, result, notices, revision}` or `{ok: false, error: {code, message}}`. The error codes are
  `bad_request`, `unknown_command`, `unknown_tool`, `tool_error`, `timeout`, `not_indexed`, `version_mismatch` (D-06).
- **Client outcomes.** `ipc.py` returns one of `Ok`, `DaemonError(code, message)`, `Unreachable`, `Timeout`. It
  refuses a reply over 16 MiB (D-06).
- **Ping** carries `version`, `protocol`, `code_root`, `state`, counts, progress, `skipped_by_cap`, `too_broad`,
  `parsers`, `failed_files` and `last_save_error` (D-06).
- **State machine.** `state` is `loading`, `indexing` (with `indexed` and `total`), `ready`, or `degraded` with reasons
  from `index_failed`, `listing_failed`, `save_failing`, `parser_off` (D-20).
- **Version rule,** applied by `ipc.ensure_daemon`. Equal versions: use the daemon. Client newer: send `shutdown`,
  wait for the instance lock, start its own daemon once, and report `version_mismatch` when they still differ. Client
  older with equal protocol: use the daemon, and the reply carries a `version_skew` notice. Client older with a
  different protocol: report `version_mismatch` and send no shutdown (D-06).
- **Notices.** The daemon writes every notice. A reply carries `notices: [{code, message}]` with the codes `indexing`,
  `catch_up_pending`, `file_cap`, `too_broad`, `failed_files`, `relink_pending`, `fallback_parser`, `truncated`,
  `version_skew`, `degraded`, `broken_callers`, `journal_truncated`. A project with no indexed file answers with error
  `not_indexed` (D-08).
- **`call_tool`** carries `deadline_ms` (D-09) and `seen_revision` (D-26). The daemon's `ToolHost` dispatches by the
  key of the one tool table (D-11). The host turns a tool's exception into `{ok: false, error}` (D-11).
- **`notify_change {path}`** is sent by the edit hook. The daemon ingests the file when its hash differs, then returns
  every journal entry for that file that has breaking items not yet returned to a hook. The daemon writes the note's
  text (D-23).
- **`dashboard`** is polled with `since`; events carry a sequence number (D-40). The summary comes from
  the new file `streamrag/overview.py`, not from `streamrag/tui/` (D-40).
- **`shutdown`** is sent by the new CLI commands `stop`, `uninstall` and `reindex` (D-04), and by
  `ipc.ensure_daemon` when the client is newer than the daemon (D-06).

### One ingestion path

- Disk is authoritative. `ingest(rel_path)` in the new file `streamrag/daemon/ingest.py` is the only way a file
  enters or leaves the graph (D-18).
- The first index, the watcher, the catch-up before a question and `notify_change` all call it with the same rules:
  inside the project, a supported extension, not ignored by git, at most 1 MB, under the cap (D-18).
- It reads and hashes the file off the loop, calls `bridge.reconcile` or `bridge.remove`, and on success bumps the
  revision and appends to the journal (D-18).
- The daemon uses only the bridge's public surface: `reconcile`, `remove`, `bulk()`, `is_current`, `tracked_files`,
  `affected_files`, `revision`, `export_state`, `from_state` (D-27).
- A failure while parsing or planning leaves the graph untouched and the hash unrecorded (D-30).
- No request handler ever indexes. `_maybe_auto_init` leaves the handlers (D-20).

### State the daemon owns

| State | Rule | Decision |
|---|---|---|
| Graph | Read and written only on the event loop, so no lock exists | D-10 |
| Revision | One whole number owned by the bridge, +1 per applied change set, saved with the graph | D-18 |
| Journal | A ring of 500 entries `{revision, time, file, added, changed, removed, breaking, warnings}`, saved with the graph | D-18 |
| Dashboard feed | An in-memory ring of 100 events, fed by tool calls and by each journal append | D-18 |
| File listing | Each listing gets a sequence number; one older than the last applied is dropped; removals come only from the newest | D-19 |
| Relink queue | Dependent nodes beyond `RELINK_BUDGET = 500` wait here; answers carry `relink_pending` until it drains | D-31 |
| State file | The daemon is the only writer and holds its instance lock for as long as it owns the file | D-39 |
| Summary | Built on the loop, cached by revision, rebuilt at most once per 5 s | D-10 |
| Extractor registry | The daemon owns one registry and injects it into the bridge | D-37 |
| TypeScript parser | A child process of this daemon over pipes, started off the loop when the first matching file is ingested | D-37 |
| Log | Opened in append mode at INFO, rotated at 1 MB; each parser start and each git failure is logged | D-21 |

The daemon keeps no per-client state. The proxy holds `base_revision` and `seen_revision` and sends `seen_revision`
with each call (D-26).

### What runs where

- On the event loop: applying a change, running a tool, building the summary (D-10).
- In a worker pool, never touching the graph: file listing, file reading and hashing, extraction, state-file writes
  and starting the parser child (D-10).
- Tools start no subprocess and walk no directory tree (D-10).

### Limits

| Limit | Value | Kind | Decision |
|---|---|---|---|
| Deadline of one tool call | 60 s, override `STREAMRAG_TOOL_TIMEOUT` | existing value | D-09 |
| Catch-up with disk | at most 10 s, and never more than what remains of the deadline | existing value | D-09 |
| Largest source file | 1 MB | existing value | D-18, D-29 |
| File cap | `STREAMRAG_MAX_FILES`, a hard limit | existing setting | D-19 |
| Journal | 500 entries | design constant | D-18 |
| Dashboard feed | 100 events | existing value | D-18 |
| Dependent nodes relinked inside one `reconcile` | 500 | design constant | D-31 |
| Retries of a failed index | after 5 s, 30 s and 120 s, then `degraded` | design constants | D-20 |
| Summary rebuild | at most once per 5 s | design constant | D-10 |
| Ping answer while a state write sleeps 3 s | under 200 ms | target | D-10 |
| Reply size the client accepts | 16 MiB | design constant | D-06 |
| Saved state behind memory | at most 60 s | existing value (`SAVE_INTERVAL_SECONDS`, `streamrag/daemon.py:84`) | D-39 |
| Failed saves before `degraded` | 3 in a row | design constant | D-39 |
| Parser restarts | after 1 s, 5 s and 30 s; off after 3 failures in a row | design constants | D-37 |
| Log rotation | 1 MB | design constant | D-21 |
| Lines per file in `streamrag/daemon/` | 800 | project limit | D-21 |

### What is deleted

- **Commands:** `get_read_context`, `classify_query`, `classify_user_prompt`, `get_compact_summary`,
  `get_session_changes`, `start_session`, `complete_session`, `rescan`, `get_graph_snapshot` (D-22). `process_change`
  is replaced by `notify_change` (D-18, D-23). `rescan` becomes the CLI command `reindex` (D-04, D-22).
- **Ingestion code:** `_process_file_change`, `_apply_content`, `_cleanup_deleted_files`, `_session_changes`,
  `daemon._graph_revision`, and all hook-path debouncing: the tier classifier, the buffer and the flush loop (D-18).
- **Unreached code:** `_execute_command`, the embedding index code, the client helpers for sessions, and the unused
  names `MAX_BATCH_SIZE`, `LARGE_GRAPH_*` and `_is_process_alive` (D-22).
- **Version-2 objects** the daemon attaches today: `VersionedGraph`, `HierarchicalGraph`, `BoundedPropagator`,
  `AdaptiveContextStabilizer` and the session manager go with `streamrag/v2/` (D-22).
- **`daemon_client.py`,** replaced by `ipc.py` (D-06).
- **The 24-hour rule** `is_state_stale` (D-39).
- **Shared parser handling:** `ParserDaemonManager`, parser sockets and PID files (D-37).
- **The read of `CLAUDE_PLUGIN_ROOT`:** the code root is the directory the daemon module was imported from (D-21).
- **The import of `streamrag.tui`** from the daemon (D-40).
- **The fixed interpreter path:** the daemon starter uses the interpreter the launcher ran with (D-03).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| daemon-A1 | What identifies a project? | `sha256(realpath)[:12]` of the path that `paths.resolve_project` returns: the explicit path, else `CLAUDE_PROJECT_DIR`, else the nearest ancestor with `.git`, else the working directory. | D-02 |
| daemon-A2 | Which change source is authoritative? | Disk is; every source calls the one function `ingest(rel_path)`, and notes and `session_changes` come from the journal. | D-18 |
| daemon-A3 | Are commands with no live caller finished or removed? | They are removed with their tests; the command table is exactly `ping`, `shutdown`, `call_tool`, `dashboard`, `notify_change`. | D-22 |
| daemon-A4 | Is the file cap a hard limit? | Yes; it is applied inside the one discovery function over a sorted list, so the index, the watcher and the catch-up see the same set. | D-19 |
| daemon-A5 | What happens when the first index fails or is still running? | Ping carries a `state`; a failed index is retried after 5 s, 30 s and 120 s and then stays `degraded`, and no request handler ever indexes. | D-20 |
| daemon-A6 | What is allowed to block the event loop? | Only graph work: applying a change, running a tool and building the summary; listing, reading, hashing, parsing, state writes and parser start run in a worker pool. | D-10 |
| daemon-A7 | What does the proxy do when the daemon fails? | It never runs a tool itself; each outcome becomes a named MCP error. | D-07 |
| daemon-A8 | What is the protocol contract after an upgrade? | Wire protocol 1 with `version` and `protocol` in ping; only a newer client restarts the daemon. | D-06 |
| daemon-A9 | Is a saved graph older than 24 hours trusted? | Yes; there is no age rule, the stamp `{format: 4, streamrag_version, project_path}` decides, and content hashes decide what is parsed again. | D-39 |
| daemon-A10 | Who owns the native parsers? | Each daemon owns one TypeScript parser as a child process over pipes; nothing is shared between projects, and the Rust binary and the JVM parser are removed. | D-37 |

## How to check

Run these once the decisions are built. Each line names the decision whose "Done when" it comes from. Tests that start
a daemon use a temporary home folder.

**Structure**

- `wc -l streamrag/daemon/*.py` shows no file over 800 lines (D-21).
- A test asserts the command table equals the five names (D-22).
- `grep -rn "_apply_content\|_process_file_change\|_graph_revision\|_session_changes\|DebounceTier" streamrag` is
  empty (D-18).
- `grep -rn "get_graph_snapshot" streamrag` is empty (D-07).
- `grep -rn "streamrag.tui" streamrag/daemon streamrag/overview.py` is empty; both paths are new (D-40).
- `grep -rn "sha256\|\.claude/streamrag" streamrag hooks scripts` matches only `paths.py`, `models.node_id` and the
  guarded literal in `launch.py` (D-02).
- `grep -rn "save_project_state\|load_project_state" streamrag hooks scripts` shows callers only in the daemon package
  (D-39).
- A lint test fails on `bridge\._[a-z]` outside `streamrag/bridge/` (D-27).
- `grep -n "socket\." streamrag/mcp_server.py streamrag/tui streamrag/cli.py` is empty (D-06).

**Identity and protocol**

- A test calls `resolve_project` from `repo/`, `repo/sub`, a symlink to `repo` and a hook payload, and gets one id
  (D-02).
- Fake-socket tests cover each outcome, each error code and an oversize reply (D-06).
- A fake daemon with an older version receives exactly one shutdown and one start (D-06).
- A fake daemon with a newer protocol produces `version_mismatch` and receives no shutdown (D-06).
- A daemon test forces each notice condition and finds the matching code (D-08).
- A daemon test with a looping tool ends within one check after the deadline (D-09).
- An unknown tool through a fake daemon returns `isError` (D-11).

**Ingestion**

- One edit delivered by watcher, catch-up and hook in every order gives one journal entry (D-18).
- An edit applied by the watcher appears in `session_changes` for a client with no hook (D-18).
- A file removal bumps the revision. Revision and journal survive a daemon restart (D-18).
- 600 edits leave 500 entries, and a query from revision 0 carries `journal_truncated` (D-18).
- A hook request for `../outside.py`, an ignored file or a 2 MB file changes nothing (D-18).
- With cap 3 and 6 files, 3 are tracked after the index, after one catch-up, after one watcher pass and after a
  restart, and `skipped_by_cap` is 3 each time (D-19).
- Applying listing 1 after listing 2 changes nothing (D-19).
- A failing fake git gives state `degraded` and an unchanged file set (D-19).
- An extractor that raises leaves `graph.compute_hash()` and `is_current` unchanged (D-30).
- A module changed to a syntax error keeps its nodes and adds a `failed_files` notice to `get_callers` (D-29).

**State and failure**

- A first index made to raise once gives state `degraded` with `index_failed`, a notice on a tool reply, then `ready`
  after the retry (D-20).
- A patched index function that fails when called from a request handler is never triggered by the suite (D-20).
- A test with a state write stubbed to sleep 3 s gets a ping answer in under 200 ms, a target (D-10).
- Two dashboard requests 1 s apart after two revision bumps call the summary builder once (D-10).
- A test starts a second client against a running daemon and finds the earlier log lines intact (D-21).
- A state file with a modification time 3 days old and unchanged sources loads with no file parsed again (D-39).
- A file with format 99 is left on disk by loading, with reason `other_version` (D-39).
- With a fake daemon in state `indexing` (3 of 10), `status` prints `indexing 3 of 10` (D-05).

**What reaches the agent**

- A daemon test deletes a called function through the watcher path; the next `call_tool` for an unrelated tool carries
  `broken_callers` once and a second call does not (D-26).
- The hook script, run against a fake socket, exits 0 with empty stdout in under 3 s when no socket exists, and the
  state folder is unchanged byte for byte (D-23).
- Renaming `foo` to `bar` with a caller gives one breaking entry with reason `renamed` (D-24).

**Parser and dashboard**

- No `*.sock` or `*.pid` file exists under the state folder's `parsers` path after indexing a TypeScript fixture
  (D-37).
- Killing the Node child three times leaves ping `parsers.typescript` at `fallback(...)` with TypeScript files still
  indexed (D-37).
- Daemon exit leaves no child process, and a second daemon on another project starts its own child (D-37).
- A dashboard request with `since=n` returns only later events, and a file removal produces a `delete` event (D-40).

**Contract tests**

- `python -m pytest tests/test_contracts.py -q` passes, with named tests for the cap and its notice, the 1 MB skip,
  idle exit, the instance lock, the retried index and the version rule. `tests/test_contracts.py` is a new file
  (D-42).
