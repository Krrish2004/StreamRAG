# MCP tools

This module holds the questions an agent can ask about the code graph. Each question is a *tool*: a Python function
that reads the graph and returns text. The MCP server (`streamrag/mcp_server.py`) lists the tools to the agent, the
daemon runs them next to the graph, and the dashboard's search box calls one of them.

Sections up to "Problems" describe the code as it is in version 3.0.0. "Target design" and the sections after it
describe what is decided in [decisions.md](../decisions.md) and is not built.

| File | What it holds today |
|---|---|
| `streamrag/mcp_tools/__init__.py` | `register_all_tools`, which calls six `register` functions |
| `streamrag/mcp_tools/host.py` | `ToolHost`, which runs the tools inside the daemon |
| `streamrag/mcp_tools/navigation.py` | `find_symbol`, `get_callers`, `get_callees`, `get_file_deps`, `get_file_rdeps`; symbol and file lookup; `tool_search` |
| `streamrag/mcp_tools/analysis.py` | `analyze_impact`, `find_path`, `find_dead_code`, `find_cycles` |
| `streamrag/mcp_tools/overview.py` | `get_file_structure`, `get_architecture`, `get_exports`, `scope_task` |
| `streamrag/mcp_tools/smart.py` | `ask_graph`, which routes a sentence to another tool |
| `streamrag/mcp_tools/tracking.py` | `session_changes` |
| `streamrag/mcp_tools/visualization.py` | `visualize_deps`, a Mermaid or DOT diagram |
| `streamrag/mcp_tools/native.py` | Regular expressions that list definitions and exports from files on disk; a walk of the project tree |
| `streamrag/mcp_tools/subprocess_search.py` | Runs `rg` or `grep` as a subprocess |
| `streamrag/mcp_tools/snippets.py` | Reads source lines for a node |
| `streamrag/mcp_tools/formatting.py` | Turns nodes and links into text; cuts long lists |
| `streamrag/smart_query.py` | Sentence patterns used by `ask_graph`; an older query runner |
| `streamrag/formatting.py`, `streamrag/classify.py`, `streamrag/errors.py`, `scripts/query_graph.py` | An older query stack that no shipped command reaches |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-mcp-tools-dark.webp">
  <img alt="Target design. An agent calls a tool on the proxy, the proxy forwards the call to ToolHost in the daemon, and ToolHost runs the tool against the only copy of the graph. One tool table with 15 tools feeds both the proxy and ToolHost. Running tools in the proxy, ask_graph and content search are removed." src="../figures/m-mcp-tools-light.webp">
</picture>

The figure shows the target design, which is not built. Today both the MCP server and the daemon register the
tools, and the MCP server runs a tool itself when the daemon gives no result (points 1 and 3 below).

## Today

**1. The tools are registered twice, from the same code.**

- `register_all_tools(mcp, server)` imports six modules in a fixed order and calls `register` in each
  (`streamrag/mcp_tools/__init__.py:20-65`).
- Each `register` defines functions inside itself and decorates them with `@mcp.tool()`. There are 16: five in
  `streamrag/mcp_tools/navigation.py:472-510`, four in `streamrag/mcp_tools/analysis.py:269-299`, four in
  `streamrag/mcp_tools/overview.py:506-536`, and one each in `streamrag/mcp_tools/smart.py:341`,
  `streamrag/mcp_tools/tracking.py:79` and `streamrag/mcp_tools/visualization.py:418`.
- In the MCP server process the first argument is `_StatusAwareApp(mcp, server)` and the second is a
  `StreamRAGMCPServer` (`streamrag/mcp_server.py:296-301`).
- In the daemon the first argument is a `_Collector` that stores each function under `fn.__name__`, and the second is
  the `ToolHost` itself (`streamrag/mcp_tools/host.py:10-20`, `streamrag/mcp_tools/host.py:26-33`). The daemon builds
  the `ToolHost` on the first tool call (`streamrag/daemon.py:726-728`).

**2. A call goes to the daemon first.**

- `_StatusAwareApp` wraps every tool. The wrapper calls `server.call_in_daemon(fn.__name__, kwargs)`
  (`streamrag/mcp_server.py:254-260`).
- `call_in_daemon` pings the daemon, then sends `{"cmd": "call_tool", "tool": ..., "arguments": ...}` with a 60-second
  socket timeout and returns `reply.get("result")` (`streamrag/mcp_server.py:156-163`, `streamrag/mcp_server.py:32`).
- The ping waits up to 20 seconds while the daemon is indexing, once per daemon instance
  (`streamrag/mcp_server.py:33`, `streamrag/mcp_server.py:146-152`).
- The daemon first compares the disk with its index, then dispatches the request (`streamrag/daemon.py:1796-1797`).
  `handle_call_tool` runs `ToolHost.call`, which is `self._tools[name](**arguments)`
  (`streamrag/daemon.py:724-736`, `streamrag/mcp_tools/host.py:41-43`). The reply is `{"result": text}`.
- When the comparison with the disk did not finish, the daemon puts one line in front of the text
  (`streamrag/daemon.py:1798-1800`). The MCP server appends a different line when the last ping said `indexing`,
  `too_broad` or `skipped_by_cap` (`streamrag/mcp_server.py:165-177`, `streamrag/mcp_server.py:263-264`).

**3. When the daemon gives nothing, the same function runs in the MCP server process.**

- `_query_daemon` returns `None` for a missing socket, a refused connection, a timeout and unreadable JSON alike
  (`streamrag/mcp_server.py:78-79`, `streamrag/mcp_server.py:108-115`).
- An error reply `{"error": ...}` has no `result` key, so `call_in_daemon` also returns `None` for it
  (`streamrag/mcp_server.py:163`, `streamrag/daemon.py:1781-1783`).
- On `None` the wrapper calls the tool function itself (`streamrag/mcp_server.py:261-262`).
- That local run takes its graph from `_ensure_graph_loaded`: a full snapshot fetched from the daemon
  (`streamrag/mcp_server.py:191-197`), else the saved state file (`streamrag/mcp_server.py:204-218`), else a new empty
  bridge (`streamrag/mcp_server.py:119-130`, `streamrag/mcp_server.py:221`).

**4. A tool reaches the graph through three names on its host.**

- `project_path`, `_ensure_graph_loaded()` and `_query_daemon(request, timeout)`. `ToolHost` supplies them at
  `streamrag/mcp_tools/host.py:30-39`; `StreamRAGMCPServer` supplies them at `streamrag/mcp_server.py:49`,
  `streamrag/mcp_server.py:69-117` and `streamrag/mcp_server.py:179-221`.
- `session_changes` also reads an optional `_session_changes` attribute (`streamrag/mcp_tools/tracking.py:36`).
- No interface is declared. The type hints name `StreamRAGMCPServer` (`streamrag/mcp_tools/navigation.py:43`,
  `streamrag/mcp_tools/tracking.py:18`).

**5. Names and paths are resolved in `streamrag/mcp_tools/navigation.py`.**

- A symbol: exact name, then every node whose name ends in `.name`, then the name used as a regular expression,
  then a filter on the raw node type (`streamrag/mcp_tools/navigation.py:61-77`).
- A file: exact key in the graph's file index, then a suffix match; with several matches the shortest path wins
  (`streamrag/mcp_tools/navigation.py:98-120`).

**6. What each tool does.**

| Tool | Behaviour today | Evidence |
|---|---|---|
| `find_symbol` | Resolves the name; lists definitions with a source snippet and replaces imports by a count line; lists imports only when no definition matches | `streamrag/mcp_tools/navigation.py:173`, `streamrag/mcp_tools/navigation.py:187-210` |
| `get_callers` | Depth limited to 1..10; follows every incoming link kind; adds a source snippet; hides entries without callers when another entry has some | `streamrag/mcp_tools/navigation.py:267-269`, `streamrag/mcp_tools/navigation.py:305-326` |
| `get_callees` | Same shape for outgoing links | `streamrag/mcp_tools/navigation.py:338-366` |
| `get_file_deps`, `get_file_rdeps` | Resolve the file, then list other files reached over links | `streamrag/mcp_tools/navigation.py:374-380`, `streamrag/mcp_tools/navigation.py:405-408` |
| `analyze_impact` | Tries the target as a file, then as a symbol, and takes the first matching node | `streamrag/mcp_tools/analysis.py:101-103`, `streamrag/mcp_tools/analysis.py:122-127` |
| `find_path` | File path first; else a path between the first 10 by 10 candidate nodes, with a "call site" line found by `rg` or `grep` | `streamrag/mcp_tools/analysis.py:162-166`, `streamrag/mcp_tools/analysis.py:187-192`, `streamrag/mcp_tools/analysis.py:204-209`, `streamrag/mcp_tools/native.py:455` |
| `find_dead_code`, `find_cycles` | Call the graph and keep the first 50 and the first 20 results | `streamrag/mcp_tools/analysis.py:238-241`, `streamrag/mcp_tools/analysis.py:255-258` |
| `get_file_structure`, `get_exports` | When the file exists on disk, list it with regular expressions; the graph listing runs only otherwise | `streamrag/mcp_tools/overview.py:255-278`, `streamrag/mcp_tools/overview.py:313-320` |
| `get_architecture` | Counts from the graph, then a walk of the whole project tree | `streamrag/mcp_tools/overview.py:345-360`, `streamrag/mcp_tools/native.py:346` |
| `scope_task` | Scores every node against keywords, sums per file, boosts neighbours of the top five files | `streamrag/mcp_tools/overview.py:435-477` |
| `ask_graph` | Matches the sentence against patterns and dispatches; else runs a content search on up to three terms | `streamrag/mcp_tools/smart.py:72-83`, `streamrag/mcp_tools/smart.py:221-222` |
| `session_changes` | Asks the daemon for `get_session_changes`, else reads the local attribute | `streamrag/mcp_tools/tracking.py:32-36` |
| `visualize_deps` | Breadth-first walk from a file or the first matching node, drawn as Mermaid or DOT | `streamrag/mcp_tools/visualization.py:67-72`, `streamrag/mcp_tools/visualization.py:391-407` |

**7. Output is plain text.**

- Lists are cut at 30 items with "... and N more" (`streamrag/mcp_tools/formatting.py:461-474`).
- Each registered function catches every exception and returns the string `"Error in <tool>: ..."`
  (`streamrag/mcp_tools/navigation.py:477-478`, `streamrag/mcp_tools/analysis.py:274-275`).

**8. Code beside the tools that the tools do not need.**

- `tool_search` is not registered as a tool. Only `ask_graph` calls it (`streamrag/mcp_tools/navigation.py:213`,
  `streamrag/mcp_tools/smart.py:147-148`, `streamrag/mcp_tools/smart.py:222`).
- `streamrag/smart_query.py` is used by the tools for `parse_query` and `_extract_code_tokens` only
  (`streamrag/mcp_tools/smart.py:73`, `streamrag/mcp_tools/smart.py:187`). Its `execute_query` is imported by
  `scripts/query_graph.py:716`.
- `streamrag/formatting.py` is imported by `scripts/query_graph.py:111` and five more lines of that script.
- `streamrag/classify.py` is imported by `streamrag/daemon.py:1165`, `streamrag/daemon.py:1189`,
  `streamrag/daemon.py:1307` and by two hook scripts (`hooks/scripts/pre_explore_redirect.py:30`,
  `hooks/scripts/pre_user_prompt.py:36`). `hooks/hooks.json:4-26` registers neither script.
- The daemon imports `scripts/query_graph.py` in `_execute_command` (`streamrag/daemon.py:1460-1473`). Its three
  callers are the handlers that import `streamrag/classify.py` (`streamrag/daemon.py:1174`,
  `streamrag/daemon.py:1196`, `streamrag/daemon.py:1313`), so the same two unregistered hook scripts are the only way
  in.
- `streamrag/errors.py` is imported by `tests/test_errors.py:3` and by nothing else.

## Contracts

What other modules rely on today.

| Contract | Who relies on it | Evidence |
|---|---|---|
| `register_all_tools(app, server)`; `app.tool()` returns a decorator | MCP server, `ToolHost` | `streamrag/mcp_tools/__init__.py:20`, `streamrag/mcp_server.py:301`, `streamrag/mcp_tools/host.py:32` |
| A tool's public name is the Python function's name | MCP server, daemon, dashboard | `streamrag/mcp_tools/host.py:18`, `streamrag/mcp_server.py:260` |
| `ToolHost(daemon)` needs `daemon.project_path`, `daemon._ensure_bridge()` and `daemon.dispatch(request)` | Daemon | `streamrag/mcp_tools/host.py:30`, `streamrag/mcp_tools/host.py:36`, `streamrag/mcp_tools/host.py:39` |
| `ToolHost.call(name, arguments)` returns text and raises `KeyError` for an unknown name | Daemon | `streamrag/mcp_tools/host.py:41-43`, `streamrag/daemon.py:731` |
| Wire command `call_tool` with `tool`, `arguments` and optional `source`; reply `{"result": text}` or `{"error": text}` | MCP server, dashboard | `streamrag/mcp_server.py:160-163`, `streamrag/daemon.py:724-736`, `streamrag/daemon.py:1781-1783`, `streamrag/tui/app.py:107-110` |
| Daemon command `get_session_changes` returns `{"changes": [{file, ops, type}]}` | `session_changes` | `streamrag/daemon.py:855-859`, `streamrag/daemon.py:1456-1458`, `streamrag/mcp_tools/tracking.py:32-34` |
| A registered tool returns a string and does not raise | MCP server | `streamrag/mcp_tools/navigation.py:475-478` |
| Tool names appear in prompts | `commands/streamrag-ask.md:6`, `commands/streamrag-context.md:6`, `agents/graph-analyzer.md:13`, `skills/streamrag-context/SKILL.md:14-24` | same lines |
| Graph methods `get_nodes_by_name`, `query_regex`, `get_incoming_edges`, `get_outgoing_edges`, `get_node`, `get_nodes_by_file`, `get_all_nodes`, `find_path`, `find_path_with_edges`, `find_file_path`, `find_dead_code`, `find_cycles`, `edge_count` | Tools | `streamrag/mcp_tools/navigation.py:62`, `streamrag/mcp_tools/navigation.py:72`, `streamrag/mcp_tools/navigation.py:305-306`, `streamrag/mcp_tools/overview.py:268`, `streamrag/mcp_tools/overview.py:347`, `streamrag/mcp_tools/overview.py:351`, `streamrag/mcp_tools/analysis.py:166`, `streamrag/mcp_tools/analysis.py:189`, `streamrag/mcp_tools/analysis.py:217`, `streamrag/mcp_tools/analysis.py:238`, `streamrag/mcp_tools/analysis.py:255` |
| Private graph fields `_nodes`, `_nodes_by_file`, `_nodes_by_name` | Tools | `streamrag/mcp_tools/navigation.py:67`, `streamrag/mcp_tools/navigation.py:99`, `streamrag/mcp_tools/overview.py:352`, `streamrag/mcp_tools/smart.py:288`, `streamrag/mcp_tools/smart.py:292` |
| Bridge method `get_affected_files_structured(file, entity, max_depth)` | `analyze_impact` | `streamrag/mcp_tools/analysis.py:107-109`, `streamrag/bridge/_original.py:2154-2157` |
| A node's `file_path` is relative to the project | `read_snippet` | `streamrag/mcp_tools/snippets.py:39` |
| `parse_query(text)` returns `(command, args)` or `None` | `ask_graph`, `streamrag/classify.py` | `streamrag/smart_query.py:151-155`, `streamrag/mcp_tools/smart.py:73-74`, `streamrag/classify.py:11` |
| Output text of one tool is parsed by another | `ask_graph`, `get_callers`, `get_callees`, `tool_search` | `streamrag/mcp_tools/smart.py:223`, `streamrag/mcp_tools/smart.py:242-249`, `streamrag/mcp_tools/navigation.py:229`, `streamrag/mcp_tools/navigation.py:322`, `streamrag/mcp_tools/navigation.py:362` |

## Failure behaviour

In the target, every failure reaches the agent as a tool result with `isError: true`. The daemon's notices come
first, one line each, then one line `<code>: <message>` (D-07, D-08).

| Situation | Today | Target |
|---|---|---|
| The daemon cannot be reached | The tool runs in the MCP server process on the saved state file or on an empty graph. No line says so (`streamrag/mcp_server.py:261-262`, `streamrag/mcp_server.py:204-221`) | Outcome `Unreachable`: the proxy runs `ipc.ensure_daemon` once inside the call's deadline, then sends the request once. When the daemon is still unreachable the result is "not_running: StreamRAG daemon is not running; run `streamrag doctor`" followed by the log path. No tool runs in the proxy (D-07) |
| The daemon replies with an error (unknown tool, wrong argument name) | The error text is dropped and the tool runs locally (`streamrag/mcp_server.py:163`, `streamrag/mcp_tools/host.py:43`, `streamrag/daemon.py:1781-1783`) | The daemon's notices, then its code and message. Nothing is sent again. `unknown_tool` has no action of its own: a version difference is refused before dispatch (D-07, D-06) |
| The daemon has another version | Ping carries no version, so the difference is not seen (`streamrag/daemon.py:711-722`) | The daemon answers `version_mismatch` and runs nothing. The proxy runs `ipc.ensure_daemon` once inside the deadline. When that replaced the daemon, the request is sent once; otherwise the result is the daemon's code and message (D-06, D-07) |
| The call takes longer than 60 s | The socket times out, `None` comes back, and the same tool starts again locally (`streamrag/mcp_server.py:108-115`, `streamrag/mcp_server.py:261-262`) | Outcome `Timeout`: "timeout: no answer from the StreamRAG daemon within N s (daemon busy)". The call is not sent again (D-07, D-09) |
| A tool function raises | The agent gets the ordinary text "Error in <tool>: ..." and the daemon records a successful query (`streamrag/mcp_tools/navigation.py:477-478`, `streamrag/daemon.py:732-735`) | Tools raise typed errors. The host maps `NotFound` to `not_found`, `Ambiguous` to `ambiguous`, `BadArguments` to `bad_request`, `ToolTimeout` to `timeout`, and every other exception to `tool_error` after logging the traceback. The reply is `{ok: false, error: {code, message}, notices, revision, epoch}` (D-11, D-06) |
| A tool is still working when time runs out | It runs to its end on the event loop (`streamrag/daemon.py:1797`) | Tools check `ToolContext.deadline` at the boundaries of their traversal loops and raise `ToolTimeout`. The daemon replies `timeout` with a message that names `state`, `indexed` and `total` (D-09) |
| The first index is still running | The MCP server waits up to 20 s, then appends a line after the answer (`streamrag/mcp_server.py:146-152`, `streamrag/mcp_server.py:168-170`) | No wait for indexing. The tool answers from the partial graph with the `indexing` notice on the first lines. An error reply carries the notice too (D-09, D-08) |
| The daemon is still loading saved state | Saved state is loaded before the socket opens, so a call in that time finds no socket and runs locally (`streamrag/daemon.py:1838-1842`, `streamrag/mcp_server.py:261-262`) | The daemon listens before it loads. A `call_tool` that arrives while `state` is `loading` waits for the load inside its deadline (D-09, D-20) |
| No file is indexed | "Symbol 'x' not found in graph" or "dead code (0): none found" (`streamrag/mcp_tools/navigation.py:176`, `streamrag/mcp_tools/formatting.py:364`) | Error `not_indexed`, never "not found" (D-08) |
| A symbol name matches several definitions, for a tool that needs one | The first node of the list is used (`streamrag/mcp_tools/analysis.py:127`, `streamrag/mcp_tools/visualization.py:396`) | The tool raises `Ambiguous`. The agent reads "ambiguous: N candidates" and one line per candidate as `file:name` with its line. Nothing is acted on. Each printed candidate is accepted as written on the next call (D-15) |
| A file argument matches several files | The shortest path wins (`streamrag/mcp_tools/navigation.py:118-120`) | Several suffix matches are `ambiguous` with each stored path; the shortest match is never picked (D-15) |
| A target is both a file and a symbol | The file wins (`streamrag/mcp_tools/analysis.py:101-103`, `streamrag/mcp_tools/visualization.py:377-379`) | `Ambiguous` with the candidates of both kinds. `./name` forces the file and `file:name` forces the symbol (D-15) |
| A path points outside the project | `get_file_structure` and `get_exports` test with `startswith`, which accepts a sibling folder whose name begins with the project's name (`streamrag/mcp_tools/overview.py:258`, `streamrag/mcp_tools/overview.py:316`) | `os.path.commonpath` check; outside the project is `bad_request` (D-15) |
| A file is not in the graph | "File 'x' not found" when the file is also missing on disk; a regular-expression listing when it exists (`streamrag/mcp_tools/overview.py:281-282`, `streamrag/mcp_tools/overview.py:255-278`) | `NotFound` with "not indexed" and the reason from `ctx.file_status`: `unsupported`, `too_large`, `over_cap`, `submodule`, `failed` or `unknown`. The tool does not look at the disk to decide (D-14, D-11) |
| The bridge call inside `analyze_impact` raises | The tool switches to a file-level traversal and prints the result under the same heading (`streamrag/mcp_tools/analysis.py:112-117`, `streamrag/mcp_tools/analysis.py:137-142`) | The exception reaches the host and is `tool_error`. No second algorithm exists (D-46) |
| An argument is out of range | `depth` is clamped to 1..10 and an unknown `format` is drawn as Mermaid (`streamrag/mcp_tools/analysis.py:97-99`, `streamrag/mcp_tools/visualization.py:367`, `streamrag/mcp_tools/visualization.py:371-372`) | `bad_request` with the allowed range in the message (D-46, D-16) |
| `rg` or `grep` times out | An empty list, the same as no match (`streamrag/mcp_tools/subprocess_search.py:139-140`, `streamrag/mcp_tools/subprocess_search.py:170-171`) | Content search is removed (D-12) |
| A file changed on disk after it was indexed | `read_snippet` prints whatever is now at the stored line numbers (`streamrag/mcp_tools/snippets.py:39-51`) | `read_snippet` hashes the bytes with `bridge.content_hash` and asks `ctx.bridge.is_current`. On a difference it returns no line for that file, and the answer carries one `stale_snippet` notice with the number of such files (D-14) |
| A list is longer than the limit | `find_dead_code` keeps 50, prints "dead code (50)" and shows 30; the real total is lost (`streamrag/mcp_tools/analysis.py:239-241`, `streamrag/mcp_tools/formatting.py:365-367`) | Every list is counted before it is cut; its header prints the total and a cut list prints "showing N of M" (D-16) |
| An answer is very long | No overall limit exists (`streamrag/mcp_tools/navigation.py:326`) | `RESULT_CHAR_LIMIT = 12,000` (design constant) covers `result` only. The host cuts at the last line break before the limit and adds a `truncated` notice (D-16) |
| The graph was built from nothing since the proxy last heard from the daemon | The `call_tool` request holds `cmd`, `tool` and `arguments` only, so no side detects it (`streamrag/mcp_server.py:160-162`) | The request's `epoch` differs from the daemon's. The daemon uses revision 0 for `base_revision` and `seen_revision`, and `session_changes` carries the `journal_truncated` notice (D-26, D-18) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| An answer from a saved or empty graph looks like an answer from the live graph | `streamrag/mcp_server.py:204-221`, `streamrag/mcp_server.py:261-264`; `status_notice` knows only three conditions, `streamrag/mcp_server.py:165-177` | High | D-07 |
| A daemon error or a timeout is treated as "no daemon" and the work is done a second time | `streamrag/mcp_server.py:163`, `streamrag/mcp_server.py:108-115`, `streamrag/mcp_server.py:261-262`, `streamrag/mcp_server.py:191` | High | D-07, D-06 |
| A search pattern is passed to `rg` and `grep` with no `-e` and no `--`, so a pattern that starts with `-` is read as an option | `streamrag/mcp_tools/subprocess_search.py:132`, `streamrag/mcp_tools/subprocess_search.py:163`, `streamrag/mcp_tools/subprocess_search.py:221`; reached from `ask_graph` at `streamrag/mcp_tools/smart.py:147-148` | Medium | D-12 |
| `ask_graph` matches patterns anywhere in the sentence, so "cycle" inside a longer question selects `find_cycles`; its `file` branch has no pattern that leads to it | `streamrag/smart_query.py:66`, `streamrag/smart_query.py:161`, `streamrag/mcp_tools/smart.py:141-142` | Medium | D-12 |
| Three tools read files with regular expressions and ignore the parsed nodes. Java lists only classes, interfaces and enums; C and C++ have no pattern | `streamrag/mcp_tools/overview.py:255-278`, `streamrag/mcp_tools/overview.py:313-320`, `streamrag/mcp_tools/overview.py:358-360`, `streamrag/mcp_tools/native.py:104-120` | Medium | D-14 |
| Python exports are top-level `class` and `def` lines without a leading underscore; `__all__` is not read | `streamrag/mcp_tools/native.py:224-235` | Medium | D-14 |
| The description of `get_file_structure` promises relationships and that of `get_architecture` promises hot spots; the output has one line of link counts | `streamrag/mcp_tools/overview.py:508`, `streamrag/mcp_tools/overview.py:516`, `streamrag/mcp_tools/overview.py:276` | Medium | D-14, D-13 |
| Tools block the daemon's event loop with subprocesses (5 s timeout each) and a walk of the project tree | `streamrag/daemon.py:1797`, `streamrag/mcp_tools/subprocess_search.py:104`, `streamrag/mcp_tools/subprocess_search.py:135`, `streamrag/mcp_tools/subprocess_search.py:212`, `streamrag/mcp_tools/native.py:346`, `streamrag/mcp_tools/native.py:455` | Medium | D-10, D-12, D-14 |
| A tool that needs one target takes the first node of a list built from a set, so the target differs between runs | `streamrag/mcp_tools/analysis.py:127`, `streamrag/mcp_tools/visualization.py:396`, `streamrag/graph.py:214-215` | Medium | D-15, D-34 |
| A name that matches nothing is tried as a regular expression without the caller asking | `streamrag/mcp_tools/navigation.py:69-74` | Medium | D-15 |
| An absolute path or a `./` path never matches a stored relative path | `streamrag/mcp_tools/navigation.py:99`, `streamrag/mcp_tools/navigation.py:104-113` | Medium | D-15 |
| The `type` filter compares raw node types while the output prints abbreviations | `streamrag/mcp_tools/navigation.py:77`, `streamrag/mcp_tools/formatting.py:16-30` | Low | D-15 |
| The containment test accepts a path outside the project | `streamrag/mcp_tools/overview.py:258`, `streamrag/mcp_tools/overview.py:316` | Medium | D-15 |
| Lists are cut before they are counted | `streamrag/mcp_tools/analysis.py:239-241`, `streamrag/mcp_tools/analysis.py:256-257`, `streamrag/mcp_tools/formatting.py:365-367` | Medium | D-16 |
| The diagram's 50-node cap is tested only before a node is taken from the queue, so one node with many neighbours passes it; the output does not say the diagram was cut | `streamrag/mcp_tools/visualization.py:67-70`, `streamrag/mcp_tools/visualization.py:138-141`, `streamrag/mcp_tools/visualization.py:406-407` | Medium | D-16 |
| Diagram ids replace every non-alphanumeric character with `_`, so `a/b.py` and `a_b.py` share one id | `streamrag/mcp_tools/visualization.py:22-28` | Medium | D-16 |
| `get_callers` prints every incoming link as a caller; the link kind is collected and then dropped; no tool prints confidence (the word does not occur in `streamrag/mcp_tools/`) | `streamrag/mcp_tools/navigation.py:309`, `streamrag/mcp_tools/formatting.py:48-58`, `streamrag/mcp_tools/formatting.py:86-99` | Medium | D-16, D-33 |
| `scope_task` sums scores over all nodes of a file and adds the neighbour boost once per link; the set meant to stop this is never updated | `streamrag/mcp_tools/overview.py:438`, `streamrag/mcp_tools/overview.py:454`, `streamrag/mcp_tools/overview.py:461-477` | Medium | D-17 |
| `session_changes` lists only edits that arrived through the Claude Code hook; the type is `added` or `modified`, never `deleted`; the list has no bound | `streamrag/daemon.py:808`, `streamrag/daemon.py:854-859`, `streamrag/mcp_tools/tracking.py:27` | Medium | D-18 |
| `StreamRAGMCPServer._session_changes` has no writer in `streamrag/mcp_server.py` | `streamrag/mcp_server.py:51`, `streamrag/mcp_tools/tracking.py:36` | Low | D-07, D-18, D-46 |
| Two unrelated classes implement an interface nobody wrote down; tools read private graph fields | `streamrag/mcp_tools/host.py:35-39`, `streamrag/mcp_server.py:69`, `streamrag/mcp_server.py:179`, `streamrag/mcp_tools/navigation.py:67`, `streamrag/mcp_tools/smart.py:288` | Medium | D-11, D-34 |
| Tool errors are ordinary strings; no `isError` exists in `streamrag/` | `streamrag/mcp_tools/navigation.py:477-478`, `streamrag/daemon.py:732-736` | Medium | D-11, D-07 |
| Notices come from two processes in two positions | `streamrag/daemon.py:1798-1800`, `streamrag/mcp_server.py:263-264` | Medium | D-08 |
| Symbol lookup is written twice in the tool layer | `streamrag/mcp_tools/navigation.py:61-74`, `streamrag/mcp_tools/smart.py:285-293` | Low | D-15, D-12 |
| An older query stack is shipped and tested although no shipped command reaches it | `scripts/query_graph.py:716`, `streamrag/smart_query.py:135-148`, `streamrag/daemon.py:1460-1473`, `tests/test_errors.py:3`, `streamrag/classify.py:10-13` | Medium | D-12, D-22 |
| The "call site" in `find_path` is the first match of the short name anywhere in the caller's file, for every link kind | `streamrag/mcp_tools/native.py:454-460` | Low | D-12, D-14 |
| `analyze_impact` switches to a different, file-level traversal when the bridge call raises, and prints the result under the same heading | `streamrag/mcp_tools/analysis.py:38`, `streamrag/mcp_tools/analysis.py:112-117`, `streamrag/mcp_tools/analysis.py:137-142` | Medium | D-46 |
| An argument out of range is changed without a word: `depth` is clamped to 1..10 and an unknown diagram `format` is drawn as Mermaid | `streamrag/mcp_tools/analysis.py:97-99`, `streamrag/mcp_tools/visualization.py:367`, `streamrag/mcp_tools/visualization.py:371-372` | Low | D-46 |
| `get_callers` and `get_callees` drop a definition with no links whenever another match has links, by testing the formatted text for "<- (none)" and "-> (none)" | `streamrag/mcp_tools/navigation.py:322-324`, `streamrag/mcp_tools/navigation.py:362-364` | Medium | D-15 |
| `find_path` tries only the first 10 by 10 candidate nodes (5 by 5 for the reverse check) and prints the shortest path among them without saying so | `streamrag/mcp_tools/analysis.py:187-192`, `streamrag/mcp_tools/analysis.py:215-217` | Medium | D-15 |
| A target that is both a file and a symbol means the file, without a word | `streamrag/mcp_tools/analysis.py:101-103`, `streamrag/mcp_tools/visualization.py:377-379` | Medium | D-15 |
| The snippet cache evicts its oldest entry even when the write only refreshes a key that is already cached; freshness is keyed on modification time and size, not on what was indexed | `streamrag/mcp_tools/snippets.py:57-61`, `streamrag/mcp_tools/snippets.py:68-72` | Low | D-14 |
| `ToolHost._query_daemon` ignores its `timeout` argument and calls `daemon.dispatch` from inside a handler that `dispatch` is already running | `streamrag/mcp_tools/host.py:38-39`, `streamrag/daemon.py:724-736`, `streamrag/daemon.py:1774-1783` | Medium | D-11 |
| Descriptions say "Use instead of Grep" and "RECOMMENDED" against the project's own measurement | `streamrag/mcp_tools/navigation.py:474`, `streamrag/mcp_tools/overview.py:532`, `streamrag/mcp_server.py:291`, `README.md:110` | Medium | D-13 |
| Docstrings give wrong counts: "Three tools" in a module that registers four; the comment in `streamrag/mcp_tools/__init__.py` leaves out `get_exports` | `streamrag/mcp_tools/overview.py:3`, `streamrag/mcp_tools/overview.py:504`, `streamrag/mcp_tools/__init__.py:43` | Low | D-11 |
| No test names `ToolHost`, `_StatusAwareApp`, `call_in_daemon` or `status_notice`; only `tests/test_end_to_end.py:52` goes through a real session | `tests/test_end_to_end.py:52` | Medium | D-11, D-42 |

## Target design

Nothing in this section is built.

**Files.** "New" marks a file that does not exist today.

| File | Role | Decision |
|---|---|---|
| `streamrag/mcp_tools/table.py` (new) | `TOOLS = [(name, function, description)]`, 15 entries. The only tool list | D-11 |
| `streamrag/mcp_tools/navigation.py`, `streamrag/mcp_tools/analysis.py`, `streamrag/mcp_tools/overview.py`, `streamrag/mcp_tools/tracking.py`, `streamrag/mcp_tools/visualization.py` (kept) | The five tool modules. They hold the tool functions, each a plain function `tool(ctx, <arguments>) -> str`. No module-level state | D-11 |
| `streamrag/mcp_tools/formatting.py` (kept) | The formatters that turn nodes and links into text. It registers no tool | D-11 |
| `streamrag/mcp_tools/host.py` (rewritten) | `ToolHost` dispatches by table key. The one implementation of `ToolContext`. Enforces the character limit. Maps an exception to a wire code | D-11, D-16 |
| `streamrag/mcp_tools/errors.py` (new) | `NotFound`, `Ambiguous`, `BadArguments`, `ToolTimeout` | D-11 |
| `streamrag/mcp_tools/resolve.py` (new) | The one resolver for symbol and file arguments | D-15 |
| `streamrag/mcp_tools/budget.py` (new) | Counting, cutting, "showing N of M", and every depth and limit constant | D-16 |
| `streamrag/mcp_tools/snippets.py` (changed) | `read_snippet(ctx, node)`, with a check of the file's hash against the indexed hash and no cache | D-14 |
| `streamrag/analysis.py` (new) | The algorithms that the tool functions in `streamrag/mcp_tools/analysis.py` call: `find_cycles`, `find_dead_code`, `find_path`, `find_file_path` | D-35 |

**Deleted.**

| What | Decision |
|---|---|
| `streamrag/mcp_tools/native.py` with the three functions D-12 leaves in it; `_file_cache` and `clear_cache` in `streamrag/mcp_tools/snippets.py` | D-14 |
| `streamrag/mcp_tools/subprocess_search.py`, `tool_search`, `native_code_search`, the ripgrep fallback; `enrich_path_with_call_sites` with its call in `find_path` (`streamrag/mcp_tools/analysis.py:203-209`), because it imports `grep_in_file` from `subprocess_search.py` (`streamrag/mcp_tools/native.py:427`) | D-12 |
| `streamrag/mcp_tools/smart.py` and the tool `ask_graph` | D-12 |
| `streamrag/smart_query.py`, `streamrag/formatting.py`, `streamrag/classify.py`, `streamrag/errors.py`, `streamrag/agent/`, `scripts/query_graph.py`, `scripts/init_graph.py`, `scripts/dump_graph.py`, with their tests | D-12 |
| `register_all_tools`, `_Collector`, the six `register()` closures, `ToolHost._ensure_graph_loaded`, `ToolHost._query_daemon`, every "Error in X" string | D-11 |
| The classes `StreamRAGMCPServer` and `_StatusAwareApp` in `streamrag/mcp_server.py`, which hold the local run, `status_notice` and `_last_ping`; the daemon command `get_graph_snapshot` | D-07, D-11 |
| `_manual_impact_traversal` and both `except Exception` branches around the bridge call; the fallback of `session_changes` to a host attribute; the "graph-only fallback" branches of `get_architecture`, `get_file_structure` and `get_exports`; the clamps on `depth` and `format` | D-46 |
| The daemon command `get_session_changes`, replaced by the journal read inside the daemon | D-18, D-22 |
| The daemon commands `get_read_context`, `classify_query`, `classify_user_prompt` and the helper `_execute_command`, in the same change as the old query stack | D-22, D-12 |

**Public surface.**

- Fifteen tools: `find_symbol`, `get_callers`, `get_callees`, `get_file_deps`, `get_file_rdeps`, `analyze_impact`,
  `find_path`, `find_dead_code`, `find_cycles`, `get_file_structure`, `get_exports`, `get_architecture`,
  `scope_task`, `session_changes`, `visualize_deps` (D-12).
- A tool's name is its table key, never `fn.__name__` (D-11).
- The proxy registers one forwarding stub per table entry with `mcp.tool(name=key, description=description)`. The
  stub's signature is the tool function's signature without its first parameter, set through `__signature__`, so
  the schema never lists `ctx`. The stub calls no tool function. The daemon's `ToolHost` dispatches by the same
  key (D-11).
- A tool function takes a `ToolContext`, a Protocol with public members only: `project_path`, `graph`, `bridge`,
  `journal`, `base_revision`, `deadline`, `overview()`, `file_status(rel_path)` and `notice(code, message)` (D-11).
- `file_status` returns one of `indexed`, `unsupported`, `too_large`, `over_cap`, `submodule`, `failed` or
  `unknown`. It reads the listing's `skipped` map (D-19), the bridge's `failed_files()` (D-29) and the language
  table (D-38) (D-11, D-14).
- `notice` adds one entry to the reply's `notices`. A tool reads the journal through `ctx.journal` and never sends
  a command to the daemon (D-11).
- Tools use only public methods of the graph and the bridge (D-11). Nothing outside `streamrag/graph.py` touches
  an underscore attribute of the graph (D-34).
- A tool is never run outside the daemon (D-07).
- A `call_tool` request from the proxy has exactly these fields: `protocol`, `version`, `cmd`, `tool`,
  `arguments`, `deadline_ms`, `epoch`, `base_revision` and `seen_revision`. The host copies `base_revision` and
  the deadline into the context. `base_revision` is never a tool argument (D-11, D-26).
- The reply is `{ok: true, result, notices, revision, epoch}` or
  `{ok: false, error: {code, message}, notices, revision, epoch}` (D-06).
- One function in `daemon/notices.py` builds the notice list for every reply. There are thirteen codes, in this
  order: `indexing`, `catch_up_pending`, `file_cap`, `too_broad`, `failed_files`, `relink_pending`,
  `fallback_parser`, `stale_snippet`, `truncated`, `version_skew`, `degraded`, `broken_callers`,
  `journal_truncated`. A reply holds at most one notice per code, and a message is one line of at most 200
  characters (design constant). The proxy prints them first, one line each as `[streamrag <code>] <message>`, and
  adds none (D-08).
- Descriptions contain nothing live: no counts, timestamps, versions or project paths. "instead of grep",
  "Use instead of Grep", "replace grep", "RECOMMENDED" and "answered in milliseconds" are removed. The tool table
  in `skills/streamrag-context/SKILL.md` is written from `streamrag/mcp_tools/table.py` by
  `python scripts/write_skill_table.py` (D-13).

**Arguments.**

- Symbols: exact name, then dotted suffix. No implicit regular-expression step. `find_symbol` takes an explicit
  `pattern` argument of at most 200 characters; a bad pattern is `bad_request` (D-15).
- A symbol is also accepted in the selector form `file:name`. The text before the last colon is resolved as a
  file and the name is looked up in that file only (D-15).
- Files: absolute and `./` forms are converted to project-relative POSIX after `realpath`; containment is checked
  with `os.path.commonpath`; a path outside the project is `bad_request`; then exact key, then suffix. Several
  suffix matches are ambiguous; the shortest match is never picked (D-15).
- The symbol argument of `find_symbol`, `get_callers` and `get_callees` acts on all matches, grouped by
  definition with file and line. Every group is printed. A definition with no link prints "(none)" (D-15).
- Every other argument resolves to exactly one target: the target of `analyze_impact` and of `visualize_deps`,
  both ends of `find_path`, and the file argument of `get_file_deps`, `get_file_rdeps`, `get_file_structure` and
  `get_exports`. No match raises `NotFound`. Several matches raise `Ambiguous` with the message "N candidates" and
  one line per candidate; the proxy prints the code first, so the agent reads "ambiguous: N candidates" (D-15).
- A target that takes a file or a symbol (`analyze_impact`, `visualize_deps`, both ends of `find_path`): a target
  with a colon is a symbol, a target with `/` is a file, and any other target is resolved both ways. Both kinds
  matching raises `Ambiguous` (D-15).
- `find_path` needs two files or two symbols; one of each is `bad_request`. No candidate list is cut and no
  shortest path is picked among candidates (D-15).
- Type filters accept raw and abbreviated names (D-15). Candidate order is fixed (D-34).
- An argument outside its range is `bad_request` with the allowed range in the message. `depth` accepts 1 to 10
  (existing bounds) and is not clamped. `visualize_deps` accepts `format` `mermaid` or `dot` (D-46).
- Ten tools take `limit`: `find_symbol`, `get_callers`, `get_callees`, `get_file_deps`, `get_file_rdeps`,
  `find_dead_code`, `find_cycles`, `analyze_impact`, `session_changes` and `scope_task`. For `scope_task` the
  argument `max_files` is renamed `limit`. `find_path`, `get_file_structure`, `get_exports`, `get_architecture`
  and `visualize_deps` take none (D-16).

**Answers.**

- Each tool has one algorithm. A failure inside it is an error with a code and never an answer from a second
  algorithm or from a default (D-46).
- Every list is counted before it is cut; its header prints the total and a cut list prints "showing N of M"
  (D-16).
- `get_callers` and `get_callees` group by link kind: `calls`, `imports`, `inherits`, `uses_type`,
  `decorated_by`. They print a link's `via` when it is not `import`. Links with low confidence are shown and
  marked. Every item carries file and line (D-16). `via` is the rule that created the link, and
  `GraphEdge.confidence` is a property derived from it; `unique-name` is low (D-33, D-34).
- Diagrams key nodes by node id, escape labels, enforce the node cap inside the loop and print "cut at N nodes"
  (D-16).
- `analyze_impact` makes one call of `bridge.affected_files(file, depth)` for a file target, and of
  `bridge.affected_files(file, depth, entity)` for a symbol target. It prints the `direct` and `transitive` lists
  that the call returns (D-46, D-27).
- `get_file_structure` lists the file's nodes in line order: type, name, line range and the signature line
  (D-14).
- `get_exports` prints `ctx.bridge.exports(rel_path)`. For Python: the names in `__all__` when it is present,
  else the top-level functions, classes and variables whose names do not start with `_`. For every other language
  the heading is "top-level definitions (export keywords are not in the graph)" (D-14, D-27).
- `get_architecture` prints fields of the daemon's summary, reached through `ctx.overview()`: counts, languages,
  the groups with their file counts, the hubs, the number of cycles and the number of unused symbols. It prints no
  entry-point list and no docstrings, and it walks no directory (D-14, D-40).
- `find_path` prints one line per node (name, type, file and line) and between two nodes the link kind and its
  `via`. It prints no "call site" line (D-14).
- Source lines are read from disk at node line ranges by `snippets.read_snippet(ctx, node)`. It reads a file at
  most once per tool call and keeps nothing between calls. Lines are read only for items printed after the cut,
  from at most `SNIPPET_FILES = 30` distinct files per call (design constant), each at most `MAX_SOURCE_BYTES`,
  with the deadline checked between files. Items past that bound print without lines. Snippets are the only file
  access in the tool layer (D-14, D-10).
- A file that is not in the graph raises `NotFound` with "not indexed" and the reason from `ctx.file_status`
  (D-14).
- `find_cycles` returns the strongly connected components of the file graph that have two or more files. Each
  result is `Cycle(files, example)`: the sorted member files and one shortest example cycle. `find_cycles`,
  `find_dead_code` and the two path functions live in `streamrag/analysis.py`, which keeps the last result of
  `find_cycles` and `find_dead_code` per `graph.generation`. No caller passes a revision (D-35).
- `scope_task` uses keywords only. A file's score is its best entity score plus a damped sum of the rest, with one
  boost per neighbouring file. Embeddings are not used (D-17).
- `session_changes` takes one optional argument `since_revision` and returns the journal entries with a revision
  greater than it, merged per file with added, changed and removed entities. It lists the breaking items of those
  entries with each caller's file and line. The default is `ToolContext.base_revision`. It reads `ctx.journal`
  only (D-18, D-25, D-46).
- When `since_revision` is lower than the journal's `dropped_through`, or the request's `epoch` differs from the
  daemon's, the answer carries a `journal_truncated` notice (D-18, D-26).
- A project with no indexed file answers with error `not_indexed` (D-08).
- When the journal holds entries with breaking items after the request's `seen_revision`, the reply carries one
  `broken_callers` notice: "N callers reference names removed or renamed since revision R: session_changes"
  (D-26).

**State.**

- The tool layer owns no state. Tool modules keep no module-level state (D-11), and the snippet cache is deleted
  (D-14).
- The bridge owns the revision and the epoch. The journal lives in `daemon/journal.py` (D-18).
- The proxy holds one state object with `base_revision`, `seen_revision`, `epoch` and one lock. `base_revision` is
  the `revision` of the first reply the proxy receives, which comes from the background ping at its start. It
  changes only when a reply carries a new `epoch`: the proxy then stores that epoch, sets `base_revision` to 0 and
  sets `seen_revision` to the reply's `revision` (D-44, D-25, D-26).
- Results of cycles and unused code are kept per `graph.generation` in `streamrag/analysis.py` (D-35).

**Limits.**

| Limit | Value | Kind | Decision |
|---|---|---|---|
| `ITEM_LIMIT`, the default of `limit` | 30 | Existing value (`streamrag/mcp_tools/formatting.py:463`) | D-16 |
| Range of `limit` | 1 to 200 | Design constant | D-16 |
| `limit` of `scope_task` | default 10, maximum 50 | Existing values (`streamrag/mcp_tools/overview.py:404`, `streamrag/mcp_tools/overview.py:415`) | D-16 |
| `RESULT_CHAR_LIMIT`, on `result` only | 12,000 | Design constant | D-16 |
| One notice message | 200 characters | Design constant | D-08 |
| Node cap of a diagram | 50 | Existing value (`streamrag/mcp_tools/visualization.py:68-69`) | D-16 |
| `depth` | 1 to 10 | Existing bounds (`streamrag/mcp_tools/analysis.py:97-99`) | D-46 |
| `pattern` argument of `find_symbol` | 200 characters | Design constant | D-15 |
| `SNIPPET_FILES`, files read for snippets in one call | 30 | Design constant | D-14 |
| `MAX_SOURCE_BYTES`, size of one file read for a snippet | 1,000,000 bytes | Existing value of `MAX_FILE_BYTES` (`streamrag/daemon.py:76`) | D-19 |
| Deadline of one call | 60 s, override `STREAMRAG_TOOL_TIMEOUT` | Existing value (`streamrag/mcp_server.py:32`) | D-09 |
| Subprocesses and directory walks in tools | None | Rule | D-10 |

**Where it runs.** Tools run to completion on the daemon's event loop, which stays the single reader and writer
of the live graph, so no lock exists. The one disk access a tool makes is `snippets.read_snippet`, which runs on
the loop, so the lines and the graph belong to one revision (D-10). Tools check `ToolContext.deadline` at the
boundaries of their traversal loops (D-09).

**Order.** From "Order of work" in decisions.md. The old query stack and content search leave in phase 2 (D-12), and `enrich_path_with_call_sites` leaves with
them, so `find_path` prints no "call site" line from phase 2 on.
The protocol, the notices and the proxy are phase 4 (D-06, D-07, D-08, D-09). The tool layer is phase 5 (D-11,
D-15, D-16, D-17, D-14, D-46). The bridge members `exports`, `content_hash` and `affected_files` arrive in phase 8
(D-27); tests that need them are marked as expected failures until then (D-42).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| mcp-tools-A1 | What happens on a daemon error, a timeout or another version? | The proxy returns an `isError` result with the daemon's notices, code and message, or the `timeout` line with "daemon busy", and sends nothing again. `version_mismatch` is the one error after which it runs `ipc.ensure_daemon` and sends the request once more. | D-07 |
| mcp-tools-A2 | What does a tool answer when no daemon runs? | The proxy runs `ipc.ensure_daemon` once, sends the request once, then returns "not_running: StreamRAG daemon is not running; run `streamrag doctor`" with the log path; no tool runs outside the daemon. | D-07 |
| mcp-tools-A3 | Which source do structure, exports and architecture read? | The graph; `streamrag/mcp_tools/native.py` is deleted. | D-14 |
| mcp-tools-A4 | Is the old query stack finished or removed? | Removed with its tests; the MCP tools and `streamrag status --json` are the only query paths. | D-12 |
| mcp-tools-A5 | How are ambiguous symbols and path forms handled? | One resolver in `streamrag/mcp_tools/resolve.py`: the three listing tools act on all matches, every other argument resolves to one target or returns "ambiguous: N candidates", `file:name` selects one symbol, and absolute and `./` paths are converted to project-relative paths. | D-15 |
| mcp-tools-A6 | Does `ask_graph` stay, and what is the tool surface? | `ask_graph` and content search are removed; fifteen tools remain. | D-12 |
| mcp-tools-A7 | What is `session_changes`? | Journal entries after `since_revision`, merged per file, from every change source. The default is `base_revision`, the revision in the first reply the proxy receives. | D-18 |
| mcp-tools-A8 | How are caps, totals, link kinds and confidence shown? | One module `streamrag/mcp_tools/budget.py` counts before it cuts and prints "showing N of M"; ten tools take `limit`; callers and callees are grouped by link kind with `via`, and low-confidence links are marked. | D-16 |
| mcp-tools-A9 | How does `scope_task` rank files? | By keywords only: the best entity score plus a damped sum of the rest, with one boost per neighbouring file. | D-17 |
| mcp-tools-A10 | What is the contract between a tool and its host, and what is allowed to block? | One table `streamrag/mcp_tools/table.py` and one `ToolContext` Protocol implemented in `streamrag/mcp_tools/host.py`; tools start no subprocess and walk no directory tree. | D-11 |

## How to check

From the "Done when" lines of the decisions that touch this module. Greps run from the repository root and pass
when they print nothing, unless the line says what they print. The fake-socket tests of the proxy are in
`tests/test_mcp_proxy.py` (D-42).

Tool table and host (D-11, D-12):

- A test asserts the proxy's tool names equal `ToolHost`'s and equal `[t[0] for t in TOOLS]`, and `len(TOOLS) == 15`.
- A test lists the proxy's tools and asserts no input schema has a property `ctx`, and that the schema of
  `get_callers` has `name` as required and `depth` as optional.
- A proxy test replaces every table function with one that raises; a forwarded call still returns the fake
  daemon's result.
- A proxy test asserts every `call_tool` request holds `deadline_ms`, `epoch`, `seen_revision` and `base_revision`.
- A host test raises each of the four typed errors and one `RuntimeError` from a stub tool and finds the codes
  `not_found`, `ambiguous`, `bad_request`, `timeout` and `tool_error`.
- `grep -rn "_ensure_graph_loaded\|_query_daemon\|Error in \|graph\._\|bridge\._\|dispatch(" streamrag/mcp_tools`
- `grep -rn "register_all_tools\|_Collector\|StreamRAGMCPServer\|_StatusAwareApp\|call_in_daemon\|_ping_daemon" streamrag`
- An unknown tool through a fake daemon returns `isError`.
- `ls` fails for `scripts/query_graph.py`, `scripts/init_graph.py`, `scripts/dump_graph.py`,
  `streamrag/smart_query.py`, `streamrag/formatting.py`, `streamrag/classify.py`, `streamrag/errors.py`,
  `streamrag/mcp_tools/smart.py`, `streamrag/mcp_tools/subprocess_search.py` and `streamrag/agent/`.
- `grep -rn "ask_graph\|query_graph\|execute_query\|tool_search\|native_code_search" streamrag hooks scripts commands skills agents`
- `grep -rn "streamrag.classify\|streamrag.smart_query\|streamrag.formatting\|streamrag.errors\|streamrag.agent" streamrag hooks scripts tests`

No tool outside the daemon (D-07, D-08, D-09):

- `grep -n "load_project_state\|deserialize_graph\|DeltaGraphBridge\|StreamRAGMCPServer\|_StatusAwareApp" streamrag/mcp_server.py`
- `grep -rn "get_graph_snapshot" streamrag`
- Fake-socket tests with a counting fake daemon and a stub starter assert `isError`, the first line and exact
  counts. Socket missing and the start fails: 0 requests, 1 start, `not_running`. Socket missing and the start
  succeeds: 1 start, 1 `call_tool`, a normal result. `tool_error`: 1 request, 0 starts. No reply before the
  deadline: 1 request, `timeout` with "daemon busy". `version_mismatch` from an older daemon: 1 `shutdown`,
  1 start, then 1 `call_tool`. `unknown_tool`: 1 request, 0 starts. In every case a spy on each table function
  records no call inside the proxy.
- A proxy test finds the notices on the first lines, as `[streamrag <code>] <message>`, for an `ok` reply and for
  an error reply. `grep -rn "status_notice\|_last_ping" streamrag`
- A daemon test forces `indexing` and asks for a missing symbol: the `not_found` reply carries the `indexing`
  notice.
- A reply built with every condition forced holds 13 notices, one per code, each message at most 200 characters.
- A daemon test sends `call_tool` with `deadline_ms: 500` to a looping tool and gets error `timeout` within one
  loop check after 500 ms, with `state` named in the message.
- A `call_tool` with no `deadline_ms` gets `bad_request`.

No blocking work in tools (D-10, D-14):

- `grep -rn "subprocess\|os.walk" streamrag/mcp_tools`
- `grep -rln "open(\|os\.stat\|os\.listdir\|os\.scandir" streamrag/mcp_tools` prints only
  `streamrag/mcp_tools/snippets.py`.
- `ls streamrag/mcp_tools/native.py` fails.
- `grep -rn "call site\|_file_cache\|clear_cache\|os.walk\|os.path.isfile" streamrag/mcp_tools`
- A Java file with two methods and a C file with one function appear in `get_file_structure`.
- A Python file with `__all__ = ["a"]` and functions `a` and `b` gives `a` only in `get_exports`; without
  `__all__`, a file with `a` and `_b` gives `a` only.
- A file edited on disk without ingestion gives no snippet and a `stale_snippet` notice.
- A call that prints items from 40 files reads 30 files.
- `get_file_structure` for a 2 MB file answers `not_found` with "not indexed: too_large", and for `x.unknownext`
  with "not indexed: unsupported".
- `get_architecture` on the fixture prints the same counts as `status --json`.

Arguments (D-15):

- Two functions named `run` in `a.py` and `b.py`: `analyze_impact("run")` returns error code `ambiguous`, shown
  by the proxy as "ambiguous: 2 candidates" and the lines `a.py:run` and `b.py:run`.
- `analyze_impact("a.py:run")` answers for that one function.
- `get_callers("run")` shows two groups; when only one has callers the other prints "(none)".
- `find_path("run", "main")` with two `run` returns `ambiguous`, and `find_path("a.py", "main")` returns
  `bad_request`.
- Files `x/util.py` and `y/util.py`: `get_file_deps("util.py")` returns `ambiguous` with both paths.
- A project with a file `setup.py` and a symbol named `setup.py` returns `ambiguous` for
  `analyze_impact("setup.py")` and resolves `./setup.py` to the file.
- `/abs/project/a.py`, `./a.py` and `a.py` resolve to one file.
- `/tmp/proj-secret/x.py` for project `/tmp/proj` is `bad_request`.
- One call in three fresh processes returns identical text.
- `grep -n "(none)\" not in\|\[:10\]\|\[:5\]\|min(matches" streamrag/mcp_tools/analysis.py streamrag/mcp_tools/navigation.py`

One algorithm per tool (D-46):

- `grep -rn "_manual_impact_traversal\|except Exception" streamrag/mcp_tools` matches only
  `streamrag/mcp_tools/host.py`.
- A test stubs `bridge.affected_files` to raise and gets error code `tool_error` from `analyze_impact`.
- Function `f` in `a.py` is called from `b.py`, and `c.py` imports another function of `a.py`:
  `analyze_impact("a.py:f")` lists `b.py` as direct and does not list `c.py` as direct.
- `analyze_impact(target, depth=0)`, `depth=11` and `visualize_deps(target, format="svg")` each return
  `bad_request`.

Answers (D-16, D-17, D-35):

- 80 unused symbols print "showing 30 of 80", and `find_dead_code(limit=50)` prints "showing 50 of 80".
- `get_callers(name, limit=0)` and `limit=201` are `bad_request`.
- A hub with 200 neighbours gives a diagram with exactly the cap and a "cut at" line.
- Files `a/b.py` and `a_b.py` are two nodes in one diagram.
- An `inherits` link appears under `inherits`.
- No `result` on the fixture exceeds 12,000 characters. A tool stubbed to return 20,000 characters gives a
  `result` of at most 12,000 that ends at a line break, with a `truncated` notice.
- `grep -rn "\[:30\]\|\[:50\]\|\[:20\]\|max_files" streamrag/mcp_tools`
- One large file with many weak matches and one small file with one exact match: `scope_task` ranks the small file
  first.
- Three files linked pairwise both ways return one `Cycle` whose `files` has three entries and whose `example` has
  three entries, first equal to last.
- Two calls of `find_cycles` with no graph change between them run the algorithm once, and a call after one
  `add_edge` runs it again.

Session changes and broken callers (D-18, D-25, D-26):

- An edit applied by the watcher appears in `session_changes` for a client with no hook.
- 600 journaled edits leave 500 entries, and a query with `since_revision=0` carries `journal_truncated`; three
  journaled edits and `since_revision=0` carry no such notice.
- A proxy test starts the proxy against a fake daemon whose ping reply has revision 7. After the fake's revision
  moves to 12, a `session_changes` call with no argument arrives as a `call_tool` with `base_revision` equal to 7,
  and no `ping` precedes that `call_tool`.
- A host test calls `session_changes` with `since_revision=3` and with no argument and gets the entries after 3
  and after `base_revision`.
- After `reindex` the epoch differs and the journal is empty; a `call_tool` that carries the old epoch and
  `seen_revision=900` is answered from revision 0 with the new epoch.
- A daemon test deletes a called function through the watcher path; the next `call_tool` for an unrelated tool
  with the earlier `seen_revision` carries `broken_callers` once, and a second call with the first reply's
  `revision` does not.
- A proxy test changes the fake daemon's `epoch`: the next request carries the new `epoch` and `base_revision` 0.

Prompts (D-13):

- `grep -rniE "instead of grep|replace grep|RECOMMENDED|answered in milliseconds" streamrag skills commands agents .claude-plugin`
- `python scripts/write_skill_table.py && git diff --exit-code skills/streamrag-context/SKILL.md` exits 0.
- A test asserts the tool names in `SKILL.md` equal the table keys.
- A test asserts the instructions and every description contain no run of three or more digits and no project path.
