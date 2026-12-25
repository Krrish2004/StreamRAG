# Phase 8: Bridge (D-24, D-27, D-28, D-30, D-31, D-32, D-33, and the last two items of D-22 due here)

Repository: `<repo>`. The text of `docs/architecture/decisions.md` wins over this plan. `O` =
`streamrag/bridge/_original.py`; line numbers are those of commit `43eb0841` and will have shifted, so find code by name.

| Package | What | Runs |
|---|---|---|
| P08-a | Evidence: module index, JavaScript modules, the rules of D-33, extractors that emit every call | with b and c |
| P08-b | Update and link: `extract`, `apply`, `remove`, `bulk`, `relink_pending`, `link_node`, change records, deletion of the old bridge and of `semantic_path.py` | with a and c |
| P08-c | Callers: daemon, storage, impact tool, hook, and their tests | with a and b |
| P08-d | Gate: property test, nine probes, contract tests, accuracy baseline, guide | after a, b, c |

a, b and c share one working copy and build at the same time against the interface pinned below. Write to the interface, not to
what you see in another package's half-written file. The full suite is red until all three are in; that is expected. Prove your own
test files, then rerun them when the others have landed. Do not edit another package's file while it is being built. P08-d
starts when the other three are finished; if its tests expose a defect in one of their files, the P08-d engineer corrects it there
and reports the change. Do not use `git stash`, `git checkout` or `git reset` in the shared copy: they destroy the others' work.
Use your own temporary home for tests that start processes.

## State this phase starts from (check it first)

- Phase 2: `streamrag/v2` holds only `__init__.py`, `debouncer.py`, `semantic_path.py`, `versioned_graph.py` (`shadow_ast.py` left in
  phase 7). `gating`, `embeddings`, `agent`, `smart_query.py`, unregistered hook scripts, old benchmarks and their tests are gone.
- Phase 3: `streamrag/__init__.py` is a docstring and `__version__`. It exports nothing, so it needs no edit here.
- Phase 4: protocol 1, `streamrag/ipc.py`, notices. `relink_pending` and similar cases are expected failures.
- Phase 5: tools take `ToolContext`. They may hold a small bridging version of `exports`, `content_hash` or `is_current` in the old bridge.
- Phase 6: frozen `GraphNode` (no `properties`, sequences are tuples, fields `typed_calls`, `ipc_calls`, `tags`, `definitions`) and
  `GraphEdge(source_id, target_id, edge_type, via)` with a derived `confidence`. `add_edge` keeps the better `via` and returns `False` on a
  missing endpoint. Lookups `nodes_in_file`, `nodes_by_method`, `nodes_by_suffix`, `referrers`, `files`, `has_file`. No `clear_edges`, no
  `snapshot`. `check_invariants()`, `generation`. `is_test_file` in `streamrag/languages/table.py`; name sets in `streamrag/languages/builtins.py`.
- Phase 7: `ExtractionResult(status, entities, reason, tier)` in `models.py`; the guard `registry.extract(file_path, source)`, which never
  raises; Python extractor `streamrag/languages/python.py` (`streamrag/extractor.py` is gone) with no name filtering, relative imports with
  their dots, and `typed_calls`; failed attempts remembered by hash.
- `streamrag/daemon.py` is still ONE file. Phase 9 splits it. Do not split it.

Read the actual signatures before you start; adapt your side, never re-add an old API. If a file listed "delete" is already gone, go on.

### Names that stay until phase 9, and why two greps are not empty yet

- The daemon command `process_change` with its handler, `get_session_changes`, `debouncer.py`, `versioned_graph.py`, the bridge member
  `_versioned`, the property `version` and the saved keys `graph_version` and `version_vector` leave in phase 9 (Order of work). The bridge
  METHOD `process_change` leaves now. So D-27's grep on `process_change` is run in this phase as `grep -rn "\.process_change("`.
- The bridge creates `_versioned` itself in its constructor and puts the two keys in `export_state()`. Nothing outside
  `streamrag/bridge/` reads or sets it, so the lint test on `bridge\._[a-z]` needs no exception.

## Pinned interface

### `streamrag/bridge/modules.py` (P08-a)

```python
class ModuleIndex:
    def __init__(self, project_root: str = "") -> None: ...   # reads tsconfig.json / package.json once
    def add(self, file: str) -> None: ...
    def remove(self, file: str) -> None: ...
    def resolve(self, module: str, importer: str) -> str | None: ...
    def names_of(self, file: str) -> frozenset[str]: ...      # every module name `file` answers to, aliases included
```

### `streamrag/bridge/resolve.py` (P08-a): plain functions, no class with state

```python
class Found(NamedTuple):  node: GraphNode; via: str

def resolve_reference(node, name, kind, graph, modules, cache) -> Found | None
    # kind: "calls" | "typed_calls" | "inherits" | "type_refs" | "decorators"
def resolve_convention(name, graph) -> Found | None            # ipc_calls only
def resolve_import(node, graph, modules, cache) -> list[Found]  # an import node; a star gives every export; sorted by node id
def exports(file, graph, modules, cache) -> list[str]
```

`cache` is a plain dict the caller creates for one batch in which no node changes, and throws away. That is the "imported files per file per
revision" cache of D-31 without scratch state on an object.

**Purity rule, the base of D-31.** Every answer is a function of the graph's NODES and the module index. No rule reads a link. Today
`_get_imported_file_paths` (O:1404), `_resolve_receiver_to_file` (O:1422), `_follow_import_chain` (O:1277) and `_find_method` (O:1931) read
links, which is why link order changes the result. Imports, re-exports and base classes are followed through `imports` and `inherits`.

### `streamrag/bridge/link.py` (P08-b)

`link_node(node, graph, modules, cache) -> bool` drops the node's outgoing links and creates them again; true when the set changed. Decisions.md
writes `link_node(node)` for short. Call it as `link.link_node(...)` so that tests can patch it.

### `streamrag/models.py` (P08-b)

```python
def node_id(file: str, kind: str, name: str) -> str          # sha256("file:kind:name")[:16]

class Change(NamedTuple):  kind: str; name: str; line: int
class Caller(NamedTuple):  name: str; file: str; line: int
@dataclass(frozen=True)
class Breaking:  name; kind; reason ("removed"|"renamed"|"file_removed"); new_name: str | None; file;
                 callers: tuple[Caller, ...]; importers: tuple[Caller, ...]
@dataclass(frozen=True)
class ChangeSet: file: str; revision: int; status: str; reason: str
                 added, changed, removed: tuple[Change, ...]; breaking: tuple[Breaking, ...]
                 warnings: tuple[str, ...]; deferred: int
```

`status`: `applied | unchanged | failed | unsupported`. `reason`: empty for the first two, a reason of D-29, or `internal`.
`CodeChange` and `GraphOperation` are deleted. No upper-case constant goes into `models.py` (D-35).

### `streamrag.bridge` (P08-b), class in `bridge/update.py`

```python
content_hash(data: bytes) -> str                                  # module function, sha256, first 16 hex characters
DeltaGraphBridge(graph=None, registry=None, project_root="")
extract(rel_path, text) -> ExtractionResult                       # registry guard; any thread; reads no graph
apply(rel_path, content_hash, result) -> ChangeSet
reconcile(rel_path, text) -> ChangeSet                            # apply(p, content_hash(text.encode("utf-8")), extract(p, text)); tests only
remove(rel_path) -> ChangeSet
bulk()                                                            # context manager
relink_pending(max_nodes: int) -> int                             # what is left
pending_relinks: int                                              # property
is_current(rel_path, content_hash) -> bool
tracked_files() -> frozenset[str]
failed_files() -> dict[str, str]                                  # path -> reason
link_failures() -> dict[str, str]                                 # node id -> message
affected_files(rel_path, depth=3, entity=None) -> {"direct": [...], "transitive": [...]}
exports(rel_path) -> list[str]
revision: int; epoch: str                                         # properties; epoch is 12 random hex characters
export_state() -> dict                                            # RuntimeError while pending_relinks > 0
from_state(state, registry, project_root="") -> DeltaGraphBridge  # classmethod
graph: LiquidGraph; version: int (until phase 9)
```

`project_root` is needed by `ModuleIndex` for its manifests. `bridge/constants.py`: `RELINK_BUDGET = 500`, `RELINK_SLICE = 200`,
`MAX_RELINK_ATTEMPTS = 3`, nothing else, each imported by another file.

**Bulk.** Inside `with bridge.bulk():` `apply` stores nodes and hashes, makes no link and leaves the revision alone. The exit puts every node on the
queue, adds 1 when a node changed, and returns at once. The caller drains: `while bridge.relink_pending(RELINK_SLICE): ...`.

**State record.** `{"nodes": [...], "edges": [... each with "via"], "files": {path: {"hash", "tier"}}, "revision": int, "epoch": str,
"graph_version": int, "version_vector": {...}}`; the last two until phase 9. Not in it: source text, module index, dependency index,
statistics, relink queue. The stamp, `project_path` and `saved_at` belong to storage.

---

## P08-a Evidence: module index, JavaScript modules, rules, unfiltered calls

**Decisions.** D-32 whole; D-33 whole; the resolver part of D-31.

**Files.**
- Create `streamrag/bridge/modules.py`, `streamrag/bridge/resolve.py`, `tests/test_module_index.py`, `tests/test_resolver.py`.
- Modify `streamrag/bridge/js_modules.py`, `streamrag/languages/table.py`, `streamrag/languages/builtins.py`,
  `streamrag/languages/regex_base.py`, `streamrag/languages/react_ast.py`, `streamrag/languages/rust_ast.py`, `streamrag/parsers/wrapper.py`,
  `parsers/typescript/src/parser.ts`, `parsers/typescript/dist/server.js`, `tests/test_js_modules.py`, `tests/test_regex_base.py`,
  `tests/test_react_extractor.py`, `tests/test_react_ast_extractor.py`, `tests/test_rust_extractor.py`, `tests/test_c_extractor.py`,
  `tests/test_native_wrapper.py`, `tests/test_typescript_native.py`.
- Delete `streamrag/similarity.py`, `streamrag/convention_resolvers.py`, `streamrag/workspace.py`, `tests/test_similarity.py`,
  `tests/test_convention_resolvers.py`, `tests/test_workspace.py`.

### Steps

1. **`ModuleIndex`** (replaces O:99-100, 161-165, 2044-2075, 2197-2201). Name to set of files. Register every dotted suffix as O:2044-2067 does, with
   `__init__`, `index`, `mod` also under the folder name.
   - One file resolves. Several: drop a `.pyi` whose `.py` is in the set, then take the longest directory prefix shared with the importer
     (whole path components, directories only); a tie gives `None`.
   - A leading dot is resolved against the importer's directory and matches exactly one path: `from .b import c` in `src/pkg/a.py` is
     `src/pkg/b.py`. No suffix matching for relative imports.
   - Filter candidates by the importer's language family, so a Python `import util` never meets `util.ts`. The importer is not a candidate
     (`json.py` containing `import json`).
   - `remove` discards from the sets, nothing else. No other code writes the index.
2. **JavaScript config.** Root `tsconfig.json` `compilerOptions.paths` and `baseUrl`, following a relative `extends`, tolerating comments and trailing
   commas. `package.json` `workspaces` (list or `{packages: [...]}`, globs): package name to folder, then `types`/`main`/`src/index.*`/`index.*`
   when indexed. A malformed file is logged and treated as absent. Never leave `project_root`. Read once; an edit takes effect at the next start.
3. **`js_modules.py`.** `JsModules(graph, modules)`, no bridge reference. Remove `ALIASES` and the suffix guess (:46-48). `binding` (:109-114) returns the
   import node for ANY import, so a package import is known to be external. The default-export fallback (:106 and O:1317) stays only for an import
   written as a default import. Use public graph lookups. Keep the cycle guard. A star re-export is recognised by `params == ("export *",)`: tuples now.
   Import shapes differ per tier until phase 12 (D-38): check what each tier emits for `import x from './y'` and recognise that shape.
4. **`resolve_reference`**. The first rule that applies ends the search, with a link or with none.

   Bare name `x` in file F:

   | Order | Rule | via |
   |---|---|---|
   | 1 | F has a module-level definition `x`, builtin name or not | `same-file` |
   | 2 | An import node of F binds `x`, or a star import of F names a project file whose `exports` contain `x`. Look the module up, follow re-exports with a visited set. Bound but not found: stop, no link | `import` |
   | 3 | `x` is in the builtin set of F's language: stop | none |
   | 4 | `unique-name` | `unique-name` |

   Dotted name `R.m` in file F:

   | Order | Rule | via |
   |---|---|---|
   | 1 | `R` is a class by bare rules 1 and 2. Own method `m`: the `via` that found the class. Else walk `inherits` with a visited set. Else stop | that `via`, or `inheritance` |
   | 2 | `R` is import-bound to a project module: `m` in that file. Import-bound to anything else: stop | `import` |
   | 3 | The name is in `typed_calls`: `Type` found by rule 1 | `type` |
   | 4 | `m` is in the builtin-method set of the language: stop | none |
   | 5 | js family: stop. Others: `unique-name` over functions named `m` or ending in `.m` | `unique-name` |

   - `unique-name`: candidates of the expected kind in the same language family; no candidate in a test file unless F is one (`is_test_file`);
     exactly one links.
   - **JS/TS bare names never reach rule 4 here, in any file.** D-33 allows it in a file with no import and no export statement, but the graph stores no
     export statement, so such a file cannot be told from a module that only exports. Omitting is allowed, inventing is not. Report this.
   - Kinds: `calls` and `decorators` accept function then class; `inherits` and `type_refs` accept class. The same rules serve all.
   - Resolve a base class in the file of the class that names it. Guard against a base that resolves to its own class.
   - Nested functions are `f.g`: then the first segment is a function, not a class, and rule 1 does not apply.
5. **`resolve_convention`**: a name from `ipc_calls` links to the one Rust function of that name decorated `command` or `tauri::command`, `via = convention`, and
   no other rule is tried. It is the only link across families. Move the useful Tauri cases of `tests/test_convention_resolvers.py` into
   `test_resolver.py`; the event and barrel cases go.
6. **`resolve_import` and `exports`.** No by-name fallback (O:1372-1402), no reverse sweep. `exports` is D-27's definition: Python `__all__` when the file defines it
   (read the names as today's `get_module_exports` does, O:2204), else module-level functions, classes and variables without a leading `_`; other languages
   their top-level definitions. A name in `__all__` that the file itself imports is followed to its definition. Guard star cycles.
7. **Extractors apply no list to `calls`** (D-33; Python was done in phase 7). Remove the builtin and common-method tests from the call collection in
   `regex_base.py` (`_extract_calls_from_body`), `react_ast.py`, `rust_ast.py` and `parser.ts` (`isBuiltinCall`, :155, :164), then `npm run build` in
   `parsers/typescript` and commit `dist/server.js`. Keep keyword filters and the regex tier's filter on DECLARATIONS (`_get_builtin_names` there stops
   `parseInt(x) {` becoming a function). `parsers/rust` and `parsers/java` are not shipped or are deleted in phase 12: leave them.
   The tests that assert `useState`, `console.log`, `push`, `printf` or `println` are absent from `calls` now assert that they are present.
8. **`ipc_calls`.** The string of `invoke('name')` goes into `ipc_calls` for the js family and nowhere else. Matching of `emit`, `listen`, `on`, `once`, `dispatch` is deleted with
   the event resolver (D-38 ties the two). Places: `regex_base.py:136-141,170-185,399-400`, `react_ast.py:882,940-942,958-981`,
   `rust_ast.py:1012-1020,1036+`, `parsers/wrapper.py:23-25,140,162-182`. This must be now: a literal left in `calls` would link by `unique-name` to an unrelated Rust
   function. The four `emit` tests in `test_rust_extractor.py:332-406` become one test that no string literal is in `calls` or `ipc_calls`.
9. **`table.py`**: if missing, add the public lookups `family(path)`, `builtins(path)` and `builtin_methods(path)` over the extensions, `.mts` and `.cts` included.
   Families are those of D-38 (`python`, `js`, `rust`, `c` for C and C++, `java`). Phase 12 turns this into the full table; add no other column.
10. Delete `NODE_STDLIB_MODULES`, `STDLIB_MODULES`, `KNOWN_EXTERNAL_PACKAGES`, `KNOWN_RUST_CRATES`, `JAVA_EXTERNAL_PREFIXES`, `WORKSPACE_MANIFEST_FILES` wherever phase 6
    left them under `streamrag/languages/`. If they are still in `models.py`, P08-b deletes them.
11. Delete the three source modules and their tests after a grep for importers.

### Tests first

- `test_module_index.py`: both orders of `x/util.py`, `y/util.py`; `x/a.py` to `x/util.py`; `z/a.py` to `None`; after removing `y/util.py`, `z/a.py` to `x/util.py`;
  `.py` with `.pyi`; `from .b`; `paths`, `baseUrl`, comments, malformed file; workspace package; other family does not collide.
- `test_resolver.py`: a `LiquidGraph` with nodes only (no links, no bridge). One test per rule: inherited method `inheritance`; annotated receiver `type`; written `Type.m`
  `import` or `same-file`; `obj.send()` with one `send` in Python `unique-name`, with two none, in TypeScript none; the only candidate in `tests/` none;
  `x.append(1)` with one project `append` none; `invoke('get_users')` `convention`, without the attribute none; bound but missing none. One test adds unrelated links
  and gets the same answers.
- `test_js_modules.py`: port `callers()` to `with bridge.bulk(): bridge.reconcile(...)` and a drain. A missing named import makes no link though the module has a
  default; `api.loadUsers()` with `api` from npm makes none. Take over `test_every_line_of_a_large_barrel_file_is_followed` from
  `tests/test_launch_regressions.py:75` (P08-c removes it there). Starting Node here stays until `index_project` exists (phase 9).

---

## P08-b Update and link

**Decisions.** D-27, D-28, D-30, D-31 (linker, relink rules, budget, queue), D-24, D-33 (`via` on every link), D-22 (`semantic_path.py`, `renamed_from`).

**Files.**
- Create `streamrag/bridge/update.py`, `streamrag/bridge/link.py`, `tests/test_bridge_reconcile.py`, `tests/test_bridge_link.py`, `tests/test_bridge_surface.py`.
- Modify `streamrag/bridge/__init__.py`, `streamrag/bridge/constants.py`, `streamrag/models.py`, `streamrag/graph.py`, `streamrag/v2/__init__.py`,
  `streamrag/v2/versioned_graph.py`, `tests/conftest.py`, `tests/test_bridge.py`, `tests/test_graph.py`, `tests/test_graph_accuracy.py`, `tests/test_integration.py`,
  `tests/test_multilang_integration.py`, `tests/test_models.py`, `tests/test_cycle_confidence.py`, `tests/test_impact_structured.py`,
  `tests/v2/test_versioned_graph.py`.
- Delete `streamrag/bridge/_original.py`, `processor.py`, `node_finder.py`, `edge_creator.py`, `edge_resolver.py`, `external_detector.py` (all in `streamrag/bridge/`),
  `streamrag/v2/semantic_path.py`, `tests/v2/test_semantic_path.py`, and in `tests/`: `test_bridge_batching.py`, `test_bridge_edge_creator.py`,
  `test_bridge_edge_resolver.py`, `test_bridge_external_detector.py`, `test_bridge_memory.py`, `test_bridge_node_finder.py`, `test_bridge_op_batch.py`,
  `test_bridge_processor.py`, `test_bridge_semantic.py`, `test_llm_resolution.py`.

### Steps

1. **`models.py` first**: the records above; delete `CodeChange`, `GraphOperation` and any external list left. `ASTEntity` needs `ipc_calls` and `typed_calls`, and
   `GraphNode.from_entity` copies both; add them if phases 6 and 7 did not. One `node_id`.
2. **`constants.py`**: the three limits, nothing else. The seven old constants go.
3. **Paths.** Absolute, `..`, backslash or empty raises `ValueError` in `extract`, `apply`, `remove`.
4. **Plan in `apply`** from the result and `graph.nodes_in_file(path)`. `apply` never parses and never sees text.
   - `failed`: touch nothing, keep the failed hash in memory, list it in `failed_files()`, status `failed` with the result's reason, revision unchanged.
     `unsupported`: remove the file's nodes, record the hash, not a failed file. `ok` clears the entry; `ok` with no entities removes the nodes.
   - An exception while planning: status `failed`, reason `internal`, logged with traceback, graph, revision and `is_current` unchanged.
   - Merge duplicates by `(kind, name)`: the last definition gives span and hashes; `calls`, `typed_calls`, `uses`, `type_refs` are unioned in order; `definitions` lists every
     range. Compare the unioned fields as well as the hashes, or a change in the first branch of an `if`/`else` is missed. Union `ipc_calls` too.
   - Imports: one node per bound name; two imports of one name (`try`/`except`) keep both pairs in `imports`. A star is `<module>.*`.
   - Same hashes, moved span: `add_node` with the new span; not in `changed`, not relinked, status `applied`, revision +1.
   - Nothing differs: `unchanged`, hash recorded, revision kept.
   - Compare hashes only when the stored tier equals the result's tier. On a tier change replace the nodes and list added and removed names only.
5. **Rename** (D-24). Functions and classes only; same parent scope; equal `structure_hash`; exactly one candidate on EACH side; sorted. No position rule. It sets `reason` and
   `new_name` in the breaking entry and nothing in the graph. Until phase 12 some extractors include the name in `structure_hash`: report, do not work around.
6. **Breaking.** Collect from incoming links before removal: import nodes into `importers`, the rest into `callers`, sorted by file, line, name. Same-file callers count.
   Sources removed in the same change do not. A name that still exists after the change is not breaking. `remove(path)` is the same code with no entities and reason
   `file_removed`, then drops hash, tier, failure and module-index entry.
7. **Apply** in one synchronous step after the plan is complete: nodes, module index, hash, tier, relink, then revision +1 once per call.
8. **`link.py`.** Links per node: `imports`, `calls` (from `calls`, `typed_calls`, `ipc_calls`), `inherits`, `uses_type`, `decorated_by`, no self-link. It is the only caller of
   `graph.add_edge` besides `from_state`. The three phases of `resolve_steps`, `_create_first_pass_edges`, `_resolve_pending_edges`, `_relink_dependents` and the reverse sweeps go.
9. **Which nodes to relink** after storing F, rules (a) to (d) of D-31:
   (a) added or changed nodes of F; (b) all nodes of F when its import bindings (module included) or module-level definition names changed; (c) for each definition name, import
   binding or export name gained or lost, `graph.referrers(last segment)` in other files; (d) when a class's `inherits` changed, nodes that mention it or a class below it
   as the first segment of a dotted name.
   The four rules miss cases that "equals a fresh build" needs. Add these, and report them:
   - F was added or removed as a file: import nodes anywhere whose module can name F (compare with `ModuleIndex.names_of(F)`; a relative module by its resolved path). Removing `y/util.py` can end a tie for a name that `y/util.py` never defined.
   - A relinked import node: the nodes of its file that mention its bound name as first or only segment (`from m import f as g`; `g()` is not a referrer of `f`).
   - A relinked class node: rule (d) for it, since its base may now resolve to another class.
   Repeat to a fixed point with a visited set, sort by id. Do not widen (a): a body-only edit of a method `get` with 50 mentions of `*.get` calls `link_node` once.
10. **Budget and queue.** At most `RELINK_BUDGET` nodes in one `apply`, F's own nodes first; the rest goes on the queue, `deferred` is their number. The queue is ordered and unique; a removed
    node leaves it.
11. **Link errors** are caught per node, logged with traceback, added to `warnings`, and the node is queued with an attempt count. After `MAX_RELINK_ATTEMPTS` it leaves the queue for
    `link_failures()`. One attempt per `relink_pending` call. It is tried again when its file is applied or a name it mentions comes or goes; success clears it.
    `relink_pending` never raises.
12. **`bulk()`** as pinned. Nested use raises `RuntimeError`. An exception in the block still ends the bulk state and queues what was stored.
13. **`affected_files`.** `direct`: other files with a link of any type into a node of the file, or into `entity` and `entity.*`. `transitive`: incoming `calls`, `imports`, `inherits`
    up to `depth` files away, without those in `direct`. Both sorted. `_dependency_index` and both `get_affected_files*` go.
14. **State.** `export_state()` raises `RuntimeError` while the queue is not empty and shares no list with the live graph. `from_state` uses `add_node` and `add_edge`, counts refused links,
    rebuilds `ModuleIndex` from `files`, restores revision and epoch (a new epoch when absent), links nothing, and raises `ValueError` on a malformed record.
15. **`graph.py`**: only the referrer index: keyed by the first AND the last segment, covering `typed_calls`, `ipc_calls` and the imported name of import nodes, exact after a
    replacement. `referrers(name)` keeps last-segment meaning; add a keyword or a second lookup for the first segment, with a test in `test_graph.py`. Skip what phase 6 did.
16. **`streamrag/v2`.** `semantic_path.py` goes; `v2/__init__.py` keeps only imports that still exist. `versioned_graph.py` imports `GraphOperation` and reads `renamed_from` (:151, :178): reduce it to
    what still has a reader: `version`, the per-file vector and `record(file_path)`, called once per change. Conflict types, `detect_conflicts`, `resolve_*` and any session class without a
    caller go. Keep `AISessionManager` only if the daemon still uses it.
17. `bridge/__init__.py` exports `DeltaGraphBridge` and `content_hash`. The docstring of `update.py` states the thread rules of D-27: `content_hash` and `extract` are pure; every other member runs on one
    thread; one writer; not re-entrant; no scratch state. Switch `__init__` over only when `update.py` and `link.py` import cleanly, and delete the old files in the same step. No file over 800 lines.

### Tests first

- `test_bridge_reconcile.py`: (f, g), broken, (f) leaves no g; syntax error gives `failed`/`syntax` with revision unchanged; comment line above `g` gives `applied`, empty lists, revision +1,
  `line_start` +1; same text twice `unchanged`; one extraction per `reconcile`; `if`/`else`; restart then removal; raising extractor and raising planner leave `compute_hash()`, `revision`,
  `is_current` unchanged; `extract` in a worker plus `apply` equals `reconcile`; tier change; both D-24 fixtures; file removal; two candidates in 20 subprocesses with different
  `PYTHONHASHSEED`; variable rename; `ValueError` for `/abs/x.py` and `../x.py`; state round trip; `export_state` with one queued node; `affected_files` with `entity`; `exports`.
- `test_bridge_link.py`: every link has one of the six `via`; `link_node` raising once is linked by the next `relink_pending`; raising always gives `pending_relinks == 0` after three calls and one
  `link_failures()` entry; 2,000 referrers: at most 500 inline, `deferred` is the rest, equal to a bulk build after draining; the `get` case; one test per extra rule of step 9.
- `test_bridge_surface.py`: the seven file names; no file over 800 lines; every upper-case name of `constants.py` is imported elsewhere; no `bridge\._[a-z]` in `streamrag`, `hooks`, `benchmarks`,
  `scripts`, `tests` outside `streamrag/bridge/`. Exclude `streamrag/parsers/`, `tests/test_native_wiring.py` and `tests/test_parser_cache.py`, whose `bridge` is the parser bridge (gone in phase 12).
  Red until P08-c is in.
- `test_bridge.py` (78 tests) is written against operations. Port behaviour that survives to `ChangeSet`; delete tests of statistics, index fields, snapshot, serialisation and by-name fallbacks
  (`test_name_collision_no_import_fallback`; `test_import_edge_reverse_resolution` becomes "definition indexed after its importer"). `test_graph_accuracy.py:15-24` uses `_bulk_loading` and
  `_file_contents`: rewrite its helpers once and drop the cache-eviction cases; P08-d builds the full property test.

---

## P08-c Callers: daemon, storage, impact tool and hook

**Decisions.** D-27 (public names only), the daemon's part of D-30 and D-31 (drain, notice, save rule, restart), D-28 and D-32 (no source text, no index in the saved state), the caller of D-24.
NOT here: one ingestion path, journal, off-loop parsing, split (phase 9); the hook's output (phase 10); the storage rules of D-39 (phase 11).

**Files.** Modify `streamrag/daemon.py`, `streamrag/storage/memory.py`, `streamrag/mcp_tools/analysis.py`, `hooks/scripts/on_file_change.py`, `tests/test_daemon.py`, `tests/test_auto_init.py`,
`tests/test_file_watcher.py`, `tests/test_launch_regressions.py`, `tests/test_live_mcp_integration.py`, `tests/test_storage.py`, `tests/test_storage_memory.py`, `tests/test_tui.py`,
`tests/test_visualization.py`, `tests/test_hooks.py`, `tests/performance/test_benchmarks.py`, `tests/test_mcp_tools/test_integration.py`, `tests/test_mcp_tools/test_analysis.py`,
`tests/test_mcp_tools/test_mcp_server.py`.

First command: `grep -rnE "CodeChange|GraphOperation|process_change|remove_file|resolve_all_edges|resolve_steps|get_affected_files|get_module_exports|extractor_registry|bridge\._[a-z]" streamrag hooks scripts benchmarks tests --include=*.py`.
Every hit outside `streamrag/bridge/`, `benchmarks/accuracy/` and the files of P08-a and P08-b is yours; if one is in a file nobody lists, say so before editing it.

### Steps

1. **Index** (`daemon.py:468-506`). When `tracked_files()` is empty: `with bridge.bulk():` extract and apply each file, then drain with `relink_pending(RELINK_SLICE)`, giving up the loop between files and
   between slices. State stays `indexing` until the queue is empty, and questions asked meanwhile get answers with the `indexing` notice. A restart uses no bulk: `remove` vanished files, apply only files
   that are not `is_current`. `note_local_package`, `_bulk_loading`, `resolve_steps` go. The index generator may be closed midway, so keep the `with` inside it.
2. **Applying a file** (`:508-547`, `:919-928`, `:1628-1640`, `:1710-1720`): read bytes, `content_hash(data)`, skip when `is_current`, then `bridge.apply(rel, hash, bridge.extract(rel, text))`. Never
   `reconcile`: D-27 forbids it to the daemon. It still runs on the loop; phase 9 moves `extract` to a worker and merges the paths. A `failed` change set is not an exception and is not logged twice.
3. **`bridge.remove`** in place of `remove_file` (`:487, 611, 1663`).
4. **Summary and feed** (`:930-963`, `_record_edit`): from `ChangeSet`: counts, and one BREAKING text per `Breaking`, with the new name for a rename and callers as `name (file:line)`. The path is made
   project-relative and checked for containment first: the bridge raises `ValueError` otherwise.
5. **Revision**: `bridge.revision` replaces `_graph_revision`. The dirty flag is separate and is set also when only a hash was recorded, or the file is parsed at every restart.
6. **Drain** after an edit in the same slices. The `relink_pending` notice counts `pending_relinks + len(link_failures())`; `failed_files` comes from `bridge.failed_files()`.
7. **Save**: skip while `bridge.pending_relinks`, also at shutdown; the next tick saves.
8. **Construction**: `DeltaGraphBridge(registry=..., project_root=...)` and `from_state(record, registry, project_root)`. `_enable_versioned_graph` goes. Session handlers use the bridge's public `version`.
9. **Storage** (`storage/memory.py`): `serialize_graph` and `deserialize_graph` become the stamp around `export_state()` and `from_state()`. Every underscore read, old key and old-format branch goes. Remove the saved
   epoch before `from_state`, so each start has a new one: keeping it safely needs the `final` mark of D-39 (phase 11). A record of an earlier phase without `files` loads as unusable, not as a crash.
   The functions keep their names until phase 11.
10. **`analyze_impact`** (`mcp_tools/analysis.py:87-150`): `affected_files(file, depth)` for a file, with `entity=` for a symbol; print `direct` and `transitive`. `depth` 1 to 10, default 3, else `bad_request` (D-46). No
    fallback path and no bare `except`. If phase 5 left bridging code for `exports`, `content_hash` or `is_current` in `mcp_tools`, use the public names. Remove expected-failure marks that waited for them.
11. **Hook**: delete `_fallback_process_change` with its imports. With no daemon print `{}` and exit 0. The rest is phase 10.
12. **Tests**: replace operation counts with `ChangeSet` or graph assertions. Delete tests of removed state keys, and `test_persisted_source_cache_supports_incremental_rename` in `test_live_mcp_integration.py` (D-42: it goes with
    D-28; the file goes when it is empty). Remove `test_every_line_of_a_large_barrel_file_is_followed` from `test_launch_regressions.py`.

New daemon tests: restart with one changed file calls `link_node` only for the nodes of rules (a) to (d) and never `bulk`; `get_callers` while a 1,000-file bulk drains answers with `indexing`; `relink_pending` appears and clears, and stays for a
failed node; no save while nodes are queued; a file removal through the watcher reports callers; a comment edit then a restart parses nothing; a file with a syntax error is parsed once per content; the saved
JSON has no source line and no module-index key.

---

## P08-d Gate: equality, probes, accuracy and guide

**Decisions.** The "Done when" of D-31 and D-33, the gate of phase 8, D-42 (contract tests), D-43 for two module pages. Needs a, b, c.

**Files.** Create `tests/test_incremental_equals_bulk.py`, `tests/test_resolution_probes.py`. Modify `benchmarks/accuracy/run.py`, `benchmarks/results/accuracy.json`, `tests/test_contracts.py`, `tests/contract_kit.py`,
`docs/architecture/README.md`, `docs/architecture/modules/update-pipeline.md`, `docs/architecture/modules/name-resolution.md`, `CLAUDE.md`.

### Steps

1. **Property test.** `random.Random(seed)`, fixed seeds, no new dependency. Fixture: `x/util.py`, `y/util.py`, a star import and a star of a star, a package re-exporting in `__init__.py`, `import f as g`, a base class in
   another file with an inherited call, a shadowed import, a name that gains and loses a second definition, a second definition of an existing method name, and a small JS set with `export *` and a renamed
   re-export (tree-sitter tier). Steps: edit body, add, rename, remove, insert a comment, remove and restore a file, break then fix, drain then restart through `export_state`/`from_state`. After each step
   `check_invariants()`; drain; compare sorted nodes with spans and sorted `(source, target, type, via)` with a fresh bulk build.
   - Compare only when every file parses: a broken file keeps nodes that a fresh build does not have.
   - Bulk in shuffled file orders gives equal graphs. Run some sequences with `RELINK_BUDGET` patched to 1.
   - On failure print seed and steps; leave the shrunk case as a named test.
2. **Nine probes**, each on the edit route and the bulk route with equal results, names and expected results exactly as D-31 lists them: `test_builtin_named_function`, `test_unknown_package_import`, `test_star_import`,
   `test_no_link_across_languages`, `test_dotted_call_on_package_import`, `test_rename_leaves_importing_caller_unlinked`, `test_link_counts_per_via`, `test_module_name_collision`,
   `test_local_definition_wins_over_import` (also after `from_state(export_state())`). Earlier sketches: `docs/plans/2026-12-26-target-architecture/probes/probe.py` and `probe2.py`. Add the case of D-33's last sentence:
   `foo` imported from `pkg/a.py`, which only defines `bar`, with `zzz/other.py:foo`: no link in a bulk build.
3. **Accuracy.** `benchmarks/results/accuracy.json` holds the committed baseline of phases 1 to 7; `--write`, `--check` and `--language` exist since phase 1. Port `build()` (:79-87) to `with bridge.bulk():` extract and apply, then
   `while bridge.relink_pending(RELINK_SLICE): pass`. Phase 9 moves it to `index_project`. Run `--check` against the OLD baseline first and keep its output.
   - Precision per project must not be below the old baseline. If it is, find the wrong links by `via` and fix the rule, never tune to one project.
   - `--check` may fail on F1 because guessing is gone: D-33 states that cost. Then `--write` the new baseline and record old value, new value and reason per project in the file and in your report.
   - The run downloads packages and needs jedi and Node. If it cannot run, say so and leave the old file. Never write invented numbers.
4. **Contract tests.** Remove the expected-failure marks this phase makes pass: BREAKING on rename and on file removal, `relink_pending`, a JavaScript named import missing from its module makes no link, a comment-only edit.
   Marks for `broken_callers`, `journal_truncated` (phase 9) and `fallback_parser` (phase 12) stay. Calls to the old bridge live in `contract_kit.py`.
5. **Guide.** The two module pages, the README text and limits rows on linking (no guessing in JavaScript, edits with only comments, the relink budget) and the `bridge/` rows of `CLAUDE.md` describe the code as built.
   Figures are phase 17. `decisions.md` is not edited.
6. Run the whole suite and every "Done when" of D-24, D-27, D-28, D-30, D-31, D-32, D-33, and report each. Known to complete later: the journal entry with the warning, "one extraction per `ingest`" and the command name
   `process_change` (phase 9).

### Points to report to the owner of decisions.md

- `project_root` in the bridge's constructor and in `from_state`; the extra arguments of `link_node`.
- The additions to relink rules (a) to (d) in P08-b step 9.
- JavaScript files with neither import nor export cannot be recognised from the graph.
- A failed node in `link_failures()` is not in the saved record, so after a restart it stays unlinked until its file or a name it mentions changes.
