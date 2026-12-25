# Name resolution (names to links) — full notes

Module id: `name-resolution`. Read-only review; nothing in the repository was changed.
All paths are relative to `<repo>`. `O` = `streamrag/bridge/_original.py`.

Probes: `docs/plans/2026-12-26-target-architecture/probes/probe.py` and `probe2.py` (in-memory bridge, Python sources or
hand-built nodes, HOME pointed at a scratch folder, no daemon, no parser processes). Output:
`docs/plans/2026-12-26-target-architecture/probes/probe_out.txt`. Results marked **[probe N]** below.

Not verified: behaviour with the native TypeScript/Rust/Java parsers running (not started, per the rules). JS/TS findings
come from reading the code plus hand-built graph nodes. The `depends_on` ids in the report are my guesses at sibling
module names; I was not given the id list.

---

## 1. How it works today

### 1.1 Where resolution is triggered (four call paths, three copies of the linking loop)

| Path | Entry | Linking code | Stats counted | Star imports expanded |
|---|---|---|---|---|
| Incremental, added entity | `process_change` O:565-566 | `_create_first_pass_edges` O:948-1040 | yes (`count_attempt=True`) | yes O:990-993 |
| Incremental, added + modified | `process_change` O:713-717 | `_resolve_pending_edges` O:1042-1145 | no | yes O:1088-1090 |
| Dependents in other files | `process_change` O:731-735 -> `_relink_dependents` O:865-885 | `_link_import` O:887-901, `_link_references` O:911-933 | no | no (`_link_import` skips `*`, O:891) |
| First index / restart with any change | `daemon.py:152-163` sets `_bulk_loading`, then `resolve_steps` O:1151-1240 | `_link_import`, phase 1b sweep O:1186-1216, `_link_references` | no | no |

- `_REFERENCE_KINDS` O:904-909 maps property -> (edge type, node types to try): calls -> function then class;
  inherits -> class; type_refs -> class (edge `uses_type`); decorators -> function then class (`decorated_by`).
- For an added entity both `_create_first_pass_edges` and `_resolve_pending_edges` run. All nodes of the file are
  added before the first pass (O:530-556, comment O:530), so the second pass repeats the same lookups.
- Bulk: `_bulk_add` O:832-863 adds nodes only. `resolve_steps` clears every edge (O:1172-1173), rebuilds the module
  index from sorted paths (O:1176-1179), links imports (1a, O:1182-1184), runs a by-name sweep for imports still
  without an edge (1b, O:1186-1216), invalidates the scorer (O:1219-1222), then links inheritance first and the rest
  second in batches of `RESOLVE_BATCH_NODES = 200` (O:67, O:1228-1240), yielding between batches. The
  imported-files cache is on only inside a batch (O:1231-1239).
- `daemon.py:158-160` runs `resolve_steps` whenever `changed` is non-zero, so one changed file on restart relinks the
  whole graph.

### 1.2 `_find_target_node` (O:1524-1587): gate and bookkeeping

1. Reset `_last_confidence` to "none" (O:1547).
2. JS/TS file and no cached answer (O:1549-1565): if the first segment is a project-internal import binding
   (`JsModules.binding`, js_modules.py:109-114, requires module to start with `.`, `@/` or `~/`), the answer is
   `JsModules.reference` and nothing else, found or not (O:1551-1558). Otherwise try `own_method` (same-file
   `Class.method`, js_modules.py:130-134).
3. `_is_external_name` (O:1458-1522): Python `BUILTINS` for every language (O:1461), per-extension builtins
   (`_LANG_BUILTINS` O:35-45), dotted names whose receiver is a builtin / stdlib / known package / Node stdlib /
   Rust crate / Java prefix, a lowercase receiver that is no module, no class and whose method name is unknown
   (O:1499-1511), and `X.common_method` with no node of that exact name (O:1516-1520).
4. `_find_target_node_impl` (O:1589-1872).
5. JS guard (O:1580-1582): a bare name resolved to another JS file is dropped if the current file has any import
   (`is_module`, js_modules.py:136-138).

### 1.3 `_find_target_node_impl` order (first hit wins)

| # | Step | Lines | Confidence |
|---|---|---|---|
| 0 | `_resolution_cache["file:name"]` | O:1598-1605 | high |
| 1 | `Upper.method`: `_find_class` then `_find_method` (walks `inherits`, BFS, no depth cap) | O:1612-1619, 1921-1947 | high |
| 2 | Receiver is an import or module: `_resolve_receiver_to_file`, then name / full name / `.method` suffix in that file | O:1622-1635, 1422-1456 | high |
| 3 | Lowercase receiver: `_nodes_by_method[method]`; single candidate; else from an imported file; else best score | O:1639-1667 | medium / medium / low |
| 4 | SemanticPath: module-level name in the same Python file (`sp_resolve(name, (), ...)`) | O:1670-1685 | high |
| 5 | Exact-name candidates: imported file > same file > any other file | O:1793-1801 | high / high / medium |
| 6 | `.name` suffix candidates: same file > imported file > any | O:1802-1810 | medium / medium / low |
| 7 | Convention registry (Tauri command, Tauri event, barrel re-export) | O:1817-1821, 1982-2018 | from the resolver (medium / low / low) |
| 8 | `Child.method` through parent classes, max 5 levels | O:1823-1828, 1949-1980 | low |
| 9 | Bare name as a method suffix: single; imported file; best score | O:1830-1852 | low |
| 10 | Any non-import node with that name, non-test first | O:1854-1871 | low |

Ties in 3, 5, 6, 9 use `EntitySimilarityScorer.score` when the scorer exists, else `_path_similarity` (O:48-58).
Test-file targets get `-inf` when the caller is not a test (O:1722-1723, 1744-1745, 1765-1766).
The docstring's priority list (O:1533-1541) does not match this table.

### 1.4 Imports

- `_find_import_target` O:1303-1402. JS/TS with a relative or alias module: `JsModules.module_file` + `export`,
  falling back to the `default` export (O:1313-1318). Otherwise: early exits for known-external modules
  (O:1320-1350); Strategy 1 exact file through `_module_file_index` then re-export chain (`_follow_import_chain`,
  5 hops, O:1277-1301) (O:1352-1370); Strategy 2 any same-name definition in another file, closest path
  (O:1372-1388); Strategy 3 re-export chains from any same-name import node (O:1390-1400).
- Edges made here are labelled `"confidence": "high"` whatever strategy found them (O:898, O:1001, O:1098).
- Reverse sweeps: on add O:568-578, on rename O:618-627, second pass O:1101-1112 — every import node in another
  file with the same name gets an `imports` edge to the new definition; no module check. Bulk 1b O:1196-1216 — one
  closest definition, only if 1a made no edge, no properties.
- `_expand_star_import` O:1242-1275 uses `get_module_exports` O:2204-2214 (`__all__` or all top-level names).
- `_get_imported_file_paths` O:1404-1420: files reached by a file's `imports` edges. This set decides "imported
  file" in steps 3, 5, 6, 9 and in `_find_class` O:1926.

### 1.5 Module index

- `_update_module_file_index` O:2044-2067 registers every dotted suffix of a path, for all languages
  (`SUPPORTED_EXTENSIONS`, models.py:306). `__init__`, `index`, `mod` are also registered under the folder name
  (O:2063-2065).
- `_register_module` O:2069-2075: first file keeps the name, a second file sets a collision flag.
  `_get_module_file` O:161-165 returns None for a flagged name. So "first file wins" (comment O:2071) is not what
  callers see; they see "nobody wins".
- `_local_packages` O:121, `note_local_package` O:784-793, `_is_external_module` O:795-799: a Python top-level
  folder or file name overrides the stdlib and known-package lists. Python only.
- Persisted: `module_file_index`, `module_file_collisions`, `dependency_index`, `resolution_stats`
  (`storage/memory.py:54-57`, restored `:117-133`). Not persisted: `_resolution_cache`, `_ambiguous_edges`,
  `_semantic_paths`, `_local_packages` (rebuilt from tracked files, `storage/memory.py:113-114`).

### 1.6 `js_modules.py`

- `module_file` :44-63 — aliases `@/`, `~/` become a dotted suffix looked up in `_module_file_index` (:46-48);
  anything not starting with `.` returns None (:49-50); relative paths try the eight extensions and `/index`
  (:51-63), and `./x.js` is tried as `./x.ts` (:53-56).
- `export` :73-91 — definition in the file, else a same-named import followed (`_follow` :98-107), else each
  `export *` (:86-90). Cycle guard is the `seen` set.
- `_follow` :106 and O:1317 fall back to the module's `default` export when the named one is missing.
- `reference` :116-128 — namespaces, then class methods through `bridge._find_method`.
- Reads `graph._nodes_by_name` directly (:67) and calls two private bridge methods (:48, :126, :134).

### 1.7 Scoring, conventions, workspaces, builtins

- `similarity.py`: `score` = 0.4 import affinity + 0.25 shared references (cap 10) + 0.2 import-graph distance
  (BFS depth 5) + 0.1 file-name trigram + 0.05 path (:127-133). `build_indexes` scans every node twice (:61-104)
  and is redone after any `invalidate()` on the next tie. Invalidated on every change with additions or
  modifications (O:706-711) and once per bulk pass (O:1219-1222). Only user: `_original.py`.
- `convention_resolvers.py`: `TauriCommandResolver` :61-147 (any TS/JS call name or its snake_case that equals a
  Rust function decorated `command`), `TauriEventResolver` :150-241 (a function in the other language that calls
  the same name), `BarrelReExportResolver` :244-361. Registry order :399-405. Only user: O:1982-2018.
- `workspace.py`: `detect_workspaces` :15-45, 30 s cache. Users: `scripts/query_graph.py:520-523` (dead code) and
  `daemon.py:1693` (cache clear). Name resolution never calls it.
- `languages/builtins.py`: per-language sets. Resolution uses only `*_BUILTINS`, `REACT_HOOKS`, `REACT_BUILTINS`
  (O:20-23, O:35-45). `*_COMMON_METHODS` are used by the extractors (`languages/typescript.py:215`,
  `rust.py:293`, `cpp.py:228`, `c.py:187`, `java.py:309`) and by the unused `ExternalDetector`.
- Python lists are in `models.py`: `BUILTINS` :70, `COMMON_ATTR_METHODS` :102, `STDLIB_MODULES` :151,
  `KNOWN_EXTERNAL_PACKAGES` :197 (about 100 hard-coded names), `NODE_STDLIB_MODULES` :229, `KNOWN_RUST_CRATES`
  :240, `JAVA_EXTERNAL_PREFIXES` :250.

### 1.8 Unused split: `node_finder.py`, `edge_resolver.py`, `external_detector.py`

- Constructed in `bridge/processor.py:75-78` ("for future use", :74) and exported from `bridge/__init__.py:8-18`.
  No production code calls a method on them; `processor.py` forwards to `_original` (`:90`, `:183-202`).
- `NodeFinder._find_in_local_scope` looks up `graph.get_node(f"{scope}::{name}")` (node_finder.py:156-157), but
  node ids are SHA-256 prefixes (O:61-64), so that branch can never match.
- `NodeFinder._find_global` returns `nodes[0]` (node_finder.py:226) — far weaker than the live resolver.
- `ExternalDetector` has a different rule set from `_is_external_name` (external_detector.py:81-161 vs O:1458-1522).
- `MAX_PENDING_EDGE_RETRIES` (constants.py:22) is referenced nowhere.
- They have their own tests: `tests/test_bridge_node_finder.py`, `test_bridge_edge_resolver.py`,
  `test_bridge_edge_creator.py`, `test_bridge_external_detector.py`.

### 1.9 "LLM-guided" resolution

- `_ambiguous_edges` (cap 100, O:1771-1788), `get_ambiguous_edges` O:1874-1876, `resolve_ambiguous_edge`
  O:1878-1919, `_resolution_cache` O:156.
- Callers outside `_original.py`: none in `streamrag/`, `hooks/`, `scripts/`, `benchmarks/` (grep). Only
  `tests/test_llm_resolution.py`.
- Recorded only when `count_attempt` is true (O:1771), i.e. only in `_create_first_pass_edges`.

### 1.10 Who reads the result

- Edge property `confidence`: `graph.py:17` `CONFIDENCE_ORDER`, `graph.py:730-735` (cycle filter, missing
  confidence counts as medium), `formatting.py:200-395`, `agent/context_builder.py:31,38`,
  `scripts/query_graph.py:94-381`.
- `streamrag/mcp_tools/`, `mcp_server.py`, `daemon.py`, `tui/`: no occurrence of "confidence" (grep -i).
- `_resolution_stats`: `processor.py:171`, `scripts/query_graph.py:684`, `scripts/dump_graph.py:73-81`,
  persisted in `storage/memory.py:57`. No MCP tool or daemon command reads it.

---

## 2. Contracts other modules rely on

1. `resolve_steps()` / `resolve_all_edges()` — `daemon.py:159`, `benchmarks/accuracy/run.py:86`. Generator that
   yields edge counts; clears all edges first; sets `_bulk_loading = False`.
2. `_bulk_loading` flag set from outside — `daemon.py:152,163`.
3. `note_local_package(rel_path)` before indexing — `daemon.py:150`, `storage/memory.py:114`.
4. Edge `properties["confidence"]` in {high, medium, low}, absent on some import edges — readers listed in 1.10.
5. Private state serialised by storage: `_module_file_index`, `_module_file_collisions`, `_dependency_index`,
   `_resolution_stats` (`storage/memory.py:54-57, 117-133`).
6. `get_module_exports(file)` — `scripts/query_graph.py:672`.
7. Graph indexes the resolver needs: `_nodes_by_name`, `_nodes_by_method`, `_callers_of`, `_nodes_by_type`,
   `get_referrers`, `index_references` (`graph.py:37-96`).
8. Node property shape written by the update pipeline and read here: `calls`, `inherits`, `type_refs`,
   `decorators`, `imports` as `[module, name]` pairs, `params == ["export *"]` for JS star re-exports
   (js_modules.py:87), `export default X` recorded as an import from module `""` (js_modules.py:100-101).
9. Qualified call names produced by the Python extractor (`Client.send` after type inference,
   `extractor.py:728-772`) — the resolver's steps 1-3 depend on that shape.
10. `bridge.graph` edges are the only output; MCP tools read edges, never call the resolver.

---

## 3. Problems (each with evidence)

### High

P1. **A same-name import in any file is linked to any new definition, and that false edge then upgrades later
guesses to "high".** O:568-578, O:1101-1112 (no module check), O:1196-1216 (bulk, closest by path), feeding
`_get_imported_file_paths` O:1404-1420 and step 5 O:1793-1795. [probe 6] `pkg/c.py` has `from pkg.a import foo`;
an unrelated `zzz/other.py: foo` is indexed later; the import node gets a second `imports` edge to
`zzz/other.py`.

P2. **Deleting or renaming a target silently retargets its callers.** `_relink_dependents` O:865-885 re-resolves
with the full fallback ladder. [probe 6] after `foo` -> `bar` in `pkg/a.py`, `pkg/c.py:use` is linked to
`zzz/other.py:foo` with confidence "high"; the operation list holds only `update_node ... renamed_from`, no
caller warning (O:695-704; `had_callers` is only gathered for removals O:504-518).

P3. **An import from a package the lists do not know is linked to a project function of the same name, labelled
high.** Strategy 2 O:1372-1388, label O:898/O:1001. The external lists are fixed sets (`models.py:197-226`,
`:240-247`, `:250-254`). [probe 2] `from somepkg.tools import parse` links to `other/z.py:parse`, and the call
`parse(1)` is "high".

P4. **Names are matched across languages.** No step filters candidates by language. [probe 4] a Python call
`render_page()` links to a Rust function in `native/x.rs`, "medium". [probe 5] in a TS file,
`api.loadUsers()` with `api` imported from an npm package links to `Store.loadUsers` in another file, "medium"
(binding is None for package imports, js_modules.py:112; the JS guard only covers bare names, O:1580).
The docs say JS "never guesses between files" (`docs/architecture/README.md:110-112`).

P5. **The same project gives different graphs depending on the route.**
- Star imports: incremental expands them (O:990-993, 1088-1090); bulk and relink skip them (O:891). [probe 3]
  bulk: no `imports` edge, call "medium"; incremental: edge present, call "high".
- Reverse sweep: incremental links all same-name imports (O:570-578), bulk links one (O:1211).
- Import edge confidence: None from the sweeps (O:574-578, 1212-1215), "high" from `_link_import`. [probe 2]
- SemanticPath step 4 depends on `_semantic_paths`, filled only when a file is parsed (O:331-339) and not saved
  (`storage/memory.py:44-58`). After a restart unchanged files are not parsed (`daemon.py:516-518`). [probe 9]
  a file that imports `helper` and also defines `helper`: fresh index links the call to the local definition;
  relinking the same graph without semantic paths links it to the imported one.
`resolve_steps` promises "identical output regardless of file processing order" (O:1157-1158); that holds only
within the bulk route.

### Medium

P6. **Project functions that share a name with a Python builtin are never linked, in any language.**
`BUILTINS` is checked before the file extension (O:1461; set at `models.py:70-99` includes `format`, `compile`,
`filter`, `map`, `open`, `type`, `id`, `hash`, `input`, `Path`, `Match`). The Python extractor also drops them
(`extractor.py:736`). [probe 1] `def format` + `format(1)` in one file: no edge; `extract` returns
`('use', ['foo'])` for a body calling `format(1)` and `foo()`.

P7. **Module-name collisions are sticky and removal leaves holes.** O:2197-2201. [probe 8] with `x/util.py` and
`y/util.py`: removing `y/util.py` leaves `util` flagged, so `_get_module_file("util")` stays None; removing
`x/util.py` deletes the `util` key and `y/util.py` is not re-registered until it changes or a full relink runs.

P8. **Resolution statistics and the ambiguity queue are empty after a full index.** Bulk and relink use
`count_attempt=False` (O:922). [probe 7] bulk: all counters 0; incremental: 1 attempted / 1 resolved. Stats also
miss edges made by the second pass ([probe 2]: resolved 0 with an edge present), accumulate for ever, and are
saved (`storage/memory.py:57`).

P9. **Confidence is recorded but the MCP tools never show it.** No "confidence" in `streamrag/mcp_tools/`,
`mcp_server.py`, `daemon.py` (grep). The agent cannot tell a followed import from a step-10 guess.

P10. **Three copies of the linking loop.** O:948-1040, O:1042-1145, O:911-933 + O:887-901. They already differ
(star imports, stats, edge properties, type order for decorators is the same but written three times).

P11. **Unbounded relink fan-out per edit.** `get_referrers` keys on the last name segment (`graph.py:77-89`);
`touched` contains every added, removed and modified entity (O:733-734). Editing a method called `get` or
`__init__` re-resolves every node in the project that mentions any `*.get`. No cap, no time slice (the bulk path
has one, O:1229).

P12. **`_get_imported_file_paths` is uncached outside the bulk pass.** O:1406-1420 walks every node and edge of
the file on each lookup; called once per reference in step 5 (O:1687) and again in step 3 (O:1642).

P13. **Scorer rebuild cost.** Any edit invalidates (O:706-711); the next tie rebuilds indexes over all nodes
(`similarity.py:61-104`).

P14. **`resolve_steps` clears all edges up front and yields in between** (O:1172-1173, 1225, 1240). Queries
answered between yields see a partly linked graph. `daemon.py:158` triggers this for a single changed file on
restart.

P15. **Hidden state as return channel.** `_last_confidence` (O:102) and `_resolve_context` (O:159) are set and
read around every call (18 assignments, O:917-1137). `_find_target_node` can return None while
`_last_confidence` still holds the inner value (O:1580-1582).

P16. **Swallowed errors.** `except (ImportError, Exception): pass` at O:338 and O:1684 hide any SemanticPath
failure, changing resolution order without a log line.

### Low

P17. `_find_method` (O:1931-1947, file-aware, no depth cap) and `_find_in_parent_classes` (O:1949-1980, not
file-aware, 5 levels, first class of that name) do the same job differently.

P18. `_path_similarity` exists three times: O:48-58 (int), `similarity.py:10-26` (normalised float),
`convention_resolvers.py:338-351` (inline).

P19. Extension lists disagree: `JS_EXTENSIONS` has `.mts`, `.cts` (js_modules.py:16); `_LANG_BUILTINS` (O:35-45),
the tuples at O:1327, O:1338, O:1483, `SUPPORTED_EXTENSIONS` (`models.py:306-310`) and
`convention_resolvers.py:70` do not.

P20. `_resolution_cache` ignores `expected_type` and edge type (O:1599-1605) and is neither saved nor cleared in
`remove_file` (O:2174-2202).

P21. `TauriCommandResolver.can_resolve` is true for every TS/JS call (convention_resolvers.py:96); any call whose
name or snake_case equals a `#[command]` Rust function links, whether or not it went through `invoke`.

P22. JS alias handling does not read `tsconfig.json`; `@/x/y` is a suffix lookup in the whole project
(js_modules.py:46-48). Workspace packages (`@scope/pkg`, bare names) are treated as external
(js_modules.py:49-50, O:1342-1343), so cross-package calls in a JS monorepo are never linked.

P23. Named-import fallback to the default export (js_modules.py:106, O:1317) contradicts the file's own header,
"nothing here is guessed" (js_modules.py:3-4).

P24. `_find_class` returns a single candidate without checking file, import or language (O:1924-1925); step 1
then labels the result "high" (O:1618).

P25. Rename path adds an `imports` edge without the `_edge_exists` check or properties (O:623-627); harmless
because `add_edge` de-duplicates (`graph.py:164-170`), but it is a fourth variant of the sweep.

### Test coverage gaps that matter

- No test asserts incremental and bulk produce the same edges for one project.
- No test for cross-language false links, unknown third-party imports, or builtin-named project functions.
- `tests/test_js_modules.py` has 5 tests (lines 50-98); none covers package imports with dotted calls, aliases
  colliding, or `.mts/.cts`.
- The unused split has four test files; the live `_find_target_node_impl` ladder has no step-by-step test.

---

## 4. Ambiguities (all of them)

A1. Which implementation is the resolver: `_original.py` or `NodeFinder`/`EdgeResolver`/`ExternalDetector`?
   Recommend: `_original` logic is the real one; delete the three classes, their four test files and the
   `processor.py` construction; later extract the live code into a `resolution/` package.

A2. Should an unresolved name fall back to a global by-name guess at all (steps 5c, 6c, 9, 10, import Strategy
   2/3, reverse sweeps)? Options: keep; keep but mark `guess` and hide by default; drop. Recommend: keep only
   inside the same language and workspace, label them `low`, and exclude `low` from default answers.

A3. Are cross-language links allowed? Options: never; only through a named convention resolver; always.
   Recommend: only through convention resolvers.

A4. One or two code paths for linking? Recommend one function `link_node(node)` used by add, modify, relink and
   bulk, so order independence is by construction.

A5. What happens to callers when their target is deleted or renamed? Options: re-resolve (today); leave
   unlinked and report; re-resolve only through import/type evidence. Recommend the third, and report
   `had_callers` for renames too.

A6. Reverse import sweep: keep by-name linking? Recommend remove; relinking importers through
   `_link_import` (already done in `_relink_dependents`) covers the forward-reference case.

A7. What decides "external"? Options: fixed lists; project manifests (`pyproject.toml`, `requirements*.txt`,
   `package.json`, `Cargo.toml`, `pom.xml`); "not found in the project module index". Recommend: an import whose
   module does not map to a project file is external, full stop; manifests and lists only speed that up.

A8. Should Python `BUILTINS` apply to other languages, and should a project definition override a builtin name?
   Recommend: per-language sets only, and a definition in the same file or an explicit import always wins.

A9. Module-name collision: first wins, nobody wins, or nearest wins? Code says nobody (O:163-164), comment says
   first (O:2071). Recommend: store all files per name; choose the one sharing the longest path prefix with the
   importer; if still tied, no link. Recompute on file removal.

A10. Same-file definition vs imported definition of the same name: which wins? Step 4 says same file, step 5
   says imported. Recommend: language scoping rules — in Python the later binding in the file; in practice
   same-file wins; and make it independent of `_semantic_paths`.

A11. `_semantic_paths`: keep, persist, or remove? It only answers "module-level name in this file", which step 5
   can answer from the graph. Recommend remove from resolution.

A12. Star imports: expand in every route or none? Recommend every route (through the single link function).

A13. JS named import missing in the target module: fall back to `default` or no link? Recommend no link unless
   the import was written as a default import.

A14. JS aliases and monorepo packages: suffix guess, or read `tsconfig.json` `paths`/`baseUrl` and
   `package.json` workspaces? Recommend read them; without them, no alias resolution.

A15. JS dotted call whose receiver is a package import or a local variable: guess by method name (today) or no
   link? Recommend no link.

A16. Confidence vocabulary: what do high/medium/low mean, and may a missing value exist? Today "high" is given to
   by-name import fallbacks and missing means medium in one reader (`graph.py:732-733`). Recommend: record the
   rule that produced the edge (`via`: import, type, same-file, inheritance, convention, unique-name,
   nearest-name) and derive confidence from it; every edge has one.

A17. Should MCP answers show confidence, and what is the default cut-off? Recommend show it and exclude
   nearest-name guesses by default.

A18. Ambiguity queue and `resolve_ambiguous_edge`: finish (expose as an MCP tool, persist the cache) or remove?
   Given the agent benchmark (tools unused in 0 of 40 runs), recommend remove; keep a counter of ambiguous names
   in the stats instead.

A19. Resolution stats: per-run or lifetime; counted on which route; saved or not? Recommend recompute from the
   edges (count by `via`), never save, expose through the status command.

A20. Who owns `_module_file_index`, `_local_packages`, the imported-files map and the scorer? Today all live on
   the bridge and storage reaches into private fields. Recommend a `ModuleIndex` object owned by the resolver
   with explicit `add_file` / `remove_file` / `to_dict` / `from_dict`.

A21. Full relink trigger: on restart with one changed file, relink everything (today) or only that file and its
   dependents? Recommend incremental; full relink only when the saved graph is discarded.

A22. Edge clearing during a full relink: clear first (today) or build and swap? Recommend build new edge maps and
   swap at the end, so queries never see a half-linked graph.

A23. Relink fan-out limit: none today. Recommend a per-edit budget with the remainder queued in the daemon's
   existing slice loop.

A24. Similarity scorer: keep the five-signal weighted score, or replace with ordered rules? Weights at
   `similarity.py:127-133` are not justified by any benchmark in the repo. Recommend ordered rules (imported,
   same package, nearest path) and delete the scorer unless the accuracy benchmark shows a loss.

A25. Convention resolvers: are Tauri command/event and barrel resolvers product features? Barrel is redundant
   for JS (js_modules follows re-exports exactly). Recommend keep Tauri command only when the call is
   `invoke("name")`, drop the event and barrel resolvers, or gate all behind detection of a Tauri manifest.

A26. `workspace.py`: should resolution respect workspace boundaries? Today unused by resolution. Recommend yes
   for by-name fallbacks (A2); move detection into the module index.

A27. Inheritance lookup depth: unlimited (`_find_method`) or 5 (`_find_in_parent_classes`)? Recommend one
   function with a visited set and no depth cap.

A28. Test-file penalty: hard exclusion (`-inf`, O:1745) only for "any other file" candidates, not for imported
   ones. Is linking non-test code to test code ever right? Recommend allow only through an explicit import.

A29. Extension list ownership: recommend one table (extension -> language -> builtin set) in one module.

A30. `.h` files get C and C++ builtins (O:42). Keep, or decide by the including file? Recommend keep; low value.

---

## 5. Upgrades

U1 (medium). One `link_node` function for all four routes; delete `_create_first_pass_edges`,
   `_resolve_pending_edges` duplication; star imports and stats handled once. Removes P5, P8, P10.
U2 (small). Delete `node_finder.py`, `edge_resolver.py`, `external_detector.py`, `edge_creator.py`,
   `MAX_PENDING_EDGE_RETRIES` and their tests; make `processor.py` a plain re-export or remove it.
U3 (medium). Evidence-first resolver: return `Resolution(node, via)` instead of setting `_last_confidence`;
   pass a context object instead of `_resolve_context`. Removes P15, fixes A16.
U4 (medium). Language and workspace scoping for every by-name fallback; cross-language only through convention
   resolvers. Removes P4, most of P1-P3.
U5 (small). Remove the reverse import sweeps; treat an import whose module is not in the project as external.
   Removes P1, P3.
U6 (medium). `ModuleIndex` class: multi-valued names, nearest-wins, correct removal, serialisation, reads
   `tsconfig.json` and `package.json` workspaces. Removes P7, P22.
U7 (small). Per-language builtin table keyed by extension; project definitions override. Removes P6, P19.
U8 (small). Surface `via`/confidence in MCP answers and add a default cut-off.
U9 (medium). Incremental relink on restart and build-then-swap for full relinks; budgeted fan-out. Removes P11,
   P14.
U10 (small). Equivalence test: index a fixture project incrementally in several file orders and in bulk, assert
   identical edge sets; add the probe cases as regression tests.
U11 (small). Cache imported files per file, invalidated when that file's import edges change. Removes P12.
U12 (small). Delete the ambiguity queue, `_resolution_cache` and SemanticPath step unless a client is built.

---

## 6. Probe output (verbatim, abridged)

```
== 1 builtin-named local functions (incremental)   -> no edges
== 2 unknown third-party import (incremental)
   ('pkg/a.py', 'parse', 'imports', 'other/z.py', 'parse', None)
   ('pkg/a.py', 'use', 'calls', 'other/z.py', 'parse', 'high')
== 2 bulk
   ('pkg/a.py', 'parse', 'imports', 'other/z.py', 'parse', 'high')
   ('pkg/a.py', 'use', 'calls', 'other/z.py', 'parse', 'high')
== 3 star import incremental
   ('pkg/a.py', '*', 'imports', 'pkg/b.py', 'helper', 'medium')
   ('pkg/a.py', 'use', 'calls', 'pkg/b.py', 'helper', 'high')
== 3 star import bulk
   ('pkg/a.py', 'use', 'calls', 'pkg/b.py', 'helper', 'medium')
== 4 python caller -> rust-only definition
   ('app/a.py', 'use', 'calls', 'native/x.rs', 'render_page', 'medium')
== 5 JS pkg-import receiver, dotted call
   ('web/a.ts', 'load', 'calls', 'web/store.ts', 'Store.loadUsers', 'medium')
== 6 before delete
   ('pkg/c.py', 'foo', 'imports', 'pkg/a.py', 'foo', 'high')
   ('pkg/c.py', 'foo', 'imports', 'zzz/other.py', 'foo', None)
   ('pkg/c.py', 'use', 'calls', 'pkg/a.py', 'foo', 'high')
   ops [('update_node', {'signature_hash': 'fea406c3f4b9', 'name': 'bar', 'renamed_from': 'foo'})]
== 6 after foo->bar in pkg/a.py
   ('pkg/c.py', 'foo', 'imports', 'zzz/other.py', 'foo', None)
   ('pkg/c.py', 'use', 'calls', 'zzz/other.py', 'foo', 'high')
== 7 bulk stats   all counters 0     == 7 inc stats   total_attempted 1, resolved 1
== 8 collisions ['util'] None
   after removing y/util.py: ['util'] None x/util.py
   after removing x/util.py (owner): [] None None y/util.py
== 9 shadowed import, fresh bulk          use -> pkg/a.py:helper (high)
== 9 relinked without semantic paths      use -> pkg/b.py:helper (high)
```

Side observation, not mine: `git status` during this review showed modified and untracked files under
`docs/architecture/figures/`. I wrote nothing inside the repository.
