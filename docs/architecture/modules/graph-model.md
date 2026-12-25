# Graph and data model

This module holds the code graph in memory and defines the records every other module passes around. A *node* is one
definition in a file (a function, class, variable, import, or the code outside any function). A *link* is a directed
relation between two nodes. The update pipeline writes nodes and links, the tools and the dashboard read them, and
storage saves them, so every answer StreamRAG gives is read from this module.

| File | Lines | What it holds today |
|---|---|---|
| `streamrag/graph.py` | 871 | `LiquidGraph`: the node map, eight more containers that index it, lookups, five breadth-first searches, the unused-code and cycle analyses, a hash and a deep copy |
| `streamrag/models.py` | 349 | Five dataclasses (`ASTEntity`, `GraphNode`, `GraphEdge`, `CodeChange`, `GraphOperation`), twelve language tables, and `_is_test_file` |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-graph-model-dark.webp">
  <img alt="Target design. The bridge, the tools and analysis.py each reach streamrag/graph.py, the store, only through a gate labelled Public methods. A line from the bridge straight towards the store, labelled graph._nodes, ends in a cross because a lint test fails on private access. analysis.py takes its rules per language from languages/table.py." src="../figures/m-graph-model-light.webp">
</picture>

## Today

Terms used below. An *index* is a dictionary inside `LiquidGraph` that answers one kind of lookup without a scan. A
*referrer* of a name is a node that mentions that name in its calls, base classes, type annotations, decorators or
imports (`streamrag/graph.py:69-75`). *Confidence* is a string in a link's `properties` (`high`, `medium`, `low`) that
says how sure the resolver was (`streamrag/graph.py:17`, `730`).

**The records.**

1. `ASTEntity` is what a parser returns for one definition: kind, scoped name, line range, two hashes and the lists of
   names it mentions (`streamrag/models.py:8-25`).
2. `GraphNode` is `id`, `type`, `name`, `file_path`, `line_start`, `line_end` and a free dictionary `properties`
   (`streamrag/models.py:28-37`). `GraphEdge` is `source_id`, `target_id`, `edge_type` and a free dictionary
   `properties` (`streamrag/models.py:40-46`). Neither is frozen and neither is validated.
3. The node id is documented in a comment as `SHA256("{file_path}:{entity_type}:{name}")[:16]`
   (`streamrag/models.py:31`). The function that computes it is `_generate_node_id` in the bridge
   (`streamrag/bridge/_original.py:61-64`), not in this module.
4. The keys of `properties` are set by four literal constructors in the bridge: `signature_hash`, `structure_hash`,
   `calls`, `uses`, `inherits`, `imports`, `type_refs`, `params`, `decorators` (`streamrag/bridge/_original.py:536-554`,
   `595-614`, `673-691`, `841-852`), plus `renamed_from` in one of them (`streamrag/bridge/_original.py:612`). The lists
   are the entity's own list objects, not copies (`streamrag/bridge/_original.py:546-552`).
5. `CodeChange` carries the old and new text of one file (`streamrag/models.py:49-56`). `GraphOperation` describes one
   node change (`streamrag/models.py:59-66`).

**The store.**

6. `LiquidGraph.__init__` creates nine containers: `_nodes`, `_nodes_by_file`, `_nodes_by_type`, `_nodes_by_name`,
   `_outgoing_edges`, `_incoming_edges`, `_callers_of`, `_nodes_by_method` and `_referrers`
   (`streamrag/graph.py:34-46`). The class docstring says "5 indexes" and lists six (`streamrag/graph.py:21-30`).
7. `add_node` inserts or overwrites. On overwrite it removes the old node from the file, type, name, method and caller
   indexes (`streamrag/graph.py:50-59`), then adds the new entries, including referrers (`streamrag/graph.py:60-75`). It
   does not remove the old node's referrer entries and does not touch links.
8. `get_referrers` drops ids of nodes that no longer exist and writes the filtered set back, so a read changes the index
   (`streamrag/graph.py:83-89`). `index_references` adds referrer entries for a node whose properties were edited in
   place (`streamrag/graph.py:91-95`).
9. `remove_node` removes the node from five indexes and deletes its links in both directions
   (`streamrag/graph.py:97-162`). It does not touch `_referrers`.
10. `add_edge` scans the source's outgoing list and returns without change when a link with the same source, target and
    type exists (`streamrag/graph.py:166-168`). Otherwise it appends the same object to the outgoing and incoming lists
    (`streamrag/graph.py:169-170`). It does not check that either end exists.
11. Lookups: `get_node` returns the stored object itself (`streamrag/graph.py:193-195`). `get_node_by_name` returns the
    first element of a set (`streamrag/graph.py:199-202`). `get_nodes_by_name` and `get_nodes_by_file` return lists in
    set order (`streamrag/graph.py:214-220`). `query` intersects index sets (`streamrag/graph.py:255-273`).
    `query_regex` compiles the caller's pattern and filters by name (`streamrag/graph.py:286-288`).

**Searches and analyses inside the store.**

12. Five breadth-first searches exist: `traverse` (`streamrag/graph.py:290-333`), `is_reachable`
    (`streamrag/graph.py:548-575`), `find_path` (`streamrag/graph.py:577-611`), `find_path_with_edges`
    (`streamrag/graph.py:613-657`) and `find_file_path` (`streamrag/graph.py:659-695`).
13. `find_dead_code` scans every node, skips entry points and a list of framework cases, and returns nodes with no
    incoming link, except methods it judges to be overrides (`streamrag/graph.py:335-456`). The React, TypeScript and
    JavaScript rules are written into this method (`streamrag/graph.py:375`, `382-403`).
14. `find_cycles` builds a file-to-file adjacency from links at or above a confidence level
    (`streamrag/graph.py:726-744`), runs one depth-first search (`streamrag/graph.py:758-781`), rotates each cycle to a
    fixed start (`streamrag/graph.py:786-796`) and drops a cycle whose file set strictly contains another's
    (`streamrag/graph.py:800-810`).
15. `compute_hash` hashes node ids, types and names and link triples (`streamrag/graph.py:820-830`). `snapshot`
    deep-copies nodes, both link maps and five indexes (`streamrag/graph.py:834-857`).
16. `edge_count` sums the length of every outgoing list on each call (`streamrag/graph.py:867`).

**Who reaches in.**

17. The bridge edits stored nodes in place and maintains `_callers_of` by hand
    (`streamrag/bridge/_original.py:640-657`), and clears both link maps before a full relink
    (`streamrag/bridge/_original.py:1172-1173`).
18. Tools, the daemon and storage read private indexes: `streamrag/mcp_tools/navigation.py:67,99,111`,
    `streamrag/mcp_tools/overview.py:352`, `streamrag/mcp_tools/smart.py:288-314`, `streamrag/daemon.py:1054,1381`,
    `streamrag/storage/memory.py:23,35`, `streamrag/bridge/js_modules.py:67`.
    `streamrag/v2/operations.py:173-179,232-238` writes two of them. The command
    `grep -rnE "graph\._[a-z]" streamrag --include=*.py | grep -v "^streamrag/graph.py"` prints 49 lines.

**The tables.**

19. `streamrag/models.py:70-310` holds twelve constants: `BUILTINS`, `COMMON_ATTR_METHODS`, `STDLIB_MODULES`,
    `KNOWN_EXTERNAL_PACKAGES`, `NODE_STDLIB_MODULES`, `KNOWN_RUST_CRATES`, `JAVA_EXTERNAL_PREFIXES`,
    `FRAMEWORK_DEAD_CODE_PATTERNS`, `JS_RUNTIME_GLOBALS`, `FRAMEWORK_ENTRY_DECORATORS`, `WORKSPACE_MANIFEST_FILES` and
    `SUPPORTED_EXTENSIONS`.
20. `_is_test_file` marks a path as a test by file-name patterns per language, or when any part of the path, the file
    name included, is named `tests`, `test`, `testing`, `__tests__` or `spec` (`streamrag/models.py:313-349`).
    `streamrag/graph.py:13`, `streamrag/bridge/_original.py:18` and `streamrag/tui/data.py:8` import it despite the
    underscore.

## Contracts

What other modules rely on today.

| Contract | Where | Relied on by |
|---|---|---|
| Node id is the first 16 hexadecimal characters of SHA-256 over `file:type:name` | `streamrag/bridge/_original.py:61-64`, comment at `streamrag/models.py:31` | Bridge lookups such as `streamrag/bridge/_original.py:822-823`; the saved file stores ids (`streamrag/storage/memory.py:25`) |
| `add_node` is an upsert keyed by id | `streamrag/graph.py:50-60` | Bridge (`streamrag/bridge/_original.py:555,615,692,841`), loader (`streamrag/storage/memory.py:81-90`) |
| `remove_node` also deletes the node's links | `streamrag/graph.py:139-160` | Bridge (`streamrag/bridge/_original.py:838`) |
| At most one link per `(source, target, type)`; the first one stored stays | `streamrag/graph.py:166-168` | Bridge, which removes links before adding changed ones (`streamrag/bridge/_original.py:668-670`) |
| `get_node` returns the live object; changing it changes the graph | `streamrag/graph.py:193-195` | Bridge (`streamrag/bridge/_original.py:638-656`, `822-826`) |
| List getters return new lists | `streamrag/graph.py:215,220,224,239,243` | The bridge, which removes links from the list it is iterating (`streamrag/bridge/_original.py:668-670`, `829-830`) |
| `get_referrers(name)` matches on the last dotted segment and returns only live ids | `streamrag/graph.py:83-89` | Dependent relinking (`streamrag/bridge/_original.py:873`) |
| A link with no `confidence` counts as `medium` in `find_cycles` | `streamrag/graph.py:730-733` | `find_cycles` callers: `streamrag/mcp_tools/analysis.py:255`, `streamrag/tui/data.py:46`, `streamrag/bridge/_original.py:2222` |
| `find_cycles` returns lists of file paths with the first file repeated at the end | `streamrag/graph.py:810` | Same callers |
| `find_dead_code` returns `GraphNode` objects with no reason attached | `streamrag/graph.py:455-456` | `streamrag/mcp_tools/analysis.py:238`, `streamrag/tui/data.py:48`, `streamrag/bridge/_original.py:2227` |
| `find_path_with_edges` returns `(node_id, link type to next)` pairs, the last with `None` | `streamrag/graph.py:647-654` | `streamrag/mcp_tools/analysis.py:189` |
| Node properties are JSON-safe and are saved as they are | `streamrag/storage/memory.py:23-31` | Storage |
| The five link types `calls`, `imports`, `inherits`, `uses_type`, `decorated_by` exist only as a comment | `streamrag/models.py:45` | Every reader that filters by type, for example `streamrag/bridge/_original.py:669` |
| `SUPPORTED_EXTENSIONS` is the extension list | `streamrag/models.py:304-310` | `streamrag/daemon.py:38`, `hooks/scripts/on_file_change.py:19`, `streamrag/bridge/_original.py:295` |
| The graph has no lock | `streamrag/graph.py:32-46` | Every caller; the store does nothing to order concurrent access |

## Failure behaviour

"Probe" means the behaviour was reproduced with an in-memory `LiquidGraph` while writing this page.

| Situation | Today | Target design |
|---|---|---|
| A link is added to or from an id that is not in the graph | Stored and counted (`streamrag/graph.py:164-170`; probe: `edge_count` is 1) | `add_edge` refuses it and returns `False` (D-34) |
| A saved file contains a link with a missing end | Loaded without a check (`streamrag/storage/memory.py:92-98`) | The loader adds each link with `add_edge` and counts the `False` returns. The count is the ping field `dropped_links`, printed by `status` (D-34, D-39) |
| The same `(source, target, type)` is added twice by two rules | The first stays (`streamrag/graph.py:166-168`; probe: low then high leaves low) | The link whose `via` ranks higher is kept. The rank is the order `import`, `same-file`, `inheritance`, `type`, `convention`, `unique-name`. The result never depends on insertion order (D-34) |
| A link is built without the rule that created it | Accepted; the link then counts as `medium` (`streamrag/graph.py:730-733`) | Constructing a `GraphEdge` without `via` raises `TypeError` (D-33). `add_edge` raises `ValueError` for a `via` outside the six values (D-34) |
| A node is replaced by one that mentions fewer names | The old referrer entry stays (`streamrag/graph.py:50-59` has no referrer clean-up; probe) | `add_node` is a full upsert that removes the old referrer entries (D-34); referrer entries are exact (D-31) |
| Code assigns to an attribute of a stored node | The node changes and no index follows (`streamrag/graph.py:193-195`) | The assignment raises: nodes and links are frozen dataclasses with slots and have no `properties` dictionary (D-34) |
| A node or link has a type outside the known ones | Accepted (`streamrag/graph.py:48-75`, `164-170`) | `add_node` and `add_edge` raise `ValueError` (D-34) |
| Several nodes share a bare name and one is asked for | An arbitrary one, by set order (`streamrag/graph.py:201`) | `get_node_by_name` is deleted. `get_nodes_by_name` returns every match ordered by `(file_path, line_start, id)` (D-34). A single-target tool raises `Ambiguous`, and the agent reads "ambiguous: N candidates" followed by one line per candidate (D-15) |
| A file defines the same kind and name twice | The second `add_node` overwrites the first, because the id is equal (`streamrag/graph.py:50-60`) | One node: the last definition supplies span and hashes, `calls`, `typed_calls`, `uses` and `type_refs` are unioned, and the `definitions` field lists every line range (D-28) |
| A node is saved and loaded | Its `(module, name)` import pairs come back as lists, and `add_node` accepts both forms (`streamrag/graph.py:74`; `streamrag/storage/memory.py:31,89`) | Every sequence field is a tuple and the loader builds nodes the same way as `from_entity`, so a loaded node equals the saved one (D-34, D-39) |
| `query_regex` receives an invalid pattern | `re.compile` raises to the caller (`streamrag/graph.py:286`; probe) | `query_regex` catches `re.error` and caps the pattern at 200 characters (D-34); a bad pattern to `find_symbol` is `bad_request` (D-15) |
| `find_cycles` receives an unknown `min_confidence` | It means "no filter" (`streamrag/graph.py:712`; probe: `"hgih"` returns a low-confidence cycle the default hides) | `ValueError` (D-35) |
| Three files depend on each other pairwise in both directions | Two of the three two-file cycles are returned (`streamrag/graph.py:765-810`; probe: `a.py`-`c.py` is missing) | One `Cycle(files, example)`: `files` has the three files and `example` is one shortest cycle with the first file repeated at the end (D-35) |
| `find_dead_code` receives an empty set of entry-point names | The defaults are used (`streamrag/graph.py:362`; probe: `main` is still excluded) | The argument does not exist: `find_dead_code(graph)` takes no rule arguments, and the rules are data in the language table (D-35, D-38) |
| A copy of the graph is taken | `snapshot` omits `_referrers` (`streamrag/graph.py:834-857`; probe: the copy returns no referrers) | `snapshot()` and `bridge.snapshot` are deleted (D-34) |

## Problems

| Problem | Evidence | Severity | Decision |
|---|---|---|---|
| Modules outside `streamrag/graph.py` read and write private indexes, so index correctness is shared with callers | `streamrag/bridge/_original.py:647-650,1172-1173`; `streamrag/v2/operations.py:173-179,232-238`; `streamrag/mcp_tools/navigation.py:67,99,111`; `streamrag/storage/memory.py:23,35` | High | D-34 |
| Stored nodes are edited in place; the caller must repair `_callers_of` and call `index_references` | `streamrag/bridge/_original.py:640-657`, `822-826`; `streamrag/graph.py:91-95` | High | D-34, D-28 |
| Referrer entries for names a node no longer mentions are never removed; the docstring says they are verified on read, and the code only checks that the node exists | `streamrag/graph.py:80-84`, `50-59` | Medium | D-34, D-31 |
| `snapshot` does not copy `_referrers`; its test compares counts and the hash, and checks that removing a node from the copy leaves the original | `streamrag/graph.py:834-857`; `tests/test_graph.py:173-185` | High | D-34 |
| A duplicate link keeps the first writer's confidence | `streamrag/graph.py:166-168` | Medium | D-34 |
| Confidence is a key of a free dictionary, so a link without it is possible and is read as `medium` | `streamrag/graph.py:730-733`; `streamrag/models.py:40-46` | Medium | D-33, D-34 |
| Links to missing nodes are accepted, and the searches treat them differently: `find_path` walks through a missing id, `traverse` stops at it | `streamrag/graph.py:164-170`, `596-609`, `328-331` | Medium | D-34 |
| `get_node_by_name` depends on set order, which changes between processes | `streamrag/graph.py:199-202`; callers `streamrag/daemon.py:1343`, `streamrag/bridge/external_detector.py:155` | High | D-34, D-15 |
| `find_cycles` misses cycles: one search tree records only the back edges it meets, then supersets are dropped | `streamrag/graph.py:765-781`, `800-810` | High | D-35 |
| An unknown `min_confidence` silently means "none" | `streamrag/graph.py:712` | Medium | D-35 |
| `find_dead_code` treats an empty entry set as "use defaults", while the decorator argument uses `is not None` | `streamrag/graph.py:362-364` | Low | D-35 |
| Language rules are written into the store | `streamrag/graph.py:375`, `382-403` | Medium | D-35, D-38 |
| Both analyses scan the whole graph on every call, and both run for each dashboard summary and each changed-file check | `streamrag/tui/data.py:46-48`; `streamrag/bridge/_original.py:2222,2227` | Medium | D-35, D-10 |
| Five separate breadth-first searches with different rules | `streamrag/graph.py:290-333`, `548-575`, `577-611`, `613-657`, `659-695` | Low | D-35, D-34 |
| `find_path` accepts an `edge_types` filter and `find_path_with_edges` does not; no production caller passes the filter | `streamrag/graph.py:581`, `613-618`; `streamrag/mcp_tools/analysis.py:189,217` | Low | D-35, D-34 |
| API with no production caller: `get_callers_of`, `is_reachable`, `CodeChange.cursor_position`, `CodeChange.change_type`; `ASTEntity.type_context` never reaches a node | `streamrag/graph.py:226-228`, `548-575`; `streamrag/models.py:22,55-56`; `streamrag/bridge/_original.py:544-552` | Low | D-34, D-27 |
| `query()` has one caller under `streamrag/`, which is `query_regex`; its other caller is `scripts/query_graph.py`, which D-12 deletes | `streamrag/graph.py:245-273`, `287`; `scripts/query_graph.py:64` | Low | D-34, D-12 |
| The `workspace_root` and `workspace_map` parameters of `find_dead_code` have one caller, in a script that D-12 deletes | `streamrag/graph.py:343-344`, `415-419`, `441-448`; `scripts/query_graph.py:533-538`; `streamrag/models.py:299` | Low | D-35, D-32 |
| The node id cannot tell two definitions with the same kind and name in one file apart; the last one replaces the first | `streamrag/bridge/_original.py:61-64`; `streamrag/graph.py:50-60` | High | D-28 |
| The id function lives in the bridge, not with the node | `streamrag/bridge/_original.py:61-64`; `streamrag/models.py:31` | Low | D-28 |
| There is no schema: property keys are repeated in literal constructors, and node lists alias the entity's lists | `streamrag/bridge/_original.py:536-554`, `595-614`, `673-691`, `841-852` | Medium | D-34 |
| A JSON round trip turns a node's `(module, name)` import pairs into lists, and `add_node` accepts both forms, so a loaded node differs from the saved one | `streamrag/graph.py:74`; `streamrag/storage/memory.py:31,89` | Medium | D-34, D-39 |
| Node and link types are comments, not checks | `streamrag/models.py:11,45`; `streamrag/graph.py:48-75`, `164-170` | Medium | D-34 |
| `compute_hash` ignores properties and confidence, so it cannot see a difference in either | `streamrag/graph.py:820-830` | Medium | D-34 |
| `query_regex` compiles a caller-supplied pattern with no guard | `streamrag/graph.py:286`; callers `streamrag/mcp_tools/navigation.py:72,237` | Medium | D-34, D-15 |
| `add_node` overwrite leaves empty sets in the indexes, and `streamrag/mcp_tools/overview.py` counts index keys as files | `streamrag/graph.py:53-59`; `streamrag/mcp_tools/overview.py:352` | Low | D-34 |
| `edge_count` sums the length of every outgoing list on each call | `streamrag/graph.py:867` | Low | D-34 |
| `_is_test_file` has a private name, lives with the records and is called by the store and the bridge. It hides nodes from unused-code results, drops links from cycles and lowers resolution targets, and a directory named `spec` anywhere in a path makes the file a test | `streamrag/models.py:313-349`; `streamrag/graph.py:377,740,754`; `streamrag/bridge/_original.py:1723,1837,1863` | Medium | D-35, D-34 |
| `streamrag/models.py` mixes records with language knowledge; `SUPPORTED_EXTENSIONS` is called the single source and `streamrag/bridge/js_modules.py` has a different list | `streamrag/models.py:70-310`, `304-310`; `streamrag/bridge/js_modules.py:16` | Medium | D-35, D-38 |
| `v2` rename and move operations change a node's name or file without changing its id or the method, caller and referrer indexes | `streamrag/v2/operations.py:173-179,232-238` | Medium | D-22 |
| The class docstring names five indexes; the class has nine containers | `streamrag/graph.py:21-30`, `34-46` | Low | D-43 |

## Target design

Nothing in this section is built.

**Files.**

- `streamrag/graph.py` is a store only. It holds no traversal and no analysis (D-34, D-35). It is under 400 lines, and
  `grep -n "tsx\|React\|def find_\|is_test_file" streamrag/graph.py` is empty (D-35, "Done when").
- `streamrag/models.py` keeps the dataclasses and `node_id` only; it holds no table (D-35). The dataclasses are
  `ASTEntity`, `GraphNode`, `GraphEdge`, `ChangeSet` (D-27) and `ExtractionResult` (D-29).
- `streamrag/analysis.py` is new. It holds four functions that read the graph only through its public API:
  `find_cycles`, `find_dead_code`, `find_path` and `find_file_path` (D-35).
- `streamrag/languages/table.py` is new. It holds the language table, the unused-code rules and `is_test_file`
  (D-35, D-38). `streamrag/languages/builtins.py` holds the builtin sets (D-35).

**Records.**

- `GraphNode` and `GraphEdge` are frozen dataclasses with slots. Neither has a `properties` dictionary (D-34).
- `GraphNode` fields: `id`, `type`, `name`, `file_path`, `line_start`, `line_end`, `signature_hash`,
  `structure_hash`, `calls`, `typed_calls`, `ipc_calls`, `uses`, `inherits`, `imports`, `type_refs`, `params`,
  `decorators`, `tags`, `definitions` (D-34).
- Every sequence field is a tuple. `imports` is a tuple of `(module, name)` tuples (D-34).
- `typed_calls` holds the `Type.m` calls whose receiver type the extractor inferred (D-36). `ipc_calls` holds the
  string arguments of `invoke('name')` (D-38). `tags` holds React roles and is never resolved as a name (D-38).
- `GraphEdge` fields: `source_id`, `target_id`, `edge_type`, `via` (D-34).
- `via` is the rule that created the link: `import`, `same-file`, `inheritance`, `type`, `convention` or
  `unique-name`. It is set on every link of every type (D-33).
- Confidence is not stored. `GraphEdge.confidence` is a read-only property derived from `via`: `import`, `same-file`
  and `inheritance` are high, `type` and `convention` are medium, `unique-name` is low (D-33, D-34).
- Closed sets. Node types: `function`, `class`, `variable`, `import`, `module_code`. Link types: `calls`, `imports`,
  `inherits`, `uses_type`, `decorated_by`. `add_node` and `add_edge` raise `ValueError` for a value outside its set
  (D-34).
- The node id is `models.node_id(file, kind, name)`, the only id function. It stays `sha256("file:kind:name")[:16]`
  (D-28). A rename is a remove plus an add, so the id still derives from the name (D-24).
- There is one node per `(file, kind, name)`. When a file defines the pair more than once, the last definition in
  source order supplies span and hashes, and `calls`, `typed_calls`, `uses` and `type_refs` are unioned over every
  definition. `definitions` is a tuple of `(line_start, line_end)` pairs that lists every line range (D-28).
- `GraphNode.from_entity(file_path, entity)` replaces the four literal constructors and copies every list of the
  entity into a tuple. The loader builds nodes the same way, so a node read from JSON equals the node that was saved
  (D-34, D-39).
- The node property `renamed_from` is deleted. The `ChangeSet` and the journal are the only record of a rename
  (D-24).
- `CodeChange` and `GraphOperation` are deleted. The one change record is the frozen dataclass
  `ChangeSet(file, revision, status, reason, added, changed, removed, breaking, warnings, deferred)` (D-27).
- `ASTEntity.type_context` is deleted (D-34). An entity carries `typed_calls` and `ipc_calls` (D-38).

**Public surface of `LiquidGraph`.**

- Four mutations: `add_node(node)`, `remove_node(id)`, `add_edge(edge)`, `remove_edge(source, target, type)` (D-34).
- `add_node` is a full upsert. It removes the old node's index entries (names, methods, referrers) and adds the new
  ones. A changed node is a new value passed to `add_node`, including a node whose only change is its line span
  (D-34, D-28).
- `add_edge` refuses a missing endpoint and returns `False`. The duplicate check is a set lookup on
  `(source, target, type)`. For a duplicate, the link whose `via` ranks higher is kept. The rank is the order
  `import`, `same-file`, `inheritance`, `type`, `convention`, `unique-name` (D-34).
- There is no bulk path and no `clear_edges()`. The loader adds each link with `add_edge` and counts the `False`
  returns; the count is the ping field `dropped_links`, printed by `status`. A full relink starts from a new
  `LiquidGraph` (D-34, D-31).
- Lookups: `get_node(id)`, `get_nodes_by_name(name)`, `nodes_in_file(path)`, `nodes_by_method(name)`,
  `nodes_by_suffix(suffix)`, `referrers(name)`, `files()`, `has_file(path)`, `get_all_nodes()`, `get_all_edges()`,
  `get_outgoing_edges(id)`, `get_incoming_edges(id)`, `query_regex(pattern)` (D-34).
- Every method that returns several nodes returns them ordered by `(file_path, line_start, id)`. The store does not
  know which files are tests (D-34).
- `query_regex` takes the pattern only, catches `re.error` and caps the pattern at 200 characters (D-34).
- Counters: `node_count` and `edge_count` are stored integers kept by the four mutations. `generation` is an integer
  that grows by 1 on every mutation that changes the graph (D-34).
- `compute_hash()` covers every field of every node, `line_start` and `line_end` included, and every link as
  `(source, target, type, via)` (D-34).
- `check_invariants()` is new. It verifies that every index entry points at a live node, that both link maps agree,
  that no link dangles and that `edge_count` equals the number of stored links (D-34).
- Tests use `compute_hash()` and `check_invariants()` (D-34).

**Analyses, in `streamrag/analysis.py`.**

- `find_cycles(graph, min_confidence="medium")` returns the strongly connected components of the file graph that
  have two or more files, found with Tarjan's algorithm (D-35).
- Each result is `Cycle(files, example)`. `files` is the sorted tuple of member files. `example` is a shortest cycle
  through the first file of `files`, written with the first file repeated at the end. Results are sorted by `files`
  (D-35).
- `min_confidence` is `high`, `medium` or `low`; any other value raises `ValueError`. Links that touch a test file
  are left out (D-35).
- The dashboard summary carries each component as `{files, example}` (D-35, D-40).
- `find_path(graph, source_id, target_id, max_depth=10)` returns a list of `(node_id, link type to the next node)`
  pairs whose last pair has `None`, or `None` when no path exists. It replaces today's `find_path` and
  `find_path_with_edges` and has no `edge_types` filter (D-35).
- `find_file_path(graph, source_file, target_file, max_depth=10)` returns a list of file paths or `None` (D-35).
- One private breadth-first helper with a parent map backs both path functions. It is the only breadth-first search
  in `streamrag/analysis.py` and `streamrag/graph.py` (D-35).
- `find_dead_code(graph)` takes no rule arguments. Each result carries the reason it was not excluded (D-35).
- Rules per language (React components, TypeScript type files, JavaScript globals, entry decorators, framework name
  prefixes) are data in the language table `streamrag/languages/table.py` (D-35, D-38).
- `is_test_file(rel_path)` is public and lives in `streamrag/languages/table.py`. The file-name patterns per language
  are a table column. The directory rule is today's: a path with a directory named `tests`, `test`, `testing`,
  `__tests__` or `spec` is a test file. No project setting overrides it (D-35).
- `streamrag/analysis.py` keeps the last result of `find_cycles` and `find_dead_code` per graph object and per
  argument tuple, in a `WeakKeyDictionary`, with the `graph.generation` it was computed at. A call with the same
  arguments and the same generation returns the stored result. No caller passes a revision (D-35).
- The dashboard summary reuses these results (D-10).

**State it owns.**

- `LiquidGraph` alone owns every index. Nothing outside `streamrag/graph.py` touches an underscore attribute (D-34).
- `_callers_of` is folded into referrers (D-34). The referrer index is keyed by the first and the last segment of
  each reference. Replacing a node drops its old references, so its entries are exact (D-31).
- The graph owns `generation`, `node_count` and `edge_count` (D-34).
- The revision and the epoch are not owned here; the bridge owns both (D-18, D-27).
- The graph has no lock. The daemon's event loop is its single reader and writer (D-10).

**Limits.**

- A regular-expression pattern is at most 200 characters (design constant, D-34).
- `streamrag/graph.py` is under 400 lines (D-35).
- The store has no size limit of its own. Discovery applies the file cap `MAX_SOURCE_BYTES` before any read (D-19).

**Deleted.**

- From `LiquidGraph`: `get_node_by_name`, `query`, `traverse`, `is_reachable`, `get_callers_of`,
  `find_path_with_edges` and `snapshot()` (D-34).
- `index_references`, the hand-kept `_callers_of` code and every in-place edit of a node (D-34).
- `bridge.snapshot` and `ASTEntity.type_context` (D-34).
- The `properties` dictionaries of `GraphNode` and `GraphEdge`, and the stored `confidence` key (D-34, D-33).
- `CodeChange` and `GraphOperation` (D-27). The node property `renamed_from` (D-24).
- The `workspace_root` and `workspace_map` parameters of `find_dead_code` (D-35). `streamrag/workspace.py` and
  `WORKSPACE_MANIFEST_FILES` (D-32).
- `SUPPORTED_EXTENSIONS` and every other copy of the extension list (D-38).
- `KNOWN_EXTERNAL_PACKAGES`, `KNOWN_RUST_CRATES`, `JAVA_EXTERNAL_PREFIXES`, `STDLIB_MODULES` and
  `NODE_STDLIB_MODULES` (D-33).
- `_is_test_file` under that name, and every upper-case constant in `streamrag/models.py` (D-35).
- The `v2` operations that write graph indexes, with all of `streamrag/v2/` (D-22).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| graph-model-A1 | Who owns the graph's indexes? | `LiquidGraph` alone; nothing outside `streamrag/graph.py` touches an underscore attribute, and public methods cover every current private use. | D-34 |
| graph-model-A2 | Are nodes values or mutable objects? | Values: `GraphNode` and `GraphEdge` are frozen dataclasses with slots and no `properties` dictionary. A changed node is a new value passed to the full upsert `add_node`. | D-34 |
| graph-model-A3 | What identifies a node, and where is the id computed? | `models.node_id(file, kind, name)` is the only id function and stays `sha256("file:kind:name")[:16]`, with one node per `(file, kind, name)`. | D-28 |
| graph-model-A4 | What happens to a duplicate link with different properties? | The link whose `via` ranks higher is kept, in the order `import`, `same-file`, `inheritance`, `type`, `convention`, `unique-name`. Insertion order never decides. | D-34 |
| graph-model-A5 | Are links to missing nodes allowed? | No: `add_edge` returns `False`, and the loader counts such links in the ping field `dropped_links`. | D-34 |
| graph-model-A6 | Which node does a lookup by bare name return? | None alone: `get_node_by_name` is deleted. `get_nodes_by_name` returns every match ordered by `(file_path, line_start, id)`, and the store does not know which files are tests. | D-34 |
| graph-model-A7 | What does `find_cycles` promise? | The strongly connected components of the file graph with two or more files, each as `Cycle(files, example)`, sorted by `files`. | D-35 |
| graph-model-A8 | Where do the unused-code rules live? | The analysis lives in `streamrag/analysis.py` and its rules per language are data in `streamrag/languages/table.py`. | D-35 |
| graph-model-A9 | What happens to graph API nothing uses? | `get_node_by_name`, `query`, `traverse`, `is_reachable`, `get_callers_of`, `find_path_with_edges` and `ASTEntity.type_context` are deleted. | D-34 |
| graph-model-A10 | What happens to `snapshot` and `compute_hash`? | `snapshot()` and `bridge.snapshot` are deleted; `compute_hash()` stays and covers every field of every node and every link as `(source, target, type, via)`. | D-34 |

## How to check

From D-34:

- A lint test fails on `graph\._[a-z]` outside `streamrag/graph.py`.
- Assigning to a node attribute raises, and `dataclasses.fields(GraphNode)` has no field named `properties`.
- Every sequence field of a node built by `from_entity` is a tuple.
- `add_node` with type `klass` and `add_edge` with type `call` raise `ValueError`.
- Adding `unique-name` then `import`, and `import` then `unique-name`, for one triple both leave `via == "import"`.
- `add_edge` to a missing id returns `False`, and a state file with one dangling link loads with ping
  `dropped_links == 1`.
- `get_nodes_by_name` returns the same list under 20 `PYTHONHASHSEED` values.
- A node saved and loaded compares equal to the original.
- `compute_hash()` changes when one node's `line_start` changes.
- `grep -n "def get_node_by_name\|def query(\|def traverse\|def is_reachable\|def get_callers_of\|def snapshot\|def clear_edges\|def find_" streamrag/graph.py`
  is empty.
- The property test of D-31 calls `check_invariants()` after every step.

From D-35:

- Three files linked pairwise both ways return one `Cycle` whose `files` has three entries and whose `example` has
  three entries, first equal to last.
- A brute-force check over random small graphs gives the same components.
- `find_cycles(graph, min_confidence="hgih")` raises `ValueError`.
- `grep -n "tsx\|React\|def find_\|is_test_file" streamrag/graph.py` is empty and `streamrag/graph.py` is under 400
  lines.
- Two calls of `find_cycles` with no graph change between them run the algorithm once, and a call after one
  `add_edge` runs it again.
- `ls streamrag/workspace.py` fails, and
  `grep -rn "workspace_map\|WORKSPACE_MANIFEST_FILES\|_is_test_file\|find_path_with_edges" streamrag` is empty.
- `grep -n "^[A-Z_]* *[:=]" streamrag/models.py` is empty.

From D-28:

- `if x: def f(): a()` with `else: def f(): b()` gives one node `f` whose calls contain `a` and `b` and whose
  `definitions` has two ranges.
- Adding one comment line above an unchanged `def g` gives a revision one higher and `g.line_start` one higher, and
  the graph equals a fresh bulk build, spans included.
- `grep -rn "old_content\|file_contents\|_refresh_line_numbers\|_generate_node_id" streamrag` is empty.

From D-33 and D-31:

- Every link in the fixture has a `via` from the six values, and constructing a `GraphEdge` without `via` raises
  `TypeError`.
- The property test asserts that the sorted nodes with spans and the sorted `(source, target, type, via)` links
  equal a fresh bulk build.

From D-15:

- With two functions named `run` in `a.py` and `b.py`, `analyze_impact("run")` returns error code `ambiguous`, shown
  by the proxy as "ambiguous: 2 candidates" and the lines `a.py:run` and `b.py:run`.
- One call in three fresh processes returns identical text.

From D-38:

- `grep -rnE "[\"']\.(py|pyi|ts|tsx|js|jsx|mjs|cjs|mts|cts|rs|c|cc|cpp|cxx|h|hh|hpp|hxx|java)[\"']" streamrag --include=*.py | grep -v "^streamrag/languages/table.py:"`
  is empty.

From D-24:

- `grep -rn "renamed_from\|had_callers" streamrag hooks` is empty.

From D-30:

- An extractor that raises leaves `graph.compute_hash()`, `revision` and `is_current` unchanged, and
  `check_invariants()` passes afterwards.
