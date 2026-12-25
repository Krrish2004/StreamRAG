# Phase 5: Tool layer (D-11, D-15, D-16, D-17, D-14, D-46)

Gate to phase 6 (Order of work): `len(TOOLS) == 15`, and no subprocess and no tree walk in `streamrag/mcp_tools`.

| Package | Owns |
|---|---|
| P05-a | The contract: table, host, errors, resolver, budget, snippets; proxy registration; daemon side; the public graph and bridge members the tools need |
| P05-b | Nine tools in `navigation.py` and `analysis.py`, and `formatting.py` |
| P05-c | Six tools in `overview.py`, `visualization.py` and `tracking.py`; removal of `native.py` |

Repository: `<repo>`. `docs/architecture/decisions.md` wins over this file: read the six decisions in full first,
and D-07, D-08, D-18, D-27, D-34 for the names used here. The checks are also listed in `docs/architecture/modules/mcp-tools.md`,
"How to check". Line numbers are of commit 43eb0841; phases 1 to 4 moved code, so find things by name.

The packages run at the same time in one working copy. Edit only files of your package. No `git stash`, `checkout`, `reset` or `clean`.
Tests first. No emojis. No file over 800 lines. Use your own temporary home for anything that starts a daemon.

**Order inside the phase.** P05-a first writes `errors.py`, `budget.py`, `resolve.py`, the signatures of `snippets.py`, the Protocols in
`host.py`, the early graph and bridge members and `tests/test_mcp_tools/fakes.py`, exactly to the contract below. P05-b and P05-c write
tests meanwhile and never create those files. `table.py` imports all 15 functions, so tests that import the table or the host fail until all
three packages are in. P05-b deletes the shared formatters only when P05-c no longer imports them.

## State relied on (check first; report what is missing, do not build it)

- Phase 1: `tests/test_contracts.py`, `tests/contract_kit.py`, `tests/test_guide.py` (its tool-table test reads the tool list through one helper).
- Phase 2: `smart.py`, `subprocess_search.py`, `tool_search`, `native_code_search`, `enrich_path_with_call_sites` and the call-site lines of
  `find_path`, `fmt_search_results` and their tests are gone. `native.py` holds three functions. `tests/test_mcp_tools/test_tool_names.py`
  and the sender test for the daemon's commands (planned name `tests/test_daemon_commands.py`) exist.
- Phase 3: `streamrag/paths.py`, `streamrag/ipc.py`; `project_path` is a realpath; `streamrag/__init__.py` imports nothing.
- Phase 4: protocol 1 replies `{ok, result | error: {code, message}, notices, revision, epoch}`; the proxy sends `protocol`, `version`, `cmd`,
  `tool`, `arguments`, `deadline_ms`, `epoch`, `base_revision`, `seen_revision`; `StreamRAGMCPServer` and `_StatusAwareApp` are gone;
  `mcp_server.py` holds `create_mcp_app`, `forward`, the state object and still `_load_mcp_class` (phase 13). One function in `daemon.py`
  builds the notices. `mcp_tools/errors.py` exists with `ToolError`, `BadArguments`, `ToolTimeout`, `UnknownTool` and a deadline check.
  Fake daemon: `tests/fake_daemon.py`. Proxy tests: `tests/test_mcp_proxy.py`. Deadline tests: `tests/test_tool_deadline.py`.
  Phase 4's way of passing the deadline to tools is replaced by `ctx.deadline`; do not keep two.
- If a test file has another name than given here, use the real one and tell the lead.

Not there yet, and not to be built here:

| Item | Phase |
|---|---|
| `streamrag/analysis.py`, cycle components, reasons for unused code, ordered lookups (D-34, D-35): call `graph.find_*` until then | 6 |
| `failed_files()` with reasons, extraction guard (D-29) | 7 |
| `via` on links, the bridge split, deletion of the old bridge methods (D-27, D-33) | 8 |
| `daemon/` package, saved journal, `journal_truncated`, listing with submodules, summary cache at 5 s, deletion of `get_session_changes` | 9 |
| `broken_callers` | 10 |
| `_load_mcp_class` deletion | 13 |
| `streamrag/overview.py` and the final summary fields (D-40) | 14 |
| Wording of descriptions and instructions, `write_skill_table.py` (D-13) | 15 |

## The contract (frozen)

```python
# mcp_tools/errors.py                     (P05-a; phase 4 made the file, keep UnknownTool)
class ToolError(Exception):    code = "tool_error"
class NotFound(ToolError):     code = "not_found"
class Ambiguous(ToolError):    code = "ambiguous"
class BadArguments(ToolError): code = "bad_request"
class ToolTimeout(ToolError):  code = "timeout"

# mcp_tools/host.py                       (P05-a)
class Journal(Protocol):
    def since(self, revision: int) -> tuple[list[dict], bool]: ...   # oldest first; True when entries are missing (always False until phase 9)
class ToolContext(Protocol):
    project_path: str; graph: "LiquidGraph"; bridge: "DeltaGraphBridge"; journal: Journal
    base_revision: int
    deadline: float                                                  # time.monotonic() value
    def overview(self) -> dict: ...
    def file_status(self, rel_path: str) -> str: ...  # indexed | unsupported | too_large | over_cap | submodule | failed | unknown
    def notice(self, code: str, message: str) -> None: ...

# mcp_tools/budget.py                     (P05-a)
ITEM_LIMIT = 30; MAX_ITEM_LIMIT = 200; RESULT_CHAR_LIMIT = 12_000; MAX_DEPTH = 10; PATTERN_LIMIT = 200
DIAGRAM_NODE_LIMIT = 50; SCOPE_DEFAULT = 10; SCOPE_FILE_LIMIT = 50; SNIPPET_FILES = 30; SNIPPET_LINES = 4
def check_deadline(ctx) -> None                                      # raises ToolTimeout
def check_depth(depth) -> int                                        # BadArguments("depth must be 1 to 10"); never clamps; bool is not an int
def check_limit(limit, maximum=MAX_ITEM_LIMIT) -> int                # the same, "limit must be 1 to N"
def cut(items, limit=ITEM_LIMIT) -> tuple[list, str]                 # (kept, "showing 30 of 80"); "" when nothing was cut
def fit(text, limit=RESULT_CHAR_LIMIT) -> tuple[str, bool]           # cuts at the last line break before the limit; host only

# mcp_tools/resolve.py                    (P05-a)
DEFINITION_TYPES: frozenset; TYPE_ABBREV: Mapping                    # from formatting.py:16-37
def abbrev(node_type) -> str
def label(node) -> str                                               # "name (fn, file.py:12)", as fmt_node today
def order(node) -> tuple                                             # (file_path, line_start, id)
def find_symbols(ctx, name, type="") -> list                         # all matches, ordered; accepts file:name; NotFound when none
def find_pattern(ctx, pattern, type="") -> list                      # may be empty; BadArguments for a bad pattern
def one_symbol(ctx, name) -> GraphNode                               # NotFound, Ambiguous
def one_file(ctx, path) -> str                                       # NotFound "not indexed: <reason>", Ambiguous, BadArguments
def one_target(ctx, text) -> tuple[str, GraphNode | None]            # (file, None) for a file; (node.file_path, node) for a symbol

# mcp_tools/snippets.py                   (P05-a)
def read_snippets(ctx, nodes, max_lines=SNIPPET_LINES) -> dict[str, list[str]]   # node id -> lines; call it ONCE per tool call, after the cut
def read_snippet(ctx, node, max_lines=SNIPPET_LINES) -> list[str]                # the same for one node; [] when there is none
def fmt_snippet(lines, indent="  ") -> str                           # from formatting.py:444-458

# mcp_tools/table.py                      (P05-a)
TOOLS: list[tuple[str, Callable, str]]                               # (name, function, description), 15 entries, order of D-12
def public_signature(fn) -> inspect.Signature                        # without the first parameter, annotations as real types

# navigation.py                           (P05-b)
find_symbol(ctx, name: str = "", type: str = "", pattern: str = "", limit: int = 30) -> str
get_callers(ctx, name: str, depth: int = 1, limit: int = 30) -> str
get_callees(ctx, name: str, limit: int = 30) -> str
get_file_deps(ctx, file: str, limit: int = 30) -> str
get_file_rdeps(ctx, file: str, depth: int = 1, limit: int = 30) -> str
# analysis.py                             (P05-b)
analyze_impact(ctx, target: str, depth: int = 3, limit: int = 30) -> str
find_path(ctx, source: str, target: str) -> str
find_dead_code(ctx, limit: int = 30) -> str
find_cycles(ctx, limit: int = 30) -> str
# overview.py                             (P05-c)
get_file_structure(ctx, file: str) -> str
get_exports(ctx, file: str) -> str
get_architecture(ctx) -> str
scope_task(ctx, task: str, limit: int = 10) -> str
# tracking.py, visualization.py           (P05-c)
session_changes(ctx, since_revision: int | None = None, limit: int = 30) -> str
visualize_deps(ctx, target: str, format: str = "mermaid", depth: int = 2) -> str
```

The functions carry the table's names, without `tool_`: D-18's later grep for `_session_changes` would match `tool_session_changes`.
Before freezing, compare parameter names with today's tools; apart from `max_files` -> `limit` no existing argument is renamed.

**Members P05-a adds early, under their final names.** The old methods stay until their own phase deletes them.

| Member | Meaning |
|---|---|
| `graph.files()`, `graph.has_file(path)`, `graph.nodes_by_suffix(suffix)` (D-34) | sorted files with at least one node; membership; nodes whose name ends in `"." + suffix` |
| `streamrag.bridge.content_hash(data: bytes) -> str` (D-27) | first 16 hexadecimal characters of the `sha256` of the bytes |
| `bridge.is_current(rel_path, hash)`, `bridge.exports(rel_path)` (D-27) | hash equals the recorded one; the export rule of D-14 |
| `bridge.affected_files(rel_path, depth=3, entity=None) -> {"direct": [...], "transitive": [...]}` (D-27) | pure query over links, sorted lists without overlap |

Other reads are public already: `get_node`, `get_nodes_by_name`, `get_nodes_by_file`, `get_all_nodes`, `get_incoming_edges`, `get_outgoing_edges`,
`query_regex`, `find_path_with_edges`, `find_file_path`, `find_dead_code`, `find_cycles`.

**Journal entry** (D-18): `{revision, time, file, added, changed, removed, breaking, warnings}`; `breaking` holds
`{name, kind, reason, new_name, file, callers: [{name, file, line}], importers}`. Read keys with `.get`: some are filled only later.

**Rules for all three packages**

- `streamrag/mcp_tools/*` is imported by the proxy. D-07's test starts a fresh process, builds the app and finds no `sys.modules` name starting with
  `streamrag.bridge`, `streamrag.storage`, `streamrag.daemon`, `streamrag.extractor` or `streamrag.languages`. Import those only inside functions or
  under `TYPE_CHECKING`; the same goes for `streamrag.graph` and `streamrag.models` if they pull one of them in. Import `ToolContext` only
  under `TYPE_CHECKING`, or `host -> table -> tool -> host` is a cycle.
- No module-level state. `except Exception` only in `host.py`. A failing bridge or graph call is an error, never another algorithm (D-46).
- Only `snippets.py` touches the disk. No `os.stat`, `os.path.isfile`, `os.listdir`, `os.scandir` elsewhere. `os.path.realpath` in `resolve.py` is allowed.
- The greps also match comments, docstrings and imports. Do not write `subprocess`, `os.walk`, `Error in `, `call site`, `dispatch(`, `graph._`,
  `bridge._`, `max_files` or `_file_cache` in any file of `mcp_tools`, and no slice `[:20]`, `[:30]`, `[:50]`.
- `check_deadline(ctx)` once per node taken from a queue, and before and after a long graph call.
- Lookups and sets have no fixed order until phase 6. Sort before printing: nodes by `order`, files by path.
- Count, sort, then cut. Every printed item has file and line; a file item has its path.

---

## P05-a: One table, one host, one resolver, one budget

**Decisions.** D-11, D-15, D-16 (budget, result limit), D-14 (snippets, `file_status`, `overview()`), D-46 (ranges, typed errors).

### Files

| | |
|---|---|
| create | `streamrag/mcp_tools/table.py`, `streamrag/mcp_tools/resolve.py`, `streamrag/mcp_tools/budget.py` |
| modify | `streamrag/mcp_tools/errors.py`, `streamrag/mcp_tools/host.py`, `streamrag/mcp_tools/__init__.py`, `streamrag/mcp_tools/snippets.py`, `streamrag/mcp_server.py`, `streamrag/daemon.py`, `streamrag/graph.py`, `streamrag/bridge/__init__.py`, `streamrag/bridge/_original.py`, `streamrag/languages/registry.py`, `streamrag/tui/data.py`, `docs/architecture/README.md`, `docs/architecture/modules/mcp-server.md` |
| tests, new | `tests/test_mcp_tools/fakes.py`, `tests/test_mcp_tools/test_table.py`, `tests/test_mcp_tools/test_host.py`, `tests/test_mcp_tools/test_resolve.py`, `tests/test_mcp_tools/test_budget.py` |
| tests, edit | `tests/test_mcp_tools/test_snippets.py`, `tests/test_mcp_tools/test_mcp_server.py`, `tests/test_mcp_tools/test_integration.py`, `tests/test_mcp_proxy.py`, `tests/test_tool_deadline.py`, `tests/test_daemon_protocol.py`, `tests/test_daemon_commands.py`, `tests/test_daemon.py`, `tests/test_graph.py`, `tests/test_bridge.py`, `tests/test_end_to_end.py`, `tests/test_contracts.py`, `tests/contract_kit.py`, `tests/test_guide.py`, `tests/test_tui.py` |
| delete | `tests/test_mcp_tools/test_tool_names.py` (replaced by `test_table.py`) |

### Tests first

`test_table.py`: `len(TOOLS) == 15`, no name twice; proxy names == `ToolHost` names == `[t[0] for t in TOOLS]`; no input schema has `ctx`; `get_callers` has `name`
required and `depth` optional; exactly the ten tools of D-16 have `limit`; no schema has `base_revision`; a function with another `__name__` still answers under its key.
`test_host.py`: a stub tool that raises each of the four typed errors and a `RuntimeError` gives `not_found`, `ambiguous`, `bad_request`, `timeout`, `tool_error`, the last
with a logged traceback; unknown key gives `unknown_tool`; unknown or missing argument gives `bad_request`, and a `TypeError` inside a tool gives `tool_error`; a
20,000-character result gives at most 12,000 ending at a line break, with one `truncated` notice; two calls at once do not share deadline, `base_revision` or notices; a
notice reported before an error is in the error reply; two reports of one code give one notice of at most 200 characters; `file_status` for each value
(`submodule` marked expected failure until phase 9); `since_revision=3` and no argument give the entries after 3 and after `base_revision`;
a `base_revision` above the daemon's revision still lists the changes after a restart.
`test_resolve.py`: `/abs/project/a.py`, `./a.py`, `a.py` give one file; `/tmp/proj-secret/x.py` for `/tmp/proj`, `../x.py` and a link that points outside are `BadArguments`;
`util.py` with `x/util.py` and `y/util.py` is `Ambiguous` with both paths; two `run`: message is `2 candidates`, then `a.py:run (line N)` and `b.py:run (line N)`, and each line
passed back resolves to that node; five files importing `run` do not make one `run` ambiguous; `setup.py` as file and symbol is `Ambiguous` with both kinds, `./setup.py`
is the file; `nosuch.py:run` is `NotFound`; `x.unknownext` is "not indexed: unsupported"; `fn` and `function` filter alike, an unknown type is `BadArguments`; `get.*` as a name is
`NotFound`; `"("` and 201 characters as a pattern are `BadArguments`.
`test_budget.py`: 0, 11, `True` and `"3"` fail `check_depth`; 0 and 201 fail `check_limit`; the range is in the message; `cut` and `fit` at, below and above the limit, and `fit` for one line longer than the limit.
`test_snippets.py` (rewrite): current hash gives lines, also for a CRLF file indexed by the daemon; an edited file gives no lines and one `stale_snippet` notice with the number of
files; nodes of 40 files open 30; five nodes of one file open it once; a file over `MAX_SOURCE_BYTES` or a missing one gives none; an expired deadline between files raises `ToolTimeout`.
`tests/test_graph.py`, `tests/test_bridge.py`: `files()` omits a file whose nodes left; `nodes_by_suffix("m")` finds `C.m`, `"C.m"` finds `A.C.m`; `exports` with `__all__ = ["a"]` gives `a`, without it `a` and not
`_b`; `affected_files("a.py", 3, "f")`: `b.py` calls `f` and is direct, `c.py` imports only `g` and is in neither list; `entity="C"` counts links into `C.m`.
`tests/test_mcp_proxy.py`: every table function replaced by one that raises, and a forwarded call still returns the fake's result; every `call_tool` holds `deadline_ms`, `epoch`,
`seen_revision`, `base_revision`; unknown tool gives `isError`; an `ambiguous` error is shown as `ambiguous: 2 candidates`; the `sys.modules` test of D-07 still passes.

### Steps

1. **Contract files**, `errors.py`, `budget.py`, `resolve.py`, Protocols, `fakes.py`. Import the phase 4 deadline check from `budget.py` only and delete the old one.
   `fakes.py`: `make_node(...)`, `FakeBridge(graph)` with settable `is_current`, `exports`, `affected_files`, `tracked_files`; `FakeJournal(entries)`; `FakeContext(graph, project_path="",
   bridge=None, entries=(), summary=None, base_revision=0, deadline=math.inf, statuses={})` that records `notices`. Take bodies from `test_navigation.py:35-72` and `test_analysis.py:33-127`.
2. **`graph.py`**, additions only: phase 6 rewrites it. `files()` skips empty sets (`_nodes_by_file` is a `defaultdict`). `nodes_by_suffix` takes candidates from
   `_nodes_by_method[last segment]`, not from a scan.
3. **Bridge.** `content_hash(data: bytes)` replaces the text function (`_original.py:70`); export it from `streamrag/bridge/__init__.py`. Change every caller: `daemon.py:37,517,545,1646,1697,1711` and any in
   `_original.py`. The daemon must hash the bytes it read, not decoded text: text mode turns CRLF into LF. So `_read_source` reads bytes once, hashes, then decodes and
   normalises newlines as text mode did. Hashes saved by an older version for CRLF files differ once and cost one parse.
   `exports`: names in `__all__` from the `uses` of the `__all__` variable node (`extractor.py:453-460`), else module-level functions, classes and variables without a leading `_`; other languages: top-level
   definitions, no import nodes. Star-import expansion keeps `get_module_exports` until phase 8: do not change linking here.
   `affected_files`: `direct` is each other file with a link into a node of the file, or into `entity` and members `entity.*`; `transitive` follows incoming
   `calls`, `imports`, `inherits` up to `depth` files away. No lookup by bare name (`_original.py:2099-2110` does that).
   `DeltaGraphBridge.__getattr__` (`processor.py`) forwards all of these. Add `tracked_files()` too: it is in D-27 and `file_status` needs it.
4. **`languages/registry.py`**: `MAX_SOURCE_BYTES = 1_000_000`, where phase 7's guard will want it; `daemon.MAX_FILE_BYTES` (`daemon.py:76`) goes.
5. **`resolve.py`.** Files: refuse empty text; build the absolute path, `realpath`, `os.path.commonpath([root, real]) == root` (a `ValueError` counts as outside). Try the lexical relative path as key, then the real one, then
   for relative input the suffix `"/" + path`. No key: `ctx.file_status(rel)`; `indexed` (tracked, but no definition in it) returns the path; anything else raises `NotFound("not indexed: <reason>")`.
   Symbols: exact, else `nodes_by_suffix`. A colon means selector: split at the last colon, resolve the left side with `one_file`, look the name up in that file only. Accept and use a trailing ` (line N)`,
   so a printed candidate works as written and separates two same-named nodes of one file. Import nodes are candidates only when no definition matches.
   `one_target`: colon is a symbol; `/` is a file; anything else both ways. A plain name must not fail as "not indexed": report `NotFound` for "no file or symbol". Both kinds: `Ambiguous`, the file
   printed as `./setup.py`, the symbol as `file:name`. Cut a long candidate list with `cut` and print the count first.
6. **`snippets.py`** as in the contract. Group nodes by file, take the first `SNIPPET_FILES` files in the order given, check the deadline between files, read at most `MAX_SOURCE_BYTES + 1` bytes, hash the bytes, ask
   `ctx.bridge.is_current`, decode UTF-8 with universal newlines. One `ctx.notice("stale_snippet", ...)` per call. `_file_cache` and `clear_cache` go. Import `content_hash` and `MAX_SOURCE_BYTES` inside the function.
   One batch call per tool call is what makes "a file is read at most once" true without a cache.
7. **`table.py`.** Descriptions: plain sentences, nothing live, none of the phrases D-13 forbids. `public_signature` uses `typing.get_type_hints(fn, localns={"ToolContext": object})`.
8. **`host.py`.** `ToolHost(daemon)`: look up by key, bind the arguments against `public_signature` (`TypeError` becomes `BadArguments`), make a fresh context, run, `fit`, map errors to codes. It returns result or error plus
   the reported notices; the daemon's one notice builder merges them (D-08 order, one per code, 200 characters). `overview()` and `handle_dashboard` share one cached-summary method (`daemon.py:749-759`).
   `file_status` asks a daemon method: tracked -> `indexed`; no parser for the extension -> `unsupported`; else the reason in a small `skipped` map (`too_large`, `over_cap`); the daemon's failed set -> `failed`; else `unknown`.
   A file that was indexed and failed later is still `indexed`.
9. **`daemon.py`.** `handle_call_tool` uses the new host; `source: "dashboard"` stays out of the feed. Fill `skipped` where the listing is cut and where an oversized file is refused, and clear a path when it is indexed.
   *Interim journal:* the append at `daemon.py:851-859` writes the entry shape above with names from `op.properties["name"]`, the breaking items of `:951-963` and the current revision; a small class gives `since(revision)`.
   Nothing is appended during the first index. `base_revision` above the daemon's revision counts as 0 until phase 9 has saved revisions and epochs.
   `handle_get_session_changes` stays until phase 9 (D-22) and returns the same entries. Its only sender was `tracking.py`, so `tests/test_daemon_commands.py` exempts this one name, with a comment "leaves in phase 9".
10. **`tui/data.py`**, one addition: `totals: {files, hubs, cycles, unused}`, the list sizes before the cuts at 400 and 60. `get_architecture` needs true counts; phase 14 adds `links` and moves the file.
11. **`mcp_server.py`.** `create_mcp_app` loops over `TOOLS`: one plain synchronous stub per entry, registered with `mcp.tool(name=key, description=description)`, `__signature__`, `__name__` and `__annotations__` from
    `public_signature`. Real types, not strings: mcp 2.x evaluates annotations. The stub calls `forward(name, arguments)` and no tool function. `register_all_tools`, `_Collector` go; `mcp_tools/__init__.py` is a docstring.
12. **Tests across packages.** `test_integration.py`: a real bridge through `ToolHost` by table key, project-relative paths (today `:105-160` builds a server without `__init__` and absolute paths). Include "one call in three
    processes with different `PYTHONHASHSEED`" and "`get_architecture` counts equal `status --json`". `test_end_to_end.py`: exactly 15 tools, "showing 30 of 250", missing symbol is `isError` with `not_found`.
    Remove the expected-failure marks this phase makes pass (`stale_snippet` and `truncated` notice cases, contracts). `test_guide.py`: its helper reads `TOOLS`.
13. **Docs.** `docs/architecture/README.md`: 15 tools, the rows on `mcp_tools`, the sentence that no tool shows a link's confidence. `mcp-server.md`: registration and error display. Describe what is built.

### Traps

- `_content_hashes` must never get a text hash and a byte hash side by side: change all writers in one edit.
- `mcp_tools/analysis.py` and `mcp_tools/overview.py` share names with later `streamrag/analysis.py` and `streamrag/overview.py`: absolute imports only.
- When the daemon runs as `__main__`, importing `streamrag.daemon` loads a second copy. The host gets the object, never the module.
- The dashboard's search calls `get_callers`: a missing name is now an error reply. Phase 4 draws those; add the test, and report it if it does not.

### Done when

- `python -m pytest tests/test_mcp_tools tests/test_mcp_proxy.py tests/test_tool_deadline.py tests/test_daemon_protocol.py tests/test_daemon_commands.py tests/test_daemon.py tests/test_graph.py tests/test_bridge.py tests/test_end_to_end.py tests/test_contracts.py tests/test_guide.py tests/test_tui.py -q` passes (all three packages in)
- `python -c "from streamrag.mcp_tools.table import TOOLS; assert len(TOOLS) == 15"`
- `grep -rn --include=*.py "_ensure_graph_loaded\|_query_daemon\|Error in \|graph\._\|bridge\._\|dispatch(" streamrag/mcp_tools` is empty
- `grep -rn --include=*.py "register_all_tools\|_Collector\|StreamRAGMCPServer\|_StatusAwareApp\|call_in_daemon\|_ping_daemon" streamrag` is empty
- `grep -rln --include=*.py "open(\|os\.stat\|os\.listdir\|os\.scandir" streamrag/mcp_tools` prints only `streamrag/mcp_tools/snippets.py`

---

## P05-b: Symbol, file and analysis tools

**Decisions.** D-15 (listing tools act on all matches, others on one), D-16 (counts, `limit`, link kinds), D-14 (`find_path` output), D-46 (one impact algorithm).

### Files

| | |
|---|---|
| modify | `streamrag/mcp_tools/navigation.py`, `streamrag/mcp_tools/analysis.py`, `streamrag/mcp_tools/formatting.py`, `docs/architecture/modules/mcp-tools.md` |
| tests, edit | `tests/test_mcp_tools/test_navigation.py`, `tests/test_mcp_tools/test_analysis.py`, `tests/test_mcp_tools/test_formatting.py` |

### Tests first

- 80 unused symbols print "showing 30 of 80", `limit=50` prints "showing 50 of 80"; 25 cycles say 25. `limit` 0 and 201 are `BadArguments` for each tool here that takes it.
- An `inherits` link is under `inherits` and not under `calls`; low confidence is marked; `via` `unique-name` is printed, `import` is not; a link with neither prints nothing extra.
- Two `run` in `a.py` and `b.py`: `get_callers("run")` has two groups, and the one without callers prints "(none)"; `get_callers("a.py:run")` has one; `analyze_impact("run")` is `Ambiguous`.
- `analyze_impact("a.py:f")` lists `b.py` as direct and `c.py` not. `affected_files` stubbed to raise: the exception leaves the tool. The bridge is called once, with `entity` only for a symbol. `depth` 0 and 11 are `BadArguments`.
- `find_path("run", "main")` with two `run` is `Ambiguous`; `find_path("a.py", "main")` is `BadArguments`; a path prints each node with type, file and line and between them the link kind and `via`.
- `get_file_deps("util.py")` with `x/util.py` and `y/util.py` is `Ambiguous`.
- `find_symbol()` and `find_symbol(name="a", pattern="b")` are `BadArguments`. A `find_symbol` that prints items of 40 files reads 30.
- An expired deadline raises `ToolTimeout` from `get_callers(depth=10)` and `get_file_rdeps(depth=10)`.

### Steps

1. **`navigation.py`**: delete `_resolve_nodes`, `_resolve_file` (42-122), the `register` closure and the helpers that take a server (125-154). `overview.py` and `visualization.py` import some of them today; P05-c drops those imports.
   One breadth-first `walk(ctx, starts, direction, depth)` with sorted neighbours, a visited set and `check_deadline`.
2. **`find_symbol`**: exactly one of `name` and `pattern`. A pattern without a match answers "no symbol matches ...", a name without one is `NotFound`. Count, cut, then one `read_snippets` call. Do not drop duplicates before counting.
3. **`get_callers`, `get_callees`**: one block per definition, `label(node)` first, then `calls`, `imports`, `inherits`, `uses_type`, `decorated_by` with counts, an unknown kind last. A small helper reads `via` and confidence
   from the edge attribute or `properties`: `via` comes in phase 8. `limit` counts items per definition; blocks are cut at `limit` too, each cut printed.
   Never decide from formatted text whether a group is empty (`navigation.py:322-324,362-364`).
4. **`get_file_deps`, `get_file_rdeps`**: `one_file`, count, sort, cut once (today cut twice, `navigation.py:393-396` and `formatting.py:148`).
5. **`analyze_impact`**: `check_depth`, `check_limit`, `one_target`, one call of `ctx.bridge.affected_files(file, depth)` or `(file, depth, node.name)`, print `direct` and `transitive`, each cut at `limit` with its own total. `_manual_impact_traversal` and both `except` blocks go. The lists are files: print paths.
6. **`find_path`**: both ends through `one_target`; files with `find_file_path`, symbols with `find_path_with_edges`; mixed is `BadArguments`. No candidate loops (`analysis.py:187-192,215-217`). Keep the hint that a reverse path exists.
7. **`find_dead_code`, `find_cycles`**: no cuts at 50 and 20 (`analysis.py:239-241,256-257`). Keep the two formatters small: phase 6 changes their input.
8. **`formatting.py`**: what moved to P05-a (`_TYPE_ABBREV`, `_DEFINITION_TYPES`, `_abbrev`, `fmt_node`, `fmt_snippet`, `truncate_results`) goes. `fmt_file_entities`, `fmt_exports`, `fmt_architecture`, `fmt_scope` go last, when P05-c has its own.
9. **`modules/mcp-tools.md`**: describe all 15 tools as built (P05-c sends its lines); move only built items out of "Target design".

### Done when

- `python -m pytest tests/test_mcp_tools/test_navigation.py tests/test_mcp_tools/test_analysis.py tests/test_mcp_tools/test_formatting.py -q` passes
- `grep -n "(none)\" not in\|\[:10\]\|\[:5\]\|min(matches" streamrag/mcp_tools/analysis.py streamrag/mcp_tools/navigation.py` is empty
- `grep -nE "_manual_impact_traversal|except Exception|def register|graph\._|bridge\._" streamrag/mcp_tools/navigation.py streamrag/mcp_tools/analysis.py streamrag/mcp_tools/formatting.py` is empty

---

## P05-c: Structure, exports, architecture, scope, diagrams, session changes

**Decisions.** D-14, D-16 (diagrams, `scope_task` limit), D-17, D-15 (one target), D-46 (one source each, `format`), D-18 (`since_revision`).

### Files

| | |
|---|---|
| modify | `streamrag/mcp_tools/overview.py`, `streamrag/mcp_tools/visualization.py`, `streamrag/mcp_tools/tracking.py` |
| delete | `streamrag/mcp_tools/native.py`, `tests/test_mcp_tools/test_native.py` |
| tests, edit | `tests/test_mcp_tools/test_overview.py`, `tests/test_mcp_tools/test_visualization.py`, `tests/test_mcp_tools/test_tracking.py` |

### Tests first

- A Java file with two methods and a C file with one function appear in `get_file_structure`, indexed through a real bridge with the fallback extractors.
- A file edited on disk without ingestion: names, types and line ranges are printed, no source line, one `stale_snippet` notice.
- `too_large`, `over_cap`, `failed`, `unsupported`, `unknown` from a fake context each give `NotFound` "not indexed: <reason>" from structure and exports; a tracked file without definitions answers "no definitions".
- `get_exports` prints what `bridge.exports` returns and nothing else; a TypeScript file has the heading "top-level definitions (export keywords are not in the graph)".
- `get_architecture` reads only `ctx.overview()` (the fake's graph raises on access) and prints `totals.cycles` and `totals.unused`, not the length of the cut lists. No entry points.
- One large file with 40 weak matches and one small file with one exact match: the small one is first. A neighbour with ten links gets the boost of one with one link. `limit` 0 and 51 are `BadArguments`.
- A hub with 200 neighbours: exactly 50 nodes and "cut at 50 nodes", for files and symbols, Mermaid and DOT; every link end is declared. `a/b.py` and `a_b.py` are two nodes. A label with `"` stays valid. `format="svg"`, `depth=0` and `depth=11` are `BadArguments`.
- `session_changes`: two edits of one file give one entry; added then removed is in neither list; removed then added is changed; breaking items show each caller's file and line; `since_revision=0` is not the default; 40 files print "showing 30 of 40".

### Steps

1. **`get_file_structure`**: nodes of `one_file` by line, without `import` and `module_code`: type, name, line range, first source line from one `read_snippets(ctx, nodes, 1)` call. No item cut and no `limit`: the character limit bounds it.
2. **`get_exports`**: `ctx.bridge.exports(rel)`; add type and line where the file has the node, a bare name otherwise (a re-export). The heading depends on the extension being Python or not.
3. **`get_architecture`**: `counts`, `languages`, groups with file counts (from `files[].group`; say when they cover only the shown files), hubs with file and line, `totals.cycles`, `totals.unused`. First line starts with `architecture:`. No graph access and no `except`.
4. **`scope_task`** (`overview.py:401-495`): per file sort entity scores high to low, `score = s[0] + sum(s[i] * DAMPING**i)`, `DAMPING = 0.25` (design constant: many matches of 0.6 reach 0.8 at most, below one exact 1.0). For the top 5 files give each neighbouring
   file without a score one boost, the larger of 0.3 x and 0.2 x as today, not one per link (454-477). Ties by path. `limit` through `check_limit(limit, SCOPE_FILE_LIMIT)`. Write 5 as a named constant. Keep the keyword functions (43-231).
5. **`visualization.py`**: `one_target`; one breadth-first function over keys (file path or node id). Test the cap when a node is added, not before a queue pop (68-69, 139-140); keep links whose two ends are kept. Diagram ids `n0`, `n1`, ... in sorted
   key order, subgraph ids `d0`, ...; `_sanitize_mermaid_id` goes. Escape labels: Mermaid `"` `#` `<` `>`, DOT `\` and `"`. Symbol labels carry file and line. Print "cut at 50 nodes" outside the diagram text.
6. **`session_changes`**: `since = ctx.base_revision if since_revision is None else since_revision`; `entries, _ = ctx.journal.since(since)`; merge per file; "N files changed" counts files. No host attribute and no request to the daemon. A negative or non-integer `since_revision` is `BadArguments`.
7. **Formatters**: write what you need of `fmt_file_entities`, `fmt_exports`, `fmt_architecture`, `fmt_scope` in `overview.py`, move their tests from `test_formatting.py` into `test_overview.py`, stop importing `formatting.py` early and tell P05-b.
8. Delete `native.py`, its test and the `register` closures of your files. Send P05-b the lines on your six tools for `mcp-tools.md`.

### Done when

- `python -m pytest tests/test_mcp_tools/test_overview.py tests/test_mcp_tools/test_visualization.py tests/test_mcp_tools/test_tracking.py -q` passes
- `ls streamrag/mcp_tools/native.py` fails
- `grep -rn --include=*.py "mcp_tools.native\|native_architecture\|native_file" streamrag tests` is empty
- `grep -rnE "except Exception|_session_changes|def register" streamrag/mcp_tools/overview.py streamrag/mcp_tools/visualization.py streamrag/mcp_tools/tracking.py` is empty

---

## Phase gate (all three in)

- `python -m pytest tests/ -q` is green; `python benchmarks/accuracy/run.py --check` is unchanged (this phase changes no linking).
- `grep -rn --include=*.py "subprocess\|os.walk" streamrag/mcp_tools` is empty.
- `grep -rn --include=*.py "call site\|_file_cache\|clear_cache\|os.path.isfile" streamrag/mcp_tools` is empty.
- `grep -rn --include=*.py "\[:30\]\|\[:50\]\|\[:20\]\|max_files" streamrag/mcp_tools` is empty.
- `grep -rn --include=*.py "_manual_impact_traversal\|except Exception" streamrag/mcp_tools` matches only `host.py`.

## Notes for the lead

- `get_session_changes` has no sender between this phase and phase 9: D-11 forbids the only one, D-22 deletes the command in phase 9. The plan keeps the command and exempts the name in the sender test.
- `affected_files`, `exports`, `is_current`, `tracked_files`, `content_hash(bytes)`, `files`, `has_file` and `nodes_by_suffix` land here under their final names. The phase 6 and phase 8 plans must keep or move them, not add them again. The phase 6
  plan says `find_by_suffix`; D-34 says `nodes_by_suffix`. `modules/mcp-tools.md` expects some of these tests to fail until phase 8; they pass from now on.
- `MAX_SOURCE_BYTES` is in `languages/registry.py` from here on; phase 7 uses it.
- Candidates print as `file:name (line N)`; the decision asks for the selector "with its line" and "accepted as written", so the resolver reads the suffix.
- The function names have no `tool_` prefix, and formatters of the six P05-c tools are in `overview.py`: later plans that name `tool_*` or `fmt_architecture` in `formatting.py` should follow.
- The names of phase 4's test files are taken from an older plan. If they changed, only the "tests, edit" row of P05-a changes.
