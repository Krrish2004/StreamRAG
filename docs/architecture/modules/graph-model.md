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
  <img alt="Target design. The bridge, the tools and analysis.py each reach graph.py, the store, only through a gate labelled Public methods. A line from the bridge straight towards the store, labelled graph._nodes, ends in a cross because a lint test fails on private access. analysis.py takes its rules per language from languages/table.py." src="../figures/m-graph-model-light.webp">
</picture>

## Today

Terms used below. An *index* is a dictionary inside `LiquidGraph` that answers one kind of lookup without a scan. A
*referrer* of a name is a node that mentions that name in its calls, base classes, type annotations, decorators or
imports (`graph.py:69-75`). *Confidence* is a string in a link's `properties` (`high`, `medium`, `low`) that says how
sure the resolver was (`graph.py:17`, `730`). A path that does not start with `streamrag/`, `hooks/`, `scripts/` or
`tests/` is under `streamrag/`, so `graph.py` is `streamrag/graph.py`.

**The records.**

1. `ASTEntity` is what a parser returns for one definition: kind, scoped name, line range, two hashes and the lists
   of names it mentions (`models.py:8-25`).
2. `GraphNode` is `id`, `type`, `name`, `file_path`, `line_start`, `line_end` and a free dictionary `properties`
   (`models.py:28-37`). `GraphEdge` is `source_id`, `target_id`, `edge_type` and a free dictionary `properties`
   (`models.py:40-46`). Neither is frozen and neither is validated.
3. The node id is documented in a comment as `SHA256("{file_path}:{entity_type}:{name}")[:16]` (`models.py:31`). The
   function that computes it is `_generate_node_id` in the bridge (`bridge/_original.py:61-64`), not in this module.
4. The keys of `properties` are set by four literal constructors in the bridge: `signature_hash`, `structure_hash`,
   `calls`, `uses`, `inherits`, `imports`, `type_refs`, `params`, `decorators` (`bridge/_original.py:536-554`,
   `595-614`, `673-691`, `841-852`), plus `renamed_from` in one of them (`bridge/_original.py:612`). The lists are the entity's
   own list objects, not copies (`bridge/_original.py:546-552`).
5. `CodeChange` carries the old and new text of one file (`models.py:49-56`). `GraphOperation` describes one node
   change (`models.py:59-66`).

**The store.**

6. `LiquidGraph.__init__` creates nine containers: `_nodes`, `_nodes_by_file`, `_nodes_by_type`, `_nodes_by_name`,
   `_outgoing_edges`, `_incoming_edges`, `_callers_of`, `_nodes_by_method` and `_referrers` (`graph.py:34-46`). The
   class docstring says "5 indexes" and lists six (`graph.py:21-30`).
7. `add_node` inserts or overwrites. On overwrite it removes the old node from the file, type, name, method and
   caller indexes (`graph.py:50-59`), then adds the new entries, including referrers (`graph.py:60-75`). It does not
   remove the old node's referrer entries and does not touch links.
8. `get_referrers` drops ids of nodes that no longer exist and writes the filtered set back, so a read changes the
   index (`graph.py:83-89`). `index_references` adds referrer entries for a node whose properties were edited in
   place (`graph.py:91-95`).
9. `remove_node` removes the node from five indexes and deletes its links in both directions (`graph.py:97-162`). It
   does not touch `_referrers`.
10. `add_edge` scans the source's outgoing list and returns without change when a link with the same source, target
    and type exists (`graph.py:166-168`). Otherwise it appends the same object to the outgoing and incoming lists
    (`graph.py:169-170`). It does not check that either end exists.
11. Lookups: `get_node` returns the stored object itself (`graph.py:193-195`). `get_node_by_name` returns the first
    element of a set (`graph.py:199-202`). `get_nodes_by_name` and `get_nodes_by_file` return lists in set order
    (`graph.py:214-220`). `query` intersects index sets (`graph.py:255-273`). `query_regex` compiles the caller's
    pattern and filters by name (`graph.py:286-288`).

**Searches and analyses inside the store.**

12. Five breadth-first searches exist: `traverse` (`graph.py:290-333`), `is_reachable` (`graph.py:548-575`),
    `find_path` (`graph.py:577-611`), `find_path_with_edges` (`graph.py:613-657`) and `find_file_path`
    (`graph.py:659-695`).
13. `find_dead_code` scans every node, skips entry points and a list of framework cases, and returns nodes with no
    incoming link, except methods it judges to be overrides (`graph.py:335-456`). The React, TypeScript and JavaScript rules are written into this method
    (`graph.py:375`, `382-403`).
14. `find_cycles` builds a file-to-file adjacency from links at or above a confidence level (`graph.py:726-744`),
    runs one depth-first search (`graph.py:758-781`), rotates each cycle to a fixed start (`graph.py:786-796`) and
    drops a cycle whose file set strictly contains another's (`graph.py:800-810`).
15. `compute_hash` hashes node ids, types and names and link triples (`graph.py:820-830`). `snapshot` deep-copies
    nodes, both link maps and five indexes (`graph.py:834-857`).
16. `edge_count` sums the length of every outgoing list on each call (`graph.py:867`).

**Who reaches in.**

17. The bridge edits stored nodes in place and maintains `_callers_of` by hand (`bridge/_original.py:640-657`), and
    clears both link maps before a full relink (`bridge/_original.py:1172-1173`).
18. Tools, the daemon and storage read private indexes: `mcp_tools/navigation.py:67,99,111`,
    `mcp_tools/overview.py:352`, `mcp_tools/smart.py:288-314`, `daemon.py:1054,1381`, `storage/memory.py:23,35`,
    `bridge/js_modules.py:67`. `v2/operations.py:173-179,232-238` writes two of them. In `streamrag/`,
    `grep -rnE "graph\._[a-z]" --include=*.py` finds 49 lines outside `graph.py` (counted for this page).

**The tables.**

19. `models.py:70-310` holds twelve constants: `BUILTINS`, `COMMON_ATTR_METHODS`, `STDLIB_MODULES`,
    `KNOWN_EXTERNAL_PACKAGES`, `NODE_STDLIB_MODULES`, `KNOWN_RUST_CRATES`, `JAVA_EXTERNAL_PREFIXES`,
    `FRAMEWORK_DEAD_CODE_PATTERNS`, `JS_RUNTIME_GLOBALS`, `FRAMEWORK_ENTRY_DECORATORS`, `WORKSPACE_MANIFEST_FILES`
    and `SUPPORTED_EXTENSIONS`.
20. `_is_test_file` marks a path as a test by file-name patterns per language, or when any part of the path, the file name included, is
    named `tests`, `test`, `testing`, `__tests__` or `spec` (`models.py:313-349`). `graph.py:13`,
    `bridge/_original.py:18` and `tui/data.py:8` import it despite the underscore.

## Contracts

What other modules rely on today.

| Contract | Where | Relied on by |
|---|---|---|
| Node id is the first 16 hexadecimal characters of SHA-256 over `file:type:name` | `bridge/_original.py:61-64`, comment at `models.py:31` | Bridge lookups such as `bridge/_original.py:822-823`; the saved file stores ids (`storage/memory.py:25`) |
| `add_node` is an upsert keyed by id | `graph.py:50-60` | Bridge (`bridge/_original.py:555,615,692,841`), loader (`storage/memory.py:81-90`) |
| `remove_node` also deletes the node's links | `graph.py:139-160` | Bridge (`bridge/_original.py:838`) |
| At most one link per `(source, target, type)`; the first one stored stays | `graph.py:166-168` | Bridge, which removes links before adding changed ones (`bridge/_original.py:668-670`) |
| `get_node` returns the live object; changing it changes the graph | `graph.py:193-195` | Bridge (`bridge/_original.py:638-656`, `822-826`) |
| List getters return new lists | `graph.py:215,220,224,239,243` | The bridge, which removes links from the list it is iterating (`bridge/_original.py:668-670`, `829-830`) |
| `get_referrers(name)` matches on the last dotted segment and returns only live ids | `graph.py:83-89` | Dependent relinking (`bridge/_original.py:873`) |
| A link with no `confidence` counts as `medium` in `find_cycles` | `graph.py:730-733` | `find_cycles` callers: `mcp_tools/analysis.py:255`, `tui/data.py:46`, `bridge/_original.py:2222` |
| `find_cycles` returns lists of file paths with the first file repeated at the end | `graph.py:810` | Same callers |
| `find_dead_code` returns `GraphNode` objects with no reason attached | `graph.py:455-456` | `mcp_tools/analysis.py:238`, `tui/data.py:48`, `bridge/_original.py:2227` |
| `find_path_with_edges` returns `(node_id, link type to next)` pairs, the last with `None` | `graph.py:647-654` | `mcp_tools/analysis.py:189` |
| Node properties are JSON-safe and are saved as they are | `storage/memory.py:23-31` | Storage |
| The five link types `calls`, `imports`, `inherits`, `uses_type`, `decorated_by` exist only as a comment | `models.py:45` | Every reader that filters by type, for example `bridge/_original.py:669` |
| `SUPPORTED_EXTENSIONS` is the extension list | `models.py:304-310` | `daemon.py:38`, `hooks/scripts/on_file_change.py:19`, `bridge/_original.py:295` |
| The graph has no lock | `graph.py:32-46` | Every caller; the store does nothing to order concurrent access |

## Failure behaviour

"Probe" means the behaviour was reproduced with an in-memory `LiquidGraph` while writing this page.

| Situation | Today | Target design |
|---|---|---|
| A link is added to or from an id that is not in the graph | Stored and counted (`graph.py:164-170`; probe: `edge_count` is 1) | `add_edge` refuses it and returns `False` (D-34) |
| A saved file contains a link with a missing end | Loaded without a check (`storage/memory.py:92-98`) | The loader drops and counts it, and `status` reports the count (D-34) |
| The same `(source, target, type)` is added twice with different confidence | The first stays (`graph.py:166-168`; probe: low then high leaves low) | The higher confidence replaces the stored properties; equal confidence keeps the first (D-34) |
| A node is replaced by one that mentions fewer names | The old referrer entry stays (`graph.py:50-59` has no referrer clean-up; probe) | `add_node` is a full upsert that removes the old referrer entries (D-34); referrer entries are exact (D-31) |
| Code assigns to an attribute of a stored node | The node changes and no index follows (`graph.py:193-195`) | The assignment raises, because nodes and links are frozen (D-34) |
| A node or link has a type outside the known ones | Accepted (`graph.py:48-75`, `164-170`) | Node and link types are closed sets checked in `add_node` and `add_edge` (D-34) |
| Several nodes share a bare name and one is asked for | An arbitrary one, by set order (`graph.py:201`) | The first in a fixed order: non-test, file path, `line_start`, id (D-34). Single-target tools answer "ambiguous: N candidates" (D-15) |
| A file defines the same kind and name twice | The second `add_node` overwrites the first, because the id is equal (`graph.py:50-60`) | One node: the last definition supplies span and hashes, `calls`, `uses` and `type_refs` are unioned, and `definitions` lists every line range (D-28) |
| `query_regex` receives an invalid pattern | `re.compile` raises to the caller (`graph.py:286`; probe) | `query_regex` catches `re.error` and caps the pattern at 200 characters (D-34); a bad pattern to `find_symbol` is `bad_request` (D-15) |
| `find_cycles` receives an unknown `min_confidence` | It means "no filter" (`graph.py:712`; probe: `"hgih"` returns a low-confidence cycle the default hides) | `ValueError` (D-35) |
| Three files depend on each other pairwise in both directions | Two of the three two-file cycles are returned (`graph.py:765-810`; probe: `a.py`-`c.py` is missing) | One component with the three files and one shortest example cycle (D-35) |
| `find_dead_code` receives an empty set of entry-point names | The defaults are used (`graph.py:362`; probe: `main` is still excluded) | An empty set means empty (D-35) |
| A copy of the graph is taken | `snapshot` omits `_referrers` (`graph.py:834-857`; probe: the copy returns no referrers) | `snapshot()` and `bridge.snapshot` are deleted (D-34) |

## Problems

| Problem | Evidence | Severity | Decision |
|---|---|---|---|
| Modules outside `graph.py` read and write private indexes, so index correctness is shared with callers | `bridge/_original.py:647-650,1172-1173`; `v2/operations.py:173-179,232-238`; `mcp_tools/navigation.py:67,99,111`; `storage/memory.py:23,35` | High | D-34 |
| Stored nodes are edited in place; the caller must repair `_callers_of` and call `index_references` | `bridge/_original.py:640-657`, `822-826`; `graph.py:91-95` | High | D-34 |
| Referrer entries for names a node no longer mentions are never removed; the docstring says they are verified on read, and the code only checks that the node exists | `graph.py:80-84`, `50-59` | Medium | D-34, D-31 |
| `snapshot` does not copy `_referrers`; its test compares counts and the hash, and checks that removing a node from the copy leaves the original | `graph.py:834-857`; `tests/test_graph.py:173-185` | High | D-34 |
| A duplicate link keeps the first writer's confidence | `graph.py:166-168` | Medium | D-34 |
| Links to missing nodes are accepted, and the searches treat them differently: `find_path` walks through a missing id, `traverse` stops at it | `graph.py:164-170`, `596-609`, `328-331` | Medium | D-34 |
| `get_node_by_name` depends on set order, which changes between processes | `graph.py:199-202`; callers `daemon.py:1343`, `bridge/external_detector.py:155` | High | D-34, D-15 |
| `find_cycles` misses cycles: one search tree records only the back edges it meets, then supersets are dropped | `graph.py:765-781`, `800-810` | High | D-35 |
| An unknown `min_confidence` silently means "none" | `graph.py:712` | Medium | D-35 |
| `find_dead_code` treats an empty entry set as "use defaults", while the decorator argument uses `is not None` | `graph.py:362-364` | Low | D-35 |
| Language rules are written into the store | `graph.py:375`, `382-403` | Medium | D-35 |
| Both analyses scan the whole graph on every call, and both run for each dashboard summary and each changed-file check | `tui/data.py:46-48`; `bridge/_original.py:2222,2227` | Medium | D-35, D-10 |
| Five separate breadth-first searches with different rules | `graph.py:290-333`, `548-575`, `577-611`, `613-657`, `659-695` | Low | D-34 |
| API with no production caller: `get_callers_of`, `is_reachable`, `CodeChange.cursor_position`, `CodeChange.change_type`; `ASTEntity.type_context` never reaches a node | `graph.py:226-228`, `548-575`; `models.py:22,55-56`; `bridge/_original.py:544-552` | Low | D-34 |
| The node id cannot tell two definitions with the same kind and name in one file apart; the last one replaces the first | `bridge/_original.py:61-64`; `graph.py:50-60` | High | D-28 |
| The id function lives in the bridge, not with the node | `bridge/_original.py:61-64`; `models.py:31` | Low | D-28 |
| There is no schema: property keys are repeated in literal constructors, and node lists alias the entity's lists | `bridge/_original.py:536-554`, `595-614`, `673-691`, `841-852` | Medium | D-34 |
| Node and link types are comments, not checks | `models.py:11,45`; `graph.py:48-75`, `164-170` | Medium | D-34 |
| `compute_hash` ignores properties and confidence, so it cannot see a difference in either | `graph.py:820-830` | Medium | D-34 |
| `query_regex` compiles a caller-supplied pattern with no guard | `graph.py:286`; callers `mcp_tools/navigation.py:72,237` | Medium | D-34, D-15 |
| `add_node` overwrite leaves empty sets in the indexes, and `mcp_tools/overview.py` counts index keys as files | `graph.py:53-59`; `mcp_tools/overview.py:352` | Low | D-34 |
| `models.py` mixes records with language knowledge; `SUPPORTED_EXTENSIONS` is called the single source and `bridge/js_modules.py` has a different list | `models.py:70-310`, `304-310`; `bridge/js_modules.py:16` | Medium | D-35, D-38 |
| `v2` rename and move operations change a node's name or file without changing its id or the method, caller and referrer indexes | `v2/operations.py:173-179,232-238` | Medium | D-22 |
| The class docstring names five indexes; the class has nine containers | `graph.py:21-30`, `34-46` | Low | D-43 |

## Target design

Nothing in this section is built.

**Files.**

- `streamrag/graph.py` is a store only (D-35). It is under 400 lines and contains no `tsx`, no `React` and no
  function whose name starts with `find_` (D-35, "Done when").
- `streamrag/models.py` keeps the records and gains a new function `models.node_id(file, kind, name)`, the only id
  function (D-28). Its language tables move to `streamrag/languages/` (D-35).
- `streamrag/analysis.py` is new. `find_cycles`, `find_dead_code` and the path functions move there and read the
  graph only through its public API (D-35).

**Records.**

- `GraphNode` and `GraphEdge` are frozen dataclasses with slots (D-34).
- The node id stays `sha256("file:kind:name")[:16]` (D-28). A rename is a remove plus an add, so the id still derives
  from the name (D-24).
- There is one node per `(file, kind, name)`. When a file defines the pair more than once, the last definition
  supplies span and hashes, `calls`, `uses` and `type_refs` are unioned, and a `definitions` property lists every
  line range (D-28).
- `GraphNode.from_entity()` replaces the four literal constructors (D-34).
- Node and link types are closed sets checked in `add_node` and `add_edge` (D-34).
- Every link stores `via`, the rule that created it: `import`, `same-file`, `inheritance`, `type`, `convention` or
  `unique-name`. Confidence is derived from `via` and is never missing: the first three are high, `type` and
  `convention` are medium, `unique-name` is low (D-33).
- React roles live in a new `tags` field that is never resolved as a name (D-38).
- `CodeChange` and `GraphOperation` are deleted; the one change record is the frozen dataclass
  `ChangeSet(file, revision, added, changed, removed, breaking, warnings)` (D-27).
- `ASTEntity.type_context` is deleted (D-34).

**Public surface of `LiquidGraph`.**

- One node mutation: `add_node(node)`, a full upsert that removes the old node's index entries (names, methods,
  referrers) and adds the new ones (D-34).
- `add_edge` refuses a missing end and returns `False`. For a duplicate `(source, target, type)` the higher
  confidence replaces the stored properties and equal confidence keeps the first. The duplicate check is a set
  lookup (D-34).
- Public methods replace every current private use: `files()`, `has_file()`, `nodes_in_file()`, `nodes_by_method()`,
  `find_by_suffix()`, `referrers()`, `clear_edges()` (D-34).
- `get_nodes_by_name` returns a fixed order (non-test, file path, `line_start`, id) and `get_node_by_name` returns
  its first element (D-34).
- One breadth-first primitive, `traverse` with a parent map, backs `find_path`, `find_path_with_edges` and
  `find_file_path` (D-34). Those three path functions are in `streamrag/analysis.py` (D-35).
- `compute_hash()` covers node properties, links and `via` (D-34).
- `check_invariants()` is new. It verifies that every index entry points at a live node, that both link maps agree
  and that no link dangles (D-34).
- Tests use `compute_hash()` and `check_invariants()` (D-34).
- `query_regex` catches `re.error` and caps the pattern at 200 characters (D-34).

**Analyses, in `streamrag/analysis.py`.**

- `find_cycles` returns the strongly connected components of the file graph, found with Tarjan's algorithm. Each
  component carries its member files and one shortest example cycle. The order is fixed. An unknown `min_confidence`
  raises `ValueError` (D-35).
- Each unused-code result carries the reason it was flagged. An empty set of entry-point names means empty (D-35).
- Rules per language (React components, TypeScript type files, JavaScript globals, entry decorators) are data in the
  language table `streamrag/languages/table.py`, a new file (D-35, D-38).
- Results are memoised by revision (D-35). The dashboard summary reuses them (D-10).

**State it owns.**

- `LiquidGraph` alone owns every index. Nothing outside `graph.py` touches an underscore attribute (D-34).
- `_callers_of` is folded into referrers (D-34). Replacing a node drops its old references, so referrer entries are
  exact (D-31).
- The graph has no lock. The daemon's event loop is its single reader and writer (D-10).
- The revision is not owned here; the bridge owns it (D-18).

**Limits.**

- A regular-expression pattern is at most 200 characters (D-34).
- `graph.py` is under 400 lines (D-35).
- The store has no size limit of its own. The file cap is applied by the daemon's discovery function (D-19).

**Deleted.**

- `index_references`, the hand-kept `_callers_of` code and in-place edits of nodes (D-34).
- `is_reachable`, `get_callers_of`, `CodeChange.cursor_position`, `CodeChange.change_type` and
  `ASTEntity.type_context` (D-34).
- `snapshot()` and `bridge.snapshot` (D-34).
- `SUPPORTED_EXTENSIONS` and the six other copies of the extension list (D-38).
- `KNOWN_EXTERNAL_PACKAGES`, `KNOWN_RUST_CRATES`, `JAVA_EXTERNAL_PREFIXES`, `STDLIB_MODULES` and
  `NODE_STDLIB_MODULES` (D-33).
- The `v2` operations that write graph indexes, with all of `streamrag/v2/` (D-22).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| graph-model-A1 | Who owns the graph's indexes? | `LiquidGraph` alone; nothing outside `graph.py` touches an underscore attribute, and public methods cover every current private use. | D-34 |
| graph-model-A2 | Are nodes values or mutable objects? | Values: `GraphNode` and `GraphEdge` are frozen dataclasses with slots, and the one mutation is the full upsert `add_node`. | D-34 |
| graph-model-A3 | What identifies a node, and where is the id computed? | `models.node_id(file, kind, name)` is the only id function and stays `sha256("file:kind:name")[:16]`, with one node per `(file, kind, name)`. | D-28 |
| graph-model-A4 | What happens to a duplicate link with different properties? | The higher confidence replaces the stored properties and equal confidence keeps the first. | D-34 |
| graph-model-A5 | Are links to missing nodes allowed? | No: `add_edge` returns `False`, and the loader drops and counts such links. | D-34 |
| graph-model-A6 | Which node does a lookup by bare name return? | The first of a fixed order: non-test, file path, `line_start`, id. | D-34 |
| graph-model-A7 | What does `find_cycles` promise? | The strongly connected components of the file graph, each with its files and one shortest example cycle, in a fixed order. | D-35 |
| graph-model-A8 | Where do the unused-code rules live? | The analysis lives in `streamrag/analysis.py` and its rules per language are data in the language table. | D-35 |
| graph-model-A9 | What happens to graph API nothing uses? | `is_reachable`, `get_callers_of`, `CodeChange.cursor_position`, `CodeChange.change_type` and `ASTEntity.type_context` are deleted. | D-34 |
| graph-model-A10 | What happens to `snapshot` and `compute_hash`? | `snapshot()` is deleted; `compute_hash()` stays and covers node properties, links and `via`. | D-34 |

## How to check

From D-34:

- A lint test fails on `graph\._[a-z]` outside `streamrag/graph.py`.
- Assigning to a node attribute raises.
- Adding one `(source, target, type)` as low then high, and as high then low, leaves high both times.
- `add_edge` to a missing id returns `False`.
- `get_node_by_name` gives one node under 20 `PYTHONHASHSEED` values.
- The property test of D-31 calls `check_invariants()` after every step.

From D-35:

- Three files linked pairwise both ways return one component of three files.
- A brute-force check over random small graphs matches `find_cycles`.
- `find_cycles(min_confidence="hgih")` raises `ValueError`.
- `grep -n "tsx\|React\|def find_" streamrag/graph.py` is empty.
- `wc -l streamrag/graph.py` is under 400.
- Two calls at one revision run the algorithm once.

From D-28:

- `if x: def f(): a()` with `else: def f(): b()` gives one node `f` whose calls contain `a` and `b` and whose
  `definitions` has two ranges.
- `grep -rn "sha256\|\.claude/streamrag" streamrag hooks scripts` matches only the new file `streamrag/paths.py`,
  `models.node_id` and the guarded literal in `scripts/launch.py` (this check is written in D-02).

From D-33 and D-31:

- Every link in the fixture has a `via` from the six values.
- The property test asserts that the sorted `(source, target, type, via)` links equal a fresh bulk build.

From D-15:

- With two functions named `run` in two files, `analyze_impact("run")` returns "ambiguous: 2 candidates".
- One call in three fresh processes returns identical text.

From D-38:

- A grep for extension literals in `streamrag/**/*.py` matches only `streamrag/languages/table.py`.

From D-30:

- An extractor that raises leaves `graph.compute_hash()` unchanged, and `check_invariants()` passes afterwards.
