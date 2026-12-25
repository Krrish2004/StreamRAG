# Name resolution

A parser reports names: a function calls `send`, a class inherits from `Session`, a file imports `encode`. Name
resolution decides which node in the graph each name means and creates the link. Every answer about callers, impact,
cycles and unused code is read from these links, so the MCP tools, the dashboard and the BREAKING note all depend on it.

On this page `_original.py` means `streamrag/bridge/_original.py`. A *link* is an edge of the graph. A *definition* is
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
| An entity is added or renamed by an edit | `_original.py:565-566`, `:617` | `_create_first_pass_edges`, `_original.py:948-1040` |
| An entity is added or changed by an edit | `_original.py:713-717` | `_resolve_pending_edges`, `_original.py:1042-1145` |
| Another file mentions a name that changed | `_original.py:731-735` | `_relink_dependents`, `_original.py:865-885`, which calls `_link_import` (`:887-901`) and `_link_references` (`:911-933`) |
| First index, or a restart that found a change | `streamrag/daemon.py:492-499` | `resolve_steps`, `_original.py:1151-1240`, which calls `_link_import` and `_link_references` |

1. An edit adds the file's nodes, then calls `_create_first_pass_edges` for each added entity (`_original.py:564-566`).
   For calls and decorators it looks for a function first and a class second (`_original.py:954-960`, `:1022-1028`).
   For base classes and type references it looks for a class (`_original.py:972-974`, `:1006-1008`).
2. In the same loop a *reverse sweep* runs: every import node in another file that has the same name as the new
   definition gets an `imports` link to it. The module the import names is not checked (`_original.py:568-578`). The
   same sweep exists for renames (`_original.py:618-627`) and in the second pass (`_original.py:1101-1112`).
3. `_resolve_pending_edges` then runs for every added and changed entity (`_original.py:713-717`), so an added entity
   is resolved twice.
4. `_relink_dependents` collects every node that mentions a touched name through `graph.get_referrers`, which matches on
   the last segment of the name (`streamrag/graph.py:77-89`). Only nodes in other files are kept
   (`_original.py:878`). Import nodes are linked again. Every other node loses its outgoing links and is resolved
   again, inheritance first (`_original.py:871-885`). There is no limit on the number of nodes.
5. During the first index the daemon sets `bridge._bulk_loading` (`streamrag/daemon.py:492`). While it is set an
   edit adds nodes and no links (`_original.py:526-527`, `:832-863`). The daemon then drains `resolve_steps` when at
   least one file changed (`streamrag/daemon.py:498-499`). `resolve_steps` clears every link in the graph and
   rebuilds the module index from sorted paths (`_original.py:1172-1179`), links imports by module (`:1182-1184`),
   links each import that still has no link to the closest definition of the same name (`:1196-1216`), and then links
   inheritance and the other references in batches of 200 nodes (`RESOLVE_BATCH_NODES`, `_original.py:67`,
   `:1228-1240`). It yields between batches.

The routes differ. A star import is expanded by the two edit routines (`_original.py:990-993`, `:1088-1090`) and
skipped by `_link_import` (`_original.py:891`), which is what the bulk pass and the relink use. Only
`_create_first_pass_edges` counts statistics; `_link_references` passes `count_attempt=False` (`_original.py:922`).

### Finding the target of a reference

`_find_target_node` (`_original.py:1524-1587`) runs for each referenced name.

1. It sets the instance field `_last_confidence` to `none` (`_original.py:1547`). The caller reads this field after the
   call to label the link (`_original.py:930`, `:957`).
2. In a JavaScript or TypeScript file with no stored answer for the name (step 0 below), when the first part of the
   name is bound by an import from inside the project, the answer is whatever `JsModules.reference` returns, found or
   not (`_original.py:1549-1558`). Otherwise a `Class.method` of a class in the same file is tried
   (`_original.py:1559-1565`).
3. `_is_external_name` rejects the name (`_original.py:1458-1522`). It tests the Python `BUILTINS` set first, for every
   language (`_original.py:1461`), then the set for the file's extension (`:1465-1468`), then dotted names whose first
   part is a builtin, a standard-library or known package, a Node module, a Rust crate or a Java prefix
   (`:1471-1495`). A dotted name with a lowercase first part is external when that part is no module and no class and
   no method of that name exists (`:1499-1511`). A dotted name whose last part is in `COMMON_ATTR_METHODS`
   (`streamrag/models.py:102`) is external when no node has the full name (`:1513-1520`).
4. `_find_target_node_impl` walks the ladder below (`_original.py:1589-1872`).
5. In a JavaScript or TypeScript file that has any import, a bare name found in another such file is dropped
   (`_original.py:1580-1582`).

The ladder; the first step that finds a node wins.

| Step | What is tried | Lines in `_original.py` | Label |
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
prefix otherwise (`_original.py:1655-1665`, `:1732-1764`, `:1847-1850`). The score is 0.4 import affinity, 0.25 shared
references, 0.2 graph distance, 0.1 file-name similarity and 0.05 path similarity
(`streamrag/similarity.py:127-133`). A candidate in a test file scores minus infinity when the caller is not a test,
but only in the "any other file" branches (`_original.py:1744-1745`, `:1765-1766`).

When more than one candidate exists and statistics are being counted, the reference is appended to `_ambiguous_edges`,
a list capped at 100 entries (`_original.py:1771-1788`).

### Finding the target of an import

`_find_import_target` (`_original.py:1303-1402`):

1. JavaScript and TypeScript with a relative or alias module: `JsModules.module_file` finds the file, then the named
   export is taken, and when it is missing the `default` export is taken (`_original.py:1313-1318`).
2. Early exit when the module is in a fixed list. The Python standard-library and known-package lists are tested
   for a file of any language; in a Python file a top-level name that is a local package is exempt
   (`_original.py:795-799`, `:1320-1335`). Then Node modules and `@scope` packages in JavaScript and TypeScript files
   (`:1337-1343`), Rust crates in `.rs` files (`:1345-1346`) and Java prefixes in `.java` files (`:1348-1350`).
3. Strategy 1: the module index gives the file; a definition of that name in it wins, else an import in it is followed
   for up to 5 hops (`_original.py:1352-1370`, `:1277-1301`).
4. Strategy 2: any definition of that name in another file, closest path first, else one in the same file
   (`_original.py:1372-1388`).
5. Strategy 3: a re-export chain from any import of that name in another file (`_original.py:1390-1400`).

Links made by `_link_import` and by the two edit routines are labelled `high` whichever strategy found the target
(`_original.py:898`, `:1001`, `:1098`). Links from the first reverse sweep and from the bulk sweep carry no
properties (`_original.py:574-578`, `:1212-1215`). Star-import links carry `medium` and `via_star`
(`_original.py:1266-1271`).

`_get_imported_file_paths` returns the files reached by a file's `imports` links (`_original.py:1404-1420`). Steps 3, 5,
6 and 9 and `_find_class` (`_original.py:1926`) use it to decide what "imported" means. It is cached only inside one
batch of the bulk pass (`_original.py:1231-1239`).

### The module index

`_update_module_file_index` registers every dotted suffix of a file path for all supported extensions, and registers
`__init__`, `index` and `mod` files under their folder name (`_original.py:2044-2067`). The first file keeps a name; a
second file sets a collision flag (`_original.py:2069-2075`). A lookup of a flagged name returns nothing
(`_original.py:161-165`). `remove_file` deletes only the keys that point at the removed file and clears the flag only
for those keys (`_original.py:2197-2201`).

`_local_packages` holds the top-level folder or file names of Python files (`_original.py:784-793`). A name in it is
never treated as external in a Python file (`_original.py:795-799`).

### JavaScript and TypeScript modules

`JsModules.module_file` turns `@/x/y` and `~/x/y` into a dotted suffix and looks it up in the module index
(`streamrag/bridge/js_modules.py:46-48`). A specifier that does not start with `.` gives nothing (`:49-50`). A relative
path is tried with eight extensions and with `/index` (`:51-63`). `export` finds a definition in the file, else follows
an import of that name, else follows each `export *` (`:73-91`). `_follow` takes the `default` export when the named one
is missing (`:106`). `binding` accepts only imports whose module starts with `.`, `@/` or `~/` (`:109-114`).

### Pieces with no caller

- `get_ambiguous_edges` and `resolve_ambiguous_edge` (`_original.py:1874-1919`) are called only from
  `tests/test_llm_resolution.py:45-196`. `resolve_ambiguous_edge` is the only writer of `_resolution_cache`
  (`_original.py:156`, `:1893`), so step 0 of the ladder never finds an answer outside that test file.
- `NodeFinder`, `EdgeResolver`, `EdgeCreator` and `ExternalDetector` are constructed in
  `streamrag/bridge/processor.py:74-78` and exported in `streamrag/bridge/__init__.py:8-18`. No other file under
  `streamrag`, `scripts`, `hooks` or `benchmarks` names them. `streamrag/bridge/processor.py` forwards work to
  `_original.py` (`streamrag/bridge/processor.py:90`, `:183-202`).
- `MAX_PENDING_EDGE_RETRIES` is defined at `streamrag/bridge/constants.py:22` and read nowhere else.
- `streamrag/workspace.py:15` is imported by `scripts/query_graph.py:520` and its cache is cleared at
  `streamrag/daemon.py:1693`. The resolver does not import it.

## Contracts

What other modules rely on today.

- **`resolve_steps()` and `resolve_all_edges()`.** A generator of link counts and its sum (`_original.py:1147-1151`).
  Callers: `streamrag/daemon.py:499`, `benchmarks/accuracy/run.py:86`. It clears every link first and sets
  `_bulk_loading` to false (`_original.py:1172-1173`, `:1224`).
- **`_bulk_loading`.** Set and cleared from outside the bridge (`streamrag/daemon.py:492`, `:503`), and cleared by
  `resolve_steps` as well (`_original.py:1224`).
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
  (`_original.py:2204-2214`). Caller outside the bridge: `scripts/query_graph.py:672`.
- **Node properties the resolver reads.** `calls`, `inherits`, `type_refs`, `decorators` (`_original.py:904-909`) and
  `imports` as `[module, name]` pairs (`_original.py:890-893`). In JavaScript, `params == ["export *"]` marks a star
  re-export (`streamrag/bridge/js_modules.py:87`) and an import with an empty module stands for `export default`
  (`streamrag/bridge/js_modules.py:100-101`).
- **Graph indexes the resolver reads directly.** `_nodes`, `_nodes_by_name`, `_nodes_by_method`, `_nodes_by_type`,
  `_callers_of`, `_outgoing_edges`, `_incoming_edges` (`_original.py:1169-1173`, `:1357`, `:1640`, `:2002-2005`) and
  `get_referrers` (`streamrag/graph.py:77-89`).
- **Output.** Links in `bridge.graph` are the only output. No MCP tool calls the resolver.

## Failure behaviour

| Situation | Today | Target design |
|---|---|---|
| A bare name has no function or class of that name in the project | Steps 9 and 10 still link it to a method or to any node of that name, labelled `low` (`_original.py:1830-1871`) | No link (D-33) |
| Several definitions share the name and nothing else decides | The scorer or the path prefix picks one, labelled `medium` or `low` (`_original.py:1740-1748`, `:1799-1810`) | No link: `unique-name` needs exactly one definition in the same language (D-33) |
| An import names a package the fixed lists do not know | Strategy 2 links it to a project definition of the same name, labelled `high` (`_original.py:1372-1388`, `:898`) | The import is external and is never linked to project code (D-33) |
| Two files claim one module name | The lookup returns nothing for both (`_original.py:161-165`) | The file sharing the longest directory prefix with the importer wins; a tie makes no link (D-32) |
| One of two colliding files is removed | The flag stays, or the key is deleted and the other file is not registered again (`_original.py:2197-2201`) | Removal deletes the file from its sets, so the other file resolves (D-32) |
| The target of a call is renamed or deleted | Callers are resolved again through the whole ladder (`_original.py:865-885`); callers are recorded only for removals (`_original.py:504-518`) | One breaking entry names the callers; they are linked again only on import, type, same-file or inheritance evidence (D-24) |
| A project function has the name of a Python builtin | Never linked, in any language (`_original.py:1461`) | A same-file definition or an explicit import of the name wins over a builtin (D-33) |
| A named JavaScript import is missing from its module | The `default` export is linked (`streamrag/bridge/js_modules.py:106`, `_original.py:1317`) | No link; the fallback applies only to an import written as a default import (D-33) |
| `SemanticPath` raises during lookup | The exception is swallowed and the next step runs (`_original.py:1684-1685`) | `SemanticPath` is deleted; same-file is decided from the graph's by-file index (D-31) |
| Linking one node raises | No handler in the linking code (`_original.py:865-885`, `:911-933`) | Caught for that node, logged, added to `ChangeSet.warnings`, and the node goes on the relink queue (D-30) |
| An edit touches a name with many referrers | All of them are resolved inside the edit (`_original.py:871-885`) | At most `RELINK_BUDGET = 500` nodes inline; the rest is queued and answers carry `relink_pending` (D-31) |
| A restart finds one changed file | Every link is cleared and rebuilt (`streamrag/daemon.py:498-499`, `_original.py:1172-1173`) | Only files whose hash differs are reconciled, like edits (D-31) |
| A question arrives during a full relink | The graph is partly linked between yields (`_original.py:1225`, `:1240`) | A full relink runs only when the graph is built from nothing, and the daemon is in state `indexing` for all of it (D-31) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| An import is linked to any new definition of the same name in another file, and that link then makes later lookups "imported" | `_original.py:568-578`, `:1101-1112`, `:1196-1216`, `:1404-1420` | High | D-31 |
| After a rename or deletion, the import and the callers move to an unrelated definition of the same name, labelled `high` | `_original.py:865-885`, `:1372-1388`, `:1793-1801` | High | D-24 |
| An import from an unknown third-party package is linked to project code, labelled `high` | `_original.py:1372-1388`, `:898`; fixed lists at `streamrag/models.py:197`, `:240`, `:250` | High | D-33 |
| No step filters candidates by language, so a Python call links to a Rust function | `_original.py:1708-1718`, `:1854-1871` | High | D-33 |
| A dotted call on a package import in JavaScript links to a project method of that name | `streamrag/bridge/js_modules.py:112`, `_original.py:1580`, `:1639-1650` | High | D-33 |
| The same project gives different links on different routes: star imports, sweeps, link properties | `_original.py:990-993`, `:891`, `:574-578`, `:1211-1215` | High | D-31 |
| Step 4 depends on `_semantic_paths`, which is filled only when a file is parsed and is not saved | `_original.py:333-338`, `:1670`; `streamrag/storage/memory.py:44-58` | High | D-31 |
| The Python `BUILTINS` set is tested before the file's language | `_original.py:1461`; `streamrag/models.py:70-99` | Medium | D-33 |
| A module-name collision is sticky and removal leaves a hole | `_original.py:2069-2075`, `:2197-2201` | Medium | D-32 |
| Statistics and the ambiguity list are filled on one route only. The counters are never reset and are saved; the list is capped at 100 entries and is not saved | `_original.py:922`, `:1771-1788`; `streamrag/storage/memory.py:57`, `:126-133` | Medium | D-33 |
| `confidence` is recorded and no MCP tool shows it | no match for "confidence" under `streamrag/mcp_tools`; `streamrag/graph.py:730-733` | Medium | D-16 |
| Three copies of the linking loop | `_original.py:948-1040`, `:1042-1145`, `:887-933` | Medium | D-31 |
| No limit on dependents relinked per edit | `streamrag/graph.py:77-89`; `_original.py:733-735`, `:871-885` | Medium | D-31 |
| `_get_imported_file_paths` walks the file's nodes on every lookup outside the bulk pass | `_original.py:1404-1420`, `:1642`, `:1687` | Medium | D-31 |
| Every edit invalidates the scorer, and the next tie rebuilds its indexes over all nodes | `_original.py:706-711`; `streamrag/similarity.py:57-64`, `:111-112` | Medium | D-33 |
| A full relink clears all links first and yields while rebuilding; one changed file at restart triggers it | `_original.py:1172-1173`, `:1225`; `streamrag/daemon.py:498-499` | Medium | D-31 |
| The result travels through instance fields `_last_confidence` and `_resolve_context` | `_original.py:102`, `:159`, `:917-930`, `:1547`, `:1776` | Medium | D-27 |
| `except (ImportError, Exception): pass` hides every `SemanticPath` failure | `_original.py:339-340`, `:1684-1685` | Medium | D-31 |
| Storage reads and writes the resolver's private fields | `streamrag/storage/memory.py:54-57`, `:117-133` | Medium | D-27, D-32, D-39 |
| The resolver reads and clears the graph's private indexes | `_original.py:1169-1173`, `:1357`, `:2002-2005`; `streamrag/bridge/js_modules.py:67` | Medium | D-34 |
| A second resolver is built and never called | `streamrag/bridge/processor.py:74-78`; `streamrag/bridge/node_finder.py:156-157`, `:226` | Medium | D-27 |
| The ambiguity list and its cache have no caller outside one test file | `_original.py:1874-1919`; `tests/test_llm_resolution.py:45-98` | Low | D-33 |
| Two inheritance walks with different rules: no depth limit, and 5 levels | `_original.py:1931-1947`, `:1949-1980` | Low | D-31 |
| Path similarity is written three times | `_original.py:48-58`; `streamrag/similarity.py:10-26`; `streamrag/convention_resolvers.py:338-351` | Low | D-33 |
| Extension lists disagree on `.mts` and `.cts` | `streamrag/bridge/js_modules.py:16`; `_original.py:35-45`, `:1327`; `streamrag/models.py:306-310` | Low | D-38 |
| The Tauri command resolver accepts every TypeScript or JavaScript call, not only `invoke` | `streamrag/convention_resolvers.py:96`, `:114-139` | Low | D-38 |
| `@/` and `~/` are a suffix lookup over the whole project; other bare specifiers are never project files | `streamrag/bridge/js_modules.py:46-50`; `_original.py:1342-1343` | Low | D-32, D-33 |
| A named import falls back to the default export although the file header says nothing is guessed | `streamrag/bridge/js_modules.py:3-4`, `:106` | Low | D-33 |
| A single class of a name is accepted without a file, import or language check, and the link is `high` | `_original.py:1924-1925`, `:1618` | Low | D-33 |
| The rename path has its own copy of the reverse sweep | `_original.py:618-627` | Low | D-31 |
| The docstring's priority list does not match the code | `_original.py:1533-1541` against `:1793-1810` | Low | D-43 |

## Target design

Nothing in this section is built.

**Files.** The bridge package will hold exactly `__init__.py`, `constants.py`, `js_modules.py`, `link.py`,
`modules.py`, `resolve.py` and `update.py` (D-27). `link.py`, `modules.py`, `resolve.py` and `update.py` are new files;
none of them exists today. Name resolution is four of the seven:

| File | Content | Decision |
|---|---|---|
| `streamrag/bridge/link.py` (new) | `link_node(node)`, the only code that creates links | D-27, D-31 |
| `streamrag/bridge/resolve.py` (new) | The resolver rules | D-27, D-33 |
| `streamrag/bridge/modules.py` (new) | `ModuleIndex` | D-27, D-32 |
| `streamrag/bridge/js_modules.py` (exists today) | JavaScript and TypeScript import following | D-27 |

The target is that no file under `streamrag/bridge` exceeds 800 lines (D-27).

**Public surface.**

- `link.link_node(node)`. Edits, dependent relinking and the bulk pass all use it (D-31).
- The resolver is an ordered list of rules that returns `(node, via)` or nothing (D-33). `via` is the rule that created
  a link.
- `ModuleIndex` maps a module name to a set of files (D-32).
- Confidence and the resolve context are arguments and return values, not fields on the bridge instance (D-27).

**Rules.** `via` is one of six values and is stored on every link. Confidence is derived from it and is never missing
(D-33).

| `via` | Confidence |
|---|---|
| `import`, `same-file`, `inheritance` | high |
| `type`, `convention` | medium |
| `unique-name` | low |

- A same-file module-level definition wins over an imported one of the same name. This is decided from the graph's
  by-file index (D-31).
- `unique-name` is the one form of linking by name alone: exactly one definition of that name exists among project
  files of the same language (D-33).
- `convention` has one resolver: Tauri `invoke('name')` to a Rust command. It is the only link across languages
  (D-33). The rule is a flag in the language table, on for TypeScript and JavaScript only, and these references stay
  `calls` links with `via = convention` (D-38).
- An import whose module maps to no project file is external and is never linked to project code (D-33).
- Builtin name sets are per language. A same-file definition or an explicit import of the name wins over a builtin
  (D-33). The builtin set is a column of the language table `streamrag/languages/table.py`, a new file (D-38).
- JavaScript and TypeScript: aliases resolve through `tsconfig.json` and workspaces with no suffix guess. The
  default-export fallback applies only to an import written as a default import. A named import missing from its module
  makes no link. A dotted call whose receiver is a package import or an unknown variable makes no link (D-33).
- Star imports are expanded on every route (D-31). A star import node is named `<module>.*` (D-28).
- Inheritance uses one walk with a visited set (D-31).
- `.pyi` files are indexed and the resolver prefers the `.py` definition when both exist (D-36).
- React role tags live in a `tags` field that is never resolved as a name (D-38).
- Former callers of a deleted or renamed definition are resolved again only on import, type, same-file or inheritance
  evidence. With none they stay unlinked and are never moved to another definition of the same name (D-24).

**Module index.** One file for a name resolves. Several resolve to the file that shares the longest directory prefix
with the importer; a tie makes no link. Removal deletes the file from its sets. The index reads `tsconfig.json`
`paths` and `baseUrl` and `package.json` `workspaces` (D-32).

**State owned.**

- `ModuleIndex`, owned by the resolver. It is not saved; it is rebuilt from tracked files on load (D-32).
- A cache of imported files per file per revision (D-31).
- `via` on each link, saved with the links in the state file (D-39).
- Resolution statistics are not state: they are counted from links per `via` on demand (D-33).

**Invariant.** For every sequence of edits, removals and restarts, the graph (nodes, links, `via`) equals a fresh bulk
build of the final files, and bulk builds in every file order are equal. A property test holds this (D-31).

**Limits.**

- `RELINK_BUDGET = 500` dependent nodes relinked inside one `reconcile`. This is a design constant. The rest goes on
  the indexer's sliced work queue, and answers carry a `relink_pending` notice with the count until it drains (D-31).
- A full relink runs only when the graph is built from nothing: first index, discarded state, `reindex`. A restart
  reconciles only the files whose hash differs (D-31).
- Referrer entries are exact: replacing a node drops its old references (D-31).

**What tools show.** `get_callers` and `get_callees` group by link kind and print each link's `via` when it is not
`import`. Links with low confidence are shown and marked (D-16).

**Deleted.**

- `_create_first_pass_edges`, `_resolve_pending_edges` and every reverse sweep over imports by name (D-31).
- `ScopeAwareExtractor` and `SemanticPath` (D-31).
- The closest-path guess, the any-node-of-that-name step, a bare name treated as a method across files, and every
  match across languages (D-33).
- `streamrag/similarity.py` and the three `_path_similarity` copies (D-33).
- The ambiguity queue with `resolve_ambiguous_edge`, and `_resolution_cache` (D-33).
- Saved resolution stats (D-33). The module index, the dependency index and resolution stats leave the state file
  (D-39).
- The Tauri event and barrel resolvers (D-33), and matching of `on()` and `emit()` (D-38).
- `KNOWN_EXTERNAL_PACKAGES`, `KNOWN_RUST_CRATES`, `JAVA_EXTERNAL_PREFIXES`, `STDLIB_MODULES` and `NODE_STDLIB_MODULES`
  (D-33).
- `SUPPORTED_EXTENSIONS` and the six other copies of the extension list (D-38).
- `_original.py` (its live code moves), `processor.py`, `node_finder.py`, `edge_creator.py`, `edge_resolver.py` and
  `external_detector.py`, with their tests (D-27).
- The instance fields `_resolve_context` and `_last_confidence` (D-27).

**Stated cost.** Recall falls where the closest-path guess was right. Rust, C, C++ and Java have no measured accuracy
today (D-33).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| name-resolution-A1 | Which resolver is real | The live code of `_original.py` moves to `link.py`, `resolve.py` and `modules.py`; `node_finder.py`, `edge_creator.py`, `edge_resolver.py` and `external_detector.py` are deleted with their tests. | D-27 |
| name-resolution-A2 | Linking by name alone | It survives in one form, `unique-name`: exactly one definition of that name among project files of the same language. | D-33 |
| name-resolution-A3 | What is external | An import whose module maps to no project file is external and is never linked to project code; the fixed lists are deleted. | D-33 |
| name-resolution-A4 | Callers of a deleted or renamed target | They are resolved again only on import, type, same-file or inheritance evidence, and otherwise stay unlinked and are reported in a breaking entry. | D-24 |
| name-resolution-A5 | Same links on every route | One function `link_node` creates every link, and a property test holds an updated graph equal to a fresh bulk build. | D-31 |
| name-resolution-A6 | Two files claim one module name | `ModuleIndex` holds a set of files per name; the longest shared directory prefix with the importer wins and a tie makes no link. | D-32 |
| name-resolution-A7 | Meaning and display of confidence | Confidence is derived from `via` and never missing: `import`, `same-file`, `inheritance` are high, `type` and `convention` medium, `unique-name` low; tools print `via` and mark low links (D-16). | D-33 |
| name-resolution-A8 | Unused resolution pieces | `similarity.py`, the ambiguity queue, `_resolution_cache`, saved stats and the Tauri event and barrel resolvers are deleted; the Tauri `invoke('name')` resolver stays. | D-33 |
| name-resolution-A9 | JavaScript aliases, workspaces, dotted calls | Aliases resolve through `tsconfig.json` and workspaces with no suffix guess, and a dotted call on a package import or an unknown variable makes no link. | D-33 |
| name-resolution-A10 | When a full relink runs; fan-out | Only when the graph is built from nothing; one `reconcile` relinks at most 500 dependent nodes inline and queues the rest. | D-31 |

## How to check

From D-33:

- A Python call makes no link to a Rust function.
- `from somepkg.tools import parse` makes no link.
- `def format` plus `format(1)` makes a `same-file` link.
- A dotted call on a package import makes no link.
- Every link in the fixture has a `via` from the six values.
- `python benchmarks/accuracy/run.py --check` passes with precision per project not below the committed baseline, and
  the recall change is recorded in the result file in the same change.
- `ls streamrag/similarity.py` fails.

From D-31:

- A property test applies random edit, rename, remove and break-then-fix sequences to a fixture that includes
  `x/util.py`, `y/util.py` and a star import, and asserts the sorted `(source, target, type, via)` links equal a fresh
  bulk build, for a fixed seed set in CI.
- The nine probes in the name-resolution notes exist as named tests.
- With 2,000 referrers of one name, at most 500 are relinked inline, a `relink_pending` notice appears, and the graph
  equals the bulk build once the queue drains.
- A restart with one changed file calls `link_node` only for that file's nodes and their referrers.

From D-32:

- Adding `x/util.py` and `y/util.py` in both orders gives identical lookups.
- `x/a.py` importing `util` resolves to `x/util.py`; `z/a.py` gets no link; after removing `y`, `z/a.py` resolves to
  `x`.
- The saved state has no module index key.

From D-24:

- Renaming `foo` to `bar` with a caller gives one breaking entry with reason `renamed` that names the caller with file
  and line, and the caller has no outgoing link to another `foo`.
- Removing the file of a called function gives reason `file_removed`.

From D-27:

- `ls streamrag/bridge` prints exactly `__init__.py constants.py js_modules.py link.py modules.py resolve.py update.py`.
- A lint test fails on `bridge\._[a-z]` outside `streamrag/bridge/`.
- No file under `streamrag/bridge` exceeds 800 lines.

From D-16:

- An `inherits` link appears under `inherits` in `get_callers`.

From D-38:

- Registry lookups succeed for `a.mts`, `a.cts` and `A.TS`.
- `emit("x")` in a Java fixture creates no reference.
- A grep for extension literals in `streamrag/**/*.py` matches only `streamrag/languages/table.py` (new).

From D-34:

- A lint test fails on `graph\._[a-z]` outside `streamrag/graph.py`.
