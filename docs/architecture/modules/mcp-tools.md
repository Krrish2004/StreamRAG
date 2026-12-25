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
- Each `register` defines functions inside itself and decorates them with `@mcp.tool()`. There are 16:
  five in `navigation.py:472-510`, four in `analysis.py:269-299`, four in `overview.py:506-536`, and one each in
  `smart.py:341`, `tracking.py:79` and `visualization.py:418`.
- In the MCP server process the first argument is `_StatusAwareApp(mcp, server)` and the second is a
  `StreamRAGMCPServer` (`streamrag/mcp_server.py:296-301`).
- In the daemon the first argument is a `_Collector` that stores each function under `fn.__name__`, and the second is
  the `ToolHost` itself (`streamrag/mcp_tools/host.py:10-20`, `host.py:26-33`). The daemon builds the `ToolHost` on
  the first tool call (`streamrag/daemon.py:726-728`).

**2. A call goes to the daemon first.**

- `_StatusAwareApp` wraps every tool. The wrapper calls `server.call_in_daemon(fn.__name__, kwargs)`
  (`streamrag/mcp_server.py:254-260`).
- `call_in_daemon` pings the daemon, then sends `{"cmd": "call_tool", "tool": ..., "arguments": ...}` with a
  60-second socket timeout and returns `reply.get("result")` (`mcp_server.py:156-163`, `mcp_server.py:32`).
- The ping waits up to 20 seconds while the daemon is indexing, once per daemon instance
  (`mcp_server.py:33`, `mcp_server.py:146-152`).
- The daemon first compares the disk with its index, then dispatches the request (`daemon.py:1796-1797`).
  `handle_call_tool` runs `ToolHost.call`, which is `self._tools[name](**arguments)`
  (`daemon.py:724-736`, `host.py:41-43`). The reply is `{"result": text}`.
- When the comparison with the disk did not finish, the daemon puts one line in front of the text
  (`daemon.py:1798-1800`). The MCP server appends a different line when the last ping said `indexing`, `too_broad` or
  `skipped_by_cap` (`mcp_server.py:165-177`, `mcp_server.py:263-264`).

**3. When the daemon gives nothing, the same function runs in the MCP server process.**

- `_query_daemon` returns `None` for a missing socket, a refused connection, a timeout and unreadable JSON alike
  (`mcp_server.py:78-79`, `mcp_server.py:108-115`).
- An error reply `{"error": ...}` has no `result` key, so `call_in_daemon` also returns `None` for it
  (`mcp_server.py:163`, `daemon.py:1781-1783`).
- On `None` the wrapper calls the tool function itself (`mcp_server.py:261-262`).
- That local run takes its graph from `_ensure_graph_loaded`: a full snapshot fetched from the daemon
  (`mcp_server.py:191-197`), else the saved state file (`mcp_server.py:204-218`), else a new empty bridge
  (`mcp_server.py:119-130`, `mcp_server.py:221`).

**4. A tool reaches the graph through three names on its host.**

- `project_path`, `_ensure_graph_loaded()` and `_query_daemon(request, timeout)`. `ToolHost` supplies them at
  `host.py:30-39`; `StreamRAGMCPServer` supplies them at `mcp_server.py:49`, `mcp_server.py:69-117` and
  `mcp_server.py:179-221`.
- `session_changes` also reads an optional `_session_changes` attribute (`tracking.py:36`).
- No interface is declared. The type hints name `StreamRAGMCPServer` (`navigation.py:43`, `tracking.py:18`).

**5. Names and paths are resolved in `navigation.py`.**

- A symbol: exact name, then every node whose name ends in `.name`, then the name used as a regular expression,
  then a filter on the raw node type (`navigation.py:61-77`).
- A file: exact key in the graph's file index, then a suffix match; with several matches the shortest path wins
  (`navigation.py:98-120`).

**6. What each tool does.**

| Tool | Behaviour today | Evidence |
|---|---|---|
| `find_symbol` | Resolves the name; lists definitions with a source snippet and replaces imports by a count line; lists imports only when no definition matches | `navigation.py:173`, `navigation.py:187-210` |
| `get_callers` | Depth limited to 1..10; follows every incoming link kind; adds a source snippet; hides entries without callers when another entry has some | `navigation.py:267-269`, `navigation.py:305-326` |
| `get_callees` | Same shape for outgoing links | `navigation.py:338-366` |
| `get_file_deps`, `get_file_rdeps` | Resolve the file, then list other files reached over links | `navigation.py:374-380`, `navigation.py:405-408` |
| `analyze_impact` | Tries the target as a file, then as a symbol, and takes the first matching node | `analysis.py:101-103`, `analysis.py:122-127` |
| `find_path` | File path first; else a path between the first 10 by 10 candidate nodes, with a "call site" line found by `rg` or `grep` | `analysis.py:162-166`, `analysis.py:187-192`, `analysis.py:204-209`, `native.py:455` |
| `find_dead_code`, `find_cycles` | Call the graph and keep the first 50 and the first 20 results | `analysis.py:238-241`, `analysis.py:255-258` |
| `get_file_structure`, `get_exports` | When the file exists on disk, list it with regular expressions; the graph listing runs only otherwise | `overview.py:255-278`, `overview.py:313-320` |
| `get_architecture` | Counts from the graph, then a walk of the whole project tree | `overview.py:345-360`, `native.py:346` |
| `scope_task` | Scores every node against keywords, sums per file, boosts neighbours of the top five files | `overview.py:435-477` |
| `ask_graph` | Matches the sentence against patterns and dispatches; else runs a content search on up to three terms | `smart.py:72-83`, `smart.py:221-222` |
| `session_changes` | Asks the daemon for `get_session_changes`, else reads the local attribute | `tracking.py:32-36` |
| `visualize_deps` | Breadth-first walk from a file or the first matching node, drawn as Mermaid or DOT | `visualization.py:67-72`, `visualization.py:391-407` |

**7. Output is plain text.**

- Lists are cut at 30 items with "... and N more" (`streamrag/mcp_tools/formatting.py:461-474`).
- Each registered function catches every exception and returns the string `"Error in <tool>: ..."`
  (`navigation.py:477-478`, `analysis.py:274-275`).

**8. Code beside the tools that the tools do not need.**

- `tool_search` is not registered as a tool. Only `ask_graph` calls it (`navigation.py:213`, `smart.py:147-148`,
  `smart.py:222`).
- `smart_query.py` is used by the tools for `parse_query` and `_extract_code_tokens` only (`smart.py:73`,
  `smart.py:187`). Its `execute_query` is imported by `scripts/query_graph.py:716`.
- `streamrag/formatting.py` is imported by `scripts/query_graph.py:111` and five more lines of that script.
- `streamrag/classify.py` is imported by `daemon.py:1165`, `daemon.py:1189`, `daemon.py:1307` and by two hook
  scripts (`hooks/scripts/pre_explore_redirect.py:30`, `hooks/scripts/pre_user_prompt.py:36`). `hooks/hooks.json:4-26`
  registers neither script.
- The daemon imports `scripts/query_graph.py` in `_execute_command` (`daemon.py:1460-1473`). Its three callers are
  the handlers that import `classify.py` (`daemon.py:1174`, `daemon.py:1196`, `daemon.py:1313`), so the same two
  unregistered hook scripts are the only way in.
- `streamrag/errors.py` is imported by `tests/test_errors.py:3` and by nothing else.

## Contracts

What other modules rely on today.

| Contract | Who relies on it | Evidence |
|---|---|---|
| `register_all_tools(app, server)`; `app.tool()` returns a decorator | MCP server, `ToolHost` | `mcp_tools/__init__.py:20`, `mcp_server.py:301`, `host.py:32` |
| A tool's public name is the Python function's name | MCP server, daemon, dashboard | `host.py:18`, `mcp_server.py:260` |
| `ToolHost(daemon)` needs `daemon.project_path`, `daemon._ensure_bridge()` and `daemon.dispatch(request)` | Daemon | `host.py:30`, `host.py:36`, `host.py:39` |
| `ToolHost.call(name, arguments)` returns text and raises `KeyError` for an unknown name | Daemon | `host.py:41-43`, `daemon.py:731` |
| Wire command `call_tool` with `tool`, `arguments` and optional `source`; reply `{"result": text}` or `{"error": text}` | MCP server, dashboard | `mcp_server.py:160-163`, `daemon.py:724-736`, `daemon.py:1781-1783`, `tui/app.py:107-110` |
| Daemon command `get_session_changes` returns `{"changes": [{file, ops, type}]}` | `session_changes` | `daemon.py:855-859`, `daemon.py:1456-1458`, `tracking.py:32-34` |
| A registered tool returns a string and does not raise | MCP server | `navigation.py:475-478` |
| Tool names appear in prompts | `commands/streamrag-ask.md:6`, `commands/streamrag-context.md:6`, `agents/graph-analyzer.md:13`, `skills/streamrag-context/SKILL.md:14-24` | same lines |
| Graph methods `get_nodes_by_name`, `query_regex`, `get_incoming_edges`, `get_outgoing_edges`, `get_node`, `get_nodes_by_file`, `get_all_nodes`, `find_path`, `find_path_with_edges`, `find_file_path`, `find_dead_code`, `find_cycles`, `edge_count` | Tools | `navigation.py:62`, `navigation.py:72`, `navigation.py:305-306`, `overview.py:268`, `overview.py:347`, `overview.py:351`, `analysis.py:166`, `analysis.py:189`, `analysis.py:217`, `analysis.py:238`, `analysis.py:255` |
| Private graph fields `_nodes`, `_nodes_by_file`, `_nodes_by_name` | Tools | `navigation.py:67`, `navigation.py:99`, `overview.py:352`, `smart.py:288`, `smart.py:292` |
| Bridge method `get_affected_files_structured(file, entity, max_depth)` | `analyze_impact` | `analysis.py:107-109`, `bridge/_original.py:2154-2157` |
| A node's `file_path` is relative to the project | `read_snippet` | `snippets.py:39` |
| `parse_query(text)` returns `(command, args)` or `None` | `ask_graph`, `classify.py` | `smart_query.py:151-155`, `smart.py:73-74`, `classify.py:11` |
| Output text of one tool is parsed by another | `ask_graph`, `get_callers`, `get_callees`, `tool_search` | `smart.py:223`, `smart.py:242-249`, `navigation.py:229`, `navigation.py:322`, `navigation.py:362` |

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| The daemon cannot be reached | The tool runs in the MCP server process on the saved state file or on an empty graph. No line says so (`mcp_server.py:261-262`, `mcp_server.py:204-221`) | The proxy starts the daemon once inside the call's deadline, retries once, then returns the MCP error "StreamRAG daemon is not running; run `streamrag doctor`" with the log path. No tool runs in the proxy (D-07) |
| The daemon replies with an error (unknown tool, wrong argument name) | The error text is dropped and the tool runs locally (`mcp_server.py:163`, `host.py:43`, `daemon.py:1781-1783`) | An MCP `isError` result with the daemon's code and message. For `unknown_tool` the version rule of D-06 is applied first (D-07) |
| The call takes longer than 60 s | The socket times out, `None` comes back, and the same tool starts again locally (`mcp_server.py:108-115`, `mcp_server.py:261-262`) | An MCP `isError` result that names the deadline and the last known state. The call is not sent again (D-07, D-09) |
| A tool function raises | The agent gets the ordinary text "Error in <tool>: ..." and the daemon records a successful query (`navigation.py:477-478`, `daemon.py:732-735`) | The tool raises a typed error and the host turns it into `{ok: false, error}` (D-11) |
| A tool is still working when time runs out | It runs to its end on the event loop (`daemon.py:1797`) | Tools check the deadline at the boundaries of their traversal loops and stop; the daemon replies `timeout` with state and progress (D-09) |
| The first index is still running | The MCP server waits up to 20 s, then appends a line after the answer (`mcp_server.py:146-152`, `mcp_server.py:168-170`) | No wait. The tool answers from the partial graph with the `indexing` notice on the first lines (D-09, D-08) |
| No file is indexed | "Symbol 'x' not found in graph" or "dead code (0): none found" (`navigation.py:176`, `mcp_tools/formatting.py:364`) | Error `not_indexed`, never "not found" (D-08) |
| A symbol name matches several definitions, for a tool that needs one | The first node of the list is used (`analysis.py:127`, `visualization.py:396`) | "ambiguous: N candidates" with file and line; the tool acts on nothing (D-15) |
| A file argument matches several files | The shortest path wins (`navigation.py:118-120`) | One resolver: exact key, then suffix, after conversion to a project-relative path (D-15) |
| A path points outside the project | `get_file_structure` and `get_exports` test with `startswith`, which accepts a sibling folder whose name begins with the project's name (`overview.py:258`, `overview.py:316`) | `os.path.commonpath` check; outside the project is `bad_request` (D-15) |
| `rg` or `grep` times out | An empty list, the same as no match (`subprocess_search.py:139-140`, `subprocess_search.py:170-171`) | Content search is removed (D-12) |
| A file changed on disk after it was indexed | `read_snippet` prints whatever is now at the stored line numbers (`snippets.py:39-51`) | The file's hash is compared with the indexed hash; on a difference the line is left out with a notice (D-14) |
| A list is longer than the limit | `find_dead_code` keeps 50, prints "dead code (50)" and shows 30; the real total is lost (`analysis.py:239-241`, `mcp_tools/formatting.py:365-367`) | Every list is counted before it is cut and prints "showing N of M" (D-16) |
| An answer is very long | No overall limit exists (`navigation.py:326`) | `RESULT_CHAR_LIMIT = 12,000` (design constant), enforced once in the host, with a `truncated` notice (D-16) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| An answer from a saved or empty graph looks like an answer from the live graph | `mcp_server.py:204-221`, `mcp_server.py:261-264`; `status_notice` knows only three conditions, `mcp_server.py:165-177` | High | D-07 |
| A daemon error or a timeout is treated as "no daemon" and the work is done a second time | `mcp_server.py:163`, `mcp_server.py:108-115`, `mcp_server.py:261-262`, `mcp_server.py:191` | High | D-07, D-06 |
| A search pattern is passed to `rg` and `grep` with no `-e` and no `--`, so a pattern that starts with `-` is read as an option | `subprocess_search.py:132`, `subprocess_search.py:163`, `subprocess_search.py:221`; reached from `ask_graph` at `smart.py:147-148` | Medium | D-12 |
| `ask_graph` matches patterns anywhere in the sentence, so "cycle" inside a longer question selects `find_cycles`; its `file` branch has no pattern that leads to it | `smart_query.py:66`, `smart_query.py:161`, `smart.py:141-142` | Medium | D-12 |
| Three tools read files with regular expressions and ignore the parsed nodes. Java lists only classes, interfaces and enums; C and C++ have no pattern | `overview.py:255-278`, `overview.py:313-320`, `overview.py:358-360`, `native.py:104-120` | Medium | D-14 |
| Python exports are top-level `class` and `def` lines without a leading underscore; `__all__` is not read | `native.py:224-235` | Medium | D-14 |
| The description of `get_file_structure` promises relationships and that of `get_architecture` promises hot spots; the output has one line of link counts | `overview.py:508`, `overview.py:516`, `overview.py:276` | Medium | D-14, D-13 |
| Tools block the daemon's event loop with subprocesses (5 s timeout each) and a walk of the project tree | `daemon.py:1797`, `subprocess_search.py:104`, `subprocess_search.py:135`, `subprocess_search.py:212`, `native.py:346`, `native.py:455` | Medium | D-10, D-12, D-14 |
| A tool that needs one target takes the first node of a list built from a set, so the target differs between runs | `analysis.py:127`, `visualization.py:396`, `graph.py:214-215` | Medium | D-15, D-34 |
| A name that matches nothing is tried as a regular expression without the caller asking | `navigation.py:69-74` | Medium | D-15 |
| An absolute path or a `./` path never matches a stored relative path | `navigation.py:99`, `navigation.py:104-113` | Medium | D-15 |
| The `type` filter compares raw node types while the output prints abbreviations | `navigation.py:77`, `mcp_tools/formatting.py:16-30` | Low | D-15 |
| The containment test accepts a path outside the project | `overview.py:258`, `overview.py:316` | Medium | D-15 |
| Lists are cut before they are counted | `analysis.py:239-241`, `analysis.py:256-257`, `mcp_tools/formatting.py:365-367` | Medium | D-16 |
| The diagram's 50-node cap is tested only before a node is taken from the queue, so one node with many neighbours passes it; the output does not say the diagram was cut | `visualization.py:67-70`, `visualization.py:138-141`, `visualization.py:406-407` | Medium | D-16 |
| Diagram ids replace every non-alphanumeric character with `_`, so `a/b.py` and `a_b.py` share one id | `visualization.py:22-28` | Medium | D-16 |
| `get_callers` prints every incoming link as a caller; the link kind is collected and then dropped; no tool prints confidence (the word does not occur in `streamrag/mcp_tools/`) | `navigation.py:309`, `mcp_tools/formatting.py:48-58`, `mcp_tools/formatting.py:86-99` | Medium | D-16, D-33 |
| `scope_task` sums scores over all nodes of a file and adds the neighbour boost once per link; the set meant to stop this is never updated | `overview.py:438`, `overview.py:454`, `overview.py:461-477` | Medium | D-17 |
| `session_changes` lists only edits that arrived through the Claude Code hook; the type is `added` or `modified`, never `deleted`; the list has no bound | `daemon.py:808`, `daemon.py:854-859`, `tracking.py:27` | Medium | D-18 |
| `StreamRAGMCPServer._session_changes` has no writer in `mcp_server.py` | `mcp_server.py:51`, `tracking.py:36` | Low | D-07, D-18 |
| Two unrelated classes implement an interface nobody wrote down; tools read private graph fields | `host.py:35-39`, `mcp_server.py:69`, `mcp_server.py:179`, `navigation.py:67`, `smart.py:288` | Medium | D-11, D-34 |
| Tool errors are ordinary strings; no `isError` exists in `streamrag/` | `navigation.py:477-478`, `daemon.py:732-736` | Medium | D-11, D-07 |
| Notices come from two processes in two positions | `daemon.py:1798-1800`, `mcp_server.py:263-264` | Medium | D-08 |
| Symbol lookup is written twice in the tool layer | `navigation.py:61-74`, `smart.py:285-293` | Low | D-15, D-12 |
| An older query stack is shipped and tested although no shipped command reaches it | `scripts/query_graph.py:716`, `smart_query.py:135-148`, `daemon.py:1460-1473`, `tests/test_errors.py:3`, `classify.py:10-13` | Medium | D-12, D-22 |
| The "call site" in `find_path` is the first match of the short name anywhere in the caller's file, for every link kind | `native.py:454-460` | Low | D-14 |
| Descriptions say "Use instead of Grep" and "RECOMMENDED" against the project's own measurement | `navigation.py:474`, `overview.py:532`, `mcp_server.py:291`, `README.md:110` | Medium | D-13 |
| Docstrings give wrong counts: "Three tools" in a module that registers four; the comment in `__init__.py` leaves out `get_exports` | `overview.py:3`, `overview.py:504`, `mcp_tools/__init__.py:43` | Low | D-43 |
| No test names `ToolHost`, `_StatusAwareApp`, `call_in_daemon` or `status_notice`; only `tests/test_end_to_end.py:52` goes through a real session | `tests/test_end_to_end.py:52` | Medium | D-11, D-42 |

## Target design

Nothing in this section is built.

**Files.** "New" marks a file that does not exist today.

| File | Role | Decision |
|---|---|---|
| `streamrag/mcp_tools/table.py` (new) | `TOOLS = [(name, function, description)]`, 15 entries. The only tool list | D-11 |
| `streamrag/mcp_tools/host.py` (rewritten) | `ToolHost` dispatches by table key. The one implementation of `ToolContext`. Enforces the character limit. Turns an exception into `{ok: false, error}` | D-11, D-16 |
| `streamrag/mcp_tools/errors.py` (new) | `NotFound`, `Ambiguous`, `BadArguments`, `ToolTimeout` | D-11 |
| `streamrag/mcp_tools/resolve.py` (new) | The one resolver for symbol and file arguments | D-15 |
| `streamrag/mcp_tools/budget.py` (new) | Counting, cutting, "showing N of M", and every depth and limit constant | D-16 |
| `streamrag/mcp_tools/snippets.py` (changed) | `read_snippet`, with a check of the file's hash against the indexed hash | D-14 |

**Deleted.**

| What | Decision |
|---|---|
| `streamrag/mcp_tools/native.py` | D-14 |
| `streamrag/mcp_tools/subprocess_search.py`, `tool_search`, the ripgrep fallback | D-12 |
| `streamrag/mcp_tools/smart.py` and the tool `ask_graph` | D-12 |
| `streamrag/smart_query.py`, `streamrag/formatting.py`, `streamrag/classify.py`, `streamrag/errors.py`, `streamrag/agent/`, `scripts/query_graph.py`, `scripts/init_graph.py`, `scripts/dump_graph.py`, with their tests | D-12 |
| The six `register()` closures, the names `_ensure_graph_loaded` and `_query_daemon`, every "Error in X" string | D-11 |
| The local run in `_StatusAwareApp` and the daemon command `get_graph_snapshot` | D-07 |
| The daemon commands `get_session_changes`, `classify_query`, `classify_user_prompt` | D-22 |
| `status_notice` and `_last_ping` | D-07, D-08 |

**Public surface.**

- Fifteen tools: `find_symbol`, `get_callers`, `get_callees`, `get_file_deps`, `get_file_rdeps`, `analyze_impact`,
  `find_path`, `find_dead_code`, `find_cycles`, `get_file_structure`, `get_exports`, `get_architecture`,
  `scope_task`, `session_changes`, `visualize_deps` (D-12).
- A tool's name is its table key, never `fn.__name__` (D-11).
- The proxy registers each table entry with FastMCP as a forwarding stub; the function signature supplies the
  schema. The daemon's `ToolHost` dispatches by the same key (D-11).
- A tool function takes a `ToolContext`, a Protocol with public members only: `project_path`, `graph`, `bridge`,
  `journal`, `base_revision`, `deadline`, `overview()` (D-11).
- Tools use only public graph methods (D-11). Nothing outside `graph.py` touches an underscore attribute of the
  graph (D-34).
- A tool is never run outside the daemon (D-07).
- The reply to `call_tool` is `{ok: true, result, notices, revision}` or `{ok: false, error: {code, message}}`
  (D-06). The daemon writes every notice; the proxy prints them first, one line each, and adds none (D-08).
- Descriptions contain nothing live: no counts, timestamps, versions or project paths. "instead of grep",
  "Use instead of Grep" and "RECOMMENDED" are removed. The tool table in `SKILL.md` is generated from
  `mcp_tools/table.py` (D-13).

**Arguments.**

- Symbols: exact name, then dotted suffix. No implicit regular-expression step. `find_symbol` takes an explicit
  `pattern` argument of at most 200 characters; a bad pattern is `bad_request` (D-15).
- Files: absolute and `./` forms are converted to project-relative POSIX after `realpath`; containment is checked
  with `os.path.commonpath`; a path outside the project is `bad_request`; then exact key, then suffix (D-15).
- `find_symbol`, `get_callers` and `get_callees` act on all matches, grouped by definition with file and line
  (D-15).
- `analyze_impact`, `find_path`, `visualize_deps` and `get_file_structure` return "ambiguous: N candidates" with
  file and line and act on nothing (D-15).
- Type filters accept raw and abbreviated names (D-15). Candidate order is fixed (D-34).

**Answers.**

- Every list is counted before it is cut and prints "showing N of M". Listing tools take a `limit` argument (D-16).
- `get_callers` and `get_callees` group by link kind: `calls`, `imports`, `inherits`, `uses_type`,
  `decorated_by`. They print a link's `via` when it is not `import`. Links with low confidence are shown and
  marked. Every item carries file and line (D-16). `via` is the rule that created the link, and confidence is
  derived from it (D-33).
- Diagrams key nodes by node id, escape labels, enforce the node cap inside the loop and print "cut at N nodes"
  (D-16).
- `get_file_structure` and `get_exports` read the file's nodes; for Python, `__all__` when present. Signature
  lines are read from disk at node line ranges through `read_snippet`. A file on disk that is not in the graph
  answers "not indexed" with the reason: unsupported, over 1 MB, over the cap, or never parsed (D-14).
- `get_architecture` is built from the daemon's cached summary (D-14), which lives in the new file
  `streamrag/overview.py` (D-40) and is reached through `ToolContext.overview()` (D-11).
- `find_cycles` returns the strongly connected components of the file graph, each with its member files and one
  shortest example cycle. `find_cycles`, `find_dead_code` and the path functions live in the new file
  `streamrag/analysis.py`, and their results are memoised by revision (D-35).
- `scope_task` uses keywords only. A file's score is its best entity score plus a damped sum of the rest, with one
  boost per neighbouring file. Embeddings are not used (D-17).
- `session_changes` returns journal entries after a revision, merged per file with added, changed and removed
  entities. The default revision is `base_revision`, the one the proxy saw at its first successful ping. When that
  revision is older than the oldest journal entry, the answer carries a `journal_truncated` notice (D-18).
- A project with no indexed file answers with error `not_indexed` (D-08).
- When the journal holds breaking entries after the proxy's `seen_revision`, a tool reply carries one
  `broken_callers` notice (D-26).

**State.**

- The tool layer owns no state. The graph, the journal and the revision belong to the daemon (D-18). The proxy
  holds `base_revision` and `seen_revision` (D-25, D-26).
- Results of cycles and unused code are memoised by revision in the new file `streamrag/analysis.py` (D-35).

**Limits.**

| Limit | Value | Kind | Decision |
|---|---|---|---|
| `ITEM_LIMIT` | 30 | Existing value (`mcp_tools/formatting.py:463`) | D-16 |
| `RESULT_CHAR_LIMIT` | 12,000 | Design constant | D-16 |
| `pattern` argument of `find_symbol` | 200 characters | Design constant | D-15 |
| Deadline of one call | 60 s, override `STREAMRAG_TOOL_TIMEOUT` | Existing value (`mcp_server.py:32`) | D-09 |
| Subprocesses and directory walks in tools | None | Rule | D-10 |

**Where it runs.** Tools run on the daemon's event loop, which stays the single reader and writer of the graph, so
no lock exists (D-10). Tools check the deadline at the boundaries of their traversal loops (D-09).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| mcp-tools-A1 | What happens on a daemon error, a timeout or another version? | The proxy returns an MCP `isError` result with the daemon's code and message, or one that names the deadline, and never runs the tool again; `unknown_tool` applies the version rule first. | D-07 |
| mcp-tools-A2 | What does a tool answer when no daemon runs? | The proxy starts the daemon once, retries once, then returns the error "StreamRAG daemon is not running; run `streamrag doctor`"; no tool runs outside the daemon. | D-07 |
| mcp-tools-A3 | Which source do structure, exports and architecture read? | The graph; `mcp_tools/native.py` is deleted. | D-14 |
| mcp-tools-A4 | Is the old query stack finished or removed? | Removed with its tests; the MCP tools and `streamrag status --json` are the only query paths. | D-12 |
| mcp-tools-A5 | How are ambiguous symbols and path forms handled? | One resolver in `mcp_tools/resolve.py`: listing tools act on all matches, single-target tools return "ambiguous: N candidates", and absolute and `./` paths are converted to project-relative paths. | D-15 |
| mcp-tools-A6 | Does `ask_graph` stay, and what is the tool surface? | `ask_graph` and content search are removed; fifteen tools remain. | D-12 |
| mcp-tools-A7 | What is `session_changes`? | Journal entries since the revision the proxy saw at its first successful ping, merged per file, from every change source. | D-18 |
| mcp-tools-A8 | How are caps, totals, link kinds and confidence shown? | One module `mcp_tools/budget.py` counts before it cuts and prints "showing N of M"; callers and callees are grouped by link kind with `via`, and low-confidence links are marked. | D-16 |
| mcp-tools-A9 | How does `scope_task` rank files? | By keywords only: the best entity score plus a damped sum of the rest, with one boost per neighbouring file. | D-17 |
| mcp-tools-A10 | What is the contract between a tool and its host, and what is allowed to block? | One table `mcp_tools/table.py` and one `ToolContext` Protocol implemented in `host.py`; tools start no subprocess and walk no directory tree. | D-11 |

## How to check

From the "Done when" lines of the decisions that touch this module. Greps run from the repository root and pass
when they print nothing.

Tool table and host (D-11, D-12):

- A test asserts the proxy's tool names equal `ToolHost`'s and equal `[t[0] for t in TOOLS]`, and `len(TOOLS) == 15`.
- `grep -rn "_ensure_graph_loaded\|_query_daemon\|Error in \|graph\._\|bridge\._" streamrag/mcp_tools`
- An unknown tool through a fake daemon returns `isError`.
- `ls` fails for `scripts/query_graph.py`, `scripts/init_graph.py`, `scripts/dump_graph.py`,
  `streamrag/smart_query.py`, `streamrag/formatting.py`, `streamrag/classify.py`, `streamrag/errors.py`,
  `streamrag/mcp_tools/smart.py`, `streamrag/mcp_tools/subprocess_search.py` and `streamrag/agent/`.
- `grep -rn "ask_graph\|query_graph\|execute_query" streamrag hooks commands skills agents`

No tool outside the daemon (D-07, D-08, D-09):

- `grep -rn "load_project_state\|deserialize_graph\|DeltaGraphBridge" streamrag/mcp_server.py`
- `grep -rn "get_graph_snapshot" streamrag`
- Fake-socket tests for socket missing, refused, `{ok:false}`, no reply before the deadline and unknown tool assert
  `isError`, the documented text, that no second request was sent and that no tool function ran in the proxy.
- A proxy test finds the notices on the first lines. `grep -rn "status_notice\|_last_ping" streamrag`
- A daemon test with a looping tool ends within one check after the deadline.

No blocking work in tools (D-10, D-14):

- `grep -rn "subprocess\|os.walk" streamrag/mcp_tools`
- `ls streamrag/mcp_tools/native.py` fails.
- A Java file with two methods and a C file with one function appear in `get_file_structure`.
- A file edited on disk without ingestion gives no snippet and a notice.

Arguments (D-15):

- Two functions named `run` in two files: `analyze_impact("run")` returns "ambiguous: 2 candidates" and
  `get_callers("run")` shows two groups.
- `/abs/project/a.py`, `./a.py` and `a.py` resolve to one file.
- `/tmp/proj-secret/x.py` for project `/tmp/proj` is `bad_request`.
- One call in three fresh processes returns identical text.

Answers (D-16, D-17, D-35):

- 80 unused symbols print "showing 30 of 80".
- A hub with 200 neighbours gives a diagram with exactly the cap and a "cut at" line.
- An `inherits` link appears under `inherits`.
- No rendered answer on the fixture exceeds the character limit.
- One large file with many weak matches and one small file with one exact match: `scope_task` ranks the small file
  first.
- Three files linked pairwise both ways: `find_cycles` returns one component of three files.

Session changes and broken callers (D-18, D-25, D-26):

- An edit applied by the watcher appears in `session_changes` for a client with no hook.
- 600 edits leave 500 journal entries, and a query from revision 0 carries `journal_truncated`.
- A proxy test asserts `session_changes` is sent with the `base_revision` captured at the first ping.
- A daemon test deletes a called function through the watcher path; the next `call_tool` for an unrelated tool
  carries `broken_callers` once and a second call does not.

Prompts (D-13):

- `grep -rniE "instead of grep|RECOMMENDED|in milliseconds" streamrag skills commands agents .claude-plugin`
- A test asserts the tool names in `SKILL.md` equal the table keys.
- A test asserts the instructions and every description contain no run of three or more digits and no project path.
