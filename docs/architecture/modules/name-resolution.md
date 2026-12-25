# Name resolution

A parser reports names: a function calls `send`, a class inherits from `Session`, a file imports `encode`. Name
resolution decides which node in the graph each name means and creates the link. Every answer about callers, impact,
cycles and unused code is read from these links, so the MCP tools, the dashboard and the BREAKING note all depend on it.

A reference that starts with a colon, such as `:617`, continues the file named just before it. A *link* is an edge of the graph. A *definition* is
a node of type `function`, `class` or `variable`.

| File | What it holds today |
|---|---|
| `streamrag/bridge/_original.py` | The live resolver: three linking routines, the lookup ladder, the module index, the external-name test |
| `streamrag/bridge/js_modules.py` | Following of JavaScript and TypeScript imports |
| `streamrag/similarity.py` | A five-part score used to break ties between candidates |
| `streamrag/convention_resolvers.py` | Three resolvers for framework conventions: Tauri command, Tauri event, barrel re-export |
| `streamrag/workspace.py` | Detection of workspace roots; the resolver does not call it |
| `streamrag/languages/builtins.py` | Builtin and common-method name sets for TypeScript, React, Rust, C, C++ and Java |
| `streamrag/models.py` | Python builtins and the fixed lists of standard-library and third-party names |
| `streamrag/bridge/node_finder.py`, `streamrag/bridge/edge_resolver.py`, `streamrag/bridge/edge_creator.py`, `streamrag/bridge/external_detector.py` | A second resolver that is constructed and never called |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-name-resolution-dark.webp">
  <img alt="Target design, not today's code. A name is offered to six rules, drawn as blocks whose height shows confidence. Three are high: same-file, import and inheritance. Two are medium: type and convention. One is low: unique-name. An arrow leaves the last rule and ends at a cross: when no rule matches there is no link and no guess." src="../figures/m-name-resolution-light.webp">
</picture>

## Today

### When linking runs

Linking code exists three times and is reached on four routes.

| Route | Entry | Linking code |
|---|---|---|
| An entity is added or renamed by an edit | `streamrag/bridge/_original.py:565-566`, `:617` | `_create_first_pass_edges`, `streamrag/bridge/_original.py:948-1040` |
| An entity is added or changed by an edit | `streamrag/bridge/_original.py:713-717` | `_resolve_pending_edges`, `streamrag/bridge/_original.py:1042-1145` |
| Another file mentions a name that changed | `streamrag/bridge/_original.py:731-735` | `_relink_dependents`, `streamrag/bridge/_original.py:865-885`, which calls `_link_import` (`:887-901`) and `_link_references` (`:911-933`) |
| First index, or a restart that found a change | `streamrag/daemon.py:492-499` | `resolve_steps`, `streamrag/bridge/_original.py:1151-1240`, which calls `_link_import` and `_link_references` |

1. An edit adds the file's nodes, then calls `_create_first_pass_edges` for each added entity (`streamrag/bridge/_original.py:564-566`).
   For calls and decorators it looks for a function first and a class second (`streamrag/bridge/_original.py:954-960`, `:1022-1028`).
   For base classes and type references it looks for a class (`streamrag/bridge/_original.py:972-974`, `:1006-1008`).
2. In the same loop a *reverse sweep* runs: every import node in another file that has the same name as the new
   definition gets an `imports` link to it. The module the import names is not checked (`streamrag/bridge/_original.py:568-578`). The
   same sweep exists for renames (`streamrag/bridge/_original.py:618-627`) and in the second pass (`streamrag/bridge/_original.py:1101-1112`).
3. `_resolve_pending_edges` then runs for every added and changed entity (`streamrag/bridge/_original.py:713-717`), so an added entity
   is resolved twice.
4. `_relink_dependents` collects every node that mentions a touched name through `graph.get_referrers`, which matches on
   the last segment of the name (`streamrag/graph.py:77-89`). Only nodes in other files are kept
   (`streamrag/bridge/_original.py:878`). Import nodes are linked again. Every other node loses its outgoing links and is resolved
   again, inheritance first (`streamrag/bridge/_original.py:871-885`). There is no limit on the number of nodes.
5. During the first index the daemon sets `bridge._bulk_loading` (`streamrag/daemon.py:492`). While it is set an
   edit adds nodes and no links (`streamrag/bridge/_original.py:526-527`, `:832-863`). The daemon then drains `resolve_steps` when at
   least one file changed (`streamrag/daemon.py:498-499`). `resolve_steps` clears every link in the graph and
   rebuilds the module index from sorted paths (`streamrag/bridge/_original.py:1172-1179`), links imports by module (`:1182-1184`),
   links each import that still has no link to the closest definition of the same name (`:1196-1216`), and then links
   inheritance and the other references in batches of 200 nodes (`RESOLVE_BATCH_NODES`, `streamrag/bridge/_original.py:67`,
   `:1228-1240`). It yields between batches.

The routes differ. A star import is expanded by the two edit routines (`streamrag/bridge/_original.py:990-993`, `:1088-1090`) and
skipped by `_link_import` (`streamrag/bridge/_original.py:891`), which is what the bulk pass and the relink use. Only
`_create_first_pass_edges` counts statistics; `_link_references` passes `count_attempt=False` (`streamrag/bridge/_original.py:922`).

### Finding the target of a reference

`_find_target_node` (`streamrag/bridge/_original.py:1524-1587`) runs for each referenced name.

1. It sets the instance field `_last_confidence` to `none` (`streamrag/bridge/_original.py:1547`). The caller reads this field after the
   call to label the link (`streamrag/bridge/_original.py:930`, `:957`).
2. In a JavaScript or TypeScript file with no stored answer for the name (step 0 below), when the first part of the
   name is bound by an import from inside the project, the answer is whatever `JsModules.reference` returns, found or
   not (`streamrag/bridge/_original.py:1549-1558`). Otherwise a `Class.method` of a class in the same file is tried
   (`streamrag/bridge/_original.py:1559-1565`).
3. `_is_external_name` rejects the name (`streamrag/bridge/_original.py:1458-1522`). It tests the Python `BUILTINS` set first, for every
   language (`streamrag/bridge/_original.py:1461`), then the set for the file's extension (`:1465-1468`), then dotted names whose first
   part is a builtin, a standard-library or known package, a Node module, a Rust crate or a Java prefix
   (`:1471-1495`). A dotted name with a lowercase first part is external when that part is no module and no class and
   no method of that name exists (`:1499-1511`). A dotted name whose last part is in `COMMON_ATTR_METHODS`
   (`streamrag/models.py:102`) is external when no node has the full name (`:1513-1520`).
4. `_find_target_node_impl` walks the ladder below (`streamrag/bridge/_original.py:1589-1872`).
5. In a JavaScript or TypeScript file that has any import, a bare name found in another such file is dropped
   (`streamrag/bridge/_original.py:1580-1582`).

The ladder; the first step that finds a node wins.

| Step | What is tried | Lines in `streamrag/bridge/_original.py` | Label |
|---|---|---|---|
| 0 | An answer stored by `resolve_ambiguous_edge` under `file:name` | 1598-1605 | high |
| 1 | `Upper.method`: find the class, then the method on it or on an ancestor | 1612-1619, 1921-1947 | high |
| 2 | The first part is an import or a module: look in that file | 1622-1635, 1422-1456 | high |
| 3 | Lowercase first part: every method of that name; one candidate, else one from an imported file, else the best score | 1639-1667 | medium, medium, low |
| 4 | A module-level name of the same Python file, through `SemanticPath` | 1670-1685 | high |
| 5 | Exact name: in an imported file, else the same file, else any other file | 1793-1801 | high, high, medium |
| 6 | Name as a `.name` suffix: same file, else imported file, else any file | 1802-1810 | medium, medium, low |
| 7 | The convention resolvers | 1817-1821, 1982-2018 | from the resolver |
| 8 | Function lookups only: `Child.method` on a parent class, at most 5 levels | 1823-1828, 1949-1980 | low |
| 9 | Function lookups only: a bare name as a method of any class: one candidate, else an imported file, else the best score | 1830-1852 | low |
| 10 | Any node of that name that is not an import, of any type, non-test files first | 1854-1871 | low |

Ties in steps 3, 5, 6 and 9 are broken by `EntitySimilarityScorer.score` when the scorer exists and by shared path
prefix otherwise (`streamrag/bridge/_original.py:1655-1665`, `:1732-1764`, `:1847-1850`). The score is 0.4 import affinity, 0.25 shared
references, 0.2 graph distance, 0.1 file-name similarity and 0.05 path similarity
(`streamrag/similarity.py:127-133`). A candidate in a test file scores minus infinity when the caller is not a test,
but only in the "any other file" branches (`streamrag/bridge/_original.py:1744-1745`, `:1765-1766`).

When more than one candidate exists and statistics are being counted, the reference is appended to `_ambiguous_edges`,
a list capped at 100 entries (`streamrag/bridge/_original.py:1771-1788`).

### Finding the target of an import

`_find_import_target` (`streamrag/bridge/_original.py:1303-1402`):

1. JavaScript and TypeScript with a relative or alias module: `JsModules.module_file` finds the file, then the named
   export is taken, and when it is missing the `default` export is taken (`streamrag/bridge/_original.py:1313-1318`).
2. Early exit when the module is in a fixed list. The Python standard-library and known-package lists are tested
   for a file of any language; in a Python file a top-level name that is a local package is exempt
   (`streamrag/bridge/_original.py:795-799`, `:1320-1335`). Then Node modules and `@scope` packages in JavaScript and TypeScript files
   (`:1337-1343`), Rust crates in `.rs` files (`:1345-1346`) and Java prefixes in `.java` files (`:1348-1350`).
3. Strategy 1: the module index gives the file; a definition of that name in it wins, else an import in it is followed
   for up to 5 hops (`streamrag/bridge/_original.py:1352-1370`, `:1277-1301`).
4. Strategy 2: any definition of that name in another file, closest path first, else one in the same file
   (`streamrag/bridge/_original.py:1372-1388`).
5. Strategy 3: a re-export chain from any import of that name in another file (`streamrag/bridge/_original.py:1390-1400`).

Links made by `_link_import` and by the two edit routines are labelled `high` whichever strategy found the target
(`streamrag/bridge/_original.py:898`, `:1001`, `:1098`). Links from the first reverse sweep and from the bulk sweep carry no
properties (`streamrag/bridge/_original.py:574-578`, `:1212-1215`). Star-import links carry `medium` and `via_star`
(`streamrag/bridge/_original.py:1266-1271`).

`_get_imported_file_paths` returns the files reached by a file's `imports` links (`streamrag/bridge/_original.py:1404-1420`). Steps 3, 5,
6 and 9 and `_find_class` (`streamrag/bridge/_original.py:1926`) use it to decide what "imported" means. It is cached only inside one
batch of the bulk pass (`streamrag/bridge/_original.py:1231-1239`).

### The module index

`_update_module_file_index` registers every dotted suffix of a file path for all supported extensions, and registers
`__init__`, `index` and `mod` files under their folder name (`streamrag/bridge/_original.py:2044-2067`). The first file keeps a name; a
second file sets a collision flag (`streamrag/bridge/_original.py:2069-2075`). A lookup of a flagged name returns nothing
(`streamrag/bridge/_original.py:161-165`). `remove_file` deletes only the keys that point at the removed file and clears the flag only
for those keys (`streamrag/bridge/_original.py:2197-2201`).

`_local_packages` holds the top-level folder or file names of Python files (`streamrag/bridge/_original.py:784-793`). A name in it is
never treated as external in a Python file (`streamrag/bridge/_original.py:795-799`).

### JavaScript and TypeScript modules

`JsModules.module_file` turns `@/x/y` and `~/x/y` into a dotted suffix and looks it up in the module index
(`streamrag/bridge/js_modules.py:46-48`). A specifier that does not start with `.` gives nothing (`:49-50`). A relative
path is tried with eight extensions and with `/index` (`:51-63`). `export` finds a definition in the file, else follows
an import of that name, else follows each `export *` (`:73-91`). `_follow` takes the `default` export when the named one
is missing (`:106`). `binding` accepts only imports whose module starts with `.`, `@/` or `~/` (`:109-114`).

### Pieces with no caller

- `get_ambiguous_edges` and `resolve_ambiguous_edge` (`streamrag/bridge/_original.py:1874-1919`) are called only from
  `tests/test_llm_resolution.py:45-196`. `resolve_ambiguous_edge` is the only writer of `_resolution_cache`
  (`streamrag/bridge/_original.py:156`, `:1893`), so step 0 of the ladder never finds an answer outside that test file.
- `NodeFinder`, `EdgeResolver`, `EdgeCreator` and `ExternalDetector` are constructed in
  `streamrag/bridge/processor.py:74-78` and exported in `streamrag/bridge/__init__.py:8-18`. No other file under
  `streamrag`, `scripts`, `hooks` or `benchmarks` names them. `streamrag/bridge/processor.py` forwards work to
  `streamrag/bridge/_original.py` (`streamrag/bridge/processor.py:90`, `:183-202`).
- `MAX_PENDING_EDGE_RETRIES` is defined at `streamrag/bridge/constants.py:22` and read nowhere else.
- `streamrag/workspace.py:15` is imported by `scripts/query_graph.py:520` and its cache is cleared at
  `streamrag/daemon.py:1692-1694`. The resolver does not import it.

## Contracts

What other modules rely on today.

- **`resolve_steps()` and `resolve_all_edges()`.** A generator of link counts and its sum (`streamrag/bridge/_original.py:1147-1151`).
  Callers: `streamrag/daemon.py:499`, `benchmarks/accuracy/run.py:86`. It clears every link first and sets
  `_bulk_loading` to false (`streamrag/bridge/_original.py:1172-1173`, `:1224`).
- **`_bulk_loading`.** Set and cleared from outside the bridge (`streamrag/daemon.py:492`, `:503`), and cleared by
  `resolve_steps` as well (`streamrag/bridge/_original.py:1224`).
- **`note_local_package(rel_path)`.** Called before indexing and on load (`streamrag/daemon.py:490`,
  `streamrag/storage/memory.py:114`).
- **Link property `confidence`.** One of `high`, `medium`, `low`, or absent. `streamrag/graph.py:17` orders the values
  and `streamrag/graph.py:730-733` treats an absent value as `medium`. No file under `streamrag/mcp_tools`, and neither
  `streamrag/mcp_server.py` nor `streamrag/daemon.py`, contains the word.
- **Private state saved by storage.** `_module_file_index`, `_module_file_collisions`, `_dependency_index` and
  `_resolution_stats` are written at `streamrag/storage/memory.py:54-57` and restored at `:117-133`.
  `_resolution_cache`, `_ambiguous_edges` and `_semantic_paths` are not in that record.
- **`_resolution_stats`.** Read by `streamrag/bridge/processor.py:171` and `scripts/query_graph.py:684`.
- **`get_module_exports(file)`.** `__all__` when the file defines it, else every top-level name
  (`streamrag/bridge/_original.py:2204-2214`). Caller outside the bridge: `scripts/query_graph.py:672`.
- **Node properties the resolver reads.** `calls`, `inherits`, `type_refs`, `decorators` (`streamrag/bridge/_original.py:904-909`) and
  `imports` as `[module, name]` pairs (`streamrag/bridge/_original.py:890-893`). In JavaScript, `params == ["export *"]` marks a star
  re-export (`streamrag/bridge/js_modules.py:87`) and an import with an empty module stands for `export default`
  (`streamrag/bridge/js_modules.py:100-101`).
- **Graph indexes the resolver reads directly.** `_nodes`, `_nodes_by_name`, `_nodes_by_method`, `_nodes_by_type`,
  `_callers_of`, `_outgoing_edges`, `_incoming_edges` (`streamrag/bridge/_original.py:1169-1173`, `:1357`, `:1640`, `:2002-2005`) and
  `get_referrers` (`streamrag/graph.py:77-89`).
- **Output.** Links in `bridge.graph` are the only output. No MCP tool calls the resolver.

## Failure behaviour

| Situation | Today | Target design |
|---|---|---|
| A bare name has no function or class of that name in the project | Steps 9 and 10 still link it to a method or to any node of that name, labelled `low` (`streamrag/bridge/_original.py:1830-1871`) | No link (D-33) |
| Several definitions share the name and nothing else decides | The scorer or the path prefix picks one, labelled `medium` or `low` (`streamrag/bridge/_original.py:1740-1748`, `:1799-1810`) | No link: `unique-name` needs exactly one candidate in the same language family (D-33) |
| An import names a package the fixed lists do not know | Strategy 2 links it to a project definition of the same name, labelled `high` (`streamrag/bridge/_original.py:1372-1388`, `:898`) | The import is external and is never linked to project code (D-33) |
| Two files claim one module name | The lookup returns nothing for both (`streamrag/bridge/_original.py:161-165`) | A `.pyi` file beside its `.py` file is dropped; then the file sharing the longest directory prefix with the importer wins; a tie makes no link (D-32) |
| One of two colliding files is removed | The flag stays, or the key is deleted and the other file is not registered again (`streamrag/bridge/_original.py:2197-2201`) | Removal deletes the file from its sets, so the other file resolves (D-32) |
| The target of a call is renamed or deleted | Callers are resolved again through the whole ladder (`streamrag/bridge/_original.py:865-885`); callers are recorded only for removals (`streamrag/bridge/_original.py:504-518`) | One breaking entry names the callers and, apart from them, the importers. `link_node` resolves the callers again under the ordinary rules: a caller that imports the name stays unlinked; a caller with no import binding gets a `unique-name` link when exactly one definition is left (D-24) |
| A project function has the name of a Python builtin | Never linked, in any language (`streamrag/bridge/_original.py:1461`); the Python extractor drops the call before that (`streamrag/extractor.py:736-738`) | The extractor emits the call (D-36); `same-file` and `import` are tried before the builtin rule, so the project function is linked (D-33) |
| A named JavaScript import is missing from its module | The `default` export is linked (`streamrag/bridge/js_modules.py:106`, `streamrag/bridge/_original.py:1317`) | No link; the fallback applies only to an import written as a default import (D-33) |
| `SemanticPath` raises during lookup | The exception is swallowed and the next step runs (`streamrag/bridge/_original.py:1684-1685`) | `SemanticPath` is deleted; same-file is decided from the graph's by-file index (D-31) |
| Linking one node raises | No handler in the linking code (`streamrag/bridge/_original.py:865-885`, `:911-933`) | Caught for that node, logged with its traceback and added to `ChangeSet.warnings`. The node goes on the relink queue, is retried up to `MAX_RELINK_ATTEMPTS = 3` (design constant) and is then listed by `link_failures()` (D-30) |
| An edit touches a name with many referrers | All of them are resolved inside the edit (`streamrag/bridge/_original.py:871-885`) | At most `RELINK_BUDGET = 500` nodes (design constant) inside one `apply`; the rest is queued, `ChangeSet.deferred` holds the count and answers carry `relink_pending` (D-31) |
| A restart finds one changed file | Every link is cleared and rebuilt (`streamrag/daemon.py:498-499`, `streamrag/bridge/_original.py:1172-1173`) | Only files whose hash differs are reconciled, like edits (D-31) |
| A question arrives during a full relink | The graph is partly linked between yields (`streamrag/bridge/_original.py:1225`, `:1240`) | A full relink runs only when the graph is built from nothing. The daemon is in state `indexing` until the relink queue is empty and answers carry the `indexing` notice (D-31) |
| A non-test file calls a name whose only definition is in a test file | The test file is ruled out only in the "any other file" branches (`streamrag/bridge/_original.py:1744-1745`, `:1765-1766`); the other steps link it | No link: definitions in test files are not `unique-name` candidates for a non-test caller (D-33) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| An import is linked to any new definition of the same name in another file, and that link then makes later lookups "imported" | `streamrag/bridge/_original.py:568-578`, `:1101-1112`, `:1196-1216`, `:1404-1420` | High | D-31 |
| After a rename or deletion, the import and the callers move to an unrelated definition of the same name, labelled `high` | `streamrag/bridge/_original.py:865-885`, `:1372-1388`, `:1793-1801` | High | D-24, D-33 |
| An import from an unknown third-party package is linked to project code, labelled `high` | `streamrag/bridge/_original.py:1372-1388`, `:898`; fixed lists at `streamrag/models.py:197`, `:240`, `:250` | High | D-33 |
| No step filters candidates by language, so a Python call links to a Rust function | `streamrag/bridge/_original.py:1708-1718`, `:1854-1871` | High | D-33 |
| A dotted call on a package import in JavaScript links to a project method of that name | `streamrag/bridge/js_modules.py:112`, `streamrag/bridge/_original.py:1580`, `:1639-1650` | High | D-33 |
| The same project gives different links on different routes: star imports, sweeps, link properties | `streamrag/bridge/_original.py:990-993`, `:891`, `:574-578`, `:1211-1215` | High | D-31 |
| Step 4 depends on `_semantic_paths`, which is filled only when a file is parsed and is not saved | `streamrag/bridge/_original.py:333-338`, `:1670`; `streamrag/storage/memory.py:44-58` | High | D-31 |
| The Python `BUILTINS` set is tested before the file's language, and the Python extractor drops builtin-named calls | `streamrag/bridge/_original.py:1461`; `streamrag/models.py:70-99`; `streamrag/extractor.py:736-738` | Medium | D-33, D-36 |
| A module-name collision is sticky and removal leaves a hole | `streamrag/bridge/_original.py:2069-2075`, `:2197-2201` | Medium | D-32 |
| Statistics and the ambiguity list are filled on one route only. The counters are never reset and are saved; the list is capped at 100 entries and is not saved | `streamrag/bridge/_original.py:922`, `:1771-1788`; `streamrag/storage/memory.py:57`, `:126-133` | Medium | D-33 |
| `confidence` is recorded and no MCP tool shows it | no match for "confidence" under `streamrag/mcp_tools`; `streamrag/graph.py:730-733` | Medium | D-16 |
| Three copies of the linking loop | `streamrag/bridge/_original.py:948-1040`, `:1042-1145`, `:887-933` | Medium | D-31 |
| No limit on dependents relinked per edit | `streamrag/graph.py:77-89`; `streamrag/bridge/_original.py:733-735`, `:871-885` | Medium | D-31 |
| `_get_imported_file_paths` walks the file's nodes on every lookup outside the bulk pass | `streamrag/bridge/_original.py:1404-1420`, `:1642`, `:1687` | Medium | D-31 |
| Every edit invalidates the scorer, and the next tie rebuilds its indexes over all nodes | `streamrag/bridge/_original.py:706-711`; `streamrag/similarity.py:57-64`, `:111-112` | Medium | D-33 |
| A full relink clears all links first and yields while rebuilding; one changed file at restart triggers it | `streamrag/bridge/_original.py:1172-1173`, `:1225`; `streamrag/daemon.py:498-499` | Medium | D-31 |
| The result travels through instance fields `_last_confidence` and `_resolve_context` | `streamrag/bridge/_original.py:102`, `:159`, `:917-930`, `:1547`, `:1776` | Medium | D-27 |
| `except (ImportError, Exception): pass` hides every `SemanticPath` failure | `streamrag/bridge/_original.py:339-340`, `:1684-1685` | Medium | D-31 |
| Storage reads and writes the resolver's private fields | `streamrag/storage/memory.py:54-57`, `:117-133` | Medium | D-27, D-32, D-39 |
| The resolver reads and clears the graph's private indexes | `streamrag/bridge/_original.py:1169-1173`, `:1357`, `:2002-2005`; `streamrag/bridge/js_modules.py:67` | Medium | D-34 |
| A second resolver is built and never called | `streamrag/bridge/processor.py:74-78`; `streamrag/bridge/node_finder.py:156-157`, `:226` | Medium | D-27 |
| The ambiguity list and its cache have no caller outside one test file | `streamrag/bridge/_original.py:1874-1919`; `tests/test_llm_resolution.py:45-98` | Low | D-33 |
| Two inheritance walks with different rules: no depth limit, and 5 levels | `streamrag/bridge/_original.py:1931-1947`, `:1949-1980` | Low | D-31 |
| Path similarity is written three times | `streamrag/bridge/_original.py:48-58`; `streamrag/similarity.py:10-26`; `streamrag/convention_resolvers.py:338-351` | Low | D-33 |
| Extension lists disagree on `.mts` and `.cts` | `streamrag/bridge/js_modules.py:16`; `streamrag/bridge/_original.py:35-45`, `:1327`; `streamrag/models.py:306-310` | Low | D-38 |
| The Tauri command resolver accepts every TypeScript or JavaScript call, not only `invoke` | `streamrag/convention_resolvers.py:96`, `:114-139` | Low | D-33, D-38 |
| `@/` and `~/` are a suffix lookup over the whole project; other bare specifiers are never project files | `streamrag/bridge/js_modules.py:46-50`; `streamrag/bridge/_original.py:1342-1343` | Low | D-32, D-33 |
| A named import falls back to the default export although the file header says nothing is guessed | `streamrag/bridge/js_modules.py:3-4`, `:106` | Low | D-33 |
| A single class of a name is accepted without a file, import or language check, and the link is `high` | `streamrag/bridge/_original.py:1924-1925`, `:1618` | Low | D-33 |
| The rename path has its own copy of the reverse sweep | `streamrag/bridge/_original.py:618-627` | Low | D-31 |
| The docstring's priority list does not match the code | `streamrag/bridge/_original.py:1533-1541` against `:1793-1810` | Low | D-33 |
| A candidate in a test file is ruled out for a non-test caller in two branches only; imported, same-file and single-candidate matches are not checked | `streamrag/bridge/_original.py:1744-1745`, `:1765-1766` | Medium | D-33 |
| The convention resolvers are a separate file outside the bridge with its own registry, loaded on first use; two of its three resolvers are removed | `streamrag/convention_resolvers.py:61`, `:150`, `:244`; `streamrag/bridge/_original.py:1992-1996` | Low | D-33 |
| `streamrag/workspace.py` detects workspace roots and the resolver never reads it; its users are one script and one cache clear | `streamrag/workspace.py:15`; `scripts/query_graph.py:520-523`; `streamrag/daemon.py:1692-1694` | Low | D-32 |
| `MAX_PENDING_EDGE_RETRIES` is defined and read nowhere | `streamrag/bridge/constants.py:22` | Low | D-27 |

## Target design

Nothing in this section is built.

**Files.** The bridge package holds seven files: `__init__.py`, `constants.py`, `js_modules.py`, `link.py`,
`modules.py`, `resolve.py` and `update.py` (D-27). `link.py`, `modules.py`, `resolve.py` and `update.py` are new files;
none of them exists today. Name resolution is four of the seven:

| File | Content | Decision |
|---|---|---|
| `streamrag/bridge/link.py` (new) | `link_node(node)`, the only code that creates links | D-27, D-31 |
| `streamrag/bridge/resolve.py` (new) | The rules as plain functions, `resolve_convention` included; there is no resolver class | D-27, D-33 |
| `streamrag/bridge/modules.py` (new) | `ModuleIndex`; the bridge builds the one instance and passes it to the rules | D-27, D-32 |
| `streamrag/bridge/js_modules.py` (exists today) | JavaScript and TypeScript import following | D-27 |

The target is that no file under `streamrag/bridge` exceeds 800 lines (D-27).

**Public surface.**

- `link.link_node(node)` drops the node's outgoing links and creates them again from the node's references. Edits,
  dependent relinking and the bulk pass all use it (D-31).
- The resolver is a fixed sequence of rules that returns `(node, via)` or nothing. The first rule that applies ends
  the search, with a link or with none (D-33).
- The rules read nodes and the `ModuleIndex`, never stored links. An import is followed through the import node's
  `imports` field and a parent class through the class node's `inherits` field, so the links of one node do not depend
  on which nodes were linked before it (D-31).
- `ModuleIndex` maps a module name to a set of files (D-32).
- `bridge.exports(rel_path)` returns the names a star import binds. For Python these are the names in `__all__` when
  the file defines it, otherwise the module-level functions, classes and variables whose names do not start with `_`.
  For other languages they are the file's top-level definitions. Star-import expansion in `link.py` and the tool
  `get_exports` call it (D-27).
- Confidence and the resolve context are arguments and return values, not fields on the bridge instance (D-27).

**Via and confidence.** `via` is one of six values. It is a field of the frozen `GraphEdge` and is set on every link of
every type. Confidence is never stored: `GraphEdge.confidence` is a read-only property derived from `via` (D-33, D-34).

| `via` | Confidence |
|---|---|
| `import`, `same-file`, `inheritance` | high |
| `type`, `convention` | medium |
| `unique-name` | low |

For two links with the same source, target and type, the graph keeps the one whose `via` comes first in the order
`import`, `same-file`, `inheritance`, `type`, `convention`, `unique-name` (D-34).

**A bare name `x` in file F**, in this order (D-33):

1. `same-file`: F has a module-level definition named `x`. This is decided from the graph's by-file index (D-31).
2. `import`: an import node of F binds `x`, or a star import of F names a project file whose `exports` contain `x`.
   The module is looked up in the `ModuleIndex` and the original name in that file, following re-exports with a
   visited set. When the import binds `x` and this finds no project definition, the search ends with no link: a name
   bound by an import is never resolved by a later rule.
3. Builtin: `x` is in the builtin set of F's language. No link.
4. `unique-name`, defined below.

**A dotted name `R.m` in file F**, in this order (D-33):

1. `R` resolves to a class by rules 1 and 2 above. A method `m` of that class links with the `via` of the rule that
   found the class. Otherwise the parents are walked through each class node's `inherits`, with a visited set, and a
   method found there links with `via = inheritance`. Otherwise no link.
2. `R` is bound by an import to a project module file. A definition `m` in that file links with `via = import`. When
   `R` is bound by an import to anything else, no link.
3. `type`: the name comes from the entity's `typed_calls`, the list of `Type.m` calls whose receiver type the
   extractor inferred (D-36). `Type` is resolved by rule 1 and the link gets `via = type`. A call written as `Type.m`
   in the source is in `calls` and never gets `type`.
4. Builtin method: `m` is in the builtin-method set of F's language. No link.
5. JavaScript and TypeScript: no link. Every other language: `unique-name`.

**`unique-name`.** Linking by name alone survives in this one form (D-33).

- The candidates are the definitions of the expected kind named `x`, or for a dotted name the functions named `m` or
  ending in `.m`, in project files of the same language family.
- The families come from the language table `streamrag/languages/table.py`, a new file: `python`, `js` (TypeScript and
  JavaScript), `rust`, `c` (C and C++ together) and `java` (D-38).
- When F is not a test file by `is_test_file`, definitions in test files are not candidates (D-33, D-35).
- Exactly one candidate links. None or several make no link.
- In a JavaScript or TypeScript file that has an import or an export statement, a bare name never reaches this rule.

**Other rules.**

- A name in `inherits`, `type_refs` or `decorators` is resolved by the same rules, and its link carries the `via` of the
  rule that found it (D-33).
- `convention` has one rule, the function `resolve_convention` in `resolve.py`. A reference in the entity's
  `ipc_calls`, the string arguments of `invoke('name')`, links to the one Rust function of that name that carries
  `#[command]` or `#[tauri::command]`. Such a reference is resolved by this rule only. It is the only link across
  languages (D-33). The IPC rule is a flag in the language table, on for the `js` family only, and these references are
  `calls` links with `via = convention` (D-38).
- An import whose module maps to no project file is external and is never linked to project code. Extractors apply no
  builtin, standard-library or third-party list: they emit every call and import as written, and only the resolver
  decides (D-33, D-36).
- The builtin set and the builtin-method set are per language, as columns of the language table. Today's `BUILTINS`
  and `COMMON_ATTR_METHODS` become the Python rows (D-33, D-38). `same-file` and `import` come before the builtin
  rule, so a project function named like a builtin is linked.
- JavaScript and TypeScript: aliases resolve through `tsconfig.json` and workspaces with no suffix guess. The
  default-export fallback applies only to an import written as a default import. A named import missing from its module
  makes no link (D-33).
- Star imports are expanded on every route (D-31). A star import node is named `<module>.*` (D-28).
- Inheritance uses one walk with a visited set (D-31).
- React role tags live in a `tags` field that is never resolved as a name (D-38).
- Former callers of a deleted or renamed definition are resolved again by `link_node` under the same rules, with no
  memory of the removed name. A name that the caller's file binds with an import is resolved through that import only:
  when the imported module no longer defines the name, the import node and the calls through it stay unlinked. A
  caller with no such binding gets a `unique-name` link when exactly one definition of the name is left in the same
  language family. The breaking entry is recorded in both cases, with import nodes listed under `importers`, apart
  from `callers` (D-24).

**Module index.** (D-32)

- A Python relative import keeps its leading dots and is resolved against the importing file's directory. An absolute
  import matches a file by every dotted suffix of its path without the extension, so `pkg.b` matches `src/pkg/b.py`.
- One file for a name resolves. For several files two steps decide. First, when the set holds a `.py` file and the
  `.pyi` file of the same path, the `.pyi` file is dropped. Then the file that shares the longest directory prefix with
  the importer resolves, and a tie makes no link.
- Removal deletes the file from its sets.
- The index reads `tsconfig.json` `paths` and `baseUrl` and `package.json` `workspaces`. `ModuleIndex` is the only
  reader of workspace manifests.
- The bridge updates the index in `apply` and `remove`. Nothing else writes it.

**State owned.**

- `ModuleIndex`, held by the bridge. It is not saved; it is rebuilt from tracked files on load (D-32).
- The relink queue, held by the bridge, with an attempt count per node. `pending_relinks` is its length and
  `link_failures()` lists the nodes that left it after three failed attempts (D-27, D-30).
- A cache of imported files per file per revision (D-31).
- `via` on each link, saved with the links in the state file (D-39).
- Resolution statistics are not state: they are counted from links per `via` on demand (D-33).

**Invariant.** For every sequence of edits, removals and restarts, the graph (nodes with spans, links, `via`) equals a
fresh bulk build of the final files, and bulk builds in every file order are equal. A property test holds this (D-31).

**Which nodes one change relinks.** After `apply` stores the nodes of file F (D-31):

- (a) every added or changed node of F;
- (b) every node of F when F's set of import bindings or of module-level definition names changed;
- (c) for every definition name, import binding or export name that F gained or lost, the nodes in other files that
  `graph.referrers` returns for its last dotted segment;
- (d) when a class's `inherits` changed, the nodes that mention that class, or a class below it, as the first segment
  of a dotted name.

A change to a body alone selects only its own node. The referrer index is keyed by the first and the last segment of
each reference, and its entries are exact: replacing a node drops its old references.

**Limits.** The three constants live in `streamrag/bridge/constants.py` (D-27).

- `RELINK_BUDGET = 500` (design constant): at most this many nodes are relinked inside one `apply`. The rest goes on
  the bridge's relink queue and `ChangeSet.deferred` holds the count (D-31).
- `RELINK_SLICE = 200` (existing value, today `RESOLVE_BATCH_NODES`): the daemon's indexer drains the queue between
  requests with `bridge.relink_pending(RELINK_SLICE)` (D-31).
- `MAX_RELINK_ATTEMPTS = 3` (design constant): a node whose linking raises is retried this many times, then leaves the
  queue and is listed by `link_failures()` (D-30).
- Answers carry a `relink_pending` notice until the queue is empty. Its count is the nodes on the queue plus the nodes
  in `link_failures()` (D-08).
- A full relink runs only when the graph is built from nothing: first index, discarded state, `reindex`. The daemon
  wraps the first index in `bridge.bulk()`; the exit queues every node and the same drain links them. The daemon is in
  state `indexing` until the queue is empty. No link is cleared in bulk. A restart reconciles only the files whose hash
  differs (D-31).
- The state file is not written while `pending_relinks` is above 0, so it never holds a half-linked graph (D-27, D-39).

**What tools show.** `get_callers` and `get_callees` group by link kind (`calls`, `imports`, `inherits`, `uses_type`,
`decorated_by`) and print each link's `via` when it is not `import`. Links with low confidence are shown and marked
(D-16).

**Deleted.**

- `_create_first_pass_edges`, `_resolve_pending_edges`, `_relink_dependents` and every reverse sweep over imports by
  name (D-31).
- `ScopeAwareExtractor` and `SemanticPath` (D-31).
- `resolve_steps`, `resolve_all_edges`, `get_module_exports`, `note_local_package`, `_local_packages` and
  `_is_external_module` (D-27).
- The closest-path guess, the any-node-of-that-name step, a bare name treated as a method across files, and every
  match across languages (D-33).
- `streamrag/similarity.py` with `tests/test_similarity.py`, and the three `_path_similarity` copies (D-33).
- The ambiguity queue with `resolve_ambiguous_edge`, and `_resolution_cache` (D-33).
- Saved resolution stats (D-33). The module index, the dependency index and resolution stats are not in the state file
  (D-39).
- `streamrag/convention_resolvers.py` and `tests/test_convention_resolvers.py`; the Tauri `invoke` cases move to the
  resolver's tests. The Tauri event and barrel resolvers are deleted (D-33), with the matching of `on()` and `emit()`
  (D-38).
- `streamrag/workspace.py`, `tests/test_workspace.py` and `WORKSPACE_MANIFEST_FILES` (D-32).
- `KNOWN_EXTERNAL_PACKAGES`, `KNOWN_RUST_CRATES`, `JAVA_EXTERNAL_PREFIXES`, `STDLIB_MODULES`, `NODE_STDLIB_MODULES`,
  `local_packages` and the extractor's `_is_external` (D-33).
- `SUPPORTED_EXTENSIONS`, `JS_EXTENSIONS`, `_LANG_BUILTINS` and the other copies of the extension list (D-38).
- `streamrag/bridge/_original.py` (its live code moves), `streamrag/bridge/processor.py`,
  `streamrag/bridge/node_finder.py`, `streamrag/bridge/edge_creator.py`, `streamrag/bridge/edge_resolver.py` and
  `streamrag/bridge/external_detector.py`, with their tests (D-27).
- `MAX_PENDING_EDGE_RETRIES` (D-27).
- The instance fields `_resolve_context` and `_last_confidence` (D-27).

**Stated cost.** Recall falls where the closest-path guess was right. Rust, C, C++ and Java have no measured accuracy
today (D-33).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| name-resolution-A1 | Which resolver is real | The live code of `streamrag/bridge/_original.py` moves to `link.py`, `resolve.py` and `modules.py`; `node_finder.py`, `edge_creator.py`, `edge_resolver.py` and `external_detector.py` are deleted with their tests. | D-27 |
| name-resolution-A2 | Linking by name alone | It survives in one form, `unique-name`: exactly one candidate of that name among project files of the same language family, with test-file definitions left out for a non-test caller. A name bound by an import never reaches it. | D-33 |
| name-resolution-A3 | What is external | An import whose module maps to no project file is external and is never linked to project code; the fixed lists are deleted. | D-33 |
| name-resolution-A4 | Callers of a deleted or renamed target | They are resolved again by `link_node` under the ordinary rules. A caller that imports the name stays unlinked; a caller with no import binding gets a `unique-name` link when exactly one definition is left. A breaking entry is recorded in both cases. | D-24 |
| name-resolution-A5 | Same links on every route | One function `link_node` creates every link, the rules never read stored links, and a property test holds an updated graph equal to a fresh bulk build. | D-31 |
| name-resolution-A6 | Two files claim one module name | `ModuleIndex` holds a set of files per name; a `.pyi` file beside its `.py` file is dropped, then the longest shared directory prefix with the importer wins and a tie makes no link. | D-32 |
| name-resolution-A7 | Meaning and display of confidence | Confidence is a property derived from `via` and is not stored: `import`, `same-file`, `inheritance` are high, `type` and `convention` medium, `unique-name` low; tools print `via` and mark low links (D-16). | D-33 |
| name-resolution-A8 | Unused resolution pieces | `streamrag/similarity.py`, the ambiguity queue, `_resolution_cache`, saved stats, `streamrag/convention_resolvers.py` and the Tauri event and barrel resolvers are deleted; the Tauri `invoke('name')` rule stays as `resolve_convention` in `resolve.py`. | D-33 |
| name-resolution-A9 | JavaScript aliases, workspaces, dotted calls | Aliases resolve through `tsconfig.json` and workspaces with no suffix guess. A dotted call in a JavaScript or TypeScript file links only through a class, an import of a project module or `typed_calls`, never by `unique-name`. | D-33 |
| name-resolution-A10 | When a full relink runs; fan-out | Only when the graph is built from nothing; one `apply` relinks at most 500 nodes inline (`RELINK_BUDGET`, design constant) and queues the rest. | D-31 |

## How to check

From D-33:

- Tests 1, 2, 4, 5, 6 and 7 of `tests/test_resolution_probes.py` (listed under D-31 below) pass.
- Every link in the fixture has a `via` from the six values, and constructing a `GraphEdge` without `via` raises
  `TypeError`.
- One unit test per rule:
  - an inherited method links with `inheritance`;
  - an annotated receiver links with `type`;
  - a written `Type.m` links with `import` or `same-file`;
  - `obj.send()` with one `send` method in a Python project links with `unique-name`, with two it makes no link, and
    the same call in a TypeScript file makes no link;
  - a non-test caller and one candidate that lives in `tests/` make no link;
  - `x.append(1)` with one project method named `append` makes no link;
  - `invoke('get_users')` links to the Rust command with `convention`.
- `python benchmarks/accuracy/run.py --check` passes with precision per project not below the committed baseline. The
  `--check` flag is new and is built in D-41. The recall change is recorded in the result file in the same change.
- `ls streamrag/similarity.py streamrag/convention_resolvers.py` fails for both.
- `grep -rn "STDLIB_MODULES\|KNOWN_EXTERNAL_PACKAGES\|local_packages\|_last_confidence" streamrag` is empty.
- With `pkg/a.py` defining `bar`, `zzz/other.py` defining `foo` and `pkg/c.py` holding `from pkg.a import foo` and a
  call of `foo`, a bulk build gives the import node and the caller no outgoing link.

From D-31:

- A property test applies random edit, rename, remove, comment-insert and break-then-fix sequences to a fixture that
  includes `x/util.py`, `y/util.py`, a star import and a second definition of an existing method name. It asserts that
  the sorted nodes with spans and the sorted `(source, target, type, via)` links equal a fresh bulk build, for a fixed
  seed set in CI and with `check_invariants()` after every step.
- `tests/test_resolution_probes.py` holds nine named tests, each run on the edit route and on the bulk route with equal
  results:
  1. `test_builtin_named_function`: `def format(x)` and `def use(): format(1)` in one file give one `calls` link with
     `via = same-file`.
  2. `test_unknown_package_import`: `from somepkg.tools import parse` with a call, and `other/z.py` defining `parse`,
     give no link between the two files.
  3. `test_star_import`: `pkg/b.py` with `def helper()` and `pkg/a.py` with `from pkg.b import *` and
     `def use(): helper()` give an `imports` link and a `calls` link to `pkg/b.py:helper`, both `via = import`.
  4. `test_no_link_across_languages`: `render_page()` called in `app/a.py` and defined only in `native/x.rs` gives no
     link.
  5. `test_dotted_call_on_package_import`: `web/a.ts` imports `api` from `some-sdk` and calls `api.loadUsers()`;
     `web/store.ts` defines `Store.loadUsers`; no link.
  6. `test_rename_leaves_importing_caller_unlinked`: with `pkg/a.py` defining `foo`, `pkg/c.py` holding
     `from pkg.a import foo` and `def use(): foo()`, and `zzz/other.py` defining `foo`, the import node has exactly one
     link before the rename; after `foo` becomes `bar`, `use` and the import node have no outgoing link, and the
     `ChangeSet` has one breaking entry with reason `renamed`.
  7. `test_link_counts_per_via`: `def a(): b()` and `def b()` give one `same-file` link, and the per-`via` counts are
     equal on both routes.
  8. `test_module_name_collision`: the checks of D-32.
  9. `test_local_definition_wins_over_import`: `pkg/b.py` with `def helper()` and `pkg/a.py` with
     `from pkg.b import helper`, `def helper()` and `def use(): helper()` link `use` to `pkg/a.py:helper` with
     `via = same-file`, also after `from_state(export_state())`.
- With 2,000 referrers of one name, adding a second definition of it relinks at most 500 inline, sets
  `ChangeSet.deferred` to the rest, shows a `relink_pending` notice, and the graph equals the bulk build once
  `relink_pending` returns 0.
- Editing only the body of a method named `get` in a project with 50 mentions of `*.get` calls `link_node` once.
- A restart with one changed file calls `link_node` only for the nodes that rules (a) to (d) select.
- A test asks for `get_callers` while a bulk build of 1,000 files is draining and gets an answer with the `indexing`
  notice.

From D-30:

- A `link_node` patched to raise once for one dependent still commits the edited file, adds 1 to the revision, puts a
  warning in the journal entry, and the next `relink_pending` call links the dependent, after which the graph equals a
  fresh bulk build.
- A `link_node` patched to raise every time for one node leaves `pending_relinks == 0` after three drains, lists the
  node in `link_failures()`, and tool answers carry `relink_pending`.

From D-32:

- Adding `x/util.py` and `y/util.py` in both orders gives identical lookups.
- `x/a.py` importing `util` resolves to `x/util.py`; `z/a.py` gets no link; after removing `y`, `z/a.py` resolves to
  `x`.
- With `x/util.py` and `x/util.pyi`, `x/a.py` and `z/a.py` both resolve `util` to `x/util.py`.
- The saved state has no module index key.
- `ls streamrag/workspace.py tests/test_workspace.py` fails for both, and
  `grep -rn "workspace import\|WORKSPACE_MANIFEST_FILES" streamrag` is empty.
- `from .b import c` in `src/pkg/a.py` links to `src/pkg/b.py`.

From D-24:

- With `pkg/a.py` defining `foo`, `zzz/other.py` defining another `foo`, and `pkg/c.py` holding `from pkg.a import foo`
  and a call: renaming `foo` to `bar` in `pkg/a.py` gives one breaking entry with reason `renamed`, `new_name` equal to
  `bar`, the caller with file and line, and the import node under `importers`. Afterwards the import node and the
  caller in `pkg/c.py` have no outgoing link.
- In a second fixture where `pkg/a.py:foo` is the only `foo` and the caller has no import, the same rename gives the
  same breaking entry and the caller has no outgoing link.
- In both fixtures no caller has a link to a `foo` in another file with a `via` other than `unique-name`, and the sorted
  `(source, target, type, via)` links equal a fresh bulk build of the final files.
- Removing the file of a called function gives reason `file_removed`.

From D-27:

- `git ls-files streamrag/bridge` prints exactly seven lines: `streamrag/bridge/__init__.py`,
  `streamrag/bridge/constants.py`, `streamrag/bridge/js_modules.py`, `streamrag/bridge/link.py`,
  `streamrag/bridge/modules.py`, `streamrag/bridge/resolve.py` and `streamrag/bridge/update.py`.
- A lint test fails on `bridge\._[a-z]` outside `streamrag/bridge/`.
- `wc -l streamrag/bridge/*.py` shows no file over 800 lines.
- A test asserts that every upper-case name in `streamrag/bridge/constants.py` is imported by another file.
- `grep -rn "get_affected_files\|get_module_exports\|note_local_package\|process_change\|resolve_all_edges" streamrag benchmarks`
  is empty.

From D-16:

- An `inherits` link appears under `inherits` in `get_callers`.

From D-38:

- Registry lookups succeed for `a.mts`, `a.cts`, `a.mjs`, `a.cjs` and `A.TS`, and `a.C` returns `unsupported`.
- A call to `f` in `a.c` links to the one definition of `f` in `a.h`.
- `emit("x")` in a Java fixture creates no reference.
- The grep for extension literals given in D-38 prints nothing outside `streamrag/languages/table.py` (new).

From D-34:

- A lint test fails on `graph\._[a-z]` outside `streamrag/graph.py`.
- Adding `unique-name` then `import`, and `import` then `unique-name`, for one triple both leave `via == "import"`.
