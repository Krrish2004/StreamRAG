# Notes: MCP server (id mcp-server)

Scope: streamrag/mcp_server.py (330 lines) and streamrag/mcp_tools/__init__.py (65 lines), plus callers.
All paths relative to <repo>. Read only; nothing run except greps and one find_spec.

## How it works today

Start-up chain
- .mcp.json:4-8 -> `python3 ${CLAUDE_PLUGIN_ROOT:-.}/scripts/launch.py mcp`.
- bin/streamrag:3-4 -> same launch.py by resolved path (used by `codex mcp add` / `agy mcp add`, cli.py:93-94).
- scripts/launch.py:99-110 builds/validates the venv in ~/.claude/streamrag/venv, sets PYTHONPATH=ROOT, execs
  `VENV_PYTHON -m streamrag.cli mcp`.
- cli.py:25-29 cmd_mcp: project = args.path or $CLAUDE_PROJECT_DIR or cwd (cli.py:20-22, 28);
  `create_mcp_app(project).run(transport="stdio")`.
- Second entry point: mcp_server.py:306-330 `main()` / `python -m streamrag.mcp_server --project-path`
  (default cwd, ignores CLAUDE_PROJECT_DIR). Only caller: tests/test_end_to_end.py:45. Docs under docs/internal and
  docs/plans still describe it as the .mcp.json command (VERIFY_V4_PRODUCTION_READINESS.md:81), which is stale.

create_mcp_app (mcp_server.py:273-303)
- _load_mcp_class (224-240): FastMCP from mcp 1.x, else MCPServer from mcp 2.x, else logs and re-raises ImportError.
  Also imported by cli.py:126 for `doctor`.
- Builds FastMCP("StreamRAG", instructions=...) (287-294). Instructions say "Use these tools for relationship queries
  (callers, deps, impact) instead of grep".
- Creates StreamRAGMCPServer(project_path) (296), wraps the app in _StatusAwareApp and calls
  register_all_tools(wrapper, server) (299-301).

register_all_tools (mcp_tools/__init__.py:20-65)
- Imports six modules in fixed order and calls each `register(mcp, server)`: navigation, analysis, overview, smart,
  tracking, visualization. No registry/table; no return value; the comments list tools by hand
  (line 31, 37, 43 omit get_exports).
- Registered tools (grep of `@mcp.tool` + next def): analysis.py:270,278,286,294 (analyze_impact, find_path,
  find_dead_code, find_cycles); navigation.py:473,481,489,497,505 (find_symbol, get_callers, get_callees,
  get_file_deps, get_file_rdeps); overview.py:507,515,523,531 (get_file_structure, get_architecture, get_exports,
  scope_task); smart.py:342 (ask_graph); tracking.py:80 (session_changes); visualization.py:419 (visualize_deps).
  Total 16, matching docs/architecture/README.md:23.
- Each registered closure wraps the real `tool_*` in try/except and returns "Error in <tool>: ..." as a string
  (navigation.py:475-478 and siblings), so tool errors are never MCP errors (isError is never set).
- navigation.py:213 tool_search exists but is not registered as an MCP tool.

_StatusAwareApp (mcp_server.py:243-270)
- .tool(*a, **kw) -> registers `with_status(**fn_kwargs)` on the real app (functools.wraps keeps name, docstring and
  signature for schema generation) and returns the ORIGINAL fn.
- with_status: result = server.call_in_daemon(fn.__name__, fn_kwargs); if None -> fn(**fn_kwargs) locally;
  then appends server.status_notice() (259-264).
- __getattr__ forwards everything else to the real app (269-270).

Same registration, second consumer: mcp_tools/host.py
- _Collector.tool records fn by fn.__name__ (host.py:10-20); ToolHost(daemon) calls
  register_all_tools(collector, self) (27-33) and stands in for the server with only: project_path (30),
  _ensure_graph_loaded -> daemon._ensure_bridge() (35-36), _query_daemon -> daemon.dispatch (38-39),
  call(name, arguments) (41-43, KeyError for unknown name).
- daemon.py:724-736 handle_call_tool creates ToolHost lazily, runs the tool synchronously, records activity unless
  source == "dashboard", returns {"result": str}.
- daemon.py:1796-1800: for cmd call_tool only, the daemon first awaits _catch_up_with_disk (761-778, up to
  CATCH_UP_SECONDS=10, daemon.py:116) and PREPENDS "[StreamRAG is still reading N changed files; ...]" to result.
- daemon.py:1779-1783: any handler exception -> {"error": str(e)} (no "result" key).

StreamRAGMCPServer (mcp_server.py:36-221)
- State: project_path (abspath, 49); _bridge (50); _session_changes list never written by anyone in this class (51);
  class-level _last_ping, _index_wait_instance, _index_wait_deadline, _next_start_attempt (43-46);
  _live_revision and _file_stamp are created ad hoc and read via getattr (189, 196, 203, 211, 218).
- _get_socket_path / _get_state_path (53-67): recompute sha256(project_path)[:12] under ~/.claude/streamrag.
  Duplicates daemon.py:174-210 (_project_hash, get_socket_path) and storage/memory.py _get_project_state_path
  (memory.py:226).
- _query_daemon (69-117): one connection per request, connect timeout 0.5 s, newline-delimited JSON, reads until
  first "\n" with no size cap, returns None on ANY failure. Line-for-line duplicate of
  daemon_client.send_request (daemon_client.py:107-150).
- _ping_daemon (132-154): ping with 5 s timeout; if None and past _next_start_attempt, sets a 10 s back-off and calls
  daemon_client.ensure_daemon (which can block START_WAIT_SECONDS=15, daemon_client.py:30, 86-96), pings again.
  Then, once per daemon instance (pid, daemon.py:716), waits up to INDEX_WAIT_SECONDS=20 polling every 0.1 s while
  ping.indexing. Stores _last_ping.
- call_in_daemon (156-163): ping, then {"cmd":"call_tool"} with 60 s timeout; returns reply["result"] or None.
- status_notice (165-177): one of three bracketed notices from _last_ping: indexing n/total; too_broad; skipped_by_cap.
- _ensure_graph_loaded (179-221), used only on the local fallback path: ping; if alive and revision present, reuse
  cached bridge when (instance, revision) unchanged, else fetch get_graph_snapshot (15 s timeout) and
  deserialize_graph. Otherwise read the saved state file through storage.memory.load_project_state, cached by
  (mtime_ns, size). Else an empty DeltaGraphBridge (_get_bridge, 119-130).

Timeouts: PING 5, START_RETRY 10, TOOL 60, INDEX_WAIT 20 (mcp_server.py:30-33); snapshot 15 (191);
default _query_daemon timeout 2.0 (70) is what tracking.py:32 uses.

## Contracts others rely on
- create_mcp_app(project_path) -> app with .run(transport="stdio") (cli.py:27-28).
- _load_mcp_class() (cli.py:126-127).
- `python -m streamrag.mcp_server` runnable, default project = cwd (tests/test_end_to_end.py:45).
- Server duck type used by tools: project_path, _ensure_graph_loaded() -> bridge with .graph,
  _query_daemon(request) -> dict|None (tracking.py:32), optional _session_changes (tracking.py:36).
  Implemented twice: StreamRAGMCPServer and host.ToolHost. Not written down as a Protocol.
- App duck type used by tool modules: `.tool()` returning a decorator; the tool's wire name is fn.__name__ for both
  _StatusAwareApp (mcp_server.py:260) and _Collector (host.py:18).
- Daemon wire protocol used here: ping -> {alive, nodes, edges, revision, instance, indexing, indexed, total,
  skipped_by_cap, too_broad} (daemon.py:711-722); call_tool {tool, arguments[, source]} -> {result} | {error}
  (724-736, 1779-1783); get_graph_snapshot -> {revision, graph} (780-784); get_session_changes -> {changes}
  (1456-1458).
- Tests reach into privates: _get_socket_path, _get_state_path, _get_bridge, _query_daemon, _ensure_graph_loaded,
  _bridge (tests/test_mcp_tools/test_mcp_server.py:79-357), _session_changes (test_integration.py:139).
- stdout is protocol only; logging to stderr (mcp_server.py:6-7, 21-26).

## Problems (with evidence)
1. Daemon errors and timeouts are indistinguishable from "no daemon". _query_daemon returns None for every failure
   (108-115); call_in_daemon returns reply.get("result") (163), which is None for {"error": ...}
   (daemon.py:1777, 1783) as well. with_status then silently re-runs the tool locally (260-262): that pulls the whole
   graph over the socket (191) and deserialises it - the cost host.py:3-4 says the design exists to avoid - and the
   daemon is still busy with the abandoned call. After a 60 s tool timeout the worst case is 60 + 5 + 15 s more.
2. Fallback answers carry no warning. When the daemon is unreachable _last_ping = {} (153) so status_notice() returns
   "" (165-177); the answer then comes from the saved file (204-221) or from an EMPTY bridge (208, 221) and reads as
   "no callers" / "not found". The MCP path never applies the 24 h staleness rule the daemon applies
   (daemon.py:309, memory.py:247); it serves a saved graph of any age. This contradicts the stated purpose of
   _StatusAwareApp (246-247).
3. Two notice mechanisms in two processes with two placements: daemon prepends the catch-up notice
   (daemon.py:1798-1800), MCP server appends the indexing/cap/too-broad notice (263-264). On the local fallback path
   the catch-up notice cannot occur at all.
4. Two server implementations of one unwritten interface (StreamRAGMCPServer vs ToolHost, host.py:23-43). Tools use
   private names (`_ensure_graph_loaded`, `_query_daemon`) as the public contract. ToolHost._query_daemon returns the
   daemon's dict, StreamRAGMCPServer's returns Optional[dict].
5. Duplicated client code: _query_daemon (69-117) == daemon_client.send_request (daemon_client.py:107-150);
   socket/state path hashing (53-67) duplicates daemon.py:174-210 and storage. A change of naming scheme in one place
   silently splits client and daemon. mcp_server already imports daemon_client (139).
6. Dead/vestigial state: self._session_changes (51) is never appended to anywhere in mcp_server; the only writer is a
   test (test_integration.py:139). tracking.py:36 falls back to it, so without a daemon session_changes always says
   nothing changed. _get_bridge's "empty bridge" (119-130) makes a missing index look like an empty project.
7. Undeclared instance attributes (_live_revision, _file_stamp via getattr, 189/211) and class-level mutable-looking
   defaults (43-46) - works, but state ownership is implicit; no lock, and correctness under concurrent tool calls
   depends on how the MCP library schedules sync tools (not verified: mcp is not importable from the system python).
8. Blocking waits inside a tool call: ensure_daemon up to 15 s (daemon_client.py:30), ping 5 s x2, index wait 20 s
   with time.sleep(0.1) (149-152), then tool 60 s; plus the daemon's own 10 s catch-up (daemon.py:116). No overall
   deadline, no relation to the agent's MCP tool timeout, no progress report.
9. No response size limit and no result size limit: _query_daemon accumulates until newline (96-101); snapshot is the
   whole graph in one JSON line (daemon.py:780-784); tool results are returned whole to the agent.
10. No version handshake. ping carries no StreamRAG or protocol version (daemon.py:711-722; no `__version__` in
    daemon.py). The daemon lives an hour past the last request (README.md:24), so after a plugin update a new MCP
    server talks to an old daemon; an unknown tool gives KeyError -> {"error"} -> silent local fallback (problem 1).
11. Tool identity is fn.__name__ in three places (mcp_server.py:260, host.py:18, FastMCP default). Passing
    `name=` to @mcp.tool would make the MCP name and the daemon name diverge with no check.
12. Server instructions and tool docstrings tell agents to prefer the tools over grep (mcp_server.py:289-293;
    navigation.py:474), which contradicts the measured positioning (README.md:61, 100-112: 0 of 40 runs used the
    tools, no better than grep for callers).
13. Two entry points with different project resolution: cli.cmd_mcp honours CLAUDE_PROJECT_DIR (cli.py:28);
    mcp_server.main does not (316-320). Neither looks for a repository root, so an agent started in a subfolder
    (Codex/Antigravity have no CLAUDE_PROJECT_DIR) gets a separate daemon and index for that subfolder
    (hash of path, mcp_server.py:56-58).
14. .mcp.json:6 `${CLAUDE_PLUGIN_ROOT:-.}` resolves relative to cwd when the variable is unset (given finding;
    file read). Observation only: in this very session the streamrag MCP server was reported "Connection closed".
15. Errors are strings, never MCP errors: "Error in find_symbol: ..." (navigation.py:477-478) is returned as a normal
    result and then gets a status notice appended; clients cannot tell failure from an answer.
16. Tests: test_mcp_server.py covers paths, lazy bridge, _query_daemon, _ensure_graph_loaded from file, and the
    ImportError of create_mcp_app (79-400). No test references _StatusAwareApp, call_in_daemon, status_notice,
    _ping_daemon, the index wait, the start back-off, the snapshot/revision cache, or _load_mcp_class's 2.x branch by
    name (grep over tests/ returned only create_mcp_app hits). The daemon path is exercised only end to end
    (tests/test_end_to_end.py:41-70); tests/conftest.py:11 disables the daemon for everything else.
17. Stale text: module docstring/class docstring (1-8, 37-41) describe fallback-first design; mcp_tools/__init__.py
    24-25 "will be imported ... as they are implemented"; comment at line 43 omits get_exports; navigation.py:470
    "all 5 navigation tools".
18. logging.basicConfig at import time (21-26) configures the root logger for any importer, including the daemon via
    host.py -> mcp_tools -> (TYPE_CHECKING only, so not at runtime) and cli doctor (cli.py:126).

## Ambiguities (each needs a decision)
A. Is local execution (snapshot or saved file) a supported mode or only an emergency path?
B. What must an answer say when it did not come from the live daemon?
C. Daemon error vs daemon absent vs timeout: retry, report, or fall back?
D. Who owns the notices (indexing, cap, too-broad, catch-up) and where do they go (prefix/suffix/structured)?
E. One server interface or two; public names for it.
F. Which client code is the real one: mcp_server._query_daemon or daemon_client.send_request; who owns path naming.
G. Which entry point is real: `streamrag mcp` or `python -m streamrag.mcp_server`.
H. What the project root is: CLAUDE_PROJECT_DIR, cwd, or nearest repository root; and symlinks (abspath vs realpath).
I. Version skew between MCP server and a long-lived daemon.
J. Time budget for one tool call and what happens when it is exceeded.
K. Tool errors: strings or MCP isError.
L. session_changes without a daemon, and the fate of _session_changes.
M. What the instructions string should say given the benchmark.
N. Where the tool list lives (hand-written imports vs a table) and whether tool names may differ from function names.
O. Result size limits.
P. How .mcp.json should locate launch.py.
Q. Whether get_graph_snapshot stays in the protocol if local execution is removed.
R. Concurrency: may two tool calls run at once in one MCP server.
