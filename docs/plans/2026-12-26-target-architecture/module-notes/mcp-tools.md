# Module notes: MCP tools (id mcp-tools)

Read-only review of StreamRAG 3.0.0. Paths are relative to <repo>.
Every claim below was read in the cited file. Things I did not verify are marked "not verified".

## 1. How it works today

### Registration and the two hosts
- `streamrag/mcp_tools/__init__.py:20-65` `register_all_tools(mcp, server)` calls `register()` in navigation,
  analysis, overview, smart, tracking, visualization. Each `register` defines closures decorated with `@mcp.tool()`.
- 16 tools: find_symbol, get_callers, get_callees, get_file_deps, get_file_rdeps (navigation.py:472-510);
  analyze_impact, find_path, find_dead_code, find_cycles (analysis.py:269-299); get_file_structure,
  get_architecture, get_exports, scope_task (overview.py:506-536); ask_graph (smart.py:341); session_changes
  (tracking.py:79); visualize_deps (visualization.py:418).
- The same closures are registered twice:
  - In the MCP process: `mcp_server.py:296-301` passes `_StatusAwareApp(mcp, server)`. Its `tool()` (254-267) wraps each
    function: first `server.call_in_daemon(fn.__name__, kwargs)` (260); if that returns None, run `fn` locally (262);
    then append `server.status_notice()` (263-264).
  - In the daemon: `mcp_tools/host.py:23-43` `ToolHost(daemon)` registers onto `_Collector` (10-20), which stores
    functions by `fn.__name__`. `ToolHost.call(name, arguments)` = `self._tools[name](**arguments)` (41-43), KeyError on
    an unknown name. Created lazily in `daemon.py:724-728`.
- Wire: `{"cmd":"call_tool","tool":..,"arguments":{..}}` -> `{"result": str}` (mcp_server.py:160-163, daemon.py:724-736).
  Optional `"source":"dashboard"` keeps the call out of the activity feed (daemon.py:732). The dashboard calls
  `get_callers` this way (tui/app.py:107-109).
- Before `call_tool` the daemon catches up with disk and may prefix "[StreamRAG is still reading N changed files...]"
  (daemon.py:1796-1800). The MCP side appends a different notice for indexing / too_broad / skipped_by_cap
  (mcp_server.py:165-177), built from `_last_ping`.
- Every tool call costs one ping plus one call_tool connection (mcp_server.py:156-163), and waits up to
  INDEX_WAIT_SECONDS=20 once per daemon instance while indexing (33, 146-152). TOOL_TIMEOUT_SECONDS=60 (32).

### The "server" duck type the tools need
- `project_path` (str), `_ensure_graph_loaded()` -> bridge with `.graph`, `_query_daemon(request, timeout)`;
  tracking also reads optional `_session_changes` (tracking.py:32-36).
- StreamRAGMCPServer implements them at mcp_server.py:49, 179-221, 69-117. ToolHost at host.py:30, 35-39.
- Type hints everywhere say `StreamRAGMCPServer` though the production object is `ToolHost`. No Protocol is declared.

### Local fallback (daemon unreachable)
- `_ensure_graph_loaded` (mcp_server.py:179-221): ping; if alive, fetch `get_graph_snapshot` when (instance, revision)
  changed (187-199); otherwise load `graph_<hash>.json` via `load_project_state`, cached by (mtime_ns, size) (204-218);
  if nothing exists, return an empty `DeltaGraphBridge` (208, 221).
- `status_notice()` returns "" when `_last_ping` is `{}` (165-177), so fallback answers carry no notice.

### Tool families
- navigation.py
  - `_resolve_nodes` (42-79): exact `get_nodes_by_name` -> suffix `.name` scan over `graph._nodes.values()` (67) ->
    `graph.query_regex(name)` (72; `re.compile(..).search(n.name)` graph.py:275-287) -> optional raw type filter (77).
  - `_resolve_file` (82-122): exact key in `graph._nodes_by_file` (99) -> suffix match -> shortest wins when several (120).
  - find_symbol (162-210): dedupe, definitions before imports, 4-line snippet per definition, truncate 30.
  - tool_search (213-248): ripgrep content search first, graph name regex as fallback. NOT registered as a tool;
    reachable only through ask_graph (smart.py:147-148, 222).
  - get_callers (251-326): depth clamp 1..10, BFS over ALL incoming edge types, snippet of target; drops "<- (none)"
    entries by substring test (322). get_callees (329-366) similar.
  - get_file_deps / get_file_rdeps (369-461): set of other files reached via any edge; cap 30.
- analysis.py
  - analyze_impact (82-144): file first, else entity `nodes[0]` (127); `bridge.get_affected_files_structured`
    (bridge/_original.py:2154-2172), on any exception falls back to file-level `_manual_impact_traversal` (38-74, 112-117, 137-142).
  - find_path (147-224): file path via `graph.find_file_path`, else entity path over first 10x10 candidates (187-192),
    then `enrich_path_with_call_sites` (204-209); reverse check 5x5 (215-222).
  - find_dead_code (227-241) cap 50; find_cycles (244-258) cap 20, defaults of graph.find_cycles (graph.py:697-701).
- overview.py
  - get_file_structure (239-296): if the file exists on disk, `native_file_structure` regex listing + one line of
    total edge counts (255-278). Graph listing `fmt_file_entities` only when the file is not on disk (280-296).
  - get_exports (299-331): `native_file_exports` when the file exists (313-320); graph fallback otherwise.
  - get_architecture (334-398): graph stats then `native_architecture` (358-360). Graph-only branch (362-398) needs
    empty project_path, which never happens (mcp_server.py:49 abspath; host.py:30).
  - scope_task (401-495): keywords (97-135), `_score_entity` per node (184-231), sum per file (435-442), boost
    neighbours of the top 5 files (449-477), top N (max 50).
- smart.py: ask_graph -> `smart_query.parse_query` (72-77) -> `_dispatch` (86-173) -> else `_keyword_fallback` (176-273),
  which runs tool_search on up to 3 terms and re-parses its text output (238-249), adds `_entity_context` (276-330),
  then scope_task, then help text.
- tracking.py: session_changes reads daemon `get_session_changes` (32-34) else local attribute (36).
- visualization.py: BFS file or entity graph (42-178), Mermaid (181-264) or DOT (267-344), stats line.
- native.py: regex definition patterns per language (92-120), exports (183-262), tree scan (333-367), README first
  line (316-330), call-site enrichment (422-462).
- subprocess_search.py: rg discovery (21-63), `grep_content` (98-109), rg / grep runners (112-173), `grep_in_file` (206-245).
- snippets.py: `read_snippet` (23-51) with a 50-file line cache keyed by (mtime_ns, size) (16-17, 54-73).
- mcp_tools/formatting.py: plain-text formatters, `truncate_results` default 30 (461-474), `_DEFINITION_TYPES` (33-37).

### Files in the module list that are not on the MCP path
- `streamrag/smart_query.py`: only `parse_query` (151-187) and `_extract_code_tokens` (190-241) are used by MCP
  (smart.py:73, 187). `execute_query`, `_graph_search_fallback`, `_run_summary`, `_run_visualize`, the LLM fallback
  (244-541) are called only from `scripts/query_graph.py:716-717`.
- `streamrag/formatting.py` (Rich): imported only by `scripts/query_graph.py` (111, 161, 346, 402, 682, 919) and tests.
- `streamrag/classify.py`: imported by `daemon.py:1165, 1189, 1307` (handlers classify_query / classify_user_prompt)
  and by `hooks/scripts/pre_explore_redirect.py:30`, `pre_user_prompt.py:36`. Those hooks are not in
  `hooks/hooks.json` (only PostToolUse on_file_change and PreCompact pre_compact are registered).
- `streamrag/errors.py`: imported only by `tests/test_errors.py:3`. No production import (grep over repo).
- `scripts/query_graph.py` is referenced by classify.py:107, benchmarks/real_claude_benchmark.{py,sh} and docs only;
  not by bin/, cli.py, launch.py, skills/, commands/ (grep).

## 2. Contracts others rely on
1. `register_all_tools(app, server)`; `app.tool()` returns a decorator; the tool name is `fn.__name__`.
2. `ToolHost(daemon)` needs `daemon.project_path`, `daemon._ensure_bridge()`, `daemon.dispatch(request)`; `.call(name, arguments) -> str`.
3. Daemon wire command `call_tool` {tool, arguments, source?} -> {"result": str}; errors come back as {"error": str} (daemon.py:1770-1774).
4. Daemon command `get_session_changes` -> {"changes":[{file, ops, type}]} (daemon.py:1456-1458).
5. Every tool returns a plain string and never raises (each closure catches Exception and returns "Error in <tool>: ...").
6. Tool names and parameter names are public API: commands/streamrag-ask.md, streamrag-context.md,
   agents/graph-analyzer.md, skills/streamrag-context/SKILL.md name get_callers, analyze_impact, find_path, ask_graph,
   get_file_rdeps, get_architecture, find_cycles, find_dead_code, scope_task.
7. Graph API used: get_nodes_by_name, get_nodes_by_file, get_all_nodes, get_node, get_incoming_edges,
   get_outgoing_edges, query_regex, find_path, find_path_with_edges, find_file_path, find_dead_code, find_cycles,
   edge_count; plus private `_nodes` (navigation.py:67, smart.py:292, 309, 314), `_nodes_by_file` (navigation.py:99, 111;
   overview.py:352), `_nodes_by_name` (smart.py:288). Bridge API: `get_affected_files_structured`.
8. `smart_query.parse_query(text) -> (command, args) | None` is also used by classify.py:67-70.
9. Node file paths are relative to the project (snippets.py:39 joins project_path + node.file_path).
10. Output text shapes are parsed by other code: smart.py:223, 242-249, 270; navigation.py:229, 322, 362.

## 3. Problems (all with evidence)

P1 HIGH. Fallback answers come from a saved or empty graph with no warning.
 mcp_server.py:260-264 runs the tool locally when the daemon gives nothing; 204-221 loads the state file or returns an
 empty bridge; 165-177 status_notice only knows indexing / too_broad / skipped_by_cap. Result: "Symbol 'x' not found in
 graph" (navigation.py:176) or "dead code (0)" from an empty graph, with no hint.

P2 HIGH. A daemon error is treated as "no daemon".
 host.py:43 raises KeyError for an unknown tool and TypeError for unknown kwargs; daemon.py:1770-1774 turns it into
 {"error": ...}; mcp_server.py:163 `reply.get("result")` -> None -> local run (262) which pulls the whole graph over the
 socket (191-197, 15 s timeout). The error text is dropped. This is the version-skew case: a daemon lives an hour and is
 shared, ping has no version (daemon.py:711-722), so a newer MCP process can meet an older daemon. A 60 s timeout takes
 the same path and then repeats the work locally.

P3 MEDIUM. Option injection into rg/grep.
 subprocess_search.py:132 `cmd.extend([pattern, search_path])`, same at 163 and 221, with no `-e` / `--`. A pattern
 starting with "-" is read as an option. `parse_query("search --pre=x")` returns ('search', ['--pre=x']) (run), which
 smart.py:147-148 hands to tool_search -> native_code_search -> rg. Also plain breakage for patterns like "->".
 Related: native.py:454-455 passes a node name as an unescaped regex.

P4 MEDIUM. ask_graph routes wrongly and has dead branches.
 Patterns are unanchored `re.search` (smart_query.py:161). Verified by running parse_query:
 "how does the daemon lifecycle work" -> cycles (66); "where is the event loop handled" -> cycles (67);
 "explain the retry statistics code" -> summary (83); "what is the overall architecture of auth" -> summary;
 "where is parse_query defined" -> search (79) -> ripgrep content search, though help text says "find symbol
 definition" (smart.py:33); "structure of daemon.py" -> exports (93) though help says "file entities and
 relationships" (smart.py:31); "what depends on Client.send" -> rdeps, a file tool, with a symbol.
 `_dispatch` "file" branch (smart.py:141-142) can never fire: no NL pattern yields "file" (command set printed).
 smart.py:223 tests for "No entities matching", a string nothing emits (grep).

P5 MEDIUM. Three overview tools bypass the graph and disagree with their descriptions.
 overview.py:255-278, 313-320, 358-360 always take the regex path for files on disk. native.py:92-107: Java pattern
 lists only class/interface/enum; C/C++ have no pattern (110-120) and fall to a `def|function` regex (137-139).
 Python exports = top-level class/def without "_" (224-235), no `__all__`, no constants.
 Descriptions promise "entities ... with their relationships" (overview.py:508) and "hot spots" (516); the output has
 one edge-count line (276) and no hot spots (native.py:270-313). `fmt_file_entities`, `fmt_exports`, `fmt_architecture`
 (mcp_tools/formatting.py:213, 290, 390) run only for a file missing from disk or never.
 native.py:346 walks the whole tree on every call with no file cap, no .gitignore, no cache; module and entry point
 lists are printed without a limit (286-299); every index.ts / index.js counts as both (27-34).

P6 MEDIUM. Blocking work on the daemon's event loop.
 daemon.py:1797 calls `dispatch` synchronously inside the asyncio client handler; handle_call_tool (724-736) runs the
 tool inline. Tools spawn subprocesses with a 5 s timeout each (subprocess_search.py:104, 135, 166, 212, 230): one per
 search term in ask_graph fallback (smart.py:221-222, up to 3) and one per hop in find_path (native.py:442-455), and
 get_architecture does a full os.walk. A timeout returns [] (139-140, 170-171), indistinguishable from "0 matches".

P7 MEDIUM. Ambiguous targets are resolved silently, and common inputs miss.
 analysis.py:127 and visualization.py:396 take `nodes[0]` (set-ordered, graph.py:214-215). navigation.py:116-120 picks
 the shortest of several file matches. navigation.py:69-74 treats a name as a regex when nothing matched, so a short
 name can match many nodes. navigation.py:104-108: an absolute path never suffix-matches a relative stored path, and
 "./x.py" does not either, so graph tools answer "not found in graph" (377, 408) for the path form agents usually have.
 navigation.py:77 filters on the raw type ("function") while output shows "fn"/"cls" (mcp_tools/formatting.py:16-30).
 overview.py:258 and 316 check containment with `startswith(realpath(project))`, which accepts a sibling such as
 /tmp/proj-secret for /tmp/proj (run: True).

P8 MEDIUM. Limits lose information or do not hold.
 analysis.py:239-241: list cut to 50, then fmt_dead_code prints "dead code (50)" and truncates to 30
 (mcp_tools/formatting.py:365-368); the real total is gone. Same for cycles at 20 (analysis.py:256-257).
 visualization.py:68-69 and 139-140 test the 50-node cap only before popping, so one hub adds all its neighbours;
 nothing in the output says the diagram was cut. `_sanitize_mermaid_id` maps "a/b.py" and "a_b.py" to the same id
 (run); entity diagrams key edges by name (157, 171), so same-named nodes merge; labels are not escaped (224, 243).
 No overall size budget: get_callers returns up to 30 entries, each up to 30 caller lines plus a snippet
 (navigation.py:326; mcp_tools/formatting.py:94-99).
 overview.py:454-477: `already_scored` is never updated, so an unscored file gets `0.3 * score` per edge, not per
 file, despite the comment "to prevent runaway boosting".
 fmt_callers / fmt_callees drop the edge type (mcp_tools/formatting.py:86-99, 123-134): an inherits or uses_type link
 prints as a "caller". Edge confidence (graph.py:729-730, `edge.properties["confidence"]`) is never shown by any tool.

P9 MEDIUM. session_changes is not what it says.
 Only `handle_process_change` appends (daemon.py:808, 851-859; the only writer, grep), i.e. only the Claude Code
 PostToolUse hook; watcher and catch-up changes are absent, so Codex and Antigravity see "No changes tracked".
 Type is only "added" or "modified" (854), never "deleted" though tracking.py:27 documents it. The list is unbounded and
 lives as long as the daemon, shared by all agents. tracking.py:64 prints entries as "files" (repeat edits count
 twice). Description promises "entity-level diffs" (tracking.py:81). `StreamRAGMCPServer._session_changes`
 (mcp_server.py:51) has no writer.

P10 MEDIUM. Dead, duplicated and untested code around the module.
 errors.py: no production import. classify.py: only reachable through unregistered hooks; its ImportError guard
 (10-13) cannot trigger because smart_query imports only the standard library (smart_query.py:6-9).
 streamrag/formatting.py and smart_query.execute_query + LLM fallback serve only scripts/query_graph.py, which nothing
 shipped invokes; `_ensure_query_graph` (smart_query.py:135-148) imports that script through sys.path and
 CLAUDE_PLUGIN_ROOT, a cycle with query_graph.py:716.
 Name resolution exists three times: navigation.py:42-79, smart.py:284-293, smart_query.py:254-266.
 Stop-word lists three times: overview.py:43-63, smart.py:193-203, smart_query.py:215-221.
 Two formatter modules with the same job (mcp_tools/formatting.py, streamrag/formatting.py).
 Tests: no test names ToolHost, _StatusAwareApp, call_in_daemon or status_notice (grep -c over tests/: only
 tests/test_end_to_end.py:52 `session.call_tool`). The production path (tool inside daemon, notices, fallback) has no
 unit test; tests/test_mcp_tools/* call the `tool_*` functions against a local server.
 Stale docs in code: overview.py:3, 504 say three tools (there are four); mcp_tools/__init__.py:43 omits get_exports;
 navigation.py:3, 470 say five tools "replace grep".

Smaller items
- native.py:455-460 shows the first match of the callee's short name anywhere in the caller's file as "call site",
  also for inherits/imports edges; it is not limited to the caller's line range.
- subprocess_search.py:23-38 hard-codes macOS and nvm rg paths, 152 and 223 hard-code /usr/bin/grep.
- subprocess_search.py:122 `--max-count` is per file; the total is cut in `_parse_output` (200).
- snippets.py:68-70 evicts an entry even when it is only refreshing an existing key.
- mcp_server.py:289-292 instructions and navigation.py:474 "Use instead of Grep", overview.py:532 "RECOMMENDED before
  starting any multi-file task" contradict the measured positioning (agent benchmark: tools unused in 0 of 40 runs,
  no better than grep at callers).
- Daemon notice is prefixed (daemon.py:1799-1800), MCP notice is appended (mcp_server.py:264): two formats.
- analysis.py:112-117 and 137-142: any exception in the bridge silently switches impact to a different algorithm.
- Tool errors are ordinary strings: the daemon records them as successful queries (daemon.py:732-735) and no MCP
  error flag is set (no "isError" anywhere in streamrag/, grep).

## 4. Ambiguities (full list; the report merges them into ten)
A1. Error contract: string vs structured; what the MCP layer does on {"error"} from the daemon.
A2. Fallback without daemon: keep, mark, or refuse; what an empty graph answers.
A3. Version skew between MCP process and daemon: detect, restart, or tolerate.
A4. Which path is real for structure/exports/architecture: regex on disk or graph.
A5. Legacy query stack (query_graph.py, smart_query.execute_query, LLM fallback, Rich formatting, classify, errors): finish or remove.
A6. Ambiguous symbol: first match, all matches, or ask back. Regex fallback on or off.
A7. Ambiguous file and path forms (absolute, ./, outside project).
A8. ask_graph: keep as router, narrow, or remove; is tool_search a tool.
A9. session_changes: who owns the list, what a session is, which sources count, bound.
A10. Truncation: one budget or per-tool caps; whether totals are always reported.
A11. Edge kinds and confidence in output: shown or hidden; is "callers" calls-only.
A12. scope_task ranking: sum vs max per file, boost per edge vs per file, embeddings or not.
A13. Where notices go and who writes them (daemon prefix vs MCP suffix).
A14. Server interface: informal duck type vs declared Protocol; private graph attributes.
A15. Blocking calls in the daemon loop: allowed with timeout, moved to executor, or removed.
A16. Tool descriptions and server instructions vs measured positioning.
A17. find_symbol `type` values: raw node types or abbreviations.
A18. Depth and cap constants: hard-coded per tool or one config.
A19. Diagram identity: names vs node ids; cap behaviour.
A20. Impact for a symbol when the bridge call fails: fall back or report.

## 5. Upgrades
U1 Tool runtime contract: one table of tools + `ToolContext` Protocol + version in ping. medium
U2 Structured result (status, items, totals, completeness) rendered once; MCP isError. medium
U3 Graph-backed structure/exports/architecture; drop regex parsers; cache tree scan. medium
U4 One resolver with candidates and path normalisation. small
U5 Safe search: `-e`, `--`, escape, executor, timeout visible. small
U6 One output budget; edge kind and confidence in answers. medium
U7 Delete legacy stack; move parse_query next to ask_graph; anchor patterns. small
U8 session_changes from every change source, bounded, per file. small
