# graph-model: notes (streamrag/graph.py 871 lines, streamrag/models.py 349 lines)

All paths relative to <repo>. Read-only review; behaviours marked [probe] were
confirmed with an in-memory Python snippet (no files written, no daemon).

## 1. How it works today

### models.py
- Five plain mutable dataclasses: ASTEntity (8-25), GraphNode (28-37), GraphEdge (40-46), CodeChange (49-56),
  GraphOperation (59-66). None frozen, none slotted, no validation.
- GraphNode.id is documented as SHA256("{file_path}:{entity_type}:{name}")[:16] (models.py:31) but the function
  that computes it lives in bridge/_original.py:61-64 (`_generate_node_id`). A second copy exists in
  tests/test_injection_gate.py:15.
- GraphNode.properties is an untyped Dict[str, Any]. The key set is defined only by convention at four literal
  construction sites in bridge/_original.py: 536-554, 595-614, 673-691, 841-852 (signature_hash, structure_hash,
  calls, uses, inherits, imports, type_refs, params, decorators; plus renamed_from at 612).
  ASTEntity.type_context (models.py:22) is never copied to a node.
- GraphEdge.edge_type is a free string. Comment lists calls|imports|inherits|uses_type|decorated_by (models.py:45);
  those are the only five written (bridge/_original.py 577, 626, 897, 967, 982, 1000, 1016, 1035, 1062, 1081, ...).
  Edge properties: confidence (high/medium/low), and module+name on import edges (bridge/_original.py:898, 1001).
- GraphOperation.op_type: add_node|remove_node|update_node (models.py:62); also used with node_type
  "propagation" (daemon.py:743) and properties {"file","phase"} (bridge/_original.py:773). `edges` field read only
  in v2/versioned_graph.py:205.
- CodeChange.cursor_position and change_type (models.py:55-56): no reader in streamrag/, hooks/, scripts/
  (only tests/test_models.py:41-44 assert the defaults).
- Language tables, lines 69-310: BUILTINS, COMMON_ATTR_METHODS, STDLIB_MODULES, KNOWN_EXTERNAL_PACKAGES,
  NODE_STDLIB_MODULES, KNOWN_RUST_CRATES, JAVA_EXTERNAL_PREFIXES, FRAMEWORK_DEAD_CODE_PATTERNS,
  JS_RUNTIME_GLOBALS, FRAMEWORK_ENTRY_DECORATORS, WORKSPACE_MANIFEST_FILES, SUPPORTED_EXTENSIONS.
  Users: bridge/_original.py:14-18, bridge/external_detector.py:6-7, workspace.py:7, graph.py:10-14,
  hooks/scripts/on_file_change.py:19, hooks/scripts/pre_read_context.py:36.
  Per-language tables for TS/React/Rust/C/C++/Java live separately in languages/builtins.py (448 lines).
- `_is_test_file` (313-349): filename patterns per language plus any path part in
  tests/test/testing/__tests__/spec. Underscore-private but imported by graph.py:13, bridge/_original.py:18,
  tui/data.py:8.

### graph.py - LiquidGraph
- State (32-46): _nodes; _nodes_by_file/_type/_name (sets of ids); _outgoing_edges/_incoming_edges (lists of the
  same GraphEdge objects); _callers_of (called name -> ids); _nodes_by_method (last segment of dotted name -> ids);
  _referrers (last segment of any referenced name -> ids). Class docstring says "5 indexes" and lists six (21-30);
  there are nine containers.
- add_node (48-75): upsert. On overwrite cleans file/type/name/method/_callers_of from the old node (50-59) but
  not _referrers and not edges; leaves empty sets behind (discard, no del).
- get_referrers (77-89): filters dead ids on read and writes the filtered set back (mutates on read).
- index_references (91-95): adds referrers for calls/inherits/type_refs/decorators; not imports (compare 72-75).
- remove_node (97-162): deletes from all indexes except _referrers, cascades both edge directions.
- add_edge (164-170): linear scan of source's out-list; duplicate = same (source,target,type); properties ignored.
  No check that either endpoint exists.
- remove_edge (172-191); getters (193-243) return copies of lists; get_node returns the live mutable object.
- get_node_by_name (197-203): `next(iter(set))`.
- query (245-273), query_regex (275-288): re.compile on caller-supplied pattern, no guard.
- traverse (290-333), is_reachable (548-575), find_path (577-611), find_path_with_edges (613-657),
  find_file_path (659-695): five separate BFS implementations.
- find_dead_code (335-456) + _is_polymorphic_override (458-521) + _is_nested_in_override (523-546).
- find_cycles (697-812): file-level adjacency filtered by confidence, iterative DFS, canonicalise, drop supersets.
- compute_hash (814-830): ids/types/names and edge triples only.
- snapshot (832-857): deep copy of nodes and both edge maps.
- node_count / edge_count (859-867): edge_count sums all out-lists each call.

### Who calls it
- Writers: bridge/_original.py (add_node 555, 615, 692, 841; remove_node 509, 592, 838, 2179; add_edge 574...1078;
  remove_edge 670, 830, 1907), storage/memory.py:82, 93 (load), v2/operations.py:45, 88, 307, 348.
- In-place node mutation by the bridge: 640-657 (body change), 821-826 (_refresh_line_numbers).
- Private index access outside graph.py:
  bridge/_original.py 647, 650 (_callers_of writes); 1169, 1172-1173 (clears both edge maps in resolve_all_edges);
  1357-1365, 1501-1518, 1640-1645, 1708-1717, 1834-1835, 1855-1859; 2002-2005 (hands _nodes, _nodes_by_name,
  _nodes_by_type, _callers_of to convention resolvers); bridge/js_modules.py:67; daemon.py:1054, 1381;
  mcp_tools/navigation.py:67, 99, 111; mcp_tools/overview.py:352; mcp_tools/smart.py:288-314; smart_query.py:260;
  storage/memory.py:23, 35; agent/context_builder.py:275; v2/operations.py:173-179, 232-238;
  hooks/scripts/pre_read_context.py:104; scripts/dump_graph.py, scripts/query_graph.py (many).
- Analysis callers: find_cycles tui/data.py:46, bridge/_original.py:2222, mcp_tools/analysis.py:255,
  scripts/query_graph.py:643. find_dead_code tui/data.py:48, bridge/_original.py:2227, mcp_tools/analysis.py:238,
  scripts/query_graph.py:533, 542. find_path analysis.py:217, query_graph.py:587. find_path_with_edges
  analysis.py:189. find_file_path analysis.py:166, 170. snapshot bridge/_original.py:2232,
  v2/versioned_graph.py:268. compute_hash scripts/init_graph.py:102, scripts/dump_graph.py:42.
- No caller outside tests: traverse (0 src / 4 test), is_reachable (0 / 7), get_callers_of (0 / 0).
  query(): only scripts/query_graph.py:64 (50 test uses).
- Concurrency: daemon uses run_in_executor only for parser start and file collection (daemon.py:557, 770, 1559);
  no threading in bridge/_original.py or mcp_tools/host.py. Graph has no lock and needs none today.

## 2. Problems (evidence)

P1 snapshot() does not copy _referrers (graph.py:832-857; index declared at 46). [probe] referrers {'a'} on the
   original, set() on the snapshot. bridge/_original.py:873 (_relink_dependents) depends on get_referrers, so a
   bridge built from snapshot (2232) never relinks dependents of pre-existing nodes. tests/test_graph.py:173-185
   checks only counts and hash. No test references get_referrers/index_references at all.
P2 find_cycles misses cycles. [probe] three files with edges both ways between every pair returns only
   a<->b and b<->c; a<->c is absent. Cause: single DFS records only back edges met on its one tree (765-781),
   then drops supersets (798-810).
P3 find_cycles(min_confidence=<unknown string>) silently means "none" (712: CONFIDENCE_ORDER.get(x, 0)).
   [probe] 'hgih' returned a low-confidence cycle that the default hides.
P4 add_edge dedupe ignores properties (166-168): first writer wins. [probe] low then high leaves confidence low.
   The bridge works around it by removing edges first (668-670, 829-830) or clearing everything (1172-1173);
   bridge also has its own _edge_exists (used at 573).
P5 Dangling edges are accepted (164-170) and traversals disagree: [probe] find_path and is_reachable route through
   a node id that does not exist; traverse stops at it (328-331); find_dead_code counts an incoming edge from a
   missing node as a live use (440, 450) except in workspace mode (445-447). edge_count includes them.
   deserialize adds edges unchecked (storage/memory.py:92-98).
P6 get_node_by_name is nondeterministic across processes (201: next(iter(set)) of str ids; hash randomisation).
   [probe] three runs returned f0.py, f2.py, f0.py for the same six nodes. Callers: daemon.py:1343,
   bridge/external_detector.py:155, bridge/_original.py:1854 fallback.
P7 Node identity cannot represent two same-named entities of one kind in one file (id = file:type:name,
   bridge/_original.py:61-64; delta maps keyed by (name, type), 408-412). Overloads (Java, C++, TS), conditional
   or repeated definitions collapse to the last one.
P8 Encapsulation is absent: ~60 private-index accesses in production code listed above, including writes
   (bridge 647-650, 1172-1173; v2/operations.py 173-179, 232-238). Index invariants are co-owned by
   graph.py and its callers.
P9 In-place mutation of live nodes (bridge/_original.py:640-657) forces the caller to maintain _callers_of by
   hand and call index_references; _referrers entries for references the node no longer has are never removed
   (docstring 80-81 claims "verified on read" but 84 only checks the node still exists). [probe] stale referrer
   survives. Effect is over-relinking, not wrong answers; unbounded growth of stale ids per name until the node
   is deleted. index_references also skips imports (91-95 vs 72-75).
P10 v2 RenameNode/MoveNode (v2/operations.py:160-238) change name/file but not the id, _nodes_by_method,
   _callers_of or _referrers, breaking id = hash(file,type,name). No production caller (only exported in
   v2/__init__.py:4, 16).
P11 Dead/unused API: get_callers_of (0 callers anywhere), traverse and is_reachable (tests only),
   CodeChange.cursor_position/change_type, ASTEntity.type_context never persisted, find_path's edge_types never
   passed (analysis.py:217, query_graph.py:587).
P12 Five BFS copies (290-333, 548-575, 577-611, 613-657, 659-695) with different rules for missing nodes and
   edge-type filters (find_path_with_edges has no edge_types).
P13 find_dead_code: `entry_point_names or {...}` / `entry_point_types or {...}` (362-363) make an empty set mean
   "defaults", while entry_decorators uses `is not None` (364). [probe] entry_point_names=set() still excludes main.
   Language heuristics (React 382-394, TS types 396-403, JS globals 375) are hard-coded in the graph store.
   Result has no reason/confidence. Full scan on every call; called with find_cycles on every changed-file check
   (bridge/_original.py:2222, 2227) and every dashboard summary (tui/data.py:46-48).
P14 Empty-set residue: add_node overwrite uses discard without delete (53-59); [probe] "bar" key remains in
   _nodes_by_name after rename-by-overwrite; bridge 647 creates empty _callers_of entries through the
   defaultdict. overview.py:352 reports len(graph._nodes_by_file) as the file count, and navigation.py:99 tests
   membership, so an empty key would count as a file (reachable only via v2 ops or foreign callers today).
P15 No schema: property keys and edge types are strings repeated at four constructors (bridge 536-554, 595-614,
   673-691, 841-852) and read by name in ~10 modules. node.properties lists alias the ASTEntity lists
   (e.g. "calls": entity.calls, 546). JSON round trip turns import tuples into lists (add_node tolerates, 74).
P16 compute_hash (814-830) ignores properties, lines and edge confidence, so it cannot detect the P4 class of
   divergence; only scripts use it.
P17 query_regex compiles an agent-supplied pattern unguarded (286); bad pattern raises re.error [probe]; no
   protection against catastrophic patterns. Callers navigation.py:72, 237; smart_query.py:264.
P18 models.py mixes the data model with language knowledge; SUPPORTED_EXTENSIONS says "single source of truth"
   (304-310) yet extension lists are repeated in daemon.py:122-123, bridge/_original.py:38-41, 1327, 1338, 1483,
   external_detector.py:136, convention_resolvers.py:70, 158, mcp_tools/native.py:39, 114, 200,
   languages/registry.py:142, 172; js_modules.py:16 additionally has .mts/.cts which SUPPORTED_EXTENSIONS lacks.
P19 _is_test_file: any directory named test/tests/testing/spec anywhere in the path marks the file (348-349);
   used to hide nodes from dead-code (377) and edges from cycles (740, 754) and to penalise resolution targets
   (bridge 1723, 1837, 1863). No project override.
P20 No size limits in the graph itself; snapshot deep-copies everything (835-850) per AI session
   (v2/versioned_graph.py:268) though no client starts sessions. edge_count is O(nodes) per call (867).
P21 Docstring drift: "5 indexes" (21); models.py:11 lists node types, graph.py never validates them.

## 3. Ambiguities - see structured report (each has options + recommendation).

## 4. Upgrades - see structured report.
