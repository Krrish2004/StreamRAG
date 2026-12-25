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

The figure shows the target design of `reconcile` (D-27 to D-31). It is not built. Today's pipeline is the twelve steps
under "One change" below.

## Today

### The class

- `streamrag.bridge.DeltaGraphBridge` is the wrapper in `processor.py` (`streamrag/bridge/__init__.py:7`). Its
  constructor builds the real bridge from `_original.py` (`streamrag/bridge/processor.py:60-66`).
- The wrapper forwards five methods by hand: `process_change`, `get_memory_usage`, `process_files_batched`,
  `process_directory` and `upsert_file` (`processor.py:81-152`). It adds `get_file_content`, `get_stats` and `version`,
  which read the inner object (`processor.py:154-180`). Every other attribute goes through `__getattr__` and
  `__setattr__` (`processor.py:183-237`).
- The wrapper also builds `ExternalDetector`, `NodeFinder`, `EdgeCreator` and `EdgeResolver` "for future use"
  (`processor.py:74-78`). No other line under `streamrag/`, `hooks/`, `scripts/` or `benchmarks/` uses the four
  attributes; `processor.py:228` only lists their names.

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
`_original.py:471-474`).

1. **Local package.** `note_local_package` records the top-level name a Python file provides. It ignores absolute
   paths (`_original.py:472`, `784-793`).
2. **Unknown old text.** When the old text is empty and the graph holds nodes for the file, `_forgotten_entities`
   parses the new text and lists the nodes that the new text no longer defines (`_original.py:479`, `801-813`). It
   returns nothing when the new text is not blank and yields no entities (`_original.py:807-808`).
3. **Gate.** The gate runs only when step 2 listed nothing (`_original.py:482`). `is_semantic_change` parses the old
   and the new text (`_original.py:373-374`) and keeps both results in
   `_last_extraction` (`_original.py:377`). It answers "no change" when the new text is not blank, yields no entities
   and the old text had some (`_original.py:381-382`). Otherwise it compares the sets of `(name, signature_hash)`
   (`_original.py:384-386`). On "no change" the pipeline moves line numbers, stores the new text as the previous
   version, and returns an empty list (`_original.py:482-492`).
4. **Compare.** `compute_delta` reuses the cached parse only when the caller passes the identical string objects
   (`_original.py:396-401`), else it parses both texts again (`_original.py:403-404`). It keys entities by
   `(name, entity_type)` (`_original.py:409-414`). A rename is a removed and an added entity of the same type whose
   line ranges overlap and whose `structure_hash` is equal; the first match found wins (`_original.py:426-440`,
   `2249-2253`). A modified entity has the same key and another `signature_hash` (`_original.py:449-453`). Renames are
   appended to the modified list (`_original.py:456`).
5. **Remove.** For each removed entity the pipeline collects the names of nodes in other files that link to it, removes
   the node, and emits a `remove_node` operation that carries `had_callers` when that list is not empty
   (`_original.py:501-524`).
6. **Bulk shortcut.** When `_bulk_loading` is true, `_bulk_add` adds or replaces nodes, makes no links, updates the
   caches and returns (`_original.py:526-527`, `832-863`).
7. **Add.** Imports are sorted first (`_original.py:531`). All nodes are added (`_original.py:533-556`). Then each
   node gets its links from `_create_first_pass_edges` (`_original.py:566`), and every import node in another file
   with the same name is linked to the new definition (`_original.py:569-578`). An `add_node` operation is emitted
   (`_original.py:579-585`).
8. **Modify.** A rename removes the old node and adds a new one with a `renamed_from` property
   (`_original.py:589-627`). A body change edits the stored node in place, writes `graph._callers_of` directly, and
   clears the node's outgoing `calls`, `inherits`, `uses_type` and `decorated_by` links (`_original.py:637-670`).
   A modified entity with no node is added (`_original.py:671-692`). An `update_node` operation is emitted
   (`_original.py:694-704`).
9. **Second link pass.** The similarity scorer is invalidated (`_original.py:707-711`), then
   `_resolve_pending_edges` runs for every added and modified entity (`_original.py:714-717`).
10. **Caches.** The new text, the tracked set, the dependency index and the module index are updated; the oldest
    cached texts are dropped over the cap (`_original.py:720-729`).
11. **Dependents.** Line numbers are refreshed for every entity of the last parse (`_original.py:732`, `815-826`).
    `_relink_dependents` takes every node in other files that mentions a touched name, links import nodes again with
    `_link_import`, and clears and rebuilds all outgoing links of the others with `_link_references`
    (`_original.py:733-735`, `865-885`). "Mentions" is matched on the last dotted segment of the name
    (`streamrag/graph.py:83`).
12. **`v2` hooks.** The operation log is wrapped in an `OperationBatch` and cleared (`_original.py:738-750`). Each
    operation is recorded in the versioned graph when one is attached (`_original.py:753-755`). The propagator runs
    with `_re_parse_file` as its update function and adds operations with `node_type="propagation"`
    (`_original.py:758-776`). `_re_parse_file` returns nothing for a file whose text or hash is unchanged
    (`_original.py:942-944`). The hierarchical graph is told the file was opened (`_original.py:779-780`).

### The first index

- The daemon removes files that vanished, notes local packages, sets `bridge._bulk_loading = True`, feeds every file
  whose hash differs through `process_change`, then runs `resolve_steps` when anything changed
  (`streamrag/daemon.py:486-501`, `508-520`).
- `resolve_steps` sorts all nodes, clears every link by writing to the graph's private maps, and rebuilds the module
  index from sorted paths (`_original.py:1169-1179`). It links imports by module (`_original.py:1182-1184`). An
  import node that still has no link is linked to the definition of the same name in the closest file
  (`_original.py:1196-1216`). It sets `_bulk_loading = False` (`_original.py:1224`). It then links `inherits`, and
  after that calls, type references and decorators, in batches of `RESOLVE_BATCH_NODES = 200`
  (`_original.py:67`, `1228-1240`).
- One changed file at restart therefore clears and rebuilds every link in the project (`daemon.py:498-500`,
  `_original.py:1172-1173`).

### Removing a file

`remove_file` removes the file's nodes, emits `remove_node` operations with only a `name`, and drops the file from the
text cache, the tracked set, the hashes, the dependency index and the module index (`_original.py:2174-2202`). The
daemon calls it from three places (`daemon.py:487`, `611`, `1663`).

### Who drives it

- The daemon's `_apply_content` takes the old text from `bridge._file_contents`, calls `process_change`, catches any
  exception, and then stores the new hash in `bridge._content_hashes` (`daemon.py:533-547`). The first index and the
  two catch-up paths call it (`daemon.py:519`, `1648`, `1713`).
- The daemon's `_process_file_change` serves the hook's `process_change` request. Its caller also takes the old text
  from `bridge._file_contents` (`daemon.py:825`, `835`). It has no exception handler (`daemon.py:915-928`); an
  exception reaches the client handler, which logs it and replies with an error (`daemon.py:1806-1810`).
- The edit hook, when it runs without a daemon, loads its own bridge, calls `process_change` and saves the state file
  (`hooks/scripts/on_file_change.py:104-121`).
- `benchmarks/accuracy/run.py:86` calls `resolve_all_edges`.
- Outside `streamrag/bridge/`, `process_files_batched` is called only by tests (`tests/test_bridge_batching.py:26`,
  `tests/test_bridge_processor.py:57`). `process_directory` and the wrapper's `upsert_file` have no caller.
  `process_file_addition` is called only by those two and by `process_files_batched` (`_original.py:217-313`,
  `processor.py:152`).

## Contracts

What other modules rely on today.

**Import path.** `from streamrag.bridge import DeltaGraphBridge` (`streamrag/daemon.py:36`,
`streamrag/storage/memory.py:11`, `streamrag/mcp_server.py:127`, `hooks/scripts/on_file_change.py:29`). The daemon also
imports `content_hash` from `streamrag.bridge._original` (`daemon.py:37`).

**Functions.**

| Function | Promise | Line |
|---|---|---|
| `process_change(CodeChange) -> List[GraphOperation]` | Applies one file change; an empty list means nothing semantic changed, or the new text did not parse | `_original.py:460`, `482-492` |
| `remove_file(path) -> List[GraphOperation]` | Removes a file's nodes and per-file caches | `_original.py:2174` |
| `resolve_steps()` | A generator that rebuilds every link and yields between batches so the daemon answers requests in between | `_original.py:1151-1240` |
| `resolve_all_edges() -> int` | The same, run to the end | `_original.py:1147-1149` |
| `note_local_package(path)` | Called by the daemon and by storage before linking | `daemon.py:490`, `storage/memory.py:114` |
| `get_affected_files`, `get_affected_files_structured` | Files that depend on a file or entity | `_original.py:2132`, `2154` |
| `content_hash(text)` | First 16 hexadecimal characters of SHA-256 of the text | `_original.py:70-71` |

**Operation format.** A `GraphOperation` has `op_type` (`remove_node`, `add_node`, `update_node`), `node_id`,
`node_type`, `properties` and `edges` (`streamrag/models.py:60-66`). Readers depend on these keys:

- `remove_node` with `properties["had_callers"]` and `properties["name"]` produces the BREAKING text
  (`daemon.py:957-962`, `hooks/scripts/on_file_change.py:128-132`).
- `node_type == "propagation"` marks an operation to ignore (`daemon.py:743`, `935`).
- `add_node` with `properties["name"]` feeds the "New unused" warning (`daemon.py:978-979`).
- The daemon counts `add_node`, `remove_node` and `update_node` operations for the dashboard feed
  (`daemon.py:742-747`) and `add_node` and `remove_node` operations for the session list (`daemon.py:852-859`).

**Node format.** A node's id is the first 16 hexadecimal characters of SHA-256 of `"file:kind:name"`
(`_original.py:61-64`). Its properties are `signature_hash`, `structure_hash`, `calls`, `uses`, `inherits`, `imports`,
`type_refs`, `params` and `decorators` (`_original.py:543-553`). A renamed node also has `renamed_from`
(`_original.py:612`).

**Private fields that other modules read or write.**

- The daemon: `_tracked_files` (`daemon.py:486`, `604`), `_bulk_loading` (`daemon.py:492`, `503`), `_content_hashes`
  (`daemon.py:517`, `545`, `925`, `1646`, `1711`), `_file_contents` (`daemon.py:539`, `604`, `825`), `_registry`
  (`daemon.py:313-314`), `_versioned` (`daemon.py:330-333`, `361-364`), `_hierarchical` (`daemon.py:342-343`,
  `1006-1007`), `_propagator` (`daemon.py:344-347`, `1536-1538`) and `_re_parse_file` (`daemon.py:1539`).
- Storage saves `_tracked_files`, `_file_contents`, `_content_hashes`, `_dependency_index`, `_module_file_index`,
  `_module_file_collisions` and `_resolution_stats` (`storage/memory.py:48-57`), reads `_versioned`
  (`storage/memory.py:61-63`), and on load writes the same fields and `_file_dep_names` (`storage/memory.py:103-133`).
- The edit hook reads `_file_contents` (`hooks/scripts/on_file_change.py:105`).

**Invariants.**

- Removals are applied before additions (`_original.py:500-524`).
- Within one change, imports are added before other entities (`_original.py:531`).
- A file's saved text is its previous version for the next change (`_original.py:484`, `720`; `daemon.py:539`).
- The bridge takes no lock: `_original.py` does not import `threading`. Re-entry through the propagator is stopped by
  the `_propagating` flag (`_original.py:758-759`, `776`).

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| A Python file with a good version is saved with a syntax error | The gate answers "no change"; the nodes stay; the broken text is stored as the previous version (`_original.py:381-382`, `484`); the daemon stores the new hash (`daemon.py:545`) | Status `failed/syntax`: the last good nodes stay, the hash does not advance, the file is listed in ping `failed_files` and in a `failed_files` notice (D-29) |
| The same file is then fixed, with one function gone | The old text is the broken text, so the comparison sees no removed entity and the node stays in the graph (`_original.py:479`, `484`) | The new text is compared with the graph's nodes for the file, so the node is removed (D-28) |
| A module is replaced by a comment, a docstring or `pass` | Treated as a failed parse; every node stays (`_original.py:381-382`) | Status `ok` with no entities removes the file's nodes (D-29) |
| A file has never parsed | It contributes no node and nothing reports it (`_original.py:381-386`, `807-808`) | It contributes nothing and is listed in `failed_files` (D-29) |
| A file with an unknown extension reaches the bridge | It is parsed as Python (`_original.py:324-325`, `343`) | Status `unsupported`; it yields nothing and is never parsed as Python (D-29) |
| An extractor raises | The exception leaves `process_change`. The daemon's index path logs it and stores the hash, so the file is skipped until it changes (`daemon.py:542-545`). On the hook path the exception reaches the client handler, which replies with an error; the hash is not stored (`daemon.py:924-925`, `1806-1810`) | The registry's guard catches every exception and returns `failed/parser_error`; the graph is untouched and the hash is not recorded (D-29, D-30) |
| An exception after some nodes were removed | The graph stays half changed; the daemon still stores the hash (`_original.py:500-735`, `daemon.py:542-545`) | Nothing is applied before the plan is complete, so the graph is untouched (D-30) |
| Linking one dependent raises | The exception leaves `_relink_dependents` after the file's nodes were changed (`_original.py:865-885`) | The error is caught for that node, logged, added to `ChangeSet.warnings`, and the node goes on the relink queue; the edited file is committed (D-30) |
| A called function is deleted | `remove_node` carries `had_callers`, a list of names that also holds the import nodes that link to it (`_original.py:504-518`) | One `breaking` entry with reason `removed` and callers with name, file and line (D-24) |
| A called function is renamed | `update_node` with `renamed_from` and no caller list; no note (`_original.py:589-634`, `694-704`) | One `breaking` entry with reason `renamed` and `new_name` (D-24) |
| The file of a called function is removed | `remove_file` collects no callers (`_original.py:2178-2185`) | `remove` collects callers like `reconcile`; reason `file_removed` (D-24) |
| An edit touches a name many nodes mention | Every such node is relinked inside the call, with no bound (`_original.py:871-885`) | At most `RELINK_BUDGET = 500` dependent nodes inline (design constant); the rest is queued and answers carry `relink_pending` (D-31) |
| Two files claim one module name | The lookup returns nothing for that name (`_original.py:161-165`) | The file sharing the longest directory prefix with the importer wins; a tie makes no link (D-32) |
| An absolute path is passed | Accepted; the node ids differ from those of the relative path (`_original.py:61-64`), and the local package is not noted (`_original.py:786-787`) | `ValueError` at entry (D-27) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| A node stays after "good, broken, fixed without it" until the file's old text is lost: the broken text becomes the previous version. Reproduced in process with (f, g), a syntax error, then (f): g stays | `_original.py:479`, `484`; `storage/memory.py:52` saves that text; the only test covers one step (`tests/test_bridge.py:98-107`) | High | D-28 |
| A file that defines nothing any more keeps all its nodes, because an empty parse of non-blank text is read as a syntax error | `_original.py:381-382`, `807-808` | High | D-29 |
| An edit and a full build give different import links: the edit path links every import node of the same name in other files; the full build links only an import with no link, to the closest file | `_original.py:569-578`, `618-627`, `1102-1112` against `1196-1215` | High | D-31 |
| Three routines link a node's references. Four copies of the reverse import sweep differ: one sets `confidence`, three set no property, and one skips the duplicate check | `_original.py:948-1040`, `1042-1145`, `887-933`; sweeps at `569-578`, `618-627`, `1102-1112`, `1196-1215` | Medium | D-31 |
| Added entities are linked twice in one change | `_original.py:566`, `714-717` | Medium | D-31 |
| Node construction is written five times | `_original.py:536-554`, `595-614`, `673-691`, `841-852`, and the in-place edit at `640-656` | Medium | D-34 |
| `add_node` operations carry the wrong properties: the loop reuses `node` from the earlier loop, so each operation gets the last added node's dictionary, which has no `name` key | `_original.py:583` (the variable is bound at `536`); reader at `daemon.py:978` | Medium | D-27 |
| Rename detection depends on set order and needs only type, overlapping lines and equal structure | `_original.py:426-440` | Medium | D-24 |
| A rename with callers produces no BREAKING note | `_original.py:589-634`; `daemon.py:957-962` reads only `remove_node` | Medium | D-24 |
| Removing a file is a second, weaker removal path: no caller list, no relinking of dependents | `_original.py:2174-2202` | Medium | D-24 |
| The module index is wrong after a removal: a collision flag is cleared only when the removed file held the key, and the surviving file is not registered again | `_original.py:2197-2201`, `2069-2075` | Medium | D-32 |
| No atomic update: the graph is changed step by step and the daemon stores the hash after a failure | `_original.py:500-735`; `daemon.py:542-545` | Medium | D-30 |
| Dependent relinking has no bound and matches on the last segment of a name | `_original.py:871-885`; `streamrag/graph.py:83` | Medium | D-31 |
| The operation log is written and never read; its imports sit inside loops behind `except ImportError` | `_original.py:130-132`, `511-515`, `558-562`, `629-634`, `659-666`, `738-750` | Medium | D-22 |
| Once the daemon has attached a propagator, propagation runs on every change although its update function returns nothing for an unchanged file; its pseudo-operations are filtered out by each reader | `daemon.py:344-345`; `_original.py:758-776`, `942-944`; `daemon.py:743`, `935` | Medium | D-22 |
| The wrapper keeps a second copy of `graph`, `_memory_limit_mb` and `_batch_size`, builds four unused helpers, and names `_process`, which does not exist | `processor.py:69-78`, `226-230` | Medium | D-27 |
| The bridge reads and writes the graph's private indexes | `_original.py:647-650` and `1172-1173` (writes), `1169` (read) | Medium | D-34 |
| The daemon and storage read and write the bridge's private fields, and both the bridge and the daemon clear the bulk flag | `daemon.py:486`, `492`, `503`, `517`, `539`, `545`; `storage/memory.py:48-57`, `103-124`; `_original.py:1224` | Medium | D-27 |
| The old text is parsed on every change although each node already stores its hashes and lines; with no old text the new text is parsed twice | `_original.py:373-374`, `806`, `543-545` | Low | D-28 |
| Scratch values on the instance (`_latest_entities`, `_last_extraction`, `_resolve_context`, `_last_confidence`) are correct only because calls run in one fixed order | `_original.py:101-102`, `159`, `377`, `821`, `917-930` | Low | D-27 |
| An evicted or missing old text makes a small edit look like a full re-add, and eviction is by first insertion | `_original.py:409-446`, `487-491`, `722-727` | Low | D-28 |
| The `ShadowAST` fallback is unreachable from `process_change`. For a non-blank text whose parse is empty the gate returns, whether the old text had entities or not; when the gate is skipped the new text has entities; and `_extract` never uses the fallback for blank text. A probe that counted calls to `_shadow_extract` over these cases saw none | `_original.py:330`, `344`, `381-386`, `400-404`, `807-808` | Low | D-29 |
| Each Python parse also runs `ScopeAwareExtractor`, and its errors are swallowed | `_original.py:333-340` | Low | D-31 |
| `had_callers` mixes import nodes with callers and holds names only | `_original.py:505-508` | Low | D-24 |
| Two definitions with one name and kind in a file collapse to the last; the earlier one's calls are lost | `_original.py:409-414` | Low | D-28 |
| Nothing reads four constants (one of them is imported and unused), and `_original.py` hard-codes its own limits | `constants.py:11`, `16`, `18`, `22`; `processor.py:18`; `_original.py:32`, `67`, `84-85`, `205` | Low | D-27 |
| `edge_creator.py` expects references as dictionaries with `name` and `line`, while nodes store lists of names; its pending list has no cap | `edge_creator.py:73-75`, `98-105`; `_original.py:546-552` | Low | D-27 |
| The "memory limit" limits nothing: usage is 0.0 without psutil, and the only reaction is a garbage collection in a batch method that only tests call | `_original.py:201-203`, `259-263` | Low | D-27 |
| `bridge.snapshot()` is called only by `tests/test_bridge.py` and returns the inner class, not the wrapper | `_original.py:2230-2246` | Low | D-34 |

## Target design

Nothing in this section is built.

**Files.** `streamrag/bridge/` holds exactly `__init__.py`, `constants.py`, `js_modules.py`, `link.py`, `modules.py`,
`resolve.py` and `update.py` (D-27). Four of them are new and do not exist today: `link.py`, `modules.py`, `resolve.py`
and `update.py`. `update.py` holds `reconcile`, `remove` and `bulk`; `link.py` holds `link_node`;
`resolve.py` holds the resolver rules; `modules.py` holds `ModuleIndex`; `constants.py` holds every limit, and code
imports it (D-27). No file under `streamrag/bridge` exceeds 800 lines (D-27).

**One class.** `DeltaGraphBridge`, importable from `streamrag.bridge`, is the only bridge class (D-27).

**Public surface.** The daemon and storage use these and no underscore attribute (D-27):

| Member | Meaning | Decision |
|---|---|---|
| `reconcile(rel_path, text) -> ChangeSet` | Bring the graph in line with the new text of one file | D-27, D-28, D-30 |
| `remove(rel_path) -> ChangeSet` | `reconcile(file, no entities)` plus dropping per-file state | D-27, D-24 |
| `bulk()` | A context manager for building the graph from nothing | D-27, D-31 |
| `is_current(rel_path, content_hash)` | Whether the graph already reflects that content | D-27 |
| `tracked_files()` | The files the graph holds | D-27 |
| `affected_files(file, depth)` | A pure graph query for dependent files | D-27, D-22 |
| `revision` | One whole number owned by the bridge, +1 per applied change set: an edit, a file removal, one per index batch; saved with the graph | D-18, D-27 |
| `export_state()`, `from_state()` | The one record storage writes and reads | D-27, D-39 |

**The change record.** `ChangeSet(file, revision, added, changed, removed, breaking, warnings)` is one frozen
dataclass. `GraphOperation` and `CodeChange` are deleted (D-27). `breaking` is a list of
`{name, kind, reason: removed|renamed|file_removed, new_name, file, callers: [{name, file, line}], importers}`, with
import nodes listed apart from callers (D-24).

**What `reconcile` does, in order.**

1. It validates the path: project-relative POSIX; an absolute path or `..` raises `ValueError` (D-27).
2. It parses only the new text, once (D-28). The extractor returns `ExtractionResult(status, entities, reason, tier)`
   (D-29).
3. Status `failed` keeps the last good nodes and does not advance the hash. Status `unsupported` yields nothing.
   Status `ok` with no entities removes the file's nodes (D-29).
4. It compares the entities with the nodes the graph holds for the file, by `(kind, name)`, `signature_hash` and
   `structure_hash`. Those nodes are the file's previous version (D-28).
5. It computes the complete plan: the new node set and the breaking list. A failure up to here leaves the graph
   untouched and the hash unrecorded (D-30).
6. It applies the plan in one step on the daemon's event loop. The change is then committed: hash, revision and
   journal entry (D-30).
7. It links through `link.link_node(node)`, the only code that creates links (D-31). An error while linking one node
   or relinking one dependent is caught, logged, added to `ChangeSet.warnings`, and the node goes on the relink queue;
   it is never raised (D-30).
8. It relinks at most `RELINK_BUDGET = 500` dependent nodes (design constant). The rest goes on the indexer's sliced
   work queue, and answers carry a `relink_pending` notice with the count until the queue drains (D-31).

**Rules the pipeline holds.**

- One node per `(file, kind, name)`. When a file defines the pair more than once, the last definition supplies span
  and hashes, `calls`, `uses` and `type_refs` are unioned, and a `definitions` property lists every line range (D-28).
- `models.node_id(file, kind, name)`, a new function, is the only id function and stays
  `sha256("file:kind:name")[:16]` (D-28).
- A rename is a remove plus an add. Detection applies to functions and classes only and needs exactly one candidate
  with an equal `structure_hash` in the same parent scope, with candidates visited in sorted order; anything else is a
  delete plus an add (D-24).
- A change is breaking when, after it is applied, a link from another definition points at a name that no longer
  exists. Deleting an entity, renaming it and removing its file are treated alike (D-24).
- Former callers are resolved again only on import, type, same-file or inheritance evidence; with none they stay
  unlinked (D-24).
- For every sequence of edits, removals and restarts, the graph (nodes, links, via) equals a fresh bulk build of the
  final files, and bulk builds in every file order are equal. A property test holds this (D-31).
- A full relink runs only when the graph is built from nothing: first index, discarded state, `reindex`. A restart
  reconciles only the files whose hash differs (D-31).
- Referrer entries are exact: replacing a node drops its old references (D-31). The bridge changes nodes only through
  `graph.add_node`, a full upsert, and touches no underscore attribute of the graph (D-34).
- A docstring-only edit gives an empty `ChangeSet` (D-36).
- One writer, not re-entrant, no scratch state on the instance: `_latest_entities`, `_last_extraction`,
  `_resolve_context` and `_last_confidence` become arguments and return values. The module docstring states this
  (D-27).

**State.** The bridge owns the graph it updates, the content hash per file, recorded only on success (D-27), the
revision (D-18) and `local_packages` (D-36). The tier that produced a file's nodes is stored per file beside its hash
(D-37, D-39). The resolver owns the `ModuleIndex`, which is rebuilt from tracked files on load and is not saved
(D-32). The daemon owns one extractor registry and injects it into the bridge (D-37). The saved record holds stamp,
`saved_at`, nodes, links with `via`, per file `{hash, tier}`, revision and journal; it holds no source text, no module
index and no dependency index (D-39).

**Limits.** `RELINK_BUDGET = 500` dependent nodes per `reconcile` (design constant, D-31). `MAX_SOURCE_BYTES = 1 MB`
(existing value) and 5 s per file (design constant) are enforced by the registry's guard, not by the bridge (D-29).
The journal that records each change set is a ring of 500 entries (design constant), kept by the daemon in the new
file `streamrag/daemon/journal.py` and saved with the graph (D-18, D-21).

**Callers.** `ingest(rel_path)` in the new file `streamrag/daemon/ingest.py` is the only caller of `reconcile` and
`remove` in the daemon (D-18). Storage calls `export_state()` and `from_state()` (D-39).

**Deleted.**

| What | Decision |
|---|---|
| `processor.py`, `_original.py` (its live code moves), `node_finder.py`, `edge_creator.py`, `edge_resolver.py`, `external_detector.py`, with their tests | D-27 |
| `process_file_addition`, `process_files_batched`, `process_directory`, `upsert_file`, `memory_limit_mb`, `batch_size`, `get_memory_usage` | D-27 |
| Old text as input, `_file_contents`, `_forgotten_entities`, the second parse in `is_semantic_change` | D-28 |
| `ShadowAST`, `IncrementalShadowAST`, the `shadow:` tag, `shadow_fallback` | D-29 |
| `_create_first_pass_edges`, `_resolve_pending_edges`, every reverse sweep over imports by name, `ScopeAwareExtractor`, `SemanticPath` | D-31 |
| `_versioned`, `_hierarchical`, `_propagator`, `_op_log`, `_last_batch`, the `propagation` operations, all of `streamrag/v2/` including `operations.py` | D-22 |
| `bridge.snapshot`, in-place node edits, the hand-kept `_callers_of` code | D-34 |
| The saved module index and its collision set | D-32, D-39 |
| The parse cache in the bridge | D-37 |

No rollback code exists in the target (D-30).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| update-pipeline-A1 | Which class is the bridge | One class `DeltaGraphBridge` in `streamrag.bridge`; the wrapper and `_original.py` are deleted | D-27 |
| update-pipeline-A2 | A file's previous version | The set of nodes the graph holds for that file; no old text is kept | D-28 |
| update-pipeline-A3 | Parser failure against empty file | Extractors return a status: `failed` keeps the last good nodes, `ok` with no entities removes them | D-29 |
| update-pipeline-A4 | Which linker; incremental equals bulk | `link.link_node` is the only linker, and a property test holds an edited graph equal to a fresh bulk build | D-31 |
| update-pipeline-A5 | Rename and file removal | Both are breaking like a deletion, and `remove(file)` collects callers the same way as `reconcile` | D-24 |
| update-pipeline-A6 | Failure midway; concurrency contract | `reconcile` plans fully and then applies in one step; an error in one dependent becomes a warning and a queued relink | D-30 |
| update-pipeline-A7 | Owner of hashes and bulk flag; path form | The bridge owns content hashes and `bulk()`; paths are project-relative POSIX and anything else raises `ValueError` | D-27 |
| update-pipeline-A8 | Change record type; hooks inside the pipeline | One record, the `ChangeSet` of D-27; the operation log, the propagator, the versioned graph and the hierarchical graph are deleted | D-22 |
| update-pipeline-A9 | Bound on dependent relinking | At most `RELINK_BUDGET = 500` dependent nodes inside one `reconcile`; the rest is queued with a `relink_pending` notice | D-31 |
| update-pipeline-A10 | Module index policy | `ModuleIndex` maps a name to a set of files; the longest shared directory prefix wins and a tie makes no link | D-32 |

## How to check

From D-27:

- `ls streamrag/bridge` prints exactly `__init__.py constants.py js_modules.py link.py modules.py resolve.py update.py`.
- A lint test fails on `bridge\._[a-z]` outside `streamrag/bridge/`.
- `reconcile("/abs/x.py", "")` raises `ValueError`.
- `wc -l streamrag/bridge/*.py` shows no file over 800 lines.

From D-28:

- A file with (f, g), then a broken save, then (f) leaves no g.
- A restart followed by an edit that removes a function leaves no stale node.
- A parse counter shows one parse per `reconcile`.
- `if x: def f(): a()` with `else: def f(): b()` gives one node `f` whose calls contain `a` and `b` and whose
  `definitions` has two ranges.
- `grep -rn "old_content\|_file_contents" streamrag` is empty.

From D-29:

- A module changed to a docstring only, a comment only, or `pass` loses all its nodes.
- A module changed to a syntax error keeps its nodes, has status `failed`, adds a `failed_files` notice to
  `get_callers`, and the next valid save reconciles.
- A 3,000-term sum returns `failed/too_complex` without raising.
- A stub extractor that sleeps 10 s returns `failed/timeout` in under 6 s.
- `x.unknownext` returns `unsupported`.

From D-30:

- An extractor that raises leaves `graph.compute_hash()` and `is_current` unchanged.
- A `link_node` patched to raise for one dependent still commits the edited file, bumps the revision, adds a warning
  to the journal entry, and the dependent is relinked on the next drain.
- `check_invariants()` passes after each case.

From D-31:

- A property test applies random edit, rename, remove and break-then-fix sequences to a fixture that includes
  `x/util.py`, `y/util.py` and a star import, and asserts the sorted `(source, target, type, via)` links equal a fresh
  bulk build, for a fixed seed set in CI. It calls `check_invariants()` after every step (D-34).
- With 2,000 referrers of one name, at most 500 are relinked inline, a `relink_pending` notice appears, and the graph
  equals the bulk build once the queue drains.
- A restart with one changed file calls `link_node` only for that file's nodes and their referrers.

From D-24:

- Renaming `foo` to `bar` with a caller gives one breaking entry with reason `renamed` naming the caller with file and
  line, and the caller has no outgoing link to another `foo`.
- Removing the file of a called function gives reason `file_removed`.
- Two candidates of the same shape give a delete plus an add, identically in 20 runs with different `PYTHONHASHSEED`.
- A variable rename gives no rename record.

From D-32:

- Adding `x/util.py` and `y/util.py` in both orders gives identical lookups.
- `x/a.py` importing `util` resolves to `x/util.py`; `z/a.py` gets no link; after removing `y`, `z/a.py` resolves to
  `x`.
- The saved state has no module index key.

From D-22 and D-18:

- `ls streamrag/v2` fails.
- `grep -rn "propagation" streamrag` is empty.
- A file removal bumps the revision.
- `grep -rn "_apply_content\|_process_file_change\|_graph_revision\|_session_changes\|DebounceTier" streamrag` is
  empty.

From D-36 and D-39:

- A docstring-only edit gives an empty `ChangeSet` and a default-value edit does not.
- A round-trip test asserts `from_state(export_state(b))` has equal nodes, links, hashes, revision and journal, and
  fails when a field is added on one side only.
- The saved JSON of the fixture contains no source line from it.
