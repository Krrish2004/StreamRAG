# MCP server

The MCP server is the process an agent starts to reach StreamRAG. It lists the tools over MCP on standard input and
output, and passes each tool call to the daemon, the one background process per project that holds the graph. The
agents (Claude Code, Codex, Antigravity CLI) depend on it, `streamrag/cli.py` starts it, and the tool modules in
`streamrag/mcp_tools/` are registered through it.

| File | What it holds |
|---|---|
| `streamrag/mcp_server.py` | The server class, the socket client, the local fallback, the wrapper that adds status notices, app creation, a second entry point (330 lines) |
| `streamrag/mcp_tools/__init__.py` | `register_all_tools`, which imports six tool modules in a fixed order (65 lines) |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-mcp-server-dark.webp">
  <img alt="Target design. The agent calls a tool, the proxy forwards the call under one 60 second deadline, and the daemon runs the tool and writes the notices. One tool table with 15 names is read by both the proxy and the daemon. The link from the proxy to the saved graph is crossed out: the proxy gives no local answer." src="../figures/m-mcp-server-light.webp">
</picture>

The figure shows the target design described under "Target design" below. It is not built.

## Today

Terms used below. A **ping** is the daemon command that reports whether it is alive and how far indexing is. A
**bridge** is the object that holds the graph (`DeltaGraphBridge`). A **notice** is a bracketed line added to an answer
to say the answer is incomplete.

**Start.**

1. Claude Code runs `python3 ${CLAUDE_PLUGIN_ROOT:-.}/scripts/launch.py mcp` (`.mcp.json:4-8`). Codex and Antigravity
   run `bin/streamrag mcp`, registered by `streamrag setup` (`streamrag/cli.py:93-94`). `bin/streamrag` runs the same
   `launch.py` by its resolved path (`bin/streamrag:3-4`).
2. `launch.py` installs the private environment when it is not ready, then replaces itself with
   `python -m streamrag.cli mcp` (`scripts/launch.py:99-110`).
3. `cmd_mcp` picks the project: the path argument, else `CLAUDE_PROJECT_DIR`, else the working directory, made absolute
   with `os.path.abspath` (`streamrag/cli.py:20-22,28`). It calls `create_mcp_app(project).run(transport="stdio")`
   (`streamrag/cli.py:27-28`).
4. A second entry point exists: `python -m streamrag.mcp_server --project-path`, which defaults to the working
   directory and does not read `CLAUDE_PROJECT_DIR` (`streamrag/mcp_server.py:306-330`). Its only caller is the
   end-to-end test (`tests/test_end_to_end.py:45`).

**Building the app.**

5. `_load_mcp_class` imports `FastMCP` from mcp 1.x, else `MCPServer` from mcp 2.x, else logs and raises `ImportError`
   (`streamrag/mcp_server.py:224-240`).
6. `create_mcp_app` creates the app with the name `StreamRAG` and a fixed instructions string that says to use the
   tools "instead of grep" (`streamrag/mcp_server.py:287-294`). It creates one `StreamRAGMCPServer(project_path)`
   (`streamrag/mcp_server.py:296`), wraps the app in `_StatusAwareApp`, and calls `register_all_tools`
   (`streamrag/mcp_server.py:299-301`).
7. `register_all_tools` imports `navigation`, `analysis`, `overview`, `smart`, `tracking` and `visualization` and calls
   each module's `register(mcp, server)` (`streamrag/mcp_tools/__init__.py:31-65`). The six modules register 16 tools
   with `@mcp.tool()` (`streamrag/mcp_tools/navigation.py:472-504`, `analysis.py:269-293`, `overview.py:506-530`,
   `smart.py:341`, `tracking.py:79`, `visualization.py:418`).
8. `_StatusAwareApp.tool` does not register the tool function. It registers a wrapper, `with_status`, that keeps the
   function's name and signature through `functools.wraps`, and returns the original function unchanged
   (`streamrag/mcp_server.py:254-267`). Every other attribute is passed to the real app
   (`streamrag/mcp_server.py:269-270`).

**One tool call.**

9. `with_status` calls `call_in_daemon(fn.__name__, arguments)` (`streamrag/mcp_server.py:260`).
10. `call_in_daemon` first pings (`streamrag/mcp_server.py:158`). `_ping_daemon` sends `ping` with a 5 s timeout
    (`streamrag/mcp_server.py:134`). When there is no reply and the 10 s back-off has passed, it calls
    `daemon_client.ensure_daemon`, which waits up to 15 s for the socket, and pings again
    (`streamrag/mcp_server.py:135-143`, `streamrag/daemon_client.py:30,86-96`).
11. While the ping says `indexing`, `_ping_daemon` sleeps 0.1 s and pings again, for at most 20 s per daemon process
    (`streamrag/mcp_server.py:146-152`). The last ping is kept in `_last_ping`; a failed ping stores an empty dict
    (`streamrag/mcp_server.py:153`).
12. With a ping, `call_in_daemon` sends `{"cmd": "call_tool", "tool", "arguments"}` with a 60 s timeout and returns the
    reply's `result`, or `None` when there is no reply or no `result` key (`streamrag/mcp_server.py:160-163`).
13. Each request is one connection: connect with a 0.5 s timeout, send one JSON line, read until the first newline with
    no size limit, and return `None` on every failure (`streamrag/mcp_server.py:69-117`). The socket path is
    `~/.claude/streamrag/daemon_<sha256(project_path)[:12]>.sock` (`streamrag/mcp_server.py:53-59`).
14. In the daemon, a `call_tool` request first waits for the catch-up with disk, at most 10 s
    (`streamrag/daemon.py:116,761-778,1796`). `handle_call_tool` runs the tool through `ToolHost` and returns
    `{"result": text}` (`streamrag/daemon.py:724-736`, `streamrag/mcp_tools/host.py:41-43`). When files are still
    pending, the daemon puts "[StreamRAG is still reading N changed files...]" before the result
    (`streamrag/daemon.py:1798-1800`). A handler exception becomes `{"error": text}` (`streamrag/daemon.py:1779-1783`).
15. When `call_in_daemon` returns `None`, `with_status` runs the tool function in the MCP server process
    (`streamrag/mcp_server.py:261-262`). A tool that reads the graph asks `_ensure_graph_loaded` for a bridge
    (`streamrag/mcp_tools/navigation.py:58`). That method pings again.
    With a live daemon it fetches the whole graph with `get_graph_snapshot` (15 s timeout) and deserialises it, cached
    by daemon process and revision (`streamrag/mcp_server.py:186-199`). Otherwise it loads the saved state file through
    `load_project_state`, cached by the file's modification time and size (`streamrag/mcp_server.py:204-220`). With no
    file it returns the bridge it already holds, or a new empty one (`streamrag/mcp_server.py:207-208,119-130`).
16. `with_status` appends at most one notice from `_last_ping` after the result: indexing progress, a home-folder
    project, or files skipped by the cap (`streamrag/mcp_server.py:165-177,263-264`). After a failed ping `_last_ping`
    is empty, so a local answer gets no notice (`streamrag/mcp_server.py:153,177`).

**Errors.** Each registered tool catches every exception and returns the text "Error in <tool>: ..." as a normal
result (for example `streamrag/mcp_tools/navigation.py:475-478`, `streamrag/mcp_tools/tracking.py:82-85`).

## Contracts

What other code relies on today.

- **`create_mcp_app(project_path)`** returns an app with `.run(transport="stdio")` (`streamrag/cli.py:27-28`,
  `streamrag/mcp_server.py:273-303`).
- **`_load_mcp_class()`** is imported by `streamrag doctor` to report the MCP library (`streamrag/cli.py:126-127`).
- **`python -m streamrag.mcp_server`** is runnable, with the working directory as the project
  (`tests/test_end_to_end.py:45-46`, `streamrag/mcp_server.py:316-320`).
- **Standard output carries only MCP messages.** Logging goes to standard error, configured on import
  (`streamrag/mcp_server.py:6-7,21-26`).
- **The server object the tools receive.** Tools use `project_path` (`streamrag/mcp_tools/analysis.py:204`),
  `_ensure_graph_loaded()` (`streamrag/mcp_tools/navigation.py:58`) and `_query_daemon(request)`, and read
  `_session_changes` when the daemon gives no list (`streamrag/mcp_tools/tracking.py:32-36`). Two classes provide these names: `StreamRAGMCPServer`
  (`streamrag/mcp_server.py:36-221`) and `ToolHost` in the daemon (`streamrag/mcp_tools/host.py:23-43`). No type
  describes the interface.
- **The app object the tool modules receive.** It has `.tool()`, which returns a decorator. Both `_StatusAwareApp` and
  the daemon's `_Collector` use the function's `__name__` as the tool's name on the wire
  (`streamrag/mcp_server.py:260`, `streamrag/mcp_tools/host.py:16-20`).
- **Daemon commands used here.** `ping` returns `alive`, `nodes`, `edges`, `revision`, `instance`, `indexing`,
  `indexed`, `total`, `skipped_by_cap`, `too_broad` (`streamrag/daemon.py:711-722`). `call_tool` returns `{"result"}`
  (`streamrag/daemon.py:736`) or `{"error"}` (`streamrag/daemon.py:1783`). `get_graph_snapshot` returns
  `{"revision", "graph"}` (`streamrag/daemon.py:780-784`). `get_session_changes` returns `{"changes"}`
  (`streamrag/daemon.py:1456-1458`).
- **Project identity.** The server, the daemon and storage each compute a hash of the absolute project path and must
  agree (`streamrag/mcp_server.py:55-58`, `streamrag/daemon.py:191`, `streamrag/storage/memory.py:191-200`).
- **Tests use private members**: `_get_socket_path`, `_get_state_path`, `_get_bridge`, `_query_daemon` and
  `_ensure_graph_loaded` (`tests/test_mcp_tools/test_mcp_server.py:79-357`), and `_session_changes`
  (`tests/test_mcp_tools/test_integration.py:139`).

## Failure behaviour

In the target column, **proxy** is the name `decisions.md` gives the MCP server process, and `isError` is the MCP flag
that marks a tool result as a failure. Every target failure is a tool result with `isError: true` whose first line is
`<code>: <message>`, below the daemon's notices when the reply has any; the proxy raises no JSON-RPC protocol error for
a daemon failure (D-07). The target column is not built.

| Situation | Today | Target |
|---|---|---|
| No socket, or the connection is refused | `_query_daemon` returns `None` (`streamrag/mcp_server.py:78-79,108-115`). One start attempt per 10 s (`streamrag/mcp_server.py:135-143`). Then the tool runs in the MCP server on the saved file or on an empty graph, with no notice (`streamrag/mcp_server.py:153,207-208,261-262`) | Outcome `Unreachable`: the request was not delivered. The proxy runs `ipc.ensure_daemon` once inside the call's deadline, then sends the request once. When the daemon is still unreachable the result is ``not_running: StreamRAG daemon is not running; run `streamrag doctor` `` followed by the log path (D-07) |
| The daemon replies `{"error": ...}` | `reply.get("result")` is `None`, so the tool runs again locally (`streamrag/mcp_server.py:163,261-262`) | Outcome `DaemonError`: the result is the daemon's notices, then its code and message. Nothing is sent again (D-07) |
| No reply within 60 s | The timeout becomes `None` (`streamrag/mcp_server.py:108-115,162`). The tool runs again locally, after one more ping (5 s) and a snapshot fetch (15 s) (`streamrag/mcp_server.py:186-191`) | Outcome `Timeout`: `timeout: no answer from the StreamRAG daemon within <N> s (daemon busy)`. The call is not sent again. The proxy keeps no daemon state; state and progress appear only in the daemon's own `timeout` reply, which arrives as a `DaemonError` (D-07, D-09) |
| The daemon does not know the tool | `ToolHost.call` raises `KeyError` (`streamrag/mcp_tools/host.py:41-43`), the daemon replies `{"error"}` (`streamrag/daemon.py:1781-1783`), the tool runs locally | Error code `unknown_tool`, reported like every other `DaemonError`. It has no action of its own: both sides read one table (D-11), and a version difference is refused before dispatch (D-06, D-07) |
| The daemon runs another version | Not detected: the ping carries no version (`streamrag/daemon.py:711-722`) | Every request carries `version`. The daemon serves an older sender with protocol 1 and adds a `version_skew` notice. It refuses a newer sender or a different `protocol` with `version_mismatch` and runs nothing (D-06). On `version_mismatch` the proxy runs `ipc.ensure_daemon` once inside the deadline; when that replaced the daemon it sends the request once, otherwise the result is the daemon's code and message (D-07) |
| The daemon is indexing | The call waits up to 20 s, then the answer gets a notice after the result (`streamrag/mcp_server.py:146-152,168-170,263-264`) | No wait. The tool answers from the partial graph with the `indexing` notice first, or with error `not_indexed` when no file is indexed (D-09, D-08, D-20) |
| The daemon is loading saved state | The saved state is loaded before the socket opens (`streamrag/daemon.py:1838-1842`), so the server finds no socket and takes the first row | The daemon listens before it loads. A `call_tool` that arrives while `state` is `loading` waits for the load inside its deadline and is not answered `not_indexed` (D-09, D-20) |
| Changed files are still being read after 10 s | The daemon puts a bracketed line before the result (`streamrag/daemon.py:1798-1800`). On the local path this line does not exist | A `catch_up_pending` notice in the reply's `notices`. The catch-up takes at most 10 s and never more than what remains of the deadline (D-08, D-09) |
| A tool raises | The text "Error in <tool>: ..." is returned as a normal result (`streamrag/mcp_tools/navigation.py:475-478`) | The host maps a typed error to one wire code (`not_found`, `ambiguous`, `bad_request`, `timeout`) and every other exception to `tool_error`. The reply is `{ok: false, error: {code, message}, notices, revision, epoch}` and the proxy shows it as an `isError` result (D-11, D-07) |
| The reply is over the size limit, is not JSON, or ends before a newline | The reply is read until the first newline with no size limit (`streamrag/mcp_server.py:96-101`). A reply that does not parse becomes `None` (`streamrag/mcp_server.py:108-115`) and the tool runs locally | `ipc` refuses a reply over 16 MiB (design constant). All three cases are `DaemonError("bad_reply", ...)` with no notices and no revision. Nothing is sent again (D-06, D-07) |
| The daemon has too many connections open | The daemon counts no connections (`streamrag/daemon.py:1787-1819`) | At most `MAX_CONNECTIONS` = 64 (design constant). A connection over the limit gets error `busy`; the proxy reports it as a `DaemonError` and does not retry within the call (D-47) |
| Two tool calls arrive at once in one server | The server's state is class-level and instance fields with no lock (`streamrag/mcp_server.py:43-51`) | `forward` holds one `threading.Lock`, so one call is forwarded at a time. Waiting for the lock draws from the call's deadline; a call whose deadline passes while it waits returns the `timeout` result and sends nothing (D-44, D-09) |
| The daemon's graph was built from nothing since the last reply | The snapshot cache is keyed by the ping's `instance` and `revision` (`streamrag/mcp_server.py:187-196`) | The reply carries a new `epoch`. The daemon answers that request from revision 0, and `session_changes` carries `journal_truncated`. The proxy stores the new epoch, sets `base_revision` to 0 and sets `seen_revision` to the reply's `revision` (D-26, D-18) |
| The saved state file is corrupt | On the local path `load_project_state` deletes the file (`streamrag/mcp_server.py:214-215`, `streamrag/storage/memory.py:235-243`), then the tool answers from the bridge it already holds, or from an empty graph (`streamrag/mcp_server.py:221`) | The proxy reads no file (D-07). No hook, script, proxy or CLI reads or writes the state file (D-39) |
| `STREAMRAG_DISABLE_DAEMON` is set | No daemon is started (`streamrag/daemon_client.py:61-62`). When none is running already, every tool runs locally | No daemon is started, and a socket that already listens is still used. With nothing listening, every tool returns `not_running` (D-07) |
| The agent starts in a subfolder | With no path argument and no `CLAUDE_PROJECT_DIR`, the project is the subfolder (`streamrag/cli.py:20-22,28`). Its hash differs, so it gets a second daemon and a second index (`streamrag/mcp_server.py:49,56-58`) | `resolve_project` applies `os.path.realpath` and walks up to the nearest ancestor that contains `.git`. The walk-up applies to every source of the path, `CLAUDE_PROJECT_DIR` included (D-02) |
| `CLAUDE_PLUGIN_ROOT` is unset | `.mcp.json` resolves `./scripts/launch.py` against the working directory (`.mcp.json:6`) | `.mcp.json` names `${CLAUDE_PLUGIN_ROOT}/bin/streamrag` with no default and is a plugin file only (D-01) |
| The `mcp` package is missing | `_load_mcp_class` logs and raises `ImportError` (`streamrag/mcp_server.py:234-240`) | `mcp>=1.2,<2` is a locked base dependency, and the ready marker is written only after every package in the lock imports. `streamrag mcp` waits for the environment build and exits 1 with the installer's output and one fix line when the build fails (D-03, D-45) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| A daemon error, a timeout and a missing daemon all become a silent second run of the tool in the MCP server | `streamrag/mcp_server.py:108-115,163,260-262` | High | D-07 |
| A local answer carries no warning. It comes from a saved file of any age or from an empty graph, and reads as "not found" | `streamrag/mcp_server.py:153,165-177,204-221` | High | D-07 |
| The MCP server deletes a state file it does not own when the file fails to load | `streamrag/mcp_server.py:214-215`; `streamrag/storage/memory.py:235-243` | High | D-07, D-39 |
| Notices come from two processes in two positions: the daemon puts one before the result, the MCP server puts one after | `streamrag/daemon.py:1798-1800`; `streamrag/mcp_server.py:263-264` | Medium | D-08 |
| Waits stack with no overall bound: start 15 s, ping 5 s twice, index wait 20 s, catch-up 10 s, tool 60 s | `streamrag/mcp_server.py:30-33,134-152,162`; `streamrag/daemon_client.py:30`; `streamrag/daemon.py:116` | High | D-09 |
| The socket client is a copy of `daemon_client.send_request` | `streamrag/mcp_server.py:69-117`; `streamrag/daemon_client.py:107-150` | Medium | D-06 |
| The socket path and the state path are computed here a second and a third time | `streamrag/mcp_server.py:53-67`; `streamrag/daemon.py:191,210`; `streamrag/storage/memory.py:191-200` | Medium | D-02 |
| A reply is read with no size limit, and the snapshot is the whole graph in one line | `streamrag/mcp_server.py:96-101,191`; `streamrag/daemon.py:780-784` | Medium | D-06, D-07 |
| No version check between the MCP server and a daemon that outlives it | `streamrag/daemon.py:711-722`; `streamrag/mcp_server.py:134` | High | D-06 |
| Two classes implement one unwritten server interface, and tools use the private names `_ensure_graph_loaded` and `_query_daemon` | `streamrag/mcp_server.py:36`; `streamrag/mcp_tools/host.py:23-43`; `streamrag/mcp_tools/tracking.py:32` | Medium | D-11 |
| The tool list is six hand-ordered imports run in two processes; its comment omits `get_exports` | `streamrag/mcp_tools/__init__.py:31-65,43`; `streamrag/mcp_tools/host.py:27-33`; `streamrag/mcp_tools/overview.py:522-523` | Medium | D-11 |
| A tool's wire name is `fn.__name__` in two places with no check that they agree | `streamrag/mcp_server.py:260`; `streamrag/mcp_tools/host.py:18` | Low | D-11 |
| A tool failure is a normal text result, so a client reads it as an answer | `streamrag/mcp_tools/navigation.py:475-478` | Medium | D-11 |
| `_session_changes` is created and never written here. With no daemon, `session_changes` always reports nothing | `streamrag/mcp_server.py:51`; `streamrag/mcp_tools/tracking.py:36` | Medium | D-07, D-18 |
| State is implicit: `_live_revision` and `_file_stamp` are created on first use, and four values are class-level defaults | `streamrag/mcp_server.py:43-46,189,196,211,218` | Low | D-07, D-44 |
| The state has no lock. `_last_ping`, `_bridge`, `_live_revision` and `_file_stamp` are replaced in the middle of a call, so two calls in one server read each other's values | `streamrag/mcp_server.py:43-51,153,189-218` | Medium | D-44 |
| The daemon is started only inside a tool call, never when the server starts. An agent that edits before its first question has no daemon from this module | `streamrag/mcp_server.py:135-143,156-163` | Medium | D-44 |
| `logging.basicConfig` runs when the module is imported and configures the root logger of every importer. `streamrag doctor` imports the module for one helper | `streamrag/mcp_server.py:21-26`; `streamrag/cli.py:126-127` | Low | D-44 |
| `_load_mcp_class` keeps import branches for two major versions of the `mcp` library, and both dependency lists allow `mcp>=1.2,<3`. Its error text says to run `pip install` | `streamrag/mcp_server.py:224-240`; `pyproject.toml:24`; `scripts/launch.py:24` | Low | D-45 |
| Two entry points resolve the project differently, and neither looks for the repository root | `streamrag/cli.py:20-22,28`; `streamrag/mcp_server.py:316-320` | Medium | D-01, D-02 |
| `.mcp.json` falls back to the working directory to find the launcher | `.mcp.json:6` | High | D-01 |
| The instructions and the `find_symbol` description say to use the tools instead of grep, and the `scope_task` description starts with "RECOMMENDED". The project's benchmark does not support either: in 40 runs the agent never called StreamRAG | `streamrag/mcp_server.py:289-293`; `streamrag/mcp_tools/navigation.py:474`; `streamrag/mcp_tools/overview.py:532`; `README.md:102-113` | Medium | D-13 |
| Docstrings are stale. The module and class docstrings describe a server that queries the daemon and loads the graph itself, and do not say that tools run in the daemon. `register_all_tools` says tools "will be imported and registered here as they are implemented" | `streamrag/mcp_server.py:1-8,37-41`; `streamrag/mcp_tools/__init__.py:23-25` | Low | D-07, D-11, D-43 |
| No test names `_StatusAwareApp`, `call_in_daemon`, `status_notice` or `_ping_daemon`; the default suite disables the daemon | `tests/test_mcp_tools/test_mcp_server.py:79-381`; `tests/conftest.py:11`; `tests/test_end_to_end.py:41-55` | Medium | D-07, D-42 |

## Target design

Nothing in this section is built. Terms, as `decisions.md` defines them: the **proxy** is the MCP server process, which
holds no graph and only forwards calls. A **revision** is one whole number owned by the bridge, which grows by 1 for
each applied change. An **epoch** is 12 random hexadecimal characters that name one build of the graph from nothing;
revisions of two epochs are never compared. The **journal** is the daemon's bounded list of applied changes. A
**notice** is a short line the daemon attaches to an answer.

**Files.**

| File | Role | Decision |
|---|---|---|
| `streamrag/mcp_server.py` | The proxy: `create_mcp_app(project_path)`, the fixed instructions string, the stub builder, one function `forward(tool, arguments)` and one state object | D-07, D-11, D-44 |
| `streamrag/mcp_tools/table.py` (new) | `TOOLS = [(name, function, description)]`, 15 entries. The proxy and the daemon's `ToolHost` both read it | D-11 |
| `streamrag/ipc.py` (new) | The only daemon client: framing, timeouts, typed outcomes, `request` and `ensure_daemon` with the version rule. Standard library only | D-06 |
| `streamrag/paths.py` (new) | `resolve_project`, the project id, the state directory and every file name in it. Standard library only | D-02 |

**Start.**

1. `bin/streamrag` is the only entry point (D-01). `.mcp.json` becomes
   `"command": "${CLAUDE_PLUGIN_ROOT}/bin/streamrag", "args": ["mcp"]` with no `:-.` default and no longer calls
   `scripts/launch.py` itself (D-01).
2. When no ready environment exists, the launcher builds it, waits, writes progress to standard error, and then runs
   the command. When the build fails it prints the installer's output and one fix line and exits 1 (D-03).
3. `cli.cmd_mcp` calls `logging.basicConfig` with `stream=sys.stderr`. Importing `streamrag/mcp_server.py` has no side
   effect (D-44).
4. The project is `paths.resolve_project(explicit)`, with the path argument as `explicit`. The start directory is
   `explicit` when given, else `CLAUDE_PROJECT_DIR` when set, else the working directory, passed through
   `os.path.realpath`. The project is the nearest ancestor of the start directory, itself included, that contains
   `.git`, else the start directory. The walk-up applies to every source (D-02). The project id is
   `sha256(realpath)[:12]`, computed only by `paths.project_id` (D-02).
5. `create_mcp_app` imports `FastMCP` from `mcp.server.fastmcp` directly (D-45) and registers one forwarding stub per
   table entry (D-11).
6. `create_mcp_app` starts one background thread that runs `ipc.ensure_daemon(project, 15 s)` (existing value of
   `START_WAIT_SECONDS`). Listing tools does not wait for it. The daemon therefore runs from the start of the agent's
   session (D-44).

**Public surface.**

- The proxy lists 15 tools: `find_symbol`, `get_callers`, `get_callees`, `get_file_deps`, `get_file_rdeps`,
  `analyze_impact`, `find_path`, `find_dead_code`, `find_cycles`, `get_file_structure`, `get_exports`,
  `get_architecture`, `scope_task`, `session_changes`, `visualize_deps` (D-12). `ask_graph` is removed (D-12).
- Each table entry is registered with `mcp.tool(name=key, description=description)` as a forwarding stub. The stub is a
  plain synchronous function. Its signature is the tool function's signature without the first parameter `ctx`, set
  through `__signature__` (D-11, D-44). A tool's name is its table key, never `fn.__name__` (D-11). The stub calls no
  tool function (D-11).
- The server instructions are one fixed string with a single when-to-call sentence. Instructions and descriptions
  contain no counts, timestamps, versions or project paths (D-13). "instead of grep", "Use instead of Grep",
  "replace grep", "RECOMMENDED" and "answered in milliseconds" are removed (D-13).
- A request is one newline-ended JSON line and gets one reply per connection (D-06). A `call_tool` request from the
  proxy has exactly these fields: `protocol`, `version`, `cmd`, `tool`, `arguments`, `deadline_ms`, `epoch`,
  `base_revision` and `seen_revision` (D-26). `protocol` is 1 and `version` is the proxy's `streamrag.__version__`
  (D-06). `deadline_ms` is the whole milliseconds left when the request is sent (D-09).
- A reply is `{ok: true, result, notices, revision, epoch}` or
  `{ok: false, error: {code, message}, notices, revision, epoch}` (D-06).
- The proxy renders the notices first, one line each as `[streamrag <code>] <message>`, above the result or above the
  error line, and adds none of its own (D-08). The daemon builds the list in `daemon/notices.py`: thirteen codes, at
  most one notice per code, in a fixed order (D-08).

**One call.** `forward(tool, arguments)` does this (D-44):

1. It fixes the deadline on its own monotonic clock when the call arrives (D-09).
2. It joins the start thread. The join returns at once when that thread has ended, so only a call that arrives during
   the start waits here.
3. It takes the lock. Waiting for the start thread and for the lock draws from the deadline. A call whose deadline
   passes while it waits returns the `timeout` result and sends nothing.
4. It sends `call_tool` with `base_revision`, `seen_revision` and `epoch`. No `ping` precedes a `call_tool`.
5. It stores the reply's `revision`, applies the epoch rule of D-26, and releases the lock.

`ipc.ensure_daemon` runs in three places and no other: once in the start thread, inside a call after `Unreachable`,
and inside a call after `version_mismatch` (D-44). `forward` never runs it before it sends. When the start ping
failed, the call sends `call_tool` and reaches `ipc.ensure_daemon` through `Unreachable`.

**What the proxy does per outcome.** `ipc` returns one of four outcomes: `Ok`, `DaemonError(code, message, ...)`,
`Unreachable`, `Timeout` (D-06).

| Outcome | Proxy action | Decision |
|---|---|---|
| `Ok` | Return the notices, then the result. Store the reply's `revision` as the next `seen_revision` | D-08, D-26 |
| `Unreachable` | The request was not delivered. Run `ipc.ensure_daemon` once inside the call's deadline, then send the request once. When the daemon is still unreachable the result is ``not_running: StreamRAG daemon is not running; run `streamrag doctor` `` followed by the log path | D-07 |
| `DaemonError` with code `version_mismatch` | The daemon refused the request and ran nothing. Run `ipc.ensure_daemon` once inside the deadline. When it replaced the daemon, send the request once. Otherwise the result is the daemon's code and message | D-07 |
| Every other `DaemonError`, with `unknown_tool`, `busy` and `bad_reply` included | The result is the daemon's notices, then its code and message. Nothing is sent again | D-07, D-47 |
| `Timeout` | `timeout: no answer from the StreamRAG daemon within <N> s (daemon busy)`. The call is not sent again | D-07 |

A request is sent a second time only in the two cases where the first was not run (D-07). The proxy never runs a tool,
loads a file or holds a graph (D-07). `STREAMRAG_DISABLE_DAEMON` keeps today's meaning: no daemon is started, and a
socket that already listens is still used. With the variable set and nothing listening, every tool returns
`not_running` (D-07). The codes `bad_reply` and `not_running` are never sent by the daemon: `ipc` makes the first and
the proxy makes the second (D-06).

**State the proxy owns.** One state object in process memory, outside the agent's context, with three values and one
`threading.Lock` (D-44).

| Value | Set | Changes | Decision |
|---|---|---|---|
| `base_revision` | The `revision` of the first reply the proxy receives, from the start ping or from a call | Only when a reply carries a new `epoch`: it becomes 0 | D-44, D-25, D-26 |
| `seen_revision` | Starts equal to `base_revision` | Assigned from every later reply that carries a revision, `ok` or error. It is assigned, never maximised | D-44, D-26 |
| `epoch` | The `epoch` of the first reply | Replaced when a reply carries a different one | D-18, D-26 |

The start thread sets the values under the same lock (D-44). `session_changes` has one optional argument,
`since_revision`; with no argument the host uses `ToolContext.base_revision`, which it copies from the request (D-11,
D-25). "Session" therefore means the life of the agent's proxy, and compaction of the agent's context does not change
it (D-18, D-25). `base_revision` is never a tool argument (D-11). The daemon keeps no state per client (D-26).

**Limits.**

| Limit | Value | Kind | Decision |
|---|---|---|---|
| Deadline of one tool call | 60 s, override `STREAMRAG_TOOL_TIMEOUT` in seconds; a value that is not a positive number is ignored | Existing value of `TOOL_TIMEOUT_SECONDS` | D-09 |
| Proxy socket timeout | The time left plus 1 s | Design constant | D-09 |
| Deadline of `ipc.ensure_daemon` at proxy start | 15 s | Existing value of `START_WAIT_SECONDS` | D-06, D-44 |
| Catch-up with disk inside a call | At most 10 s, and never more than what remains | Existing value of `CATCH_UP_SECONDS` | D-09 |
| Largest reply the client accepts | 16 MiB | Design constant | D-06 |
| Largest request line the daemon accepts | `MAX_REQUEST_BYTES` = 65,536 bytes | Existing value | D-47 |
| Connections open at once in the daemon | `MAX_CONNECTIONS` = 64 | Design constant | D-47 |
| Length of one notice message | One line of at most 200 characters | Design constant | D-08 |
| Tools listed | 15 | Decided count | D-12 |

Waiting for the proxy's lock, `ipc.ensure_daemon` with all of the version rule, the load of saved state, the catch-up
with disk and tool execution all draw from the one deadline (D-09). The proxy does not wait for indexing and contains
no sleep (D-09). The 12,000-character limit covers `result` only and is enforced in the daemon's host, not in the
proxy; the notice lines are outside it (D-08, D-16).

**Deleted from this module.**

| What | Decision |
|---|---|
| `mcp_server.main` and its `__main__` block | D-01 |
| The whole class `StreamRAGMCPServer`: `_get_socket_path`, `_get_state_path`, `_query_daemon`, `_get_bridge`, `_ping_daemon`, `call_in_daemon`, `status_notice`, `_ensure_graph_loaded`, and the fields `_last_ping`, `_index_wait_instance`, `_index_wait_deadline`, `_next_start_attempt`, `_bridge`, `_session_changes`, `_live_revision`, `_file_stamp` | D-07, D-11 |
| The whole class `_StatusAwareApp` | D-07, D-11 |
| The constants `PING_TIMEOUT_SECONDS`, `START_RETRY_SECONDS` and `INDEX_WAIT_SECONDS`, and `time.sleep` | D-07, D-09 |
| The socket client copy, replaced by `streamrag/ipc.py`; `streamrag/daemon_client.py` is deleted too | D-06 |
| The project hash computed here; `streamrag/paths.py` is the only owner | D-02 |
| The daemon command `get_graph_snapshot` and `handle_get_graph_snapshot`, in phase 4 | D-07, D-22 |
| `_load_mcp_class` and its `MCPServer` branch; the "MCP library" line of `doctor` | D-45 |
| The `logging.basicConfig` call at import, moved into `cli.cmd_mcp` | D-44 |
| `register_all_tools`, `_Collector`, the six `register()` closures, `ToolHost._ensure_graph_loaded`, `ToolHost._query_daemon`, every "Error in X" string | D-11 |
| The `ask_graph` tool and `streamrag/mcp_tools/smart.py` | D-12 |
| The "instead of grep" wording in the instructions | D-13 |

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| mcp-server-A1 | Is a tool ever run locally in the proxy? | Never: the proxy holds no graph, loads no file and runs no tool function. | D-07 |
| mcp-server-A2 | What does the proxy do on each named failure? | Every failure is an `isError` result whose first line is `<code>: <message>`. `Unreachable` and `version_mismatch` get one `ipc.ensure_daemon` and one resend; every other `DaemonError` and `Timeout` are reported and nothing is sent again. | D-07 |
| mcp-server-A3 | Who writes notices and where do they appear? | The daemon writes every notice into `notices`, on `ok` and error replies alike. The proxy renders them first as `[streamrag <code>] <message>`, above the result or the error line, and adds none. | D-08 |
| mcp-server-A4 | Which daemon client is real, and who owns paths? | The new `streamrag/ipc.py` is the only client. It is built on the new `streamrag/paths.py`, the only owner of the project id and file names (D-02). | D-06 |
| mcp-server-A5 | How are versions checked against the daemon? | Every request carries `version` and `protocol`, and ping returns both. The daemon refuses a newer sender or a different protocol with `version_mismatch` and serves an older sender with a `version_skew` notice. `ipc.ensure_daemon` applies one rule in which only a newer client restarts the daemon. | D-06 |
| mcp-server-A6 | What is the time budget of one call? | One deadline of 60 s, override `STREAMRAG_TOOL_TIMEOUT`, fixed by the proxy when the call arrives and sent as the duration `deadline_ms`. Every stage draws from it, the wait for the proxy's lock included. | D-09 |
| mcp-server-A7 | What is the project root and who decides it? | `paths.resolve_project(explicit=None)`: the start is the explicit path, else `CLAUDE_PROJECT_DIR`, else the working directory, through `realpath`; the project is the nearest ancestor with `.git`, else the start. The walk-up applies to every source. | D-02 |
| mcp-server-A8 | How does `.mcp.json` find the launcher? | Its command is `${CLAUDE_PLUGIN_ROOT}/bin/streamrag` with no default, and `bin/streamrag` is the only entry point. | D-01 |
| mcp-server-A9 | Is there one server interface for tools? | One `ToolContext` Protocol with public members only (`project_path`, `graph`, `bridge`, `journal`, `base_revision`, `deadline`, `overview()`, `file_status(rel_path)`, `notice(code, message)`), implemented once in `streamrag/mcp_tools/host.py`. | D-11 |
| mcp-server-A10 | Where do the tool list, names, errors and the size limit live? | The list and names are the new `streamrag/mcp_tools/table.py`; tools raise typed errors from the new `streamrag/mcp_tools/errors.py` that the host maps to wire codes; the 12,000-character result limit is enforced in the host (D-16). | D-11 |

Three more questions from this module's report had no register id. New decisions settle them.

| Question | Answer | Decision |
|---|---|---|
| Do two calls ever run at once in one proxy, and what is `seen_revision` when replies arrive out of order? | No. `forward` holds one lock, so replies arrive in order and `seen_revision` is assigned from each. | D-44 |
| What does importing `streamrag/mcp_server.py` do? | Nothing. `logging.basicConfig` moves into `cli.cmd_mcp`. | D-44 |
| Does the proxy support two major versions of the `mcp` library? | No. The range is `mcp>=1.2,<2`, the lock pins one 1.x version, and `_load_mcp_class` is deleted. | D-45 |

## How to check

These checks come from the "Done when" lines of the decisions. They describe the target, and this page does not claim that any of them passes today. The fake-socket tests of the proxy live in the new file `tests/test_mcp_proxy.py` (D-42).

- **D-01.** `grep -n "__main__\|def main" streamrag/mcp_server.py` prints nothing.
- **D-01.** A test parses `.mcp.json`, asserts it contains no `:-`, and asserts the command exists under the repository
  root and is executable.
- **D-01.** The end-to-end test starts `bin/streamrag mcp` from a subfolder and lists 15 tools.
- **D-02.** A test builds `repo/` with a `.git` folder, `repo/sub` and a symbolic link `link -> repo`, and gets one id
  from `resolve_project()` in `repo` and in `repo/sub`, from `resolve_project(explicit="link")` and
  `resolve_project(explicit="repo/sub")`, and from `resolve_project()` with `CLAUDE_PROJECT_DIR=link` and with
  `CLAUDE_PROJECT_DIR=repo/sub`.
- **D-02.** `grep -rn "hexdigest()\[:12\]" streamrag hooks scripts --include="*.py"` matches only `streamrag/paths.py`.
- **D-02.** `grep -rn "\.claude/streamrag" streamrag hooks scripts --include="*.py"` matches only `streamrag/paths.py`
  and the one guarded literal in `scripts/launch.py`.
- **D-06.** `grep -rn "socket\." streamrag/mcp_server.py streamrag/tui streamrag/cli.py` prints nothing.
- **D-06.** `grep -rn "daemon_client" streamrag hooks scripts benchmarks tests` prints nothing.
- **D-06.** Fake-socket tests of `ipc.request` cover the four outcomes, each daemon error code, and `bad_reply` for an
  oversize reply, a reply that is not JSON, and a connection closed before a newline.
- **D-06.** `ipc.ensure_daemon` tests with a stub starter: a fake daemon with an older version receives exactly one
  `shutdown` and the starter runs once; a fake daemon with a newer version and `protocol: 2` gives `version_mismatch`
  and receives no `shutdown`.
- **D-07.** `grep -n "load_project_state\|deserialize_graph\|DeltaGraphBridge\|StreamRAGMCPServer\|_StatusAwareApp" streamrag/mcp_server.py`
  prints nothing.
- **D-07.** `grep -rn "get_graph_snapshot" streamrag` prints nothing.
- **D-07.** A subprocess test imports `streamrag.mcp_server`, builds the app, and finds no name in `sys.modules` that
  starts with `streamrag.bridge`, `streamrag.storage`, `streamrag.daemon`, `streamrag.extractor` or
  `streamrag.languages`.
- **D-07.** Fake-socket tests with a counting fake daemon and a stub starter assert `isError`, the first line, and
  exact counts. Each test builds the app, joins the start thread of D-44, sets up its case and sets the counters to
  zero: the counts are the `call_tool` and `shutdown` requests delivered and the starter calls made inside the one
  call that follows, without the `ping` and the start of the start thread. Socket missing and the start fails: 0 requests delivered, 1 start, `not_running`. Socket missing and
  the start succeeds: 1 start, 1 `call_tool` delivered, a normal result. `{ok: false, error: {code: "tool_error"}}`:
  1 request, 0 starts. No reply before the deadline: 1 request, `timeout` with "daemon busy". `version_mismatch` from
  a fake daemon with an older version: 1 `shutdown`, 1 start, then 1 `call_tool` delivered to the new daemon.
  `unknown_tool`: 1 request, 0 starts. In every case a spy on each function of the tool table records no call inside
  the proxy.
- **D-07.** With `STREAMRAG_DISABLE_DAEMON=1` and no socket the result is `not_running` with 0 starts, counted from
  the creation of the app; with the
  variable set and a fake socket the tool answers.
- **D-08.** `grep -rn "status_notice\|_last_ping" streamrag` prints nothing.
- **D-08.** A proxy test finds the notices on the first lines, as `[streamrag <code>] <message>`, for an `ok` reply and
  for an error reply.
- **D-09.** `grep -n "time.sleep" streamrag/mcp_server.py` prints nothing.
- **D-09.** With `STREAMRAG_TOOL_TIMEOUT=2` and a fake daemon that sleeps 5 s, the proxy returns the `timeout` result
  in under 3.5 s and the fake daemon counts one request.
- **D-09.** With `STREAMRAG_TOOL_TIMEOUT=2` and a fake daemon with an older version that ignores `shutdown`, the proxy
  returns a `timeout` result in under 3.5 s.
- **D-09.** With `STREAMRAG_TOOL_TIMEOUT=abc` the proxy sends `deadline_ms` of 60,000 or less.
- **D-11.** A test asserts the proxy's tool names equal `ToolHost`'s and equal `[t[0] for t in TOOLS]`, and
  `len(TOOLS) == 15`.
- **D-11.** A test lists the proxy's tools and asserts no input schema has a property `ctx`.
- **D-11.** A proxy test replaces every table function with one that raises and asserts a forwarded call still returns
  the fake daemon's result.
- **D-11.** `grep -rn "register_all_tools\|_Collector\|StreamRAGMCPServer\|_StatusAwareApp\|call_in_daemon\|_ping_daemon" streamrag`
  prints nothing.
- **D-11.** An unknown tool through a fake daemon returns `isError`.
- **D-12.** `grep -rn "ask_graph\|query_graph\|execute_query\|tool_search\|native_code_search" streamrag hooks scripts commands skills agents`
  prints nothing.
- **D-13.** `grep -rniE "instead of grep|replace grep|RECOMMENDED|answered in milliseconds" streamrag skills commands agents .claude-plugin`
  prints nothing.
- **D-13.** A test asserts the instructions and every description contain no run of three or more digits and no
  project path.
- **D-25.** A proxy test starts the proxy against a fake daemon whose ping reply has revision 7. The fake receives one
  `ping` before any tool is called. After the fake's revision moves to 12, a `session_changes` call with no argument
  arrives as a `call_tool` with `base_revision` equal to 7, and no `ping` precedes that `call_tool`.
- **D-26.** A proxy test asserts the keys of a `call_tool` request equal `protocol`, `version`, `cmd`, `tool`,
  `arguments`, `deadline_ms`, `epoch`, `base_revision`, `seen_revision`, and that `seen_revision` in the second request
  equals `revision` of the first reply.
- **D-26.** A proxy test changes the fake daemon's `epoch`: the next request carries the new `epoch` and
  `base_revision` 0.
- **D-42.** `python -m pytest tests/test_contracts.py -q` passes (`tests/test_contracts.py` is a new file). It holds
  the tests named for the version rule and for the proxy never answering locally.
- **D-44.** `grep -n "basicConfig" streamrag/mcp_server.py` prints nothing, and a subprocess test imports
  `streamrag.mcp_server` and finds `logging.getLogger().handlers == []`.
- **D-44.** A test builds the app against a fake daemon and finds one `ping` delivered before any tool call, and the
  tool list returned while the fake daemon delays that ping by 2 s.
- **D-44.** A test with replies carrying revisions 7, 9 and 8 finds requests carrying `seen_revision` 7, then 9, then
  8, and `base_revision` 7 in all of them.
- **D-44.** Two calls started from two threads reach a fake daemon that sleeps 0.5 s per request one after the other:
  the second connection opens after the first reply.
- **D-44.** With `STREAMRAG_TOOL_TIMEOUT=1` and a first call that holds the lock for 2 s, the second call returns
  `timeout` and the fake daemon counts one `call_tool`.
- **D-44.** A fake daemon counts zero `ping` requests during ten calls after the first reply.
- **D-45.** `grep -rn "_load_mcp_class\|mcp\.server\.mcpserver" streamrag` prints nothing.
- **D-45.** `grep -n '"mcp' pyproject.toml` shows `mcp>=1.2,<2`, and a test reads `requirements.lock` and asserts the
  pinned `mcp` version starts with `1.`.
- **D-45.** `grep -n "mcp_server" streamrag/cli.py` shows one line, the import inside `cmd_mcp`.
- **D-47.** With 64 idle connections held open, the 65th gets `busy`, and after one is closed the next request is
  served.
