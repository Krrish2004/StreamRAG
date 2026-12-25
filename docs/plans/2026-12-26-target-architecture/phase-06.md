# Phase 6: Graph store

Decisions: D-34 and D-35, read in full first. Rows that bound this phase: D-33 (`via`, confidence), D-22 (what leaves later).
Gate before phase 7: the lint test on private access passes and `check_invariants()` exists.

| Package | Owns |
|---|---|
| P06-a | The store and the values: `graph.py`, `models.py`, the language table and name sets, removal of `workspace.py` |
| P06-b | The writer: everything under `bridge/`, the two resolver helpers, the extractor and the parser wrapper |
| P06-c | The analyses and their readers: new `analysis.py`, `mcp_tools/`, the dashboard |
| P06-d | Save, load, ping and `status`: `storage/memory.py`, `daemon.py`, `cli.py`, the edit hook; the lint test |

They run at the same time in one working copy; no file is in two packages. Line numbers are of commit `43eb0841` and phases
1 to 5 moved code, so find things by name. If a listed file or line is already gone, skip it and say so.
`$PY = .venv/bin/python` (`python` is not on PATH). Never run `git stash`,
`checkout`, `clean`, `reset` or `restore`: other people's work is uncommitted here. Run greps with
`-I --exclude-dir=__pycache__`.

**Order inside the phase.** P06-a lands `models.py`, `graph.py`, `languages/table.py`, `languages/builtins.py` and
`languages/externals.py` first, complete, to the contract below. This is not additive: `properties` and the old names are
gone at once, so the tree is broken until all four packages are in. The others write their tests and code against the
contract meanwhile and never edit P06-a's files. Whoever finishes last runs the whole suite.

## State relied on (check first; report what is missing, do not build it)

- Phase 2: `streamrag/v2/` holds `__init__.py`, `debouncer.py`, `semantic_path.py`, `shadow_ast.py`, `versioned_graph.py`.
  `_versioned`, `_semantic_paths` and the `version` property stay. `scripts/*_graph.py`, `rescan`, sessions, embeddings and
  the old benchmarks are gone, so `workspace.py` has no importer left.
- Phase 4: ping has the field `dropped_links`, probably a fixed 0. `streamrag/__init__.py` exports only `__version__`.
- Phase 5: `mcp_tools/{table,errors,resolve,budget}.py` and `tests/test_mcp_tools/fakes.py` exist; `native.py` is gone.
  Phase 5 may have added `files()`, `has_file()` and a suffix lookup to `graph.py`; the last is `nodes_by_suffix` here.

## The contract (frozen)

```python
# streamrag/models.py: dataclasses and node_id only, no module constant
def node_id(file_path: str, kind: str, name: str) -> str          # sha256("file:kind:name")[:16]

class ASTEntity: ...      # type_context deleted; new, empty by default: typed_calls, ipc_calls, tags

@dataclass(frozen=True, slots=True)
class GraphNode:          # the first six stay positional
    id; type; name; file_path; line_start; line_end
    signature_hash = ""; structure_hash = ""
    calls = (); typed_calls = (); ipc_calls = (); uses = (); inherits = ()
    imports = ()          # ((module, name), ...)
    type_refs = (); params = (); decorators = (); tags = ()
    definitions = ()      # ((line_start, line_end), ...)
    @classmethod
    def from_entity(cls, file_path, entity) -> "GraphNode"
    @classmethod
    def from_record(cls, record: dict) -> "GraphNode"             # JSON lists become tuples, same helper

@dataclass(frozen=True, slots=True)
class GraphEdge:
    source_id; target_id; edge_type; via                          # no default: without via it is a TypeError
    @property
    def confidence(self) -> str                                   # derived, never stored

# streamrag/graph.py
NODE_TYPES = {"function", "class", "variable", "import", "module_code"}
EDGE_TYPES = {"calls", "imports", "inherits", "uses_type", "decorated_by"}
VIA_ORDER = ("import", "same-file", "inheritance", "type", "convention", "unique-name")   # best first
class LiquidGraph:                                                # must stay weak-referenceable
    add_node(node) -> None                 # full upsert; keeps the node's links
    remove_node(id) -> GraphNode | None
    add_edge(edge) -> bool                 # False only for a missing endpoint
    remove_edge(source, target, type) -> GraphEdge | None
    get_node(id)
    get_nodes_by_name(name); nodes_in_file(path); nodes_by_method(name); nodes_by_suffix(suffix)
    referrers(name)                        # nodes (not ids) that mention the last segment of name, as today
    get_all_nodes(); query_regex(pattern)
    files() -> list[str]; has_file(path) -> bool
    get_all_edges(); get_outgoing_edges(id); get_incoming_edges(id)
    node_count; edge_count; generation     # read-only integers
    compute_hash() -> str; check_invariants() -> None             # AssertionError naming the entry

# streamrag/languages/table.py
def is_test_file(rel_path) -> bool
SUPPORTED_EXTENSIONS                       # moved as it is; phase 12 deletes it (D-38)
# plus the unused-code rules as data, see P06-a step 4

# streamrag/languages/builtins.py:  PYTHON_BUILTINS, PYTHON_COMMON_METHODS   (today's BUILTINS, COMMON_ATTR_METHODS)
# streamrag/languages/externals.py: STDLIB_MODULES, KNOWN_EXTERNAL_PACKAGES, NODE_STDLIB_MODULES, KNOWN_RUST_CRATES,
#                                   JAVA_EXTERNAL_PREFIXES, unchanged; phase 8 deletes the file (D-33)

# streamrag/analysis.py (P06-c)
class Cycle(NamedTuple):  files: tuple[str, ...]; example: tuple[str, ...]
class Unused(NamedTuple): node: GraphNode; reason: str
find_cycles(graph, min_confidence="medium") -> tuple[Cycle, ...]
find_dead_code(graph) -> tuple[Unused, ...]
find_path(graph, source_id, target_id, max_depth=10) -> list[tuple[str, str | None]] | None
find_file_path(graph, source_file, target_file, max_depth=10) -> list[str] | None

# bridge (P06-b):  bridge.dropped_links: int = 0, set by the loader (P06-d), read by ping (P06-d)
```

Rules for all:

- Every method that returns several nodes orders them by `(file_path, line_start, id)`. The store knows nothing of tests.
- Confidence: `import`, `same-file`, `inheritance` high; `type`, `convention` medium; `unique-name` low.
- `nodes_by_suffix("run")` finds names that end in `.run`; pass the suffix without the dot. The node named `run` is not in it.
- A duplicate link is not a refusal: `add_edge` returns `True`, and keeps the link whose `via` ranks higher. Were it `False`,
  the loader would count duplicates as dropped.
- `generation` is a cache key inside the process. It is not the revision of D-18, is not saved and is not sent.

## Not in this phase

The new resolver, deletion of the ambiguity queue, `similarity.py`, `convention_resolvers.py` and the external lists (D-33,
phase 8); the union of duplicate definitions and `ChangeSet` (D-28, D-27, phase 8); `CodeChange` and `GraphOperation`
(phase 8); the extractor's own `_type_context` and what fills `typed_calls` (D-36, phase 7); `ipc_calls`, `tags`, the full
table (D-38, phase 12); `from_state` and the state file of D-39 (phase 11); the summary of D-40 (phase 14). The property
test of D-31 is phase 8; it calls `check_invariants()` from here.

---

## P06-a The store and the values

### Files

| | |
|---|---|
| modify | `streamrag/graph.py`, `streamrag/models.py`, `streamrag/languages/builtins.py`, `docs/architecture/modules/graph-model.md`, `docs/architecture/README.md` |
| create | `streamrag/languages/table.py`, `streamrag/languages/externals.py` |
| delete | `streamrag/workspace.py`, `tests/test_workspace.py` |
| tests, new | `tests/test_graph_store.py`, `tests/test_language_table.py` |
| tests, edit | `tests/test_graph.py`, `tests/test_graph_advanced.py`, `tests/test_models.py` |

### Tests first

`tests/test_graph_store.py`:

1. Assigning to a node or a link attribute raises `FrozenInstanceError`. The field names of `GraphNode` are exactly the 19 of
   D-34, in that order; none is `properties`. `GraphEdge` has four; without `via` it raises `TypeError`; setting `confidence` raises.
2. Every sequence field of a node from `from_entity` is a tuple, `imports` holds tuples, and changing the entity's lists
   afterwards changes nothing in the node.
3. `add_node` with type `klass`, `add_edge` with type `call` and `add_edge` with via `guess` raise `ValueError`.
4. For one triple, `unique-name` then `import` and `import` then `unique-name` both leave `import` in
   `get_outgoing_edges` and in `get_incoming_edges`; `edge_count` stays 1. Run it over every pair of the six values.
5. `add_edge` to a missing source or target returns `False` and stores nothing; a duplicate returns `True`.
6. Upsert: a node whose `calls` was `("a",)` replaced by one with `("b",)`: `referrers("a")` is empty, `referrers("b")` has it,
   the node's links stay. The same for a changed name, method index and import pairs.
7. `get_nodes_by_name` gives the same list in 20 subprocesses with `PYTHONHASHSEED` 0 to 19 (two files, two lines, one test file).
8. `compute_hash()` changes when only `line_start`, one `calls` entry or one link's `via` changes; it is equal for two
   insertion orders and after `GraphNode.from_record(json.loads(json.dumps(...)))`.
9. `query_regex("(")` and a 201-character pattern raise `ValueError` with a readable message, never `re.error`.
10. `check_invariants()` passes after a fixed-seed random sequence of the four mutations, and fails after the test corrupts one
    index. Build that attribute name at run time (`getattr(graph, "_" + "nodes")`), so P06-d's lint test stays clean.
11. `generation` grows by 1 on a real change, an upgraded `via` included; not on a refused link, an equal or weaker duplicate,
    an equal node or a missing id.

`tests/test_language_table.py`: the cases of `test_is_test_file_detection` (`tests/test_bridge.py:635`) for `is_test_file`, one
per language, plus the directory rule; `import streamrag.languages.table` and `import streamrag.extractor` each work in a fresh
process.

### Steps

1. **`models.py`** to the contract. One private helper turns a list into a tuple and pairs into tuples; both class methods use
   it. `from_entity` sets `definitions` to the entity's own one range; phase 8 fills it with every definition. The confidence map
   lives inside the property, because `grep -n "^[A-Z_]* *[:=]"` on this file must be empty. `CodeChange` and `GraphOperation` do
   not change.
2. **`graph.py`**, rewritten under 400 lines. Suggested shape: indexes are dicts used as ordered sets; links are
   `outgoing[source][(target, type)]` and `incoming[target][(source, type)]`, so the duplicate check is one lookup and
   `remove_edge` costs one step. One private function lists the names a node refers to; `add_node`, `remove_node` and
   `check_invariants` all use it. Leave no empty entry behind. `referrers` replaces `get_referrers` and the callers index.
   `check_invariants` rebuilds the expected indexes, compares, and checks that both link maps agree, no link dangles and both
   counters are right.
   Delete `get_node_by_name`, `get_nodes_by_file`, `get_referrers`, `index_references`, `get_callers_of`, `query`, `traverse`,
   `is_reachable`, `find_path_with_edges`, `snapshot`, `CONFIDENCE_ORDER` and the four `find_*` analyses with their two helpers.
   P06-c takes their code from `git show HEAD:streamrag/graph.py`.
3. **Name sets.** `BUILTINS` and `COMMON_ATTR_METHODS` go to `builtins.py` under the contract's names; the five external lists go
   to `externals.py` unchanged. If phase 5 put `MAX_SOURCE_BYTES` in `models.py`, move it to `languages/registry.py` (D-29's home
   for it), take that file into this package and tell its importers.
4. **`table.py`**, data and `is_test_file` only, no import from `streamrag`. A row per extension with its test-file patterns and
   its unused-code rules: entry decorators, framework name prefixes, JavaScript runtime globals (`models.py:258-296`), "a
   capitalised function is a component" for `.tsx` and `.jsx`, and the type-file rule (`graph.py:399-405`). `FRAMEWORK_*` and
   `JS_RUNTIME_GLOBALS` may stay named sets that rows refer to. The rules apply to the same files as today: globals and prefixes
   to every language, the type-file rule to every class. `test_` as a name prefix is a test file in every language today; keep it
   in every row. Phase 12 adds the other columns to this same table.
5. Delete `workspace.py`, its test and `WORKSPACE_MANIFEST_FILES`. D-35 names D-32 (phase 8) as their owner, but its own check
   needs them gone now. If anything still imports the module, stop and report.
6. **Tests.** `test_graph.py`: delete snapshot, `query`, traverse, reachability, path, dead-code and cycle tests, and
   `test_query_regex_with_type_filter`; tell P06-c, who ports the analysis cases. `test_graph_advanced.py`:
   `test_add_edge_to_nonexistent_nodes` flips; 98, 103 and 208-213 use the public API. `test_models.py`: node and link defaults,
   `node_id`; keep the `CodeChange` and `GraphOperation` tests.
7. **Docs.** `graph-model.md` describes what is built. In `README.md` only the lines on `graph.py`'s indexes and the node id
   change, plus what the other packages send you.

### Traps

- `nodes_in_file` runs for each reference while linking, and `get_all_nodes` now sorts. Keep the sorted list until the next
  change. Time `benchmarks/scale.py` before and after; report a slowdown over 5 percent.
- `languages/__init__` imports `base`, which imports `models`. `models.py` must import nothing from `streamrag`.
- A node's links survive an upsert. The bridge relies on it for edits and moved lines.

### Done when

- `$PY -m pytest tests/test_graph_store.py tests/test_language_table.py tests/test_graph.py tests/test_graph_advanced.py tests/test_models.py -q`
- `grep -n "def get_node_by_name\|def query(\|def traverse\|def is_reachable\|def get_callers_of\|def snapshot\|def clear_edges\|def find_" streamrag/graph.py` is empty
- `grep -n "tsx\|React\|def find_\|is_test_file" streamrag/graph.py` is empty; `wc -l < streamrag/graph.py` is under 400
- `grep -n "^[A-Z_]* *[:=]" streamrag/models.py` is empty; `ls streamrag/workspace.py` fails

---

## P06-b The bridge writes values

### Files

| | |
|---|---|
| modify | `streamrag/bridge/_original.py`, `streamrag/bridge/js_modules.py`, `streamrag/bridge/external_detector.py`, `streamrag/bridge/node_finder.py`, `streamrag/bridge/edge_creator.py`, `streamrag/bridge/edge_resolver.py`, `streamrag/convention_resolvers.py`, `streamrag/similarity.py`, `streamrag/extractor.py`, `streamrag/parsers/wrapper.py`, `docs/architecture/modules/name-resolution.md` |
| tests, new | `tests/test_bridge_values.py` |
| tests, edit | `tests/test_bridge.py`, `tests/test_bridge_edge_creator.py`, `tests/test_bridge_edge_resolver.py`, `tests/test_bridge_node_finder.py`, `tests/test_convention_resolvers.py`, `tests/test_similarity.py`, `tests/test_native_wrapper.py`, `tests/test_launch_regressions.py`, `tests/test_shadow_integration.py`, `tests/test_integration.py`, `tests/test_llm_resolution.py` |

### Tests first

`tests/test_bridge_values.py`:

1. Every link of a small Python project and a small TypeScript project has a `via` of the six. One case per row of the table below.
2. Blank lines inserted above a function: its lines and `definitions` move, links to and from it stay, `check_invariants()` passes.
3. A body edit that stops calling `a` and calls `b`: `referrers("a")` no longer holds the node.
4. After the first yield of `resolve_steps()`, apply an edit that only moves the lines of one file, drain the generator: that
   file's call links exist (trap 1).
5. Two functions added in one edit: each `add_node` operation carries its own entity's name.

### Steps

1. **`_original.py`, nodes.** `_generate_node_id` becomes `models.node_id`. The four literal constructors (536-554, 595-614,
   673-691, 841-852) become `GraphNode.from_entity(...)`. The body change (640-657) becomes one `add_node`; keep the removal of the
   four outgoing link kinds after it. `_refresh_line_numbers` uses `dataclasses.replace` with the new lines and `definitions`, only when
   they differ. Line 583 passes the properties of the last node of the loop for every added entity: build a small dictionary with
   `name`, `calls` and the two hashes from the entity itself.
   `renamed_from` is not a field of D-34, so it leaves the node here. It stays in `GraphOperation.properties` (702) until phase 8.
2. **`_original.py`, reads.** Private reads become public ones. `node.properties[...]` and `.get(...)` become fields, in
   `_link_import`, `_link_references`, `_resolve_receiver_to_file`, `_update_dependency_index`, `get_module_exports` and others.
   Where the old code walked `sorted(ids)`, sort by `n.id` again: some tie-breaks keep the first, and this phase changes no result.
   `resolve_steps` clears links by `remove_edge` over `list(get_all_edges())`. D-34 says a full relink starts from a new graph;
   that is D-31's `bulk()` in phase 8. The wrapper, the finder and the daemon hold this graph object, so do not swap it now.
   `get_referrers` (873) returned ids and `referrers` returns nodes: collect `n.id`.
   Delete `bridge.snapshot` (2230-2246).
3. **`_original.py`, links.** `_last_confidence` becomes `_last_via`. All `GraphEdge(` sites (574 to 1909) pass `via`:

   | How the target was found | `via` |
   |---|---|
   | JavaScript binding; receiver resolved to an imported file; exact name in an imported file; `_link_import`; star import; the ambiguity cache and `resolve_ambiguous_edge` (phase 8 deletes both) | `import` |
   | Exact name in the same file; SemanticPath | `same-file` |
   | `Class.method` on the class itself; `own_method` in JavaScript | `same-file` when the class is in the caller's file, else `import` |
   | A method found on an ancestor; `_find_in_parent_classes` | `inheritance` |
   | A convention resolver | `convention` |
   | Everything found by name alone: the lowercase-receiver step, closest path, suffix matches, a bare name taken as a method, any node of that name, both reverse import sweeps, `EdgeCreator`, `EdgeResolver` | `unique-name` |

   `_find_method` must say whether it stopped at the class or an ancestor. A class picked by name in a file that is not imported is
   `unique-name`. `_edge_exists` may stay for the counts, but call `add_edge` even when the link exists, or the better `via` is lost.
4. **`_original.py`, analyses.** `check_new_cycles` returns `[list(c.example) for c in analysis.find_cycles(self.graph) if file_path in c.files]`
   and `check_new_dead_code` the nodes of `analysis.find_dead_code` in that file. The daemon reads these shapes.
   Add `self.dropped_links = 0` in `__init__`; `processor.py:183-237` forwards reads and writes.
5. **The other bridge files.** `js_modules._node`: one `get_node(node_id(...))`; `params == ["export *"]` becomes
   `("export *",)`. `external_detector.py:155` takes the first of `get_nodes_by_name`. `node_finder.py:162` uses `nodes_in_file`.
   Imports of name sets follow the contract, here and in `extractor.py:7`; `is_test_file` and `SUPPORTED_EXTENSIONS` come from
   `languages.table`.
6. **`convention_resolvers.py`**: `can_resolve` and `resolve` take `(source_file, called_name, graph)`. The event resolver uses
   `graph.referrers(name)`, keeps nodes whose `calls` hold the exact name and visits them by id. `ConventionMatch.confidence` goes.
   Smallest correct change: phase 8 deletes the file. `similarity.py:89-92` reads fields.
7. `extractor.py:341` and `parsers/wrapper.py:209` stop passing `type_context`. The extractor's own `_type_context` stays for phase 7.
8. **Tests.** `test_bridge.py`: `query(name=..., entity_type=...)` becomes a small local helper over `get_nodes_by_name` and
   `get_all_nodes`; delete both snapshot tests (145 ff., 453 ff.) and `test_is_test_file_detection` (P06-a has it); 486 uses format 2,
   which is refused now; 673 expects `low`; 962 checks `via == "import"`; 1185-1202 use `nodes_by_method`.
   `test_launch_regressions.py:77-86` builds import nodes with a properties dictionary. `test_native_wrapper.py`: drop
   `type_context` (47, 83, 106). `test_integration.py:128` uses `nodes_in_file`; `test_llm_resolution.py:144` drops `query`; `test_convention_resolvers.py` builds a `LiquidGraph`.
9. **`name-resolution.md`**: `via` per step and the derived confidence, as built.

### Traps

1. `resolve_steps` (1238) links a node only if `get_node(node.id) is node`. A line refresh replaces the object, so a file whose
   lines moved during the relink would lose all its links. Take the current node by id and link it when it exists.
2. Labels change, links do not. Name guesses fall from medium to low, so `find_cycles` leaves them out by default; star imports
   and inherited methods rise to high. Say this in the hand-over. The accuracy run must not move.
3. The hook imports the bridge under the bare system `python3`: no new third-party import.
4. `except (ImportError, Exception): pass` around the SemanticPath block hides a wrong name. Test that path once without the `try`.

### Done when

- `$PY -m pytest tests/test_bridge_values.py tests/test_bridge.py tests/test_bridge_edge_creator.py tests/test_bridge_edge_resolver.py tests/test_bridge_node_finder.py tests/test_bridge_external_detector.py tests/test_bridge_semantic.py tests/test_convention_resolvers.py tests/test_similarity.py tests/test_native_wrapper.py tests/test_launch_regressions.py tests/test_shadow_integration.py tests/test_integration.py tests/test_js_modules.py tests/test_graph_accuracy.py tests/test_llm_resolution.py tests/test_extractor.py -q`
- `grep -rnE "graph\._[a-z]|_last_confidence|_generate_node_id|def snapshot|type_context=" streamrag/bridge streamrag/convention_resolvers.py streamrag/similarity.py streamrag/extractor.py streamrag/parsers/wrapper.py` is empty
- `grep -rn "\.properties" streamrag/bridge streamrag/convention_resolvers.py streamrag/similarity.py` is empty
- `$PY benchmarks/accuracy/run.py --check` passes (needs its downloads; say so if they are missing)

---

## P06-c Analyses leave the store

### Files

| | |
|---|---|
| create | `streamrag/analysis.py` |
| modify | `streamrag/mcp_tools/analysis.py`, `streamrag/mcp_tools/formatting.py`, `streamrag/mcp_tools/navigation.py`, `streamrag/mcp_tools/overview.py`, `streamrag/mcp_tools/visualization.py`, `streamrag/mcp_tools/resolve.py`, `streamrag/tui/data.py`, `streamrag/tui/views.py`, `docs/architecture/modules/mcp-tools.md`, `docs/architecture/modules/dashboard.md` |
| tests, new | `tests/test_analysis.py` |
| tests, edit | `tests/test_cycle_confidence.py`, `tests/test_dead_code_v3.py`, `tests/test_tui.py`, `tests/test_mcp_tools/fakes.py`, and in the same folder `test_analysis.py`, `test_formatting.py`, `test_navigation.py`, `test_overview.py`, `test_visualization.py`, `test_resolve.py`, `test_snippets.py`, `test_integration.py`, `test_mcp_server.py` |

### Tests first

`tests/test_analysis.py` (port the path, dead-code and cycle cases of `git show HEAD:tests/test_graph.py`, lines 306 on):

1. Three files linked pairwise both ways: one `Cycle`, `files` has three entries, `example` has three, first equal to last.
2. 200 random graphs of up to 7 files, fixed seed: the components equal the classes of mutual reachability of two or more files,
   computed by plain closure. `example` is a real closed walk through `files[0]`, and no shorter one through it exists.
3. `find_cycles(graph, min_confidence="hgih")` raises `ValueError` naming the three values.
4. Two calls run the algorithm once (count calls of the inner function); after one `add_edge` it runs again; other arguments and
   a second graph share nothing; the memo does not keep a dropped graph alive.
5. A link that touches a test file, at either end, makes no cycle. A `unique-name` cycle shows only at `low`.
6. `find_path`: `(node_id, link type)` pairs, last `None`; `None` without a path, for an unknown id and beyond `max_depth`; source equal
   to target gives one pair. The same path in 3 processes with different `PYTHONHASHSEED`.
7. A chain of 1,500 files with a back edge gives one component without recursion.
8. Each `Unused.reason` is a non-empty phrase; results are ordered by `(file_path, line_start, id)`.

### Steps

1. **`streamrag/analysis.py`**, public graph API only, exactly four public functions.
   - One private breadth-first helper with a parent map, `neighbours` as a function, neighbours in sorted order. Both path functions
     and the cycle example use it. It is the only breadth-first search in this file, so the walk up the parent classes in
     `_is_polymorphic_override` (`graph.py:462-522`) uses it too, with depth 5.
   - `find_cycles`: file adjacency from links whose confidence is at or above the level, without test files; iterative Tarjan;
     components of two or more; sorted by `files`. Return tuples.
   - `find_dead_code(graph)`: moved from `graph.py:362-546`, without the rule arguments, the glob patterns and the workspace
     branches. Rules come from `languages/table.py`. "Prefer the class in the same file" falls back to the first of `get_nodes_by_name`.
   - Memo for `find_cycles` and `find_dead_code`: `WeakKeyDictionary`, graph to generation and results per argument tuple. Paths have none.
2. **`mcp_tools/analysis.py`** calls these. `find_cycles` prints per component the file count, the example and the files the example
   leaves out; `find_dead_code` prints the reason; both keep "showing N of M" from `budget.py`. `find_path` prints name, type, file and
   line per node and between nodes the link type with its `via` (D-16), read from `get_outgoing_edges`.
   Phase 5 may name a local import `analysis`; the two modules share a name, so import functions, not the module.
3. **The other tool files**: `nodes_in_file`, `nodes_by_suffix`, `referrers` (nodes now, not ids), `edge.via` and `edge.confidence`.
   `resolve.py`: `is_test_file` from the table if its order uses it; `query_regex` raises `ValueError`, which becomes `BadArguments`;
   drop its own pattern check if it repeats the store's. Run
   `grep -rlE "get_nodes_by_file|get_node_by_name|get_referrers|find_by_suffix|find_path_with_edges|\.properties|_is_test_file" streamrag/mcp_tools`
   for files phase 5 added; they belong to this package.
4. **Dashboard.** `tui/data.py`: `"cycles": [{"files": [...], "example": [...]}]`, still cut at `MAX_ROWS`; `"unused"` keeps its shape.
   `tui/views.py:104-105` joins `c["example"]` and adds "(N files)" when the component is larger. `tui/app.py:167` and `cli.py:84` take
   only `len()` and need no change.
5. **Tests.** `test_cycle_confidence.py`: links with `via` in place of confidence strings; delete the `import_backed_only`, missing
   confidence, `cmd_cycles` and `CONFIDENCE_ORDER` tests. `test_dead_code_v3.py`: delete the workspace, glob and custom or empty
   decorator classes, whose arguments are gone. `test_tui.py:52` reads `c["files"]`. `test_overview.py:418` puts an empty file into an
   index: use the bridge's file status of D-14. Test helpers that took `properties=` take fields.

### Done when

- `$PY -m pytest tests/test_analysis.py tests/test_cycle_confidence.py tests/test_dead_code_v3.py tests/test_tui.py tests/test_mcp_tools -q`
- `grep -nE "graph\._[a-z]" streamrag/analysis.py` and `grep -rnE "graph\.(find_|traverse)|get_nodes_by_file|\.properties" streamrag/mcp_tools streamrag/tui` are empty
- `$PY -c "import inspect, streamrag.analysis as a; print(sorted(n for n, f in inspect.getmembers(a, inspect.isfunction) if f.__module__ == a.__name__ and n[0] != '_'))"` prints the four names

---

## P06-d Save, load, ping, status and the lint test

### Files

| | |
|---|---|
| modify | `streamrag/storage/memory.py`, `streamrag/v2/versioned_graph.py`, `streamrag/v2/__init__.py`, `streamrag/daemon.py`, `streamrag/cli.py`, `hooks/scripts/on_file_change.py`, `docs/architecture/modules/storage.md` |
| tests, new | `tests/test_graph_access.py` |
| tests, edit | `tests/test_storage_memory.py`, `tests/test_storage.py`, `tests/v2/test_versioned_graph.py`, `tests/test_daemon.py`, `tests/test_cli.py`, `tests/test_hooks.py`, `tests/test_multilang_integration.py` |

### Tests first

1. `tests/test_graph_access.py`:
   - `graph\._[a-z]` over `git ls-files "*.py"` plus untracked files, fails with file and line for any hit outside `streamrag/graph.py`.
     Build the pattern from parts so that the test does not match itself. `docs/` is out of scope.
   - An `ast` check for aliases: take the underscore names in `vars(LiquidGraph())` and fail on `x._that_name` outside `graph.py` unless
     `x` is `self`. When another class owns the same name, allow that file with a comment.
2. `test_storage_memory.py`: a node saved, passed through JSON and loaded equals the original, `imports` included; links keep `via`;
   a file with one dangling link loads and `bridge.dropped_links == 1`; a duplicate link is not counted; an unknown node type is a corrupt file.
3. `test_storage.py`: formats 3 and 999 and a file without the key raise `ValueError`.
4. `test_daemon.py`: ping has `dropped_links`, 0 on a clean graph and 1 after loading the file with one dangling link.
5. `test_cli.py`: `status` prints one line about dropped links when the count is above 0 and nothing when it is 0; `--json` is unchanged.

### Steps

1. **`storage/memory.py`.** Save every field of a node by name and links as the four fields, through the public API. Load with
   `GraphNode.from_record` and `add_edge`, count the `False` returns into `bridge.dropped_links`. The shape changed, so
   `CURRENT_FORMAT_VERSION` becomes 4 and any other number is refused: the project indexes once more. Everything else in the
   file stays, `graph_version` and `version_vector` included (phase 9). Correct the docstrings.
   **Tell the lead:** phase 7 raises the number too, so it must use 5. The file of phase 11 has a new key, `format`.
2. **`v2/versioned_graph.py`.** `AISessionManager.start_session` calls `graph.snapshot()`. Phase 2 removed its callers: delete
   `AISession`, `SessionResult` and `AISessionManager`, the name `AISessionManager` in `streamrag/v2/__init__.py`,
   and tests 105 to the end. `VersionedGraph` stays until phase 9.
3. **`daemon.py`.** `dropped_links` in ping reads the bridge. Rename lookups; `SUPPORTED_EXTENSIONS` comes from `languages.table` if
   still imported. The new-cycle warning, if phase 3 left it, reads `check_new_cycles`, whose shape P06-b keeps.
4. **`cli.py`** `cmd_status`: one line from ping, such as "1 saved link pointed at a missing symbol and was dropped". Phase 13 redesigns
   the command; keep this to a few lines.
5. **`hooks/scripts/on_file_change.py:19`**: import from `languages.table`. Check it with the system `python3 -c "import sys; sys.path.insert(0, '.'); import streamrag.languages.table"`.
   `op.properties` (129-131) is an operation and stays.
6. **Tests.** `test_hooks.py:246-262` and `test_multilang_integration.py:23-36, 392-393, 419` use the public API.
   `test_storage_memory.py`: `_sample_node` and `_sample_edge` take fields; tests that add a link to a node they never add must add the node.
7. **`storage.md`**: the saved fields, the format number, dropped links.

### Traps

- The lint test is the phase gate. It flags the other packages' files until they finish, so run it last.
- `git ls-files` leaves out new files of this phase; add `git ls-files --others --exclude-standard "*.py"`.
- `rg` or `grep` for `properties` still finds `GraphOperation.properties`. That is right until phase 8.

### Done when

- `$PY -m pytest tests/test_graph_access.py tests/test_storage_memory.py tests/test_storage.py tests/v2 tests/test_daemon.py tests/test_cli.py tests/test_hooks.py tests/test_multilang_integration.py -q`
- `grep -rnE "graph\._[a-z]" streamrag hooks scripts --include=*.py | grep -v "^streamrag/graph.py"` is empty
- `grep -rnE "\.snapshot\(\)" streamrag hooks scripts --include=*.py` is empty

---

## End of phase (whoever finishes last)

- `$PY -m pytest tests/ -q`
- `grep -rnI --exclude-dir=__pycache__ "workspace_map\|WORKSPACE_MANIFEST_FILES\|_is_test_file\|find_path_with_edges" streamrag` is empty
- `grep -rnIE --exclude-dir=__pycache__ "get_nodes_by_file|get_node_by_name|get_referrers|index_references|get_callers_of|find_by_suffix" streamrag hooks scripts tests` is empty
- `$PY benchmarks/accuracy/run.py --check`

## For the lead

- `CLAUDE.md` gets no edit here. Its layout table needs a row for `streamrag/analysis.py` (D-43); that is the user's file, so
  leave it to the guide phase with the user's agreement.
- Phase 8 finds `workspace.py` gone and `renamed_from` only on operations; it has less to delete than D-22 and D-32 say.
