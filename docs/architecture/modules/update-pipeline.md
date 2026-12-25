# Update pipeline

The update pipeline turns one changed file into changes to the graph: nodes added, removed or replaced, and links made
again. The daemon calls it for every file it indexes, the storage module rebuilds it from the saved file, and every
tool answer rests on the graph it leaves behind. "Bridge" on this page means the class `DeltaGraphBridge`, which holds
the pipeline.

| File | What it holds |
|---|---|
| `streamrag/bridge/_original.py` | The real `DeltaGraphBridge`, 2,253 lines: the pipeline, the linkers and name resolution |
| `streamrag/bridge/processor.py` | The class other modules import; it forwards everything to `_original.py` |
| `streamrag/bridge/__init__.py` | Exports the wrapper class and four helper classes |
| `streamrag/bridge/constants.py` | Seven constants; `processor.py` uses three as defaults and nothing reads the other four |
| `streamrag/bridge/edge_creator.py` | A linker helper that the wrapper builds and nothing calls |
| `streamrag/v2/operations.py` | Operation classes the pipeline creates and never reads back |

Name resolution (how a name such as `client.send` picks its target) lives in the same file and has its own page,
[name-resolution.md](name-resolution.md).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-update-pipeline-dark.webp">
  <img alt="The target design, not today's code. Six steps: the new text is the only text read, it is parsed once, the result is compared with the nodes the graph holds for that file, a complete plan is made, the plan is applied in one step, and link_node links the result. An arrow from the graph to the compare step shows that the graph's nodes are the file's previous version; an arrow from the apply step to the graph shows where the planned nodes are written." src="../figures/m-update-pipeline-light.webp">
</picture>

The figure shows the target design of `reconcile` (D-27 to D-31): `extract` is steps 1 and 2 and `apply` is steps 3
to 6. It is not built. Today's pipeline is the twelve steps under "One change" below.

## Today

### The class

- `streamrag.bridge.DeltaGraphBridge` is the wrapper in `processor.py` (`streamrag/bridge/__init__.py:7`). Its
  constructor builds the real bridge from `_original.py` (`streamrag/bridge/processor.py:60-66`).
- The wrapper forwards five methods by hand: `process_change`, `get_memory_usage`, `process_files_batched`,
  `process_directory` and `upsert_file` (`streamrag/bridge/processor.py:81-152`). It adds `get_file_content`, `get_stats` and `version`,
  which read the inner object (`streamrag/bridge/processor.py:154-180`). Every other attribute goes through `__getattr__` and
  `__setattr__` (`streamrag/bridge/processor.py:183-237`).
- The wrapper also builds `ExternalDetector`, `NodeFinder`, `EdgeCreator` and `EdgeResolver` "for future use"
  (`streamrag/bridge/processor.py:74-78`). No other line under `streamrag/`, `hooks/`, `scripts/` or `benchmarks/` uses the four
  attributes; `streamrag/bridge/processor.py:228` only lists their names.

### State the bridge holds

All of it is set in `DeltaGraphBridge.__init__` (`streamrag/bridge/_original.py:81-159`). The line numbers in the
table are in that file.

| Field | Meaning | Line |
|---|---|---|
| `graph` | The graph store | 95 |
| `_file_contents` | Path to the last text seen, at most `MAX_FILE_CONTENTS = 500` files | 96, 32 |
| `_tracked_files` | Paths that have been processed | 97 |
| `_dependency_index`, `_file_dep_names` | Called name to the files that call it, and the reverse | 98, 112 |
| `_module_file_index`, `_module_file_collisions` | Module name to one file, and names two files claim | 99-100 |
| `_latest_entities` | The entities of the most recent parse; a scratch value | 101 |
| `_bulk_loading` | While true, `process_change` adds nodes and makes no links | 116 |
| `_content_hashes` | Path to the hash of the indexed text | 118 |
| `_local_packages` | Top-level Python names this project provides | 121 |
| `_op_log`, `_last_batch`, `_op_log_mark` | A log of `v2` operation objects | 130-132 |
| `_versioned`, `_hierarchical`, `_propagator`, `_propagating` | Hooks into the `v2` package, and a guard against re-entry | 135-143 |

### One change: `process_change`

An **entity** is one function, class, variable, import or block of top-level code that a parser found. The caller
passes a `CodeChange` with the file path, the old text and the new text (`streamrag/models.py:50-54`,
`streamrag/bridge/_original.py:471-474`).

1. **Local package.** `note_local_package` records the top-level name a Python file provides. It ignores absolute
   paths (`streamrag/bridge/_original.py:472`, `:784-793`).
2. **Unknown old text.** When the old text is empty and the graph holds nodes for the file, `_forgotten_entities`
   parses the new text and lists the nodes that the new text no longer defines (`streamrag/bridge/_original.py:479`, `:801-813`). It
   returns nothing when the new text is not blank and yields no entities (`streamrag/bridge/_original.py:807-808`).
3. **Gate.** The gate runs only when step 2 listed nothing (`streamrag/bridge/_original.py:482`). `is_semantic_change` parses the old
   and the new text (`streamrag/bridge/_original.py:373-374`) and keeps both results in
   `_last_extraction` (`streamrag/bridge/_original.py:377`). It answers "no change" when the new text is not blank, yields no entities
   and the old text had some (`streamrag/bridge/_original.py:381-382`). Otherwise it compares the sets of `(name, signature_hash)`
   (`streamrag/bridge/_original.py:384-386`). On "no change" the pipeline moves line numbers, stores the new text as the previous
   version, and returns an empty list (`streamrag/bridge/_original.py:482-492`).
4. **Compare.** `compute_delta` reuses the cached parse only when the caller passes the identical string objects
   (`streamrag/bridge/_original.py:396-401`), else it parses both texts again (`streamrag/bridge/_original.py:403-404`). It keys entities by
   `(name, entity_type)` (`streamrag/bridge/_original.py:409-414`). A rename is a removed and an added entity of the same type whose
   line ranges overlap and whose `structure_hash` is equal; the first match found wins (`streamrag/bridge/_original.py:426-440`,
   `:2249-2253`). A modified entity has the same key and another `signature_hash` (`streamrag/bridge/_original.py:449-453`). Renames are
   appended to the modified list (`streamrag/bridge/_original.py:456`).
5. **Remove.** For each removed entity the pipeline collects the names of nodes in other files that link to it, removes
   the node, and emits a `remove_node` operation that carries `had_callers` when that list is not empty
   (`streamrag/bridge/_original.py:501-524`).
6. **Bulk shortcut.** When `_bulk_loading` is true, `_bulk_add` adds or replaces nodes, makes no links, updates the
   caches and returns (`streamrag/bridge/_original.py:526-527`, `:832-863`).
7. **Add.** Imports are sorted first (`streamrag/bridge/_original.py:531`). All nodes are added (`streamrag/bridge/_original.py:533-556`). Then each
   node gets its links from `_create_first_pass_edges` (`streamrag/bridge/_original.py:566`), and every import node in another file
   with the same name is linked to the new definition (`streamrag/bridge/_original.py:569-578`). An `add_node` operation is emitted
   (`streamrag/bridge/_original.py:579-585`).
8. **Modify.** A rename removes the old node and adds a new one with a `renamed_from` property
   (`streamrag/bridge/_original.py:589-627`). A body change edits the stored node in place, writes `graph._callers_of` directly, and
   clears the node's outgoing `calls`, `inherits`, `uses_type` and `decorated_by` links (`streamrag/bridge/_original.py:637-670`).
   A modified entity with no node is added (`streamrag/bridge/_original.py:671-692`). An `update_node` operation is emitted
   (`streamrag/bridge/_original.py:694-704`).
9. **Second link pass.** The similarity scorer is invalidated (`streamrag/bridge/_original.py:707-711`), then
   `_resolve_pending_edges` runs for every added and modified entity (`streamrag/bridge/_original.py:714-717`).
10. **Caches.** The new text, the tracked set, the dependency index and the module index are updated; the oldest
    cached texts are dropped over the cap (`streamrag/bridge/_original.py:720-729`).
11. **Dependents.** Line numbers are refreshed for every entity of the last parse (`streamrag/bridge/_original.py:732`, `:815-826`).
    `_relink_dependents` takes every node in other files that mentions a touched name, links import nodes again with
    `_link_import`, and clears and rebuilds all outgoing links of the others with `_link_references`
    (`streamrag/bridge/_original.py:733-735`, `:865-885`). "Mentions" is matched on the last dotted segment of the name
    (`streamrag/graph.py:83`).
12. **`v2` hooks.** The operation log is wrapped in an `OperationBatch` and cleared (`streamrag/bridge/_original.py:738-750`). Each
    operation is recorded in the versioned graph when one is attached (`streamrag/bridge/_original.py:753-755`). The propagator runs
    with `_re_parse_file` as its update function and adds operations with `node_type="propagation"`
    (`streamrag/bridge/_original.py:758-776`). `_re_parse_file` returns nothing for a file whose text or hash is unchanged
    (`streamrag/bridge/_original.py:942-944`). The hierarchical graph is told the file was opened (`streamrag/bridge/_original.py:779-780`).

### The first index

- The daemon removes files that vanished, notes local packages, sets `bridge._bulk_loading = True`, feeds every file
  whose hash differs through `process_change`, then runs `resolve_steps` when anything changed
  (`streamrag/daemon.py:486-501`, `:508-520`).
- `resolve_steps` sorts all nodes, clears every link by writing to the graph's private maps, and rebuilds the module
  index from sorted paths (`streamrag/bridge/_original.py:1169-1179`). It links imports by module (`streamrag/bridge/_original.py:1182-1184`). An
  import node that still has no link is linked to the definition of the same name in the closest file
  (`streamrag/bridge/_original.py:1196-1216`). It sets `_bulk_loading = False` (`streamrag/bridge/_original.py:1224`). It then links `inherits`, and
  after that calls, type references and decorators, in batches of `RESOLVE_BATCH_NODES = 200`
  (`streamrag/bridge/_original.py:67`, `:1228-1240`).
- One changed file at restart therefore clears and rebuilds every link in the project (`streamrag/daemon.py:498-500`,
  `streamrag/bridge/_original.py:1172-1173`).

### Removing a file

`remove_file` removes the file's nodes, emits `remove_node` operations with only a `name`, and drops the file from the
text cache, the tracked set, the hashes, the dependency index and the module index (`streamrag/bridge/_original.py:2174-2202`). The
daemon calls it from three places (`streamrag/daemon.py:487`, `:611`, `:1663`).

### Who drives it

- The daemon's `_apply_content` takes the old text from `bridge._file_contents`, calls `process_change`, catches any
  exception, and then stores the new hash in `bridge._content_hashes` (`streamrag/daemon.py:533-547`). The first index and the
  two catch-up paths call it (`streamrag/daemon.py:519`, `:1648`, `:1713`).
- The daemon's `_process_file_change` serves the hook's `process_change` request. Its caller also takes the old text
  from `bridge._file_contents` (`streamrag/daemon.py:825`, `:835`). It has no exception handler (`streamrag/daemon.py:915-928`); an
  exception reaches the client handler, which logs it and replies with an error (`streamrag/daemon.py:1806-1810`).
- The edit hook, when it runs without a daemon, loads its own bridge, calls `process_change` and saves the state file
  (`hooks/scripts/on_file_change.py:104-121`).
- `benchmarks/accuracy/run.py:86` calls `resolve_all_edges`.
- Outside `streamrag/bridge/`, `process_files_batched` is called only by tests (`tests/test_bridge_batching.py:26`,
  `tests/test_bridge_processor.py:57`). `process_directory` and the wrapper's `upsert_file` have no caller.
  `process_file_addition` is called only by those two and by `process_files_batched` (`streamrag/bridge/_original.py:217-313`,
  `streamrag/bridge/processor.py:152`).

## Contracts

What other modules rely on today.

**Import path.** `from streamrag.bridge import DeltaGraphBridge` (`streamrag/daemon.py:36`,
`streamrag/storage/memory.py:11`, `streamrag/mcp_server.py:127`, `hooks/scripts/on_file_change.py:29`). The daemon also
imports `content_hash` from `streamrag.bridge._original` (`streamrag/daemon.py:37`).

**Functions.**

| Function | Promise | Line |
|---|---|---|
| `process_change(CodeChange) -> List[GraphOperation]` | Applies one file change; an empty list means nothing semantic changed, or the new text did not parse | `streamrag/bridge/_original.py:460`, `:482-492` |
| `remove_file(path) -> List[GraphOperation]` | Removes a file's nodes and per-file caches | `streamrag/bridge/_original.py:2174` |
| `resolve_steps()` | A generator that rebuilds every link and yields between batches so the daemon answers requests in between | `streamrag/bridge/_original.py:1151-1240` |
| `resolve_all_edges() -> int` | The same, run to the end | `streamrag/bridge/_original.py:1147-1149` |
| `note_local_package(path)` | Called by the daemon and by storage before linking | `streamrag/daemon.py:490`, `streamrag/storage/memory.py:114` |
| `get_affected_files`, `get_affected_files_structured` | Files that depend on a file or entity | `streamrag/bridge/_original.py:2132`, `:2154` |
| `content_hash(text)` | First 16 hexadecimal characters of SHA-256 of the text | `streamrag/bridge/_original.py:70-71` |

**Operation format.** A `GraphOperation` has `op_type` (`remove_node`, `add_node`, `update_node`), `node_id`,
`node_type`, `properties` and `edges` (`streamrag/models.py:60-66`). Readers depend on these keys:

- `remove_node` with `properties["had_callers"]` and `properties["name"]` produces the BREAKING text
  (`streamrag/daemon.py:957-962`, `hooks/scripts/on_file_change.py:128-132`).
- `node_type == "propagation"` marks an operation to ignore (`streamrag/daemon.py:743`, `:935`).
- `add_node` with `properties["name"]` feeds the "New unused" warning (`streamrag/daemon.py:978-979`).
- The daemon counts `add_node`, `remove_node` and `update_node` operations for the dashboard feed
  (`streamrag/daemon.py:742-747`) and `add_node` and `remove_node` operations for the session list (`streamrag/daemon.py:852-859`).

**Node format.** A node's id is the first 16 hexadecimal characters of SHA-256 of `"file:kind:name"`
(`streamrag/bridge/_original.py:61-64`). Its properties are `signature_hash`, `structure_hash`, `calls`, `uses`, `inherits`, `imports`,
`type_refs`, `params` and `decorators` (`streamrag/bridge/_original.py:543-553`). A renamed node also has `renamed_from`
(`streamrag/bridge/_original.py:612`).

**Private fields that other modules read or write.**

- The daemon: `_tracked_files` (`streamrag/daemon.py:486`, `:604`), `_bulk_loading` (`streamrag/daemon.py:492`, `:503`), `_content_hashes`
  (`streamrag/daemon.py:517`, `:545`, `:925`, `:1646`, `:1711`), `_file_contents` (`streamrag/daemon.py:539`, `:604`, `:825`), `_registry`
  (`streamrag/daemon.py:313-314`), `_versioned` (`streamrag/daemon.py:330-333`, `:361-364`), `_hierarchical` (`streamrag/daemon.py:342-343`,
  `:1006-1007`), `_propagator` (`streamrag/daemon.py:344-347`, `:1536-1538`) and `_re_parse_file` (`streamrag/daemon.py:1539`).
- Storage saves `_tracked_files`, `_file_contents`, `_content_hashes`, `_dependency_index`, `_module_file_index`,
  `_module_file_collisions` and `_resolution_stats` (`streamrag/storage/memory.py:48-57`), reads `_versioned`
  (`streamrag/storage/memory.py:61-63`), and on load writes the same fields and `_file_dep_names` (`streamrag/storage/memory.py:103-133`).
- The edit hook reads `_file_contents` (`hooks/scripts/on_file_change.py:105`).

**Invariants.**

- Removals are applied before additions (`streamrag/bridge/_original.py:500-524`).
- Within one change, imports are added before other entities (`streamrag/bridge/_original.py:531`).
- A file's saved text is its previous version for the next change (`streamrag/bridge/_original.py:484`, `:720`; `streamrag/daemon.py:539`).
- The bridge takes no lock: `_original.py` does not import `threading`. Re-entry through the propagator is stopped by
  the `_propagating` flag (`streamrag/bridge/_original.py:758-759`, `:776`).

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| A Python file with a good version is saved with a syntax error | The gate answers "no change"; the nodes stay; the broken text is stored as the previous version (`streamrag/bridge/_original.py:381-382`, `:484`); the daemon stores the new hash (`streamrag/daemon.py:545`) | `extract` returns `failed/syntax` and `apply` returns a `ChangeSet` with status `failed`: the last good nodes stay, hash and revision do not advance, and the file is listed by `failed_files()`, in ping `failed_files` and in a `failed_files` notice. The hash of the failed attempt is kept in memory, so the same bytes are not parsed twice (D-29) |
| The same file is then fixed, with one function gone | The old text is the broken text, so the comparison sees no removed entity and the node stays in the graph (`streamrag/bridge/_original.py:479`, `:484`) | `apply` compares the new result with the graph's nodes for the file, so the node is removed (D-28) |
| A module is replaced by a comment, a docstring or `pass` | Treated as a failed parse; every node stays (`streamrag/bridge/_original.py:381-382`) | Status `ok` with no entities removes the file's nodes (D-29) |
| A file has never parsed | It contributes no node and nothing reports it (`streamrag/bridge/_original.py:381-386`, `:807-808`) | It contributes nothing and is listed in `failed_files` until its next `ok` result or its removal (D-29) |
| A file with an unknown extension reaches the bridge | It is parsed as Python (`streamrag/bridge/_original.py:324-325`, `:343`) | Status `unsupported`, reason `extension`: `apply` removes any nodes the file has and records the hash; the file is never parsed as Python and is not listed in `failed_files` (D-29) |
| An extractor raises | The exception leaves `process_change`. The daemon's index path logs it and stores the hash, so the file is skipped until it changes (`streamrag/daemon.py:542-545`). On the hook path the exception reaches the client handler, which replies with an error; the hash is not stored (`streamrag/daemon.py:924-925`, `:1806-1810`) | The guard `registry.extract` never raises: `RecursionError` and `MemoryError` give `failed/too_complex`, a parse over `EXTRACT_BUDGET_S = 5` seconds (design constant) gives `failed/timeout`, every other exception gives `failed/parser_error`. Graph, hash and revision are untouched (D-29, D-30) |
| An exception after some nodes were removed | The graph stays half changed; the daemon still stores the hash (`streamrag/bridge/_original.py:500-735`, `streamrag/daemon.py:542-545`) | `apply` touches the graph only when the plan is complete. An exception while planning returns status `failed` with reason `internal`, is logged with its traceback, and leaves graph, hash and revision untouched (D-30) |
| Linking one dependent raises | The exception leaves `_relink_dependents` after the file's nodes were changed (`streamrag/bridge/_original.py:865-885`) | The error is caught for that node, logged with its traceback and added to `ChangeSet.warnings`; the edited file is committed. The node goes on the relink queue, and after `MAX_RELINK_ATTEMPTS = 3` failed attempts (design constant) it is listed by `link_failures()`. The `relink_pending` notice counts queued and failed nodes (D-30) |
| A called function is deleted | `remove_node` carries `had_callers`, a list of names that also holds the import nodes that link to it (`streamrag/bridge/_original.py:504-518`) | One `breaking` entry with reason `removed` and callers with name, file and line; import nodes are listed apart as `importers` (D-24) |
| A called function is renamed | `update_node` with `renamed_from` and no caller list; no note (`streamrag/bridge/_original.py:589-634`, `:694-704`) | One `breaking` entry with reason `renamed`, `new_name` and the callers; a caller that imports the old name stays unlinked (D-24) |
| The file of a called function is removed | `remove_file` collects no callers (`streamrag/bridge/_original.py:2178-2185`) | `remove` collects callers like `reconcile`; reason `file_removed` (D-24) |
| An edit touches a name many nodes mention | Every such node is relinked inside the call, with no bound (`streamrag/bridge/_original.py:871-885`) | A body-only edit selects only its own node. A gained or lost name relinks at most `RELINK_BUDGET = 500` nodes (design constant) inside one `apply`; the rest goes on the bridge's relink queue, `ChangeSet.deferred` holds the count, and answers carry `relink_pending` (D-31) |
| Two files claim one module name | The lookup returns nothing for that name (`streamrag/bridge/_original.py:161-165`) | A `.pyi` file is dropped when the `.py` file of the same path is in the set; then the file sharing the longest directory prefix with the importer wins, and a tie makes no link (D-32) |
| An absolute path is passed | Accepted; the node ids differ from those of the relative path (`streamrag/bridge/_original.py:61-64`), and the local package is not noted (`streamrag/bridge/_original.py:786-787`) | The bridge raises `ValueError` at entry for an absolute path or `..` (D-27). The daemon converts the absolute path of `notify_change` to a project-relative path before it calls `ingest` (D-18) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| A node stays after "good, broken, fixed without it" until the file's old text is lost: the broken text becomes the previous version. Reproduced in process with (f, g), a syntax error, then (f): g stays | `streamrag/bridge/_original.py:479`, `:484`; `streamrag/storage/memory.py:52` saves that text; the only test covers one step (`tests/test_bridge.py:98-107`) | High | D-28 |
| A file that defines nothing any more keeps all its nodes, because an empty parse of non-blank text is read as a syntax error | `streamrag/bridge/_original.py:381-382`, `:807-808` | High | D-29 |
| An edit and a full build give different import links: the edit path links every import node of the same name in other files; the full build links only an import with no link, to the closest file | `streamrag/bridge/_original.py:569-578`, `:618-627`, `:1102-1112` against `:1196-1215` | High | D-31 |
| Three routines link a node's references. Four copies of the reverse import sweep differ: one sets `confidence`, three set no property, and one skips the duplicate check | `streamrag/bridge/_original.py:948-1040`, `:1042-1145`, `:887-933`; sweeps at `:569-578`, `:618-627`, `:1102-1112`, `:1196-1215` | Medium | D-31 |
| Added entities are linked twice in one change | `streamrag/bridge/_original.py:566`, `:714-717` | Medium | D-31 |
| Node construction is written five times | `streamrag/bridge/_original.py:536-554`, `:595-614`, `:673-691`, `:841-852`, and the in-place edit at `:640-656` | Medium | D-34 |
| `add_node` operations carry the wrong properties: the loop reuses `node` from the earlier loop, so each operation gets the last added node's dictionary, which has no `name` key | `streamrag/bridge/_original.py:583` (the variable is bound at `:536`); reader at `streamrag/daemon.py:978` | Medium | D-27 |
| Rename detection depends on set order and needs only type, overlapping lines and equal structure | `streamrag/bridge/_original.py:426-440` | Medium | D-24 |
| A rename with callers produces no BREAKING note | `streamrag/bridge/_original.py:589-634`; `streamrag/daemon.py:957-962` reads only `remove_node` | Medium | D-24 |
| Removing a file is a second, weaker removal path: no caller list, no relinking of dependents | `streamrag/bridge/_original.py:2174-2202` | Medium | D-24 |
| The module index is wrong after a removal: a collision flag is cleared only when the removed file held the key, and the surviving file is not registered again | `streamrag/bridge/_original.py:2197-2201`, `:2069-2075` | Medium | D-32 |
| No atomic update: the graph is changed step by step and the daemon stores the hash after a failure | `streamrag/bridge/_original.py:500-735`; `streamrag/daemon.py:542-545` | Medium | D-30 |
| Dependent relinking has no bound: every node that mentions a touched name is relinked inside the call | `streamrag/bridge/_original.py:871-885` | Medium | D-31 |
| The operation log is written and never read; its imports sit inside loops behind `except ImportError` | `streamrag/bridge/_original.py:130-132`, `:511-515`, `:558-562`, `:629-634`, `:659-666`, `:738-750` | Medium | D-22, D-27 |
| Once the daemon has attached a propagator, propagation runs on every change although its update function returns nothing for an unchanged file; its pseudo-operations are filtered out by each reader | `streamrag/daemon.py:344-345`; `streamrag/bridge/_original.py:758-776`, `:942-944`; `streamrag/daemon.py:743`, `:935` | Medium | D-22 |
| The wrapper keeps a second copy of `graph`, `_memory_limit_mb` and `_batch_size`, builds four unused helpers, and names `_process`, which does not exist | `streamrag/bridge/processor.py:69-78`, `:226-230` | Medium | D-27 |
| The bridge reads and writes the graph's private indexes | `streamrag/bridge/_original.py:647-650` and `:1172-1173` (writes), `:1169` (read) | Medium | D-34 |
| The daemon and storage read and write the bridge's private fields: 15 distinct matches of `bridge\.(_[a-z_]+)` in the two files, which are 14 attributes and the private module `_original`. Both the bridge and the daemon clear the bulk flag | `streamrag/daemon.py:37`, `:486`, `:492`, `:503`, `:517`, `:539`, `:545`; `streamrag/storage/memory.py:48-57`, `:103-124`; `streamrag/bridge/_original.py:1224` | Medium | D-27 |
| A body-only edit relinks every node that mentions the edited name: modified names count as touched, and a mention is matched on the last dotted segment, so editing the body of a method named `get` selects every `*.get` | `streamrag/bridge/_original.py:733-735`, `:871-873`; `streamrag/graph.py:83` | Medium | D-31 |
| Lines of unchanged entities are moved by editing stored node objects in place, on all three routes | `streamrag/bridge/_original.py:483`, `:732`, `:856`, `:815-826` | Medium | D-28, D-34 |
| Parsing and the graph change are one blocking call, so nothing says which part may leave the daemon's event loop | `streamrag/bridge/_original.py:373-374`, `:500-735`; `streamrag/daemon.py:533-547` | Medium | D-27, D-30 |
| The old text is parsed on every change although each node already stores its hashes and lines; with no old text the new text is parsed twice | `streamrag/bridge/_original.py:373-374`, `:806`, `:543-545` | Low | D-28 |
| Scratch values on the instance (`_latest_entities`, `_last_extraction`, `_resolve_context`, `_last_confidence`) are correct only because calls run in one fixed order | `streamrag/bridge/_original.py:101-102`, `:159`, `:377`, `:821`, `:917-930` | Low | D-27 |
| An evicted or missing old text makes a small edit look like a full re-add, and eviction is by first insertion | `streamrag/bridge/_original.py:409-446`, `:487-491`, `:722-727` | Low | D-28 |
| The `ShadowAST` fallback is unreachable from `process_change`. For a non-blank text whose parse is empty the gate returns, whether the old text had entities or not; when the gate is skipped the new text has entities; and `_extract` never uses the fallback for blank text. A probe that counted calls to `_shadow_extract` over these cases saw none | `streamrag/bridge/_original.py:330`, `:344`, `:381-386`, `:400-404`, `:807-808` | Low | D-29 |
| Each Python parse also runs `ScopeAwareExtractor`, and its errors are swallowed | `streamrag/bridge/_original.py:333-340` | Low | D-31 |
| `had_callers` mixes import nodes with callers and holds names only | `streamrag/bridge/_original.py:505-508` | Low | D-24 |
| Two definitions with one name and kind in a file collapse to the last; the earlier one's calls are lost | `streamrag/bridge/_original.py:409-414` | Low | D-28 |
| Nothing reads four constants (one of them is imported and unused), and `_original.py` hard-codes its own limits | `streamrag/bridge/constants.py:11`, `:16`, `:18`, `:22`; `streamrag/bridge/processor.py:18`; `streamrag/bridge/_original.py:32`, `:67`, `:84-85`, `:205` | Low | D-27 |
| `edge_creator.py` expects references as dictionaries with `name` and `line`, while nodes store lists of names; its pending list has no cap | `streamrag/bridge/edge_creator.py:73-75`, `:98-105`; `streamrag/bridge/_original.py:546-552` | Low | D-27 |
| The "memory limit" limits nothing: usage is 0.0 without psutil, and the only reaction is a garbage collection in a batch method that only tests call | `streamrag/bridge/_original.py:201-203`, `:259-263` | Low | D-27 |
| `bridge.snapshot()` is called only by `tests/test_bridge.py` and returns the inner class, not the wrapper | `streamrag/bridge/_original.py:2230-2246` | Low | D-34 |
| The content hash is taken over decoded text and is imported by the daemon from the private file | `streamrag/bridge/_original.py:70-71`; `streamrag/daemon.py:37` | Low | D-27, D-18 |

## Target design

Nothing in this section is built. The bridge changes in phase 8 of the order of work in
[decisions.md](../decisions.md). The extraction result (D-29) arrives in phase 7, `ingest` (D-18) in phase 9 and the
saved record (D-39) in phase 11.

**Files.** `streamrag/bridge/` holds exactly seven files (D-27):

| File | What it holds |
|---|---|
| `__init__.py` | Exports `DeltaGraphBridge` |
| `update.py` | `content_hash`, `extract`, `apply`, `reconcile`, `remove`, `bulk`, `relink_pending` |
| `link.py` | `link_node`, the only code that creates links (D-31) |
| `resolve.py` | The rules of D-33 as plain functions; there is no resolver class |
| `modules.py` | `ModuleIndex` (D-32) |
| `js_modules.py` | JavaScript and TypeScript import lookup, as today |
| `constants.py` | The bridge's limits and nothing else |

Four of them are new: `link.py`, `modules.py`, `resolve.py` and `update.py`. No file under `streamrag/bridge` exceeds
800 lines (D-27).

**One class.** `DeltaGraphBridge`, importable from `streamrag.bridge`, is the only bridge class (D-27).

**Public surface.** The daemon, the tools and the tests use these names and no underscore attribute (D-27):

| Member | Meaning | Decision |
|---|---|---|
| `content_hash(data: bytes) -> str` | A module function and the only hash of file content: the first 16 hexadecimal characters of the `sha256` of the file's bytes | D-27, D-18 |
| `extract(rel_path, text) -> ExtractionResult` | Calls the registry guard. It reads no graph and is safe in any thread | D-27, D-29 |
| `apply(rel_path, content_hash, result) -> ChangeSet` | Compares the result with the stored nodes, applies the plan and relinks | D-27, D-28, D-30, D-31 |
| `reconcile(rel_path, text) -> ChangeSet` | Exactly `apply(rel_path, content_hash(text.encode("utf-8")), extract(rel_path, text))`. It blocks for the length of the parse, so the daemon never calls it. Tests call it | D-27 |
| `remove(rel_path) -> ChangeSet` | `reconcile(file, no entities)` plus dropping per-file state | D-27, D-24 |
| `bulk()` | A context manager for building the graph from nothing. Inside it `apply` stores nodes and hashes, creates no link and does not change the revision. Its exit puts every node on the relink queue, raises the revision by 1 when a node changed, and returns at once | D-27, D-31 |
| `relink_pending(max_nodes) -> int` | Links up to `max_nodes` nodes from the queue and returns how many are left | D-27, D-31 |
| `pending_relinks` | The length of the relink queue | D-27 |
| `is_current(rel_path, content_hash) -> bool` | True when the hash equals the recorded one or the hash of the file's last failed attempt | D-27, D-29 |
| `tracked_files()` | The files the graph holds | D-27 |
| `failed_files() -> {rel_path: reason}` | The files whose last extraction failed | D-27, D-29 |
| `link_failures() -> {node_id: message}` | The nodes that left the queue after `MAX_RELINK_ATTEMPTS` failed attempts | D-27, D-30 |
| `affected_files(rel_path, depth=3, entity=None) -> {"direct": [...], "transitive": [...]}` | A pure query over links. Its one caller is the tool `analyze_impact` | D-27, D-46 |
| `exports(rel_path) -> [name]` | The one export rule. Star-import expansion in `link.py` and the tool `get_exports` call it | D-27, D-14 |
| `revision` | One whole number. The bridge is the only code that changes it | D-18, D-27 |
| `epoch` | 12 random hexadecimal characters (design constant) that the bridge takes each time it is created empty | D-18, D-39 |
| `export_state()`, `from_state(state, registry)` | The graph part of the saved record. `export_state()` raises `RuntimeError` while `pending_relinks` is above 0 | D-27, D-39 |

**The change record.** `ChangeSet(file, revision, status, reason, added, changed, removed, breaking, warnings,
deferred)` is one frozen dataclass in `streamrag/models.py` with ten fields (D-27).

- `status` is `applied`, `unchanged`, `failed` or `unsupported`.
- `reason` is empty for `applied` and `unchanged`, one of the reasons of D-29 for `failed` and `unsupported`, or
  `internal` when planning raised.
- `revision` is the bridge's revision after the call.
- `deferred` is the number of nodes this call put on the relink queue.
- A `failed` change set has empty lists and an unchanged revision. Nothing is raised for a file's content.
- `breaking` is a list of
  `{name, kind, reason: removed|renamed|file_removed, new_name, file, callers: [{name, file, line}], importers}`, with
  import nodes listed apart from callers (D-24).

`GraphOperation` and `CodeChange` are deleted (D-27).

**The extraction result.** Every extractor returns `ExtractionResult(status, entities, reason, tier)`, a frozen
dataclass in `streamrag/models.py` (D-29).

| Status | Reasons | What `apply` does |
|---|---|---|
| `ok` | none | Compares and applies. With no entities it removes the file's nodes |
| `failed` | `syntax`, `too_complex`, `timeout`, `parser_error` | Keeps the last good nodes and does not advance the hash. The file and its reason go into `failed_files()`. The hash of the failed attempt is kept in memory only |
| `unsupported` | `extension`, `too_large` | Removes any nodes the file has and records the hash. The file is not listed in `failed_files` and is never parsed as Python |

Bytes that are not valid UTF-8 are a `failed` extraction with reason `parser_error` (D-18, D-29). C and C++ are the
one exception to "an error node is `failed/syntax`": their extractors skip a declaration that holds an error node
(D-37).

**What one change does, in order.** `ingest(rel_path)` in the new file `streamrag/daemon/ingest.py` drives steps 1
to 3 (D-18). Steps 4 to 9 are inside `apply`.

1. Off the loop, `ingest` reads the file's bytes and hashes them with `content_hash`. On the loop,
   `is_current(rel_path, hash)` ends the call when the graph already reflects those bytes (D-18).
2. Off the loop, `extract` parses only the new text, once, through the registry guard (D-28, D-29).
3. On the loop, `ingest` calls `apply` with the hash and the result. `apply` never parses and never waits (D-18).
4. `apply` validates the path: project-relative POSIX; an absolute path or `..` raises `ValueError` (D-27).
5. It handles `failed` and `unsupported` as the table above states (D-29).
6. It compares the entities with the nodes the graph holds for the file, by `(kind, name)`, `signature_hash`,
   `structure_hash` and span (`line_start`, `line_end`). Those nodes are the file's previous version (D-28).
7. It computes the complete plan: the new node set, the moved spans, the breaking list and the relink set. An
   exception up to here returns status `failed` with reason `internal` and leaves graph, hash and revision untouched
   (D-30).
8. It applies the plan in one synchronous call with no `await` inside. The change is then committed: the bridge
   records the hash and adds 1 to the revision (D-30).
9. It links through `link.link_node(node)` and relinks at most `RELINK_BUDGET = 500` nodes (design constant). The rest
   goes on the bridge's relink queue and `ChangeSet.deferred` holds the count (D-31). An error while linking one node
   or relinking one dependent is caught for that node, logged with its traceback and added to `ChangeSet.warnings`. It
   is never raised (D-30).

After `apply` returns, `ingest` appends the journal entry from the `ChangeSet` in the same loop turn. An entry is
written only when `added`, `changed`, `removed`, `breaking` or `warnings` is not empty (D-30). Inside `bulk()` nothing
is journaled (D-18).

**Which nodes one change relinks.** After `apply` stores the nodes of file F (D-31):

- (a) every added or changed node of F;
- (b) every node of F when F's set of import bindings or of module-level definition names changed;
- (c) for every definition name, import binding or export name that F gained or lost, the nodes in other files that
  `graph.referrers` returns for its last dotted segment;
- (d) when a class's `inherits` changed, the nodes that mention that class, or a class below it, as the first segment
  of a dotted name.

A change to a body alone selects only its own node. Rule (c) matches on the last segment on purpose: `unique-name`
counts every definition of a name in the project, so a second `get` anywhere changes the answer for each mention of
`*.get` (D-31).

**The relink queue.** It lives in the bridge (D-31).

- The daemon's indexer drains it between requests with `relink_pending(RELINK_SLICE)`, 200 nodes a call (existing
  value, today `RESOLVE_BATCH_NODES` at `streamrag/bridge/_original.py:67`).
- A node whose linking raised carries an attempt count. After `MAX_RELINK_ATTEMPTS = 3` failed attempts (design
  constant) it leaves the queue and is listed by `link_failures()`. It is linked again when its file is reconciled or
  when a name it mentions is added or removed (D-30).
- Answers carry a `relink_pending` notice until the queue is empty. The notice counts queued and failed nodes (D-08,
  D-30).
- `export_state()` raises `RuntimeError` while the queue is not empty, so the daemon skips that save and the saved
  file never holds a half-linked graph (D-27, D-39).

**The revision.** The bridge adds 1 in each call of `apply`, `remove` or `relink_pending`, and at each exit of
`bulk()`, that changed at least one node, span or link. `ingest` never adds to it (D-27, D-18).

- A node whose hashes are equal and whose span moved is replaced through `graph.add_node` with the new span. It is
  not listed in `changed` and it is not relinked. The revision still grows by 1, because answers quote lines (D-28).
- When no node, span or link differs, the status is `unchanged`: the hash is recorded and the revision stays (D-28).
- A docstring-only edit that moves lines gives status `applied` with empty `added`, `changed` and `removed` lists
  (D-18, D-36).

**Rules the pipeline holds.**

- One node per `(file, kind, name)`. When a file defines the pair more than once, the last definition in source order
  supplies span and hashes; `calls`, `typed_calls`, `uses` and `type_refs` are unioned over every definition; and the
  node's `definitions` field, a tuple of `(line_start, line_end)` pairs, lists every line range (D-28, D-34).
- Imports are de-duplicated per file by bound name, and a star import is named `<module>.*` (D-28).
- `models.node_id(file, kind, name)`, a new name for today's `_generate_node_id`, is the only id function and stays
  `sha256("file:kind:name")[:16]` (D-28).
- Hashes are compared only when the file's stored tier equals the tier of the new result. On a tier change the
  `ChangeSet` lists added and removed names only (D-28, D-37).
- A rename is a remove plus an add. Detection applies to functions and classes only and needs exactly one candidate
  with an equal `structure_hash` in the same parent scope, with candidates visited in sorted order; anything else is a
  delete plus an add. It sets only `reason` and `new_name` in the breaking entry and never changes the graph (D-24).
- A change is breaking when, after it is applied, a link from another definition points at a name that no longer
  exists. Deleting an entity, renaming it and removing its file are treated alike (D-24).
- Former callers are resolved again by `link_node` under the ordinary rules of D-33, with no memory of the removed
  name. A name that the caller's file binds with an import is resolved through that import only, so it stays unlinked
  when the imported module no longer defines the name. A caller with no such binding gets a `unique-name` link when
  exactly one definition of the name is left in the same language (D-24).
- `link_node` drops a node's outgoing links and creates them again from the node's references. The rules read nodes
  and the `ModuleIndex`, never stored links, so the links of one node do not depend on which nodes were linked before
  it (D-31, D-33). Every link carries `via`; confidence is derived from `via` and is not stored (D-33).
- The pipeline copies `calls`, `typed_calls` and `ipc_calls` from the entity into the node through
  `GraphNode.from_entity`; each list feeds its own rule (D-33, D-34, D-38). Extractors emit builtin-named calls, and
  only the resolver decides what is external (D-33, D-36).
- For every sequence of edits, removals and restarts, the graph (nodes with spans, links, `via`) equals a fresh bulk
  build of the final files, and bulk builds in every file order are equal. A property test holds this (D-31).
- A full relink runs only when the graph is built from nothing: first index, discarded state, `reindex`. The daemon
  wraps that build in `bridge.bulk()`, and the same drain links the queued nodes. No link is ever cleared in bulk. A
  restart reconciles only the files whose hash differs (D-31).
- Referrer entries are exact: replacing a node drops its old references (D-31). The bridge changes nodes only through
  `graph.add_node`, a full upsert, and touches no underscore attribute of the graph (D-34).
- `content_hash` and `extract` are pure. Every other member runs on one thread, the daemon's loop: one writer, not
  re-entrant, no scratch state on the instance. `_latest_entities`, `_last_extraction`, `_resolve_context` and
  `_last_confidence` become arguments and return values. The module docstring states this (D-27).

**State.** The bridge owns:

- the graph it updates;
- the content hash per file, recorded only when `apply` returns status `applied`, `unchanged` or `unsupported`
  (D-27);
- the hash and reason of each file's last failed attempt, in memory only (D-29);
- the tier that produced each file's nodes: `ast`, `native` or `tree-sitter` (D-37);
- the relink queue and the link failures (D-30, D-31);
- the revision and the epoch (D-18);
- the one `ModuleIndex`, which it updates in `apply` and `remove` and passes to the rules in `resolve.py`. The index
  is rebuilt from tracked files on load and is not saved (D-32).

The daemon builds one extractor registry and injects it into the bridge (D-37). The bridge holds no journal, no
source text, no dependency index and no `local_packages` (D-18, D-28, D-27, D-36).

**Saved record.** `export_state()` returns the graph part: nodes, links with `via`, per file `{hash, tier}`, the
revision and the epoch. The new file `streamrag/daemon/save.py` joins it with the journal part from
`streamrag/daemon/journal.py` under the stamp `{format: 4, streamrag_version, project_path}`, `saved_at` and `final`
(D-39). `from_state` restores the epoch its argument holds and takes a new one when the argument holds none (D-39).

**Limits.**

| Constant | Value | Kind | Where | Decision |
|---|---|---|---|---|
| `RELINK_BUDGET` | 500 nodes inside one `apply` | design constant | `streamrag/bridge/constants.py` | D-27, D-31 |
| `RELINK_SLICE` | 200 nodes per drain call | existing value | `streamrag/bridge/constants.py` | D-27, D-31 |
| `MAX_RELINK_ATTEMPTS` | 3 | design constant | `streamrag/bridge/constants.py` | D-27, D-30 |
| `MAX_SOURCE_BYTES` | 1,000,000 bytes | existing value, today `MAX_FILE_BYTES` at `streamrag/daemon.py:76` | `streamrag/languages/registry.py` | D-29 |
| `EXTRACT_WORKERS` | 4 threads | design constant | `streamrag/languages/registry.py` | D-29 |
| `EXTRACT_BUDGET_S` | 5 seconds per file | design constant | `streamrag/languages/registry.py` | D-29 |

The journal is a ring of 500 entries (design constant), kept by the daemon in `streamrag/daemon/journal.py` (D-18).

**Callers.**

- `ingest` is the only caller of `extract`, `apply` and `remove` in the daemon (D-18).
- The daemon's indexer calls `relink_pending(RELINK_SLICE)` (D-21, D-31).
- `index_project(root, files=None)` in `streamrag/daemon/ingest.py` wraps the first index in `bulk()`. The daemon's
  first index, the accuracy benchmark and tests call it (D-18, D-41).
- `streamrag/daemon/save.py` calls `export_state()` and `from_state()`. `streamrag/storage/memory.py` imports neither
  the bridge nor the graph (D-39).
- The tool `analyze_impact` calls `affected_files`, and an exception from it is `tool_error` (D-46). The tool
  `get_exports` calls `exports`, and the snippet check calls `content_hash` (D-14).

**Deleted.**

| What | Decision |
|---|---|
| `processor.py`, `_original.py` (its live code moves), `node_finder.py`, `edge_creator.py`, `edge_resolver.py`, `external_detector.py`, with their tests | D-27 |
| `process_change`, `resolve_all_edges`, `resolve_steps`, `remove_file` | D-27 |
| `process_file_addition`, `process_files_batched`, `process_directory`, `upsert_file`, `memory_limit_mb`, `batch_size`, `get_memory_usage` | D-27 |
| `get_affected_files`, `get_affected_files_structured`, `_dependency_index`, `get_module_exports` | D-27 |
| `note_local_package`, `_local_packages`, `_is_external_module` | D-27, D-36 |
| The constants `DEFAULT_MEMORY_LIMIT_MB`, `MEMORY_WARNING_THRESHOLD`, `BATCH_SIZE_DEFAULT`, `BATCH_SIZE_GC_TRIGGER`, `MAX_FUNCTION_COMPLEXITY`, `MAX_NESTING_DEPTH`, `MAX_PENDING_EDGE_RETRIES` | D-27 |
| The classes `GraphOperation` and `CodeChange` | D-27 |
| Old text as input, `_file_contents`, `_forgotten_entities`, `_refresh_line_numbers`, the second parse in `is_semantic_change` | D-28 |
| The calls into `ShadowAST`, `_shadow_extract`, the `shadow:` tag, `shadow_fallback` | D-29 |
| `_create_first_pass_edges`, `_resolve_pending_edges`, `_relink_dependents`, every reverse sweep over imports by name, `ScopeAwareExtractor`, `SemanticPath` | D-31 |
| `_versioned`, `_hierarchical`, `_propagator`, `_propagating`, `_op_log`, `_op_log_mark`, `_last_batch`, `_re_parse_file`, the `version` property, the `propagation` operations, all of `streamrag/v2/` including `operations.py` | D-22 |
| The node property `renamed_from` and the operation property `had_callers` | D-24, D-22 |
| `bridge.snapshot`, in-place node edits, the hand-kept `_callers_of` code | D-34 |
| The saved module index and its collision set; `streamrag/workspace.py` | D-32, D-39 |
| The parse cache of `NativeParserBridge` | D-37 |

No rollback code exists in the target (D-30).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| update-pipeline-A1 | Which class is the bridge | One class `DeltaGraphBridge` in `streamrag.bridge`; the wrapper and `_original.py` are deleted | D-27 |
| update-pipeline-A2 | A file's previous version | The set of nodes the graph holds for that file; no old text is kept | D-28 |
| update-pipeline-A3 | Parser failure against empty file | Extractors return a status: `failed` keeps the last good nodes, `ok` with no entities removes them | D-29 |
| update-pipeline-A4 | Which linker; incremental equals bulk | `link.link_node` is the only linker, and a property test holds an edited graph equal to a fresh bulk build | D-31 |
| update-pipeline-A5 | Rename and file removal | Both are breaking like a deletion, and `remove(file)` collects callers the same way as `reconcile` | D-24 |
| update-pipeline-A6 | Failure midway; concurrency contract | `extract` parses in a worker thread and reads no graph; `apply` plans fully on the loop and then applies in one step; an error in one dependent becomes a warning and a queued relink; `ingest` runs one extract-then-apply pair per file at a time | D-30, D-18 |
| update-pipeline-A7 | Owner of hashes and bulk flag; path form | The bridge owns content hashes and `bulk()`; paths are project-relative POSIX and anything else raises `ValueError` | D-27 |
| update-pipeline-A8 | Change record type; hooks inside the pipeline | One record, the `ChangeSet` of D-27 with ten fields; the operation log, the propagator, the versioned graph and the hierarchical graph are deleted | D-27, D-22 |
| update-pipeline-A9 | Bound on dependent relinking | At most `RELINK_BUDGET = 500` nodes (design constant) inside one `apply`; the rest goes on the bridge's queue, is counted in `ChangeSet.deferred` and is reported by a `relink_pending` notice | D-31 |
| update-pipeline-A10 | Module index policy | `ModuleIndex` maps a name to a set of files; a `.pyi` file gives way to the `.py` file of the same path, then the longest shared directory prefix wins and a tie makes no link | D-32 |

## How to check

From D-27:

- `git ls-files streamrag/bridge` prints exactly seven lines: `streamrag/bridge/__init__.py`,
  `streamrag/bridge/constants.py`, `streamrag/bridge/js_modules.py`, `streamrag/bridge/link.py`,
  `streamrag/bridge/modules.py`, `streamrag/bridge/resolve.py` and `streamrag/bridge/update.py`.
- A lint test fails on `bridge\._[a-z]` outside `streamrag/bridge/`.
- `reconcile("/abs/x.py", "")` and `reconcile("../x.py", "")` raise `ValueError`.
- `wc -l streamrag/bridge/*.py` shows no file over 800 lines.
- A test asserts that every upper-case name in `bridge/constants.py` is imported by another file.
- A test calls `extract` from a worker thread and `apply` on the main thread and gets the same `ChangeSet` as
  `reconcile`.
- `reconcile` of a file with a syntax error returns status `failed`, reason `syntax`, and leaves `revision` unchanged.
- `export_state()` raises `RuntimeError` inside a test that leaves one node on the queue.
- `analyze_impact` on a symbol with one caller file returns that file under `direct`.
- `grep -rn "get_affected_files\|get_module_exports\|note_local_package\|process_change\|resolve_all_edges" streamrag benchmarks`
  is empty.

From D-28:

- A file with (f, g), then a broken save, then (f) leaves no g.
- A restart followed by an edit that removes a function leaves no stale node.
- A parse counter shows one extraction per `reconcile` and one per `ingest`.
- `if x: def f(): a()` with `else: def f(): b()` gives one node `f` whose calls contain `a` and `b` and whose
  `definitions` has two ranges.
- Adding one comment line above an unchanged `def g` gives a `ChangeSet` with status `applied`, empty `added`,
  `changed` and `removed`, a revision one higher, and `g.line_start` one higher; the graph equals a fresh bulk build,
  spans included.
- Saving the same text twice gives status `unchanged` and the same revision.
- `grep -rn "old_content\|file_contents\|_refresh_line_numbers\|_generate_node_id" streamrag` is empty.

From D-29:

- A module changed to a docstring only, a comment only, or `pass` loses all its nodes.
- A module changed to a syntax error keeps its nodes, has status `failed` and reason `syntax`, adds a `failed_files`
  notice to `get_callers`, and the next valid save reconciles and clears the entry.
- A sum of `2 * sys.getrecursionlimit()` terms returns `failed/too_complex` without raising, and at limit 5,000 a sum
  of 3,000 terms returns `ok`.
- A stub extractor that sleeps 10 s returns `failed/timeout` in under 6 s, and a second file extracted while the stub
  still sleeps returns `ok`.
- A stub that raises `ValueError` returns `failed/parser_error`.
- `x.unknownext` returns `unsupported/extension`.
- A `.py` source of 1,000,001 bytes returns `unsupported/too_large`, and `apply` removes the nodes the file had.
- `grep -rn "MAX_FILE_BYTES\|ShadowAST\|shadow_fallback" streamrag` is empty.

From D-30:

- An extractor that raises leaves `graph.compute_hash()`, `revision` and `is_current` unchanged, and `apply` returns
  status `failed`.
- A planner patched to raise returns status `failed` with reason `internal` and leaves the same three unchanged.
- A `link_node` patched to raise once for one dependent still commits the edited file, adds 1 to the revision, puts a
  warning in the journal entry, and the next `relink_pending` call links the dependent, after which the graph equals a
  fresh bulk build.
- A `link_node` patched to raise every time for one node leaves `pending_relinks == 0` after three drains, lists the
  node in `link_failures()`, and tool answers carry `relink_pending`.
- `check_invariants()` passes after each case.

From D-31:

- A property test applies random edit, rename, remove, comment-insert and break-then-fix sequences to a fixture that
  includes `x/util.py`, `y/util.py`, a star import and a second definition of an existing method name. It asserts that
  the sorted nodes with spans and the sorted `(source, target, type, via)` links equal a fresh bulk build, for a fixed
  seed set in CI and with `check_invariants()` after every step.
- `tests/test_resolution_probes.py` holds nine named tests, each run on the edit route and on the bulk route with
  equal results.
- With 2,000 referrers of one name, adding a second definition of it relinks at most 500 inline, sets
  `ChangeSet.deferred` to the rest, shows a `relink_pending` notice, and the graph equals the bulk build once
  `relink_pending` returns 0.
- Editing only the body of a method named `get` in a project with 50 mentions of `*.get` calls `link_node` once.
- A restart with one changed file calls `link_node` only for the nodes that rules (a) to (d) select.
- A test asks for `get_callers` while a bulk build of 1,000 files is draining and gets an answer with the `indexing`
  notice.

From D-24:

- With `pkg/a.py` defining `foo`, `zzz/other.py` defining another `foo`, and `pkg/c.py` holding
  `from pkg.a import foo` and a call: renaming `foo` to `bar` in `pkg/a.py` gives one breaking entry with reason
  `renamed`, `new_name` equal to `bar`, the caller with file and line, and the import node under `importers`.
  Afterwards the import node and the caller in `pkg/c.py` have no outgoing link.
- In a second fixture where `pkg/a.py:foo` is the only `foo` and the caller has no import, the same rename gives the
  same breaking entry and the caller has no outgoing link.
- In both fixtures the sorted `(source, target, type, via)` links equal a fresh bulk build of the final files.
- Removing the file of a called function gives reason `file_removed`.
- Two candidates of the same shape give a delete plus an add, identically in 20 runs with different `PYTHONHASHSEED`.
- A variable rename gives no rename record.
- `grep -rn "renamed_from\|had_callers" streamrag hooks` is empty.

From D-32:

- Adding `x/util.py` and `y/util.py` in both orders gives identical lookups.
- `x/a.py` importing `util` resolves to `x/util.py`; `z/a.py` gets no link; after removing `y`, `z/a.py` resolves to
  `x`.
- With `x/util.py` and `x/util.pyi`, `x/a.py` and `z/a.py` both resolve `util` to `x/util.py`.
- `from .b import c` in `src/pkg/a.py` links to `src/pkg/b.py`.
- The saved state has no module index key.

From D-22 and D-18:

- `ls streamrag/v2` fails.
- `grep -rnE "_propagat|\"propagation\"|_op_log|_last_batch|_versioned|_hierarchical|_re_parse_file|renamed_from" streamrag`
  is empty.
- A file removal raises the revision by 1 and writes one journal entry.
- A docstring-only edit that moves lines raises the revision and writes no entry; rewriting a file with the same bytes
  changes neither.
- `index_project` on the six-file fixture gives a graph equal to the daemon's first index.
- `grep -rnE "_apply_content|_process_file_change|_graph_revision|\._session_changes|get_session_changes|DebounceTier|_debounce_" streamrag`
  is empty.

From D-36, D-39 and D-46:

- A docstring-only edit gives an empty `ChangeSet` and a default-value edit does not.
- A round-trip test asserts `from_state(export_state(b))` has equal nodes, links, hashes, tiers, revision and epoch,
  and a second assertion compares the key set of the exported part with a literal set in the test.
- The saved JSON of the fixture contains no source line from it.
- `export_state()` is not called while one node is on the relink queue.
- A test stubs `bridge.affected_files` to raise and gets error code `tool_error` from `analyze_impact`.
