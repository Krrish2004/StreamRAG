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
| No daemon runs when a client asks | `ensure_daemon` starts one and waits up to 15 s (`streamrag/daemon_client.py:30,99-104`). When that fails the MCP server runs the tool itself (`streamrag/mcp_server.py:260-262`) | The proxy starts the daemon once when it starts (D-44). A call whose request was not delivered runs `ipc.ensure_daemon` once inside the call's deadline and sends the request once more. When the daemon is still unreachable the result is `isError` with the first line ``not_running: StreamRAG daemon is not running; run `streamrag doctor` `` and the log path. No tool runs outside the daemon (D-07) |
| Two daemons start at the same moment | The `flock` lets one through; the other exits (`streamrag/daemon.py:1877-1887`) | The same lock on `daemon_<id>.lock` (D-02), in the new file `streamrag/daemon/server.py` (D-21), with a named contract test (D-42) |
| A client connects while the saved graph is being loaded | The daemon loads the bridge before it opens the socket (`streamrag/daemon.py:1838-1842`), so the client finds no socket and waits up to 15 s (`streamrag/daemon_client.py:30,87-96`) | The daemon listens first. State is `loading`: `ping` and `dashboard` answer at once, and `call_tool` and `notify_change` wait for the load inside their own deadline. When the deadline passes first the reply is `timeout` with state `loading` (D-09, D-10, D-20) |
| The event loop is busy for longer than the client's timeout | `send_request` returns `None` (`streamrag/daemon_client.py:148-149`), and so does the MCP server's own copy (`streamrag/mcp_server.py:108-115`). The MCP server then runs the tool itself and does not say so (`streamrag/mcp_server.py:158-163,260-262`) | `ipc` returns `Timeout`. The proxy shows `timeout: no answer from the StreamRAG daemon within <N> s (daemon busy)`, never "not running", and does not send the call again (D-07, D-10) |
| A tool raises | `{"error": text}` (`streamrag/daemon.py:1781-1783`). The reply has no `result`, so the MCP server runs the tool itself (`streamrag/mcp_server.py:163,260-262`) | `{ok: false, error: {code: tool_error, message}, notices, revision, epoch}`, shown as an MCP `isError` result with the notices above the message (D-06, D-07, D-11) |
| A tool runs past its deadline | The MCP server gives up after 60 s and runs the tool itself (`streamrag/mcp_server.py:30-33,160-163,260-262`) | The tool raises `ToolTimeout` at a loop boundary. The daemon replies `timeout` with a message that names `state`, `indexed` and `total`. The call is not sent again (D-07, D-09) |
| Unknown tool name | A `KeyError` text in `{"error"}` (`streamrag/mcp_tools/host.py:41-43`; `streamrag/daemon.py:1783`) | Error code `unknown_tool`. The proxy shows the notices, the code and the message and sends nothing again (D-06, D-07) |
| Unknown command or a line that is not JSON | `{"error": text}` (`streamrag/daemon.py:1777,1806-1811`) | Error codes `unknown_command` and `bad_request` (D-06) |
| A request line longer than 65,536 bytes | The limit is asyncio's default; `start_unix_server` gets no `limit=` (`streamrag/daemon.py:1842`) | `MAX_REQUEST_BYTES` = 65,536 is passed as `limit=`. A longer line is answered `bad_request` and the connection is closed (D-47) |
| A connection sends no complete line | Closed after 10 s with a debug log line and no reply (`streamrag/daemon.py:103,1790,1804-1805`) | The same: closed after 10 s (existing value of `CLIENT_READ_TIMEOUT`) with no reply (D-47) |
| Many connections are open at once | Connections are not counted (`streamrag/daemon.py:1787-1819`) | At most `MAX_CONNECTIONS` = 64 (design constant). A connection over the limit gets the error envelope with code `busy` and empty `notices`, and is closed before its request is read (D-47) |
| The first index raises | Logged only (`streamrag/daemon.py:564-565`). Ping says `indexing: false` (`streamrag/daemon.py:504`). Catch-up and watcher do nothing because `_initialized` stays false (`streamrag/daemon.py:767,1555`) | State `degraded` with reason `index_failed` and a `degraded` notice on every answer. The pass runs again after 5 s, 30 s and 120 s. After the third failed retry only `streamrag reindex` or a daemon restart starts one (D-20) |
| A tool call arrives during the first index | The MCP server waits up to 20 s, then adds its own notice after the answer (`streamrag/mcp_server.py:33,149-152,263-264`) | No wait for the index. The daemon answers from the partial graph with an `indexing` notice placed first, or with error `not_indexed`, whose message gives `state`, `indexed` and `total`, when the graph holds no file (D-08, D-09, D-20) |
| More files than the cap | The first index stops at the cap (`streamrag/daemon.py:478-482`). The watcher and the catch-up list files with no cap (`streamrag/daemon.py:1605`) and add the rest | A hard limit inside the one discovery function. `skipped_by_cap` is exact, and a file cut by the cap is in the listing's `skipped` map with reason `over_cap` (D-19) |
| `git ls-files` fails or times out | The daemon walks the tree with other skip rules, without a log line (`streamrag/daemon.py:150-151,460-466`) | The previous listing is kept, the reason `listing_failed` makes the state `degraded`, and a new listing is taken at the next watcher interval (D-19, D-20). Each git failure is logged (D-21). `os.walk` is used only when the project is not a git repository, decided once at start (D-19) |
| A file over 1 MB | Skipped by the index and the watcher (`streamrag/daemon.py:526-527`); read whole by the hook path (`streamrag/daemon.py:883-886`) | One rule for every source. Discovery compares the `os.stat` size with `MAX_SOURCE_BYTES` = 1,000,000 bytes (existing value) and never reads the file (D-18, D-19). An indexed file that grows past the limit loses its nodes, and its journal entry has the warning `too_large` (D-18). The extraction guard checks the size for every other caller (D-29) |
| A file makes the bridge raise | Logged; the new hash is stored anyway, so the file is not tried again until its content changes (`streamrag/daemon.py:542-545`) | `apply` returns a `ChangeSet` with status `failed`. Graph, hash and revision are untouched (D-30). The file is listed in `failed_files` with its reason. The hash of the failed attempt is kept in memory, so the same bytes are not parsed twice, and the file is tried again on its next change or at restart (D-29) |
| A mass change takes more than 10 s to read | The answer starts with a line that gives the number of pending files (`streamrag/daemon.py:771-777,1798-1800`) | A `catch_up_pending` notice (D-08). The catch-up takes at most 10 s and never more than what remains of the deadline (D-09) |
| An older listing is applied after a newer one | A file created in between is removed from the graph (`streamrag/daemon.py:1633,1661-1666`) | Listings are numbered. An older one is dropped, and removals come only from the newest (D-19) |
| A save fails | A warning in the log; the next loop tries again (`streamrag/daemon.py:664-668`) | Ping carries `last_save_error`. Three failures in a row set `degraded` with `save_failing`. One successful save clears both (D-39) |
| The daemon is killed between two saves | The next daemon loads the last saved graph, and its revision counter starts at 0 again (`streamrag/daemon.py:258,661-675`) | The record on disk has `final: false`. The next daemon loads graph, hashes, tiers and revision, takes a new epoch and starts with an empty journal. The files whose hashes differ are parsed again (D-39) |
| The state file is more than 24 hours old | Ignored; the project is indexed from nothing (`streamrag/daemon.py:309-312`) | No age rule. The file is used when its stamp `{format: 4, streamrag_version, project_path}` matches. Content hashes decide what is parsed (D-39) |
| A native parser does not start or dies | Tried once per daemon life (`streamrag/daemon.py:574-580`) | `NodeParser` waits 1 s after the first failure in a row and 5 s after the second. The third switches the parser off for the daemon's life. Meanwhile the tree-sitter fallback parses. Ping reports `parsers.typescript` as `fallback(<reason>)`, the state stays `ready`, and answers carry a `fallback_parser` notice (D-20, D-37) |
| Client and daemon come from different versions | Not detected: ping has no version (`streamrag/daemon.py:711-722`) | Every request carries `version`. The daemon refuses a different `protocol` or a newer `version` with `version_mismatch` and serves an older sender with a `version_skew` notice. `ipc.ensure_daemon` applies the version rule (D-06) |
| The hook runs with no daemon | The hook starts a daemon, and when that fails it indexes in its own process (`hooks/scripts/on_file_change.py:186,206`) | The hook exits 0 with empty output and starts nothing (D-23). The proxy started the daemon when the agent session began (D-44). With no daemon the edit is ingested by the catch-up when a daemon next runs (D-23) |
| No request for the idle limit | The daemon saves and exits. The comparison uses wall-clock time (`streamrag/daemon.py:290,672-678,1794`) | The daemon exits when no request line has arrived for 3,600 s (existing value; override `STREAMRAG_IDLE_SECONDS`), measured with `time.monotonic()`. Every command counts, polls included. Idle exit runs the shutdown sequence of D-21 (D-40, D-47) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| The file cap is undone after the first index. The watcher and the catch-up list files with no cap, and a file with no recorded modification time counts as changed. Ping keeps reporting the old `skipped_by_cap` | `streamrag/daemon.py:478-482,1605,1619-1622,720` | High | D-19 |
| A busy loop, a tool error and a missing daemon look the same to the MCP server, which then runs the tool itself on other data | `streamrag/daemon.py:1780-1783,1797`; `streamrag/mcp_server.py:108-115,163,260-262` | High | D-06, D-07, D-10 |
| Blocking work runs on the event loop: the save, the summary, the snapshot, and the start of a native parser from `_apply_content` | `streamrag/daemon.py:535,675,757,782`; `streamrag/parsers/manager.py:119-126` | High | D-07, D-10, D-37, D-39 |
| The saved graph is loaded before the socket opens, so a client sees no daemon for as long as the load takes | `streamrag/daemon.py:1838-1842`; `streamrag/daemon_client.py:30,87-96` | Medium | D-10, D-20 |
| A failed first index is only logged. The daemon then serves a partial graph with no notice | `streamrag/daemon.py:502-506,564-565,767,1555` | Medium | D-20 |
| A request handler runs the whole index on the event loop | `streamrag/daemon.py:433-442,821,993,1115,1211` | Medium | D-20, D-22 |
| A file listing is taken in a worker thread and applied later, and one listing is reused for up to 10 s. An older listing removes a file a newer one added | `streamrag/daemon.py:770-778,1559-1561,1633,1661-1666` | Medium | D-19 |
| Every tool call and every watcher pass runs `git ls-files` and stats every listed file. No listing is shared between callers | `streamrag/daemon.py:770,1559,1599-1611` | Medium | D-19 |
| `git ls-files` as it is called does not enter submodules, so submodule sources are missing from the graph and no answer says so | `streamrag/daemon.py:147` | Medium | D-19 |
| Two ingestion functions with different rules. The hook path has no size limit, no ignore check, stores no modification time and does not contain an exception per file | `streamrag/daemon.py:533-547,814,878-888,915-928` | Medium | D-18 |
| BREAKING notes exist only on the hook path. When the watcher or the catch-up applied the edit first, the hook's reply is empty. Agents with no hook never get a note | `streamrag/daemon.py:629-630,831-832,849,1648,1713`; `hooks/hooks.json:4-14` | Medium | D-18, D-23, D-26 |
| `_session_changes` is filled only by the hook path, is never trimmed, and covers the daemon's life, not an agent's session | `streamrag/daemon.py:293,855-859,1456-1458` | Medium | D-18, D-25 |
| The revision counter lives in the daemon, is bumped in four places and is not saved with the graph. It starts at 0 in every new daemon | `streamrag/daemon.py:258,551,613,1542,1665` | Medium | D-18, D-27 |
| A bridge error still stores the new content hash, so a half-applied file is not tried again | `streamrag/daemon.py:542-545` | Medium | D-29, D-30 |
| Three handlers whose only senders are unregistered hook scripts fill 429 lines with their helpers. Beside them stand the embedding code, `_execute_command`, the two session handlers and their client helpers, and the compact summary, whose output Claude Code discards | `streamrag/daemon.py:986-1414,374-431,582-595,1460-1529,1416-1454`; `streamrag/daemon_client.py:154-169`; `hooks/hooks.json:4-26`; `docs/architecture/README.md`, "Code that nothing uses yet" | Medium | D-12, D-22, D-25 |
| `rescan` clears hashes and modification times and feeds the same content back. It runs on the event loop and lists the project twice per pass | `streamrag/daemon.py:1574,1683-1704` | Medium | D-04, D-22 |
| The project is named by `abspath` of whatever folder the caller had, and the id is computed six times in four files. A symlink or a subfolder start gives a second daemon | `streamrag/daemon.py:191,392`; `streamrag/mcp_server.py:56-58,64-66`; `streamrag/storage/memory.py:191-193`; `hooks/scripts/pre_user_prompt.py:131`; the callers that pick the path: `streamrag/mcp_server.py:318`; `streamrag/cli.py:20-22` | Medium | D-02 |
| The daemon takes its code root from `CLAUDE_PLUGIN_ROOT`, which the client's own comment calls untrusted and still passes on | `streamrag/daemon.py:26-34,266,1462`; `streamrag/daemon_client.py:64-68` | Medium | D-21 |
| Ping has no version or protocol field. An old daemon keeps serving after an upgrade | `streamrag/daemon.py:711-722` | Medium | D-06 |
| Every start attempt opens the log with mode `"w"`, also one that loses the lock, so it empties the running daemon's log. The default level is WARNING, so the start and stop lines at INFO are never written | `streamrag/daemon_client.py:72-74`; `streamrag/daemon.py:1830,1850,1927,1936` | Medium | D-21 |
| The socket is bound with default permissions and narrowed afterwards. The state folder is created with no mode, and the log file with default permissions | `streamrag/daemon.py:169-170,1842-1843`; `streamrag/daemon_client.py:72` | Medium | D-47 |
| The size of a request line is limited only by a library default, and open connections are not counted | `streamrag/daemon.py:1787-1819,1842` | Low | D-47 |
| Idle time is the difference of two wall-clock readings, so a clock change ends a daemon early or keeps it past the limit | `streamrag/daemon.py:290,676,1794` | Low | D-47 |
| Native parsers are shared by all daemons, tried once each, and stopped by the last daemon that sees no other live socket | `streamrag/daemon.py:574-580,680-689` | Medium | D-37 |
| A git failure switches to the tree walk and its other skip list without a log line | `streamrag/daemon.py:109-115,150-151,460-466` | Medium | D-19, D-21 |
| A saved graph older than 24 hours is thrown away although each file is checked by hash | `streamrag/daemon.py:309-312,517` | Medium | D-39 |
| The client module imports the whole daemon module to get two path functions, so every importer loads the bridge and the gating code | `streamrag/daemon_client.py:16`; `streamrag/daemon.py:36-51` | Medium | D-02, D-06 |
| The MCP server holds a second copy of the socket path and of `send_request` | `streamrag/mcp_server.py:53-117` | Medium | D-06, D-07 |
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
| `streamrag/daemon/__init__.py` | No logic | D-21 |
| `streamrag/daemon/__main__.py` | Argument parsing; calls `server.run`. `python -m streamrag.daemon` stays the start command | D-21 |
| `streamrag/daemon/server.py` | Instance lock, socket and its limits, the table of five commands, deadlines per request, the state machine, signals, idle exit, log rotation | D-20, D-21, D-47 |
| `streamrag/daemon/ingest.py` | Discovery, the cap, numbered and shared listings, `ingest`, the index pass and its retry timers, the watcher, the catch-up, `index_project`, the one call of `build_registry` with its `NodeParser`, and the task that calls `bridge.relink_pending(RELINK_SLICE)` between requests | D-18, D-19, D-20, D-21, D-31, D-37 |
| `streamrag/daemon/journal.py` | The journal, `dropped_through`, the dashboard feed, the hook reply text for breaking entries, the count behind the `broken_callers` notice | D-18, D-21, D-23, D-26 |
| `streamrag/daemon/notices.py` | One function that builds the `notices` list of every reply | D-08, D-21 |
| `streamrag/daemon/save.py` | Reading the saved state at start, the dirty flag, composing the record, the write in a worker thread, `last_save_error` and the `save_failing` count | D-21, D-39 |
| `streamrag/ipc.py` | The one client: framing, timeouts, typed outcomes, `request`, `ensure_daemon`. It replaces `streamrag/daemon_client.py` | D-06 |
| `streamrag/paths.py` | `resolve_project`, `project_id`, `daemon_ids`, the state directory and every name in it | D-02 |
| `streamrag/parsers/node.py` | `NodeParser`, the owner of the TypeScript parser child. The daemon package has no file for the parser | D-21, D-37 |

`streamrag/daemon.py` becomes the new package `streamrag/daemon/` with exactly the seven files above. The split happens
after the deletions of D-22, and no file in the package is over 800 lines (D-21). `streamrag/ipc.py` and
`streamrag/paths.py` use the standard library only, and importing them loads no other module of the package:
`streamrag/__init__.py` keeps its docstring and `__version__` and nothing else (D-02, D-06).

The names in the state directory are the socket `daemon_<id>.sock`, the instance lock `daemon_<id>.lock`, the log
`daemon_<id>.log` with its rotated copy `daemon_<id>.log.1`, and the state file `graph_<id>.json` with its temporary
file `graph_<id>.json.tmp`. There is no PID file and no parser log (D-02).

### Public surface

- **Five commands, and no others:** `ping`, `shutdown`, `call_tool`, `dashboard`, `notify_change`. When the ship gate of
  D-23 fails, `notify_change` is deleted and the table has four names (D-22).
- **Wire protocol 1.** One newline-ended JSON request and one reply per connection. Every request carries `cmd`,
  `protocol: 1` and `version`, the sender's `streamrag.__version__`. A reply is
  `{ok: true, result, notices, revision, epoch}` or `{ok: false, error: {code, message}, notices, revision, epoch}`.
  `revision` and `epoch` are `null` while `state` is `loading` (D-06).
- **Error codes sent by the daemon:** `bad_request`, `unknown_command`, `unknown_tool`, `not_found`, `ambiguous`,
  `tool_error`, `timeout`, `not_indexed`, `version_mismatch`, `busy`. Two codes are made by a client and never sent by
  the daemon: `bad_reply`, made by `streamrag/ipc.py`, and `not_running`, made by the proxy (D-06, D-07, D-47).
- **Client outcomes.** `streamrag/ipc.py` returns one of `Ok(result, notices, revision, epoch)`,
  `DaemonError(code, message, notices, revision, epoch)`, `Unreachable`, `Timeout`. A reply over 16 MiB (design
  constant), a reply that is not a JSON object with `ok`, and a connection closed before a full line are all
  `DaemonError("bad_reply", ...)` (D-06).
- **Three client calls.** `ipc.request(project, cmd, fields, deadline)` sends one request and never starts or stops a
  daemon. `ipc.request_id(project_id, cmd, fields, deadline)` does the same for a daemon named by the id in its
  socket name; `ipc.request` calls it with `paths.project_id(project)`, and `streamrag stop --all` calls it with each
  id from `paths.daemon_ids()` (D-04). `ipc.ensure_daemon(project, deadline)` pings, starts a daemon with the `sys.executable` of the calling client
  when the outcome is `Unreachable`, applies the version rule and returns the first ping whose `state` is not
  `loading`. It never starts a daemon when `STREAMRAG_DISABLE_DAEMON` is set. The proxy, the CLI and the dashboard call
  `ensure_daemon`. The edit hook calls only `ipc.request` (D-06, D-07, D-23).
- **Ping** has exactly fifteen fields: `version`, `protocol`, `code_root`, `state`, `reasons`, `nodes`, `edges`,
  `indexed`, `total`, `skipped_by_cap`, `too_broad`, `parsers`, `failed_files`, `last_save_error`, `dropped_links`.
  It answers with the ok envelope, so it carries `revision` and `epoch`. Today's `alive`, `indexing` and `instance` are
  dropped, and today's `revision` moves to the envelope (D-06).
- **State machine.** `state` is the first that applies of `loading`, `indexing` (with `indexed` and `total`),
  `degraded` (no pass is running and `reasons` is not empty) and `ready`. `reasons` is a list from `index_failed`,
  `listing_failed`, `save_failing` and is present in every state. There is no `parser_off` reason: a parser that is
  switched off is reported by `parsers.typescript` and by the `fallback_parser` notice and does not change `state`
  (D-20, D-37).
- **Version rule.** The daemon answers `ping` and `shutdown` for every protocol and version. For every other command it
  refuses a request whose `protocol` differs, or whose `version` is newer than its own, with `version_mismatch`, and
  runs nothing. It serves an older sender with protocol 1 and adds a `version_skew` notice. `ipc.ensure_daemon` acts on
  the ping result. Equal versions: use the daemon. Client newer: send `shutdown`, wait for the instance lock, start
  its own daemon once, and return `version_mismatch` when the versions still differ. Client older with equal protocol:
  use the daemon. Client older with a different protocol: return `version_mismatch` and send no shutdown. A ping reply
  with no `version` field comes from a 3.0.0 daemon and counts as older with a different protocol (D-06).
- **Notices.** The daemon writes every notice, in one function in `streamrag/daemon/notices.py`. Every reply, ok and
  error alike, carries `notices: [{code, message}]`. The thirteen codes, in this order: `indexing`,
  `catch_up_pending`, `file_cap`, `too_broad`, `failed_files`, `relink_pending`, `fallback_parser`, `stale_snippet`,
  `truncated`, `version_skew`, `degraded`, `broken_callers`, `journal_truncated`. A reply holds at most one notice per
  code, and a message is one line of at most 200 characters (design constant). The `relink_pending` message counts the
  nodes on the relink queue plus the nodes in `bridge.link_failures()`. The `fallback_parser` notice is raised only by
  TypeScript and JavaScript files whose stored tier is `tree-sitter`. The notices are outside the 12,000-character
  limit of `result`. A project with no indexed file answers with error `not_indexed` (D-08, D-16, D-30, D-37).
- **`call_tool`** from a proxy has exactly the fields `protocol`, `version`, `cmd`, `tool`, `arguments`,
  `deadline_ms`, `epoch`, `base_revision` and `seen_revision`. The dashboard adds `source: "dashboard"`. A request with
  no `deadline_ms` is `bad_request`. A request with no `epoch`, `base_revision` or `seen_revision` is answered as if it
  carried the daemon's current values. When the request's `epoch` differs from the daemon's, the daemon uses revision
  0 for both numbers, and `session_changes` carries the `journal_truncated` notice (D-06, D-09, D-26).
- **Tool host.** The daemon's `ToolHost` dispatches by the key of the one tool table and is the one implementation of
  `ToolContext`: `project_path`, `graph`, `bridge`, `journal`, `base_revision`, `deadline`, `overview()`,
  `file_status(rel_path)` and `notice(code, message)`. The host maps `NotFound` to `not_found`, `Ambiguous` to
  `ambiguous`, `BadArguments` to `bad_request`, `ToolTimeout` to `timeout`, and every other exception to `tool_error`
  (D-11).
- **`broken_callers`.** For each `call_tool`, `streamrag/daemon/notices.py` asks `streamrag/daemon/journal.py` for the
  entries after `seen_revision` that have breaking items. When there are any, the reply carries one `broken_callers`
  notice. The notice does not depend on the hook (D-26).
- **`notify_change {path}`** is sent by the edit hook with an absolute path. The daemon converts it to a
  project-relative path and calls `ingest`. A relative `path`, or a path outside the project root, is answered
  `bad_request` and changes nothing. The reply is `{ok: true, result: {note: <text or null>}, notices, revision,
  epoch}`. When `ingest` applied a change, `note` is built from the breaking items of the journal entry it appended.
  When the file's hash was already current, `note` is built from the newest journal entry for that file, and only when
  that entry was appended at most 5 s earlier (design constant). In every other case `note` is null. The daemon writes
  the note's text, at most 600 characters (design constant), and keeps no record of what a hook received (D-18, D-23).
- **`dashboard`.** Request: `{cmd: "dashboard", protocol: 1, version, since, summary_revision}`. Result:
  `{instance, status, events, next, summary_revision, summary}`. `instance` is 8 random hexadecimal characters (design
  constant) that the daemon makes at process start; it is in this result only and is not a ping field. `status` holds
  the ping fields. `summary` is present when state is `ready` or `degraded` and the request's `summary_revision`
  differs from the result's. The summary comes from the new file `streamrag/overview.py`, not from `streamrag/tui/`
  (D-10, D-40).
- **`shutdown`** is sent by the CLI commands `stop`, `stop --all`, `uninstall` and `reindex` (D-04), and by
  `ipc.ensure_daemon` when the client is newer than the daemon (D-06). `reindex` and `stop --all` delete the state
  file only while they hold the instance lock (D-04, D-39).
- **`index_project(root, files=None)`** in `streamrag/daemon/ingest.py` is a context manager that runs the first-index
  path in-process with the daemon's rules and registry and closes the parser child on exit. The daemon's first index,
  the accuracy benchmark and tests call it (D-18, D-41).

### One ingestion path

- Disk is authoritative. The coroutine `ingest(rel_path)` in the new file `streamrag/daemon/ingest.py` is the only way
  a file enters or leaves the graph. The first index, the watcher, the catch-up before a question and `notify_change`
  all call it (D-18).
- **Admission.** A path is ingested only when the one discovery function admits it: inside the project, a supported
  extension, not ignored by git, not inside a submodule, at most `MAX_SOURCE_BYTES` = 1,000,000 bytes (existing value),
  under the cap. For `notify_change`, a path in the listing the daemon holds is admitted; for a path that is not in it,
  `ingest` takes a new listing. A tracked path that is no longer admitted is removed with `bridge.remove`; when the
  file still exists the journal entry's `warnings` names the rule: `too_large`, `ignored` or `over_cap` (D-18, D-19).
- **Steps.** Off the loop: `os.stat`, read the bytes, hash them with `bridge.content_hash`. On the loop:
  `bridge.is_current(rel_path, hash)` ends the call with status `current`. Otherwise, off the loop: decode UTF-8 and
  run `bridge.extract`. Then, on the loop: `bridge.apply` receives the hash and the extraction result and returns a
  `ChangeSet`. `apply` never parses and never waits. Bytes that are not valid UTF-8 are a `failed` extraction with
  reason `parser_error` (D-10, D-18, D-29).
- **One call per path at a time.** A call that waited compares the hash again, so one edit seen by the watcher, the
  catch-up and the hook gives one `apply` (D-18).
- **Result.** `ingest` returns `IngestResult(status, change_set)` with status `applied`, `current`, `removed`,
  `not_admitted` or `failed` (D-18).
- **Journal.** `ingest` appends one entry for each `ChangeSet` in which `added`, `changed`, `removed`, `breaking` or
  `warnings` is not empty, in the same loop turn. While the graph is built from nothing, inside `bridge.bulk()`,
  `ingest` appends nothing to the journal and nothing to the feed (D-18, D-30).
- **Bridge surface the daemon uses:** `content_hash`, `extract`, `apply`, `remove`, `bulk()`,
  `relink_pending(max_nodes)`, `pending_relinks`, `is_current`, `tracked_files`, `failed_files`, `link_failures`,
  `revision`, `epoch`, `export_state`, `from_state`. The daemon never calls `reconcile`, which blocks for the length of
  the parse; tests call it. The daemon uses no underscore attribute of the bridge (D-27).
- A `failed` extraction, or an exception while planning, leaves graph, hash and revision untouched (D-30).
- **Listings.** One discovery function produces every listing, off the loop. A listing is
  `{rel_path: (size, mtime_ns)}` plus `skipped: {rel_path: reason}` with reason `too_large`, `over_cap` or `submodule`.
  At most one listing runs at a time. A caller uses only a listing that started after the caller asked, and callers
  that arrive while a listing runs share the next one. The watcher skips its pass when a listing started within the
  current watcher interval. Files inside a git submodule are not indexed (D-19).
- **Index pass.** After loading, one index pass runs in the background: a listing, then `ingest` for each listed file.
  With no usable saved state it is a build from nothing inside `bridge.bulk()` and ends when the relink queue is empty.
  The watcher and the catch-up start when the first pass has completed (D-20, D-31).
- No request handler ever indexes. `_maybe_auto_init` is deleted (D-20).

### State the daemon owns

| State | Rule | Decision |
|---|---|---|
| Graph | Read and written only on the event loop, so no lock exists | D-10 |
| Revision | One whole number owned by the bridge, which alone changes it: +1 in each call of `apply`, `remove` or `relink_pending`, and at each exit of `bulk()`, that changed a node, span or link. Saved with the graph. `ingest` never changes it | D-18, D-27 |
| Epoch | 12 random hexadecimal characters (design constant) that the bridge takes each time it is created empty. In the saved record and in every reply. It survives a restart only from a record with `final: true` | D-18, D-39 |
| Journal | In `streamrag/daemon/journal.py`: a ring of 500 entries `{revision, time, file, added, changed, removed, breaking, warnings}` with `dropped_through`, saved in the same record. An entry carries no mark of what a hook received | D-18, D-23 |
| Dashboard feed | An in-memory ring of 100 events, fed by tool calls and by each journal append. Not saved. Sequence numbers start at 1 in each daemon process | D-18, D-40 |
| File listing | Each listing gets a sequence number; one older than the last applied is dropped; removals come only from the newest. Its `skipped` map is rebuilt by every listing and is not saved | D-19 |
| Relink queue | Inside the bridge. Dependent nodes beyond `RELINK_BUDGET = 500` wait there; the daemon drains it between requests with `bridge.relink_pending(RELINK_SLICE)`, and answers carry `relink_pending` until it is empty | D-21, D-31 |
| State file | `streamrag/daemon/save.py` is the only caller of `read_record` and `write_record`. The daemon is the only writer and holds its instance lock for as long as it owns the file. The record has the stamp `{format: 4, streamrag_version, project_path}`, `saved_at`, `final`, a graph part and a journal part | D-39 |
| Summary | Built on the loop, cached with the revision it was built from, rebuilt at most once per 5 s | D-10 |
| Extractor registry | The daemon builds one registry with `build_registry(node_parser)` in `streamrag/daemon/ingest.py` and injects it into the bridge | D-37 |
| TypeScript parser | A child process of this daemon over stdin and stdout, owned by `NodeParser` in `streamrag/parsers/node.py`, started off the loop when the first matching file is ingested or found in loaded state. `streamrag/daemon/server.py` reads its state for ping | D-21, D-37 |
| Log | One file, `daemon_<id>.log`, opened in append mode with mode 0600; the daemon logs at INFO. Over 1 MB it is copied to `daemon_<id>.log.1` and truncated. Parser lines carry the prefix `parser:`. Each parser start and each git failure is logged | D-21, D-37 |

The daemon keeps no per-client state. The proxy holds `base_revision`, `seen_revision` and `epoch` and sends all three
with each call (D-26, D-44).

### What runs where

- On the event loop: `bridge.apply`, running a tool, building the summary, encoding the saved record with
  `json.dumps` (D-10, D-39).
- In the loop's thread pool, never touching the live graph: file listing, reading and hashing a file, extraction with
  `bridge.extract`, reading and decoding the state file, state-file writes and starting the parser child (D-10).
- Tools run to completion on the loop. They start no subprocess and walk no directory tree. The one disk access a tool
  makes is `snippets.read_snippet`: at most 30 files per call, each at most `MAX_SOURCE_BYTES` (D-10, D-14).

### Start, save and stop

- **Start.** The daemon calls `os.umask(0o077)` before it creates anything, takes the instance lock, opens the socket,
  and only then loads saved state in the pool. `state` is `loading` until the finished bridge is swapped in on the loop
  (D-10, D-20, D-47).
- **Load.** `read_record(path, expected_stamp)` returns a record with a reason; `streamrag/daemon/save.py` passes the
  stamp `{format, streamrag_version, project_path}` it expects. Every reason except `ok` means index from nothing. A record
  with `final: false` is loaded without its epoch, so the bridge takes a new epoch and the journal starts empty. After
  a load, `streamrag/daemon/save.py` writes the record once with `final: false` before the index pass starts (D-39).
- **Four save triggers,** all in `streamrag/daemon/save.py`: once after a load, the write with `final: false` named
  under Load; every 60 s when dirty (existing value of `SAVE_INTERVAL_SECONDS`, `streamrag/daemon.py:84`); once when
  an index pass completes; once at shutdown. One write is
  in flight at a time. No record is encoded while `bridge.pending_relinks` is above 0 (D-21, D-27, D-39).
- **Shutdown.** The `shutdown` command, SIGTERM, SIGINT and idle exit run one path. It stops accepting connections,
  waits for a running write to finish, writes once more with `final: true`, waits at most 10 s (design constant) for
  that write, and only then releases the instance lock. A shutdown with a non-empty relink queue writes nothing, so the
  next start loads a record that is not final. The daemon removes its socket before it releases the lock (D-02, D-21,
  D-39).
- **Permissions.** The socket, the lock file, the state file, its temporary file and the log have mode 0600, and the
  state directory has mode 0700. The `os.chmod` after bind is deleted (D-47).

### Limits

| Limit | Value | Kind | Decision |
|---|---|---|---|
| Deadline of one tool call | 60 s, override `STREAMRAG_TOOL_TIMEOUT` | existing value | D-09 |
| Proxy's socket timeout | the time left plus 1 s | design constant | D-09 |
| Deadline of `ipc.ensure_daemon` from the CLI, the dashboard and the proxy's start | 15 s | existing value (`START_WAIT_SECONDS`, `streamrag/daemon_client.py:30`) | D-06, D-44 |
| Catch-up with disk | at most 10 s, and never more than what remains of the deadline | existing value | D-09 |
| Largest source file | `MAX_SOURCE_BYTES` = 1,000,000 bytes, defined once in `streamrag/languages/registry.py` | existing value (`streamrag/daemon.py:76`) | D-19, D-29 |
| File cap | `STREAMRAG_MAX_FILES`, a hard limit | existing setting | D-19 |
| `git ls-files` timeout | 20 s | existing value (`streamrag/daemon.py:148`) | D-19 |
| Journal | 500 entries | design constant | D-18 |
| Dashboard feed | 100 events | existing value | D-18 |
| Notice message | one line of at most 200 characters | design constant | D-08 |
| Hook note | at most 600 characters; built from an entry at most 5 s old | design constants | D-23 |
| Dependent nodes relinked inside one `apply` | `RELINK_BUDGET` = 500 | design constant | D-31 |
| Nodes linked per drain call | `RELINK_SLICE` = 200 | existing value | D-27, D-31 |
| Link attempts per node | `MAX_RELINK_ATTEMPTS` = 3 | design constant | D-30 |
| Extraction | `EXTRACT_WORKERS` = 4 threads, `EXTRACT_BUDGET_S` = 5 seconds | design constants | D-29 |
| Retries of a failed index | after 5 s, 30 s and 120 s, then `degraded` until `reindex` or a restart | design constants | D-20 |
| Summary rebuild | at most once per 5 s | design constant | D-10 |
| Ping answer while a state write, a state read or an extraction sleeps 3 s | under 200 ms | target | D-10 |
| Reply size the client accepts | 16 MiB | design constant | D-06 |
| Request line | `MAX_REQUEST_BYTES` = 65,536 bytes | existing value (asyncio's default limit) | D-47 |
| Read timeout for a request line | 10 s | existing value (`CLIENT_READ_TIMEOUT`, `streamrag/daemon.py:103`) | D-47 |
| Open connections | `MAX_CONNECTIONS` = 64 | design constant | D-47 |
| Idle exit | 3,600 s, override `STREAMRAG_IDLE_SECONDS` | existing value (`streamrag/daemon.py:75`) | D-47 |
| Saved state behind memory | a save starts at most 60 s after a change | existing value (`SAVE_INTERVAL_SECONDS`, `streamrag/daemon.py:84`) | D-39 |
| Wait for the last write at shutdown | 10 s | design constant | D-39 |
| State file size | `MAX_STATE_BYTES` = 1 GiB | design constant | D-39 |
| Failed saves before `degraded` | 3 in a row | design constant | D-39 |
| Parser start | first frame within 10 s | design constant | D-37 |
| Parser restarts | wait 1 s after the first failure in a row and 5 s after the second; off after the third | design constants | D-37 |
| Log rotation | 1 MB | design constant | D-21 |
| Lines per file in `streamrag/daemon/` | 800 | project limit | D-21 |

### What is deleted

- **Commands:** `get_read_context`, `classify_query`, `classify_user_prompt`, `start_session`, `complete_session`
  (D-22), `get_compact_summary` (D-25), `get_session_changes` (D-18), `get_graph_snapshot` (D-07) and `rescan`, which
  the CLI command `reindex` replaces (D-04, D-22). `process_change` is replaced by `notify_change` (D-18, D-23).
- **Ingestion code:** `handle_process_change`, `_process_file_change`, `_apply_content`, `_index_file`,
  `_read_file_content`, `_normalize_file_path`, `_cleanup_deleted_files`, `_session_changes`,
  `handle_get_session_changes`, `daemon._graph_revision`, `_mark_changed`, and all hook-path debouncing: the tier
  classifier, the buffers and the flush loop (D-18). `_maybe_auto_init` (D-20).
- **Unreached code:** `_execute_command`, the embedding index code, the client helpers for sessions, and the unused
  names `MAX_BATCH_SIZE`, `LARGE_GRAPH_*` and `_is_process_alive` (D-22). The daemon handlers that import the old
  query stack leave in the same change as that stack (D-12).
- **Version-2 objects** the daemon attaches today: `VersionedGraph`, `HierarchicalGraph`, `BoundedPropagator`,
  `AdaptiveContextStabilizer` and the session manager go with `streamrag/v2/`, and the propagation loop goes with
  them (D-18, D-22).
- **`streamrag/daemon_client.py`,** replaced by `streamrag/ipc.py` (D-06).
- **The PID file:** `get_pid_path` and both uses of the file (D-02).
- **The 24-hour rule** `is_state_stale` (D-39).
- **Shared parser handling:** `ParserDaemonManager`, parser sockets and PID files (D-37).
- **The read of `CLAUDE_PLUGIN_ROOT`:** the code root is the directory the daemon package was imported from (D-21).
- **The import of `streamrag.tui`** from the daemon (D-40).
- **The fixed interpreter path:** `_daemon_python` is deleted, and the daemon starter uses the `sys.executable` of the
  client that starts it (D-03).
- **The `os.chmod` after bind** and every `time.time()` in the idle check (D-47).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| daemon-A1 | What identifies a project? | `sha256(realpath)[:12]` of the path that `paths.resolve_project(explicit=None)` returns. The start directory is `explicit`, else `CLAUDE_PROJECT_DIR`, else the working directory. The project is the nearest ancestor of it that contains `.git`, else the start directory. The walk-up applies to every source. | D-02 |
| daemon-A2 | Which change source is authoritative? | Disk is; every source calls the one coroutine `ingest(rel_path)`, the bridge alone owns the revision, and notes and `session_changes` come from the journal in `streamrag/daemon/journal.py`. | D-18 |
| daemon-A3 | Are commands with no live caller finished or removed? | They are removed with their tests; the command table is exactly `ping`, `shutdown`, `call_tool`, `dashboard`, `notify_change`, or four names without `notify_change` when the ship gate of D-23 fails. | D-22 |
| daemon-A4 | Is the file cap a hard limit? | Yes; it is applied inside the one discovery function over the sorted path list, so the index, the watcher, the catch-up and `notify_change` see the same set. | D-19 |
| daemon-A5 | What happens when the first index fails or is still running? | Ping carries `state` and `reasons`; a failed pass sets `index_failed` and is run again after 5 s, 30 s and 120 s, then the daemon stays `degraded`, and no request handler ever indexes. | D-20 |
| daemon-A6 | What is allowed to block the event loop? | Only graph work: `bridge.apply`, running a tool and building the summary; listing, reading, hashing, `bridge.extract`, state reads and writes and parser start run in the loop's thread pool. | D-10 |
| daemon-A7 | What does the proxy do when the daemon fails? | It never runs a tool itself; every failure is a tool result with `isError: true` whose first line is `<code>: <message>`. | D-07 |
| daemon-A8 | What is the protocol contract after an upgrade? | Wire protocol 1 with `protocol` and `version` in every request and in ping; only a newer client restarts the daemon. | D-06 |
| daemon-A9 | Is a saved graph older than 24 hours trusted? | Yes; there is no age rule, the stamp `{format: 4, streamrag_version, project_path}` decides, and content hashes decide what is parsed again. | D-39 |
| daemon-A10 | Who owns the native parsers? | Each daemon owns one TypeScript parser as a child process over stdin and stdout, through `NodeParser` in `streamrag/parsers/node.py`; nothing is shared between projects, and the Rust binary and the JVM parser are removed. | D-37 |

## How to check

Run these once the decisions are built. Each line names the decision whose "Done when" it comes from. Tests that start
a daemon use a temporary home folder.

**Structure**

- `ls streamrag/daemon` prints exactly `__init__.py __main__.py ingest.py journal.py notices.py save.py server.py`
  (D-21).
- `wc -l streamrag/daemon/*.py` shows no file over 800 lines (D-21).
- At the end of phase 10, a test asserts the command table equals the five names when
  `benchmarks/results/hook_note.json` holds `passed: true`, and the four names without `notify_change` otherwise
  (D-22).
- `grep -rnE "_apply_content|_process_file_change|_graph_revision|\._session_changes|get_session_changes|DebounceTier|_debounce_" streamrag`
  is empty (D-18).
- `grep -rn "get_graph_snapshot" streamrag` is empty (D-07).
- `grep -rn "_maybe_auto_init\|parser_off" streamrag` is empty (D-20).
- `grep -rn "CLAUDE_PLUGIN_ROOT" streamrag/daemon` is empty (D-21).
- `grep -rn "streamrag.tui" streamrag/daemon streamrag/overview.py` is empty; both paths are new (D-40).
- `grep -rn "hexdigest()\[:12\]" streamrag hooks scripts --include="*.py"` matches only `streamrag/paths.py` (D-02).
- `grep -rn "\.claude/streamrag" streamrag hooks scripts --include="*.py"` matches only `streamrag/paths.py` and the
  one guarded literal in `scripts/launch.py` (D-02).
- `grep -rn "get_pid_path" streamrag hooks scripts --include="*.py"` is empty, and a daemon started in a temporary
  home leaves no `*.pid` file in the state directory (D-02).
- `grep -rl "read_record\|write_record" streamrag hooks scripts` prints exactly `streamrag/daemon/save.py` and
  `streamrag/storage/memory.py` (D-39).
- A lint test fails on `bridge\._[a-z]` outside `streamrag/bridge/` (D-27).
- `ls streamrag/daemon_client.py` fails, and `grep -rn "daemon_client" streamrag hooks scripts benchmarks tests` is
  empty (D-06).
- `grep -rn "socket\." streamrag/mcp_server.py streamrag/tui streamrag/cli.py` is empty (D-06).
- `grep -rn "_daemon_python\|venv/bin/python" streamrag --include="*.py"` is empty (D-03).
- `grep -n "time.time()" streamrag/daemon/server.py` and `grep -rn "os.chmod" streamrag/daemon` are empty (D-47).
- `grep -rn "build_registry(" streamrag hooks scripts` shows the definition and one call in `streamrag/daemon/`
  (D-37).

**Identity and protocol**

- A test builds `repo/` with a `.git` folder, `repo/sub` and a symbolic link `link -> repo`, and gets one id from
  `resolve_project()` in `repo` and in `repo/sub`, from `resolve_project(explicit="link")`, from
  `resolve_project(explicit="repo/sub")`, and from `resolve_project()` with `CLAUDE_PROJECT_DIR` set to `link` and to
  `repo/sub` (D-02).
- Fake-socket tests of `ipc.request` cover the four outcomes, each daemon error code, and `bad_reply` for an oversize
  reply, a reply that is not JSON, and a connection closed before a newline (D-06).
- A fake daemon whose ping has an older version receives exactly one `shutdown` and the starter runs once; a fake
  daemon whose ping has no `version` field gets the same (D-06).
- A fake daemon with a newer version and `protocol: 2` gives `version_mismatch` and receives no `shutdown` (D-06).
- A `call_tool` with an older `version` is served with a `version_skew` notice. A `call_tool` with a newer `version` or
  with `protocol: 2` gets `version_mismatch` and the tool spy shows no call. A `ping` with `protocol: 2` is answered
  (D-06).
- An `{ok: false}` reply carries `notices` and `revision`, and `ping` returns exactly the fifteen field names (D-06).
- One table-driven daemon test has one case per notice code that forces the condition and finds the code in
  `notices`. A reply built with every condition forced holds 13 notices, one per code, each message at most 200
  characters (D-08).
- A daemon test forces `indexing` and asks for a missing symbol: the `not_found` reply carries the `indexing` notice
  (D-08).
- A daemon test sends `call_tool` with `deadline_ms: 500` to a looping tool and gets error `timeout` within one loop
  check after 500 ms, with `state` named in the message. A `call_tool` with no `deadline_ms` gets `bad_request` (D-09).
- A host test raises each of the four typed errors and one `RuntimeError` from a stub tool and finds the codes
  `not_found`, `ambiguous`, `bad_request`, `timeout` and `tool_error`. An unknown tool through a fake daemon returns
  `isError` (D-11).

**Socket**

- A daemon started in a temporary home with umask 022 has mode 0600 on the socket, lock, log and state file and 0700
  on the state directory (D-47).
- A request line of 70,000 bytes gets `bad_request`. A connection that sends nothing is closed after 10 s with no
  reply (D-47).
- With 64 idle connections held open, the 65th gets `busy`, and after one is closed the next request is served
  (D-47).
- A test patches `time.time` to jump forward 2 hours and the daemon keeps running; with `STREAMRAG_IDLE_SECONDS=1` and
  no request it exits within 3 s (D-47).

**Ingestion**

- One edit delivered by watcher, catch-up and hook in each of the six orders gives one journal entry and raises the
  revision by 1 (D-18).
- An edit applied by the watcher appears in `session_changes` for a client with no hook (D-18).
- A file removal raises the revision by 1 and writes one entry. A docstring-only edit that moves lines raises the
  revision and writes no entry; rewriting a file with the same bytes changes neither (D-18).
- The first index of a six-file fixture leaves the journal and the feed empty (D-18).
- Revision, epoch and journal are equal before and after a daemon restart made with `shutdown` (D-18).
- 600 journaled edits leave 500 entries, and a query with `since_revision=0` carries `journal_truncated` (D-18).
- After `reindex` the epoch differs and the journal is empty; a `call_tool` that carries the old epoch and
  `seen_revision=900` is answered from revision 0 with the new epoch (D-18, D-26).
- `index_project` on the six-file fixture gives a graph equal to the daemon's first index (D-18).
- `notify_change` with a relative `path`, or with an absolute path outside the project root, returns `bad_request`;
  for an ignored file and for a file of 2,000,000 bytes, `graph.compute_hash()` and the revision are equal before and
  after (D-18).
- An indexed file that grows past the limit loses its nodes and its journal entry has the warning `too_large` (D-18).
- With cap 3 and 6 files, 3 are tracked after the index, after one catch-up, after one watcher pass and after a
  restart, and `skipped_by_cap` is 3 each time (D-19).
- Applying listing 1 after listing 2 changes nothing (D-19).
- A failing fake git gives the reason `listing_failed` and an unchanged file set (D-19).
- Five `call_tool` requests sent together run the listing function at most twice (D-19).
- A fixture with a submodule that holds `a.py` leaves `a.py` out of the graph, and `get_file_structure` on it answers
  "not indexed" with the reason `submodule` (D-19).
- A file of 2,000,000 bytes is never opened and is in `skipped` with `too_large` (D-19).
- An extractor that raises leaves `graph.compute_hash()`, `revision` and `is_current` unchanged, and `apply` returns
  status `failed` (D-30).
- A module changed to a syntax error keeps its nodes, has status `failed` and reason `syntax`, and adds a
  `failed_files` notice to `get_callers` (D-29).
- A test patches `bridge.apply` to record its thread and finds the loop's thread for every call, and a parse counter
  inside `apply` stays at 0 (D-10).

**State and failure**

- A daemon whose state read is stubbed to sleep 3 s answers ping in under 200 ms (target) with state `loading`, and a
  `call_tool` sent during the sleep is answered after it (D-20).
- A first index made to raise once gives state `degraded` with `index_failed`, a `degraded` notice on a tool reply,
  then `ready` after the retry. A first index that always raises is attempted four times and no more (D-20).
- A patched index function that fails when called from a request handler is never triggered by the suite (D-20).
- Three tests get a ping answer in under 200 ms (target): with a state write stubbed to sleep 3 s, with the
  state-file read stubbed to sleep 3 s, and with an extractor stubbed to sleep 3 s during an ingestion (D-10).
- Two dashboard requests 1 s apart after two revision bumps call the summary builder once (D-10).
- A test starts a second client against a running daemon and finds the earlier log lines intact (D-21).
- A test grows the log past 1 MB, runs one save tick and finds `daemon_<id>.log.1` holding the old lines and the log
  under 1 MB (D-21).
- A test sends `shutdown` while a write is stubbed to sleep 1 s and finds a complete state file and no held lock
  afterwards (D-21).
- A state file with a modification time 3 days old and unchanged sources loads with no file parsed again (D-39).
- `read_record` on a file with format 99 returns `other_version`, and the directory listing and every file's bytes
  are equal before and after (D-39).
- With `write_record` stubbed to raise, the third failure gives ping state `degraded` with `save_failing` and a
  `last_save_error`; one success clears both (D-39).
- `export_state()` is not called while one node is on the relink queue (D-39).
- A daemon that loads a record with `final: true` leaves a record with `final: false` on disk before its first
  `apply` (D-39).
- A daemon killed with SIGKILL after an edit starts again with a different epoch and an empty journal; a daemon
  stopped with `shutdown` starts again with the same epoch and its journal (D-39).
- With a fake daemon in state `indexing` (3 of 10), `status` prints `indexing 3 of 10` (D-05).

**What reaches the agent**

- A daemon test deletes a called function through the watcher path; the next `call_tool` for an unrelated tool with
  the earlier `seen_revision` carries `broken_callers` once, and a second call with the first reply's `revision` does
  not (D-26).
- A daemon test sends a `call_tool` with an `epoch` that is not the daemon's and `seen_revision` 900 against a journal
  with one breaking entry at revision 3: the reply carries `broken_callers` (D-26).
- The hook script, run against a fake socket, exits 0 with empty stdout in under 3 s when no socket exists, and the
  state directory is unchanged byte for byte (D-23).
- A daemon test deletes a called function, lets the watcher path ingest it, then sends `notify_change` for that file:
  the reply holds the note; with a fake clock moved 6 s on, the same request returns `note: null`; the journal has one
  entry in both cases (D-23).
- Renaming `foo` to `bar` in `pkg/a.py`, with a caller in `pkg/c.py`, gives one breaking entry with reason `renamed`
  and `new_name` equal to `bar` (D-24).

**Parser and dashboard**

- `find "$STATE" -path "*parsers*" \( -name "*.sock" -o -name "*.pid" \)` prints nothing after indexing a TypeScript
  fixture, where `STATE` is the state directory of the test's temporary home (D-37).
- Ping shows `parsers.typescript == "not_started"` for a Python-only project and `"running"` after a `.ts` file is
  ingested (D-37).
- Killing the Node child three times in a row leaves `parsers.typescript` at `fallback(crashed)`, state `ready`, and
  TypeScript files still indexed with tier `tree-sitter` (D-20, D-37).
- Daemon exit leaves no child process, and a second daemon on another project starts its own child (D-37).
- A dashboard request with `since=n` returns only later events, and a file removal produces a `delete` event (D-40).
- A fake daemon whose `instance` changes: the client's next request has `since == 0` and a null `summary_revision`
  (D-40).

**Contract tests**

- `python -m pytest tests/test_contracts.py -q` passes, with named tests for the cap and its notice, the size-limit
  skip, idle exit, the instance lock, the retried index and the version rule. `tests/test_contracts.py` is a new file
  (D-42).
