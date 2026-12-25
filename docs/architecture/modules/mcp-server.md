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
that marks a tool result as a failure. The target column is not built. In the tables below, short file names stand for
files under `streamrag/`: `mcp_server.py`, `daemon.py`, `daemon_client.py` and `storage/memory.py` are in `streamrag/`,
and `host.py` and `navigation.py` are in `streamrag/mcp_tools/`.

| Situation | Today | Target |
|---|---|---|
| No socket, or the connection is refused | `_query_daemon` returns `None` (`mcp_server.py:78-79,108-115`). One start attempt per 10 s (`mcp_server.py:135-143`). Then the tool runs in the MCP server on the saved file or on an empty graph, with no notice (`mcp_server.py:153,207-208,261-262`) | Start the daemon once inside the call's deadline, retry once, then an MCP error "StreamRAG daemon is not running; run `streamrag doctor`" with the log path (D-07) |
| The daemon replies `{"error": ...}` | `reply.get("result")` is `None`, so the tool runs again locally (`mcp_server.py:163,261-262`) | An `isError` result with the daemon's code and message (D-07) |
| No reply within 60 s | The timeout becomes `None` (`mcp_server.py:108-115,162`). The tool runs again locally, after one more ping (5 s) and a snapshot fetch (15 s) (`mcp_server.py:186-191`) | An `isError` result that names the deadline and the last known state. The call is not sent again (D-07, D-09) |
| The daemon does not know the tool | `ToolHost.call` raises `KeyError` (`host.py:41-43`), the daemon replies `{"error"}` (`daemon.py:1781-1783`), the tool runs locally | Error code `unknown_tool`. The proxy applies the version rule, then reports (D-06, D-07) |
| The daemon runs another version | Not detected: the ping carries no version (`daemon.py:711-722`) | The version rule of `ipc.ensure_daemon`: a newer client sends `shutdown` and starts its own daemon once; an older client with an equal protocol uses the daemon and gets a `version_skew` notice; a different protocol is `version_mismatch` (D-06) |
| The daemon is indexing | The call waits up to 20 s, then the answer gets a notice after the result (`mcp_server.py:146-152,168-170,263-264`) | No wait. The tool answers from the partial graph with the `indexing` notice first, or with error `not_indexed` when no file is indexed (D-09, D-08, D-20) |
| Changed files are still being read after 10 s | The daemon puts a bracketed line before the result (`daemon.py:1798-1800`). On the local path this line does not exist | A `catch_up_pending` notice in the reply's `notices`. The catch-up takes at most 10 s and never more than what remains of the deadline (D-08, D-09) |
| A tool raises | The text "Error in <tool>: ..." is returned as a normal result (`navigation.py:475-478`) | A typed error becomes `{ok: false, error}` in the host and an `isError` result in the proxy (D-11, D-07) |
| The saved state file is corrupt | On the local path `load_project_state` deletes the file (`mcp_server.py:214-215`, `storage/memory.py:235-243`), then the tool answers from the bridge it already holds, or from an empty graph (`mcp_server.py:221`) | The proxy reads no file (D-07). No client reads or writes the state file (D-39) |
| `STREAMRAG_DISABLE_DAEMON` is set | No daemon is started (`daemon_client.py:61-62`). When none is running already, every tool runs locally | Every tool returns the not-running error (D-07) |
| The agent starts in a subfolder | With no path argument and no `CLAUDE_PROJECT_DIR`, the project is the subfolder (`cli.py:20-22,28`). Its hash differs, so it gets a second daemon and a second index (`mcp_server.py:49,56-58`) | `resolve_project` walks up to the nearest folder that contains `.git` and applies `os.path.realpath` (D-02) |
| `CLAUDE_PLUGIN_ROOT` is unset | `.mcp.json` resolves `./scripts/launch.py` against the working directory (`.mcp.json:6`) | `.mcp.json` names `${CLAUDE_PLUGIN_ROOT}/bin/streamrag` with no default and is a plugin file only (D-01) |
| The `mcp` package is missing | `_load_mcp_class` logs and raises `ImportError` (`mcp_server.py:234-240`) | `mcp` is a locked base dependency. `streamrag mcp` waits for the environment build and exits non-zero with "run streamrag doctor" when the build fails (D-03) |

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
| State is implicit: `_live_revision` and `_file_stamp` are created on first use, and four values are class-level defaults | `streamrag/mcp_server.py:43-46,189,196,211,218` | Low | D-07 |
| Two entry points resolve the project differently, and neither looks for the repository root | `streamrag/cli.py:20-22,28`; `streamrag/mcp_server.py:316-320` | Medium | D-01, D-02 |
| `.mcp.json` falls back to the working directory to find the launcher | `.mcp.json:6` | High | D-01 |
| The instructions and the `find_symbol` description say to use the tools instead of grep, and the `scope_task` description starts with "RECOMMENDED". The project's benchmark does not support either: in 40 runs the agent never called StreamRAG | `streamrag/mcp_server.py:289-293`; `streamrag/mcp_tools/navigation.py:474`; `streamrag/mcp_tools/overview.py:532`; `README.md:102-113` | Medium | D-13 |
| Docstrings are stale. The module and class docstrings describe a server that queries the daemon and loads the graph itself, and do not say that tools run in the daemon. `register_all_tools` says tools "will be imported and registered here as they are implemented" | `streamrag/mcp_server.py:1-8,37-41`; `streamrag/mcp_tools/__init__.py:23-25` | Low | D-43 |
| No test names `_StatusAwareApp`, `call_in_daemon`, `status_notice` or `_ping_daemon`; the default suite disables the daemon | `tests/test_mcp_tools/test_mcp_server.py:79-381`; `tests/conftest.py:11`; `tests/test_end_to_end.py:41-55` | Medium | D-07, D-42 |

## Target design

Nothing in this section is built. Terms, as `decisions.md` defines them: the **proxy** is the MCP server process, which
holds no graph and only forwards calls. A **revision** is one whole number owned by the graph, which grows by 1 for
each applied change. The **journal** is the daemon's bounded list of applied changes. A **notice** is a short line the
daemon attaches to an answer.

**Files.**

| File | Role | Decision |
|---|---|---|
| `streamrag/mcp_server.py` | The proxy: app creation, one forwarding stub per tool, rendering of notices and errors | D-07, D-11 |
| `streamrag/mcp_tools/table.py` (new) | `TOOLS = [(name, function, description)]`, 15 entries. The proxy and the daemon's `ToolHost` both read it | D-11 |
| `streamrag/ipc.py` (new) | The only daemon client: framing, timeouts, typed outcomes, `ensure_daemon` with the version rule. Standard library only | D-06 |
| `streamrag/paths.py` (new) | `resolve_project`, the project id, the state directory and every file name in it. Standard library only | D-02 |

**Start.** `bin/streamrag` is the only entry point (D-01). `.mcp.json` becomes
`"command": "${CLAUDE_PLUGIN_ROOT}/bin/streamrag", "args": ["mcp"]` with no `:-.` default (D-01). The project is
`resolve_project(explicit)`: the explicit path, else `CLAUDE_PROJECT_DIR`, else the nearest ancestor of the working
directory that contains `.git`, else the working directory, passed through `os.path.realpath` (D-02). The project id is
`sha256(realpath)[:12]` (D-02). `resolve_project` lives in the new file `streamrag/paths.py`. When no ready environment exists, `streamrag mcp` waits for the build, writes progress
to standard error, and exits non-zero with "run streamrag doctor" when the build fails (D-03).

**Public surface.**

- The proxy lists 15 tools: `find_symbol`, `get_callers`, `get_callees`, `get_file_deps`, `get_file_rdeps`,
  `analyze_impact`, `find_path`, `find_dead_code`, `find_cycles`, `get_file_structure`, `get_exports`,
  `get_architecture`, `scope_task`, `session_changes`, `visualize_deps` (D-12). `ask_graph` is removed (D-12).
- Each table entry is registered with FastMCP as a forwarding stub. The function's signature supplies the schema
  (D-11). A tool's name is its table key, never `fn.__name__` (D-11).
- The server instructions are one fixed string with a single when-to-call sentence. Instructions and descriptions
  contain no counts, timestamps, versions or project paths (D-13). "instead of grep", "Use instead of Grep",
  "RECOMMENDED" and "answered in milliseconds" are removed (D-13).
- The proxy sends requests with `protocol: 1`, one newline-ended JSON request and one reply per connection (D-06). A
  `call_tool` request carries `deadline_ms` (D-09) and `seen_revision` (D-26).
- A reply is `{ok: true, result, notices, revision}` or `{ok: false, error: {code, message}}` (D-06). The proxy renders
  the notices first, one line each, above the result, and adds none of its own (D-08).

**What the proxy does per outcome.** `ipc` returns one of four outcomes: `Ok`, `DaemonError(code, message)`,
`Unreachable`, `Timeout` (D-06).

| Outcome | Proxy action | Decision |
|---|---|---|
| `Ok` | Return the notices, then the result. Store the reply's `revision` as the next `seen_revision` | D-08, D-26 |
| `Unreachable` | Start the daemon once inside the call's deadline, retry once, then an MCP error "StreamRAG daemon is not running; run `streamrag doctor`" with the log path | D-07 |
| `DaemonError` | An `isError` result with the daemon's code and message | D-07 |
| `DaemonError` with code `unknown_tool` | Apply the version rule of D-06, then report | D-07 |
| `Timeout` | An `isError` result that names the deadline and the last known state. The call is not sent again | D-07 |

The proxy never runs a tool, loads a file or holds a graph (D-07). `STREAMRAG_DISABLE_DAEMON` makes every tool return
the not-running error (D-07).

**State the proxy owns.** Two numbers in process memory, outside the agent's context: `base_revision`, the revision
at the proxy's first successful ping (D-18, D-25), and `seen_revision`, the revision of the last reply it received,
which starts equal to `base_revision` (D-26). `session_changes` with no argument uses `base_revision`, so "session"
means the agent's session, and compaction of the agent's context does not change it (D-18, D-25). The daemon keeps no
state per client (D-26).

**Limits.**

| Limit | Value | Kind | Decision |
|---|---|---|---|
| Deadline of one tool call | 60 s, override `STREAMRAG_TOOL_TIMEOUT` | Existing value of `TOOL_TIMEOUT_SECONDS` | D-09 |
| Proxy socket timeout | The deadline plus 1 s | Design constant | D-09 |
| Largest reply the client accepts | 16 MiB | Design constant | D-06 |
| Tools listed | 15 | Decided count | D-12 |

Daemon start, the catch-up with disk and tool execution all draw from the one deadline (D-09). The proxy does not wait
for indexing and contains no sleep (D-09). The 12,000-character limit on a result is enforced in the daemon's host, not
in the proxy (D-16).

**Deleted from this module.**

| What | Decision |
|---|---|
| `mcp_server.main` and its `__main__` block | D-01 |
| The socket client copy `_query_daemon`, replaced by `ipc.py` | D-06 |
| `_get_socket_path` and the hash it computes; `paths.py` is the only owner | D-02 |
| `_ensure_graph_loaded`, `_get_bridge`, `_get_state_path`, the snapshot cache, `_last_ping`, `_session_changes`, the local branch of `_StatusAwareApp` | D-07 |
| The daemon command `get_graph_snapshot` | D-07, D-22 |
| `status_notice` | D-08 |
| The 20 s index wait, the per-stage timeouts and `time.sleep` | D-09 |
| The six `register()` closures that `register_all_tools` calls, the private names `_ensure_graph_loaded` and `_query_daemon`, every "Error in X" string | D-11 |
| The `ask_graph` tool | D-12 |
| The "instead of grep" wording in the instructions | D-13 |

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| mcp-server-A1 | Is a tool ever run locally in the proxy? | Never: the proxy holds no graph, loads no file and re-runs nothing. | D-07 |
| mcp-server-A2 | What does the proxy do on each named failure? | `Unreachable` gets one start and one retry and then an MCP error; `DaemonError` and `Timeout` become `isError` results; `unknown_tool` goes through the version rule first. | D-07 |
| mcp-server-A3 | Who writes notices and where do they appear? | The daemon writes every notice into `notices`, and the proxy renders them first, above the result, and adds none. | D-08 |
| mcp-server-A4 | Which daemon client is real, and who owns paths? | The new `streamrag/ipc.py` is the only client. It is built on the new `streamrag/paths.py`, the only owner of the project id and file names (D-02). | D-06 |
| mcp-server-A5 | How are versions checked against the daemon? | Ping carries `version` and `protocol`, and `ipc.ensure_daemon` applies one rule in which only a newer client restarts the daemon. | D-06 |
| mcp-server-A6 | What is the time budget of one call? | One deadline of 60 s, computed once by the proxy and sent as `deadline_ms`; every stage draws from it. | D-09 |
| mcp-server-A7 | What is the project root and who decides it? | `paths.resolve_project`: explicit path, else `CLAUDE_PROJECT_DIR`, else the nearest ancestor with `.git`, else the working directory, through `realpath`. | D-02 |
| mcp-server-A8 | How does `.mcp.json` find the launcher? | Its command is `${CLAUDE_PLUGIN_ROOT}/bin/streamrag` with no default, and `bin/streamrag` is the only entry point. | D-01 |
| mcp-server-A9 | Is there one server interface for tools? | One `ToolContext` Protocol with public members only, implemented once in `streamrag/mcp_tools/host.py`. | D-11 |
| mcp-server-A10 | Where do the tool list, names, errors and the size limit live? | The list and names are the new `streamrag/mcp_tools/table.py`; tools raise typed errors from the new `streamrag/mcp_tools/errors.py` that the host turns into `{ok: false, error}`; the 12,000-character result limit is enforced in the host (D-16). | D-11 |

## How to check

These checks come from the "Done when" lines of the decisions. They describe the target, and this page does not claim that any of them passes today.

- **D-01.** `grep -n "__main__\|def main" streamrag/mcp_server.py` prints nothing.
- **D-01.** A test parses `.mcp.json`, asserts it contains no `:-`, and asserts the command exists under the repository
  root and is executable.
- **D-01.** The end-to-end test starts `bin/streamrag mcp` from a subfolder and lists 15 tools.
- **D-02.** A test calls `resolve_project` from `repo/`, `repo/sub` and a symlink to `repo`, and from a hook payload,
  and gets one id.
- **D-02.** `grep -rn "sha256\|\.claude/streamrag" streamrag hooks scripts` matches only `paths.py`,
  `models.node_id` and the guarded literal in `launch.py`.
- **D-06.** `grep -n "socket\." streamrag/mcp_server.py streamrag/tui streamrag/cli.py` prints nothing.
- **D-06.** Fake-socket tests cover each outcome, each error code and an oversize reply. A fake daemon with an older
  version receives exactly one shutdown and one start. A fake daemon with a newer protocol produces
  `version_mismatch` and receives no shutdown.
- **D-07.** `grep -rn "load_project_state\|deserialize_graph\|DeltaGraphBridge" streamrag/mcp_server.py` prints
  nothing.
- **D-07.** `grep -rn "get_graph_snapshot" streamrag` prints nothing.
- **D-07.** Fake-socket tests for socket missing, refused, `{ok:false}`, no reply before the deadline and unknown tool
  assert `isError`, the documented text, that no second request was sent, and that no tool function ran in the proxy.
- **D-08.** `grep -rn "status_notice\|_last_ping" streamrag` prints nothing.
- **D-08.** A proxy test finds the notices on the first lines of the answer.
- **D-09.** `grep -n "time.sleep" streamrag/mcp_server.py` prints nothing.
- **D-09.** With the deadline set to 2 s and a fake daemon that sleeps 5 s, the proxy returns a timeout error in under
  3.5 s and sends no second request.
- **D-11.** A test asserts the proxy's tool names equal `ToolHost`'s and equal `[t[0] for t in TOOLS]`, and
  `len(TOOLS) == 15`.
- **D-11.** `grep -rn "_ensure_graph_loaded\|_query_daemon\|Error in \|graph\._\|bridge\._" streamrag/mcp_tools` prints
  nothing.
- **D-11.** An unknown tool through a fake daemon returns `isError`.
- **D-12.** `grep -rn "ask_graph\|query_graph\|execute_query" streamrag hooks commands skills agents` prints nothing.
- **D-13.** `grep -rniE "instead of grep|RECOMMENDED|in milliseconds" streamrag skills commands agents .claude-plugin`
  prints nothing.
- **D-13.** A test asserts the instructions and every description contain no run of three or more digits and no
  project path.
- **D-25.** A proxy test asserts `session_changes` is sent with the `base_revision` captured at the first ping.
- **D-26.** A daemon test deletes a called function through the watcher path; the next `call_tool` for an unrelated
  tool carries `broken_callers` once and a second call does not.
- **D-42.** `python -m pytest tests/test_contracts.py -q` passes (`tests/test_contracts.py` is a new file), including the tests named for the version rule and
  for the proxy never answering locally.
