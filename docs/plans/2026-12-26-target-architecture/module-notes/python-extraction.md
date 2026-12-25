# python-extraction: full notes

Scope: streamrag/extractor.py (810 lines), streamrag/languages/python.py (56), streamrag/v2/shadow_ast.py (234),
streamrag/v2/semantic_path.py (255). Callers read: streamrag/bridge/_original.py, streamrag/daemon.py,
streamrag/languages/registry.py, streamrag/models.py, streamrag/v2/__init__.py, streamrag/__init__.py.
All experiments were in-memory snippets (Python 3.15.3) with a registry holding only PythonExtractor; no daemon,
no file written to the repo. Module ids in depends_on are my guesses at the names other stages use.

## 1. How it works today

### extractor.py
- Entry: `ASTExtractor.extract(source, file_path)` extractor.py:173-207; convenience `extract()` :800-810.
  Returns [] for blank source (:179-180) and for SyntaxError (:182-185). Only SyntaxError is caught.
- Pre-passes over the whole tree (:195-204): all Import/ImportFrom anywhere in the file; `_aliases` from
  `from x import a as b` only (:196-200); `_stdlib_names` = names imported from stdlib or known external packages
  (:236-248); `_external_type_names` = capitalised names from external packages, stdlib excluded (:250-270);
  `_module_type_context` from top-level assignments (:272-298).
- External test `_is_external` :214-222: relative imports and `local_packages` are local; a KNOWN_EXTERNAL_PACKAGES
  name is local if it is a directory in the file's own path; else stdlib.
- `_absolute_module` :224-234 turns `from .x import y` into a dotted path built from file_path's directories.
- Walk: `StatementVisitor` :136-145 only descends body/handlers/orelse/finalbody/cases, never expressions.
- Entities produced (ASTEntity, models.py:9-25):
  - function :314-350. Name scoped `A.m`, `f.g` (:300-304). params = args.args minus self/cls (:328).
    calls :723-742, uses :790-797, type_refs :553-603, decorators :605-634, type_context :674-721.
  - class :352-394. inherits from Name/Attribute/Subscript bases with alias mapping (:359-369).
    Sets `_enclosing_class`, `_class_bases`, `_attr_types` (:385-394, :396-431) for methods.
  - variable :433-473. Module level only (:435-436). Name is `", ".join(targets)` (:450). `__all__` string list
    replaces `uses` (:453-460).
  - import :475-515. One entity per alias; name is asname or the full dotted name; imports=[(module, name)].
  - module_code `__module__` :517-541. Calls of all top-level statements that are not defs; line 1 to 1 (:533-534);
    only emitted when there are calls (:529).
- Hashes: `_sha256_short` 12 hex chars (:10-20). signature_hash for function/class = name + args.args + `_body_digest`
  (:636-656). `_body_digest` :55-69 is `ast.dump` of the node with nested defs replaced by their own digest, cached on
  the node as `_digest`. ast.dump has no line numbers, so moving code does not change it; it does include decorators,
  annotations, defaults and the docstring. structure_hash :658-672 = arg names + top-level statement type names, no
  name; for variable/import it is a constant per node type (:468, :479, :500).
- Call naming `_attribute_call_targets` :744-774: super() -> each non-external base (:749-752); self/cls -> enclosing
  class (:755-756); receiver that is an external import -> dropped (:757-758); typed receiver -> `Type.method`
  (:760-765); generic method names dropped unless receiver is capitalised (:767-771); else `receiver.method` (:772-773)
  or bare method (:774). Receiver type `_receiver_type` :776-788: local type_context, module type context,
  `self.attr` via `_attr_types`, `Foo(...).m()`.
- Local shadowing: `_local_bindings` :118-133 (params + Store names − globals) stacked in `_local_names` (:327, :738).
- `take_tree()` :209-212 hands the parsed tree to the caller once.
- Per-node caches written onto ast nodes: `_scope_nodes` (:49-52), `_digest` (:61-69).

### languages/python.py
- `PythonExtractor` wraps ONE shared `ASTExtractor` instance (:13-15), extensions .py and .pyi (:33),
  `extract` forwards (:56). Registered in `create_default_registry` registry.py:214-217.

### v2/shadow_ast.py
- `ShadowAST.parse` :43-65: full parse -> one VALID region (parses twice: `ast.parse` :53 then
  `ASTExtractor().extract` :55). On SyntaxError `_binary_search_regions` :67-108 halves by line number until a chunk
  parses or one line is left; single invalid lines go to three regexes (:29-31, :110-169) producing entities with
  `shadow:` hashes and a `confidence` smuggled through `__dict__` (:136, :153, :166).
- `IncrementalShadowAST` :172-234: region cache keyed by line range.

### v2/semantic_path.py
- `SemanticPath` frozen dataclass :26-51 (fqn, unique_id, scope_depth).
- `ScopeAwareExtractor` :54-230: function, parameter (args.args only :128), class, variable at every scope, import.
  Reuses `StatementVisitor` and `_body_digest` from extractor.py (:8). Accepts a pre-parsed tree (:74-82).
- `find_entity_at_position` :233-240, `resolve_name` :243-255 (innermost-to-outermost linear scan).

### Callers
- bridge/_original.py:315-346 `_extract`: picks extractor from registry (:324); reaches into `ext._extractor` with
  getattr and assigns `local_packages` (:326-328); runs extraction (:329); if empty and shadow_fallback and .py ->
  `_shadow_extract` (:330-331); if non-empty and .py runs ScopeAwareExtractor on the handed-over tree and stores
  `_semantic_paths[file_path]` (:333-340) under `except (ImportError, Exception): pass`.
  Falls back to Python `extract(source)` for any path with no extractor or no path (:342-346).
- `_shadow_extract` :348-362 prefixes every hash with `shadow:`; swallows every exception.
- `is_semantic_change` :364-386: extracts old and new without shadow; "new non-blank, no new entities, some old
  entities" => not a semantic change (:380-382); else compares {(name, signature_hash)}.
- `compute_delta` :388-458: reuses the cached pair by identity (:396-401), keys by (name, entity_type) (:409-414),
  rename = same type + overlapping lines + equal structure_hash (:426-440).
- `process_change` :460-495: `_forgotten_entities` (:801-813) only when old_content is empty; gate; delta.
- `_refresh_line_numbers` :815-826 uses `_latest_entities`.
- Node properties copied from the entity: signature_hash, structure_hash, calls, uses, inherits, imports, type_refs,
  params, decorators (:544-552, :844-851). type_context is NOT copied.
- SemanticPath use in resolution: :1669-1685, always `sp_resolve(name, (), current_paths)`.
  `_semantic_paths` dropped only in remove_file (:2191).
- daemon.py:533-547 wraps process_change in `except Exception` and logs; daemon.py:526 skips files > 1 MB
  (MAX_FILE_BYTES daemon.py:76); daemon.py:117 and :1944 raise the recursion limit to 5000.
- Public exports: streamrag/__init__.py:7 (ASTExtractor, extract); streamrag/v2/__init__.py:8-9,19-20.

## 2. Experiments (what I ran and saw)

E1 New broken file through process_change (`def foo(x)\n    return x\n\nclass Bar:\n    pass\n`, old ""):
   0 operations, 0 nodes. ShadowAST never ran: is_semantic_change sees [] vs [] and returns False (:384-386).
E2 good -> broken: 0 ops, nodes foo and Bar kept (the documented "keeps last good version").
E3 ShadowAST standalone on a file whose last line is broken: recovers class A, A.m, A.n, top with right lines.
E4 ShadowAST on a 12,001-line file with one broken last line: 2.29 s, 1,756 regions.
E6/E10 `x = a.b.b...` (5000 attrs), `x = 1+1+...` (20000 terms), and a function returning a 3000-term sum:
   ast.parse succeeds, `extract` raises RecursionError from ast.dump (via visit_Assign :451 or _body_digest :68) at the
   default limit; `process_change` propagates it. The daemon catches it (daemon.py:542) and raises the limit to 5000.
E7 signature_hash changes for kw-only default, decorator and annotation changes (covered by the body digest).
   params for `def f(a, *, k=1)` is ['a'].
E8 - `x: int = 5` at module level -> no entity at all.
   - `X = 1\nX = 2` -> two variable entities named X; `if/else` defining f twice -> two function entities f.
   - `class A: x = 1` -> no entity for x.
   - `try: import json / except ImportError: json = None` -> import json and variable json.
   - `def f(): import os` -> import entity named `os` (unscoped) although functions nested in f are `f.g`.
   - `import a.b.c` -> import named `a.b.c`; `from .m import *` -> import named `*`.
   - `a, (b, c) = ...` -> variable `a`; `d = e = 5` -> one variable named `d, e`; `*f, g = [1]` -> `g`;
     `a, b = 1, 2` -> one variable named `a, b`.
   - lambda body calls are attributed to `__module__`.
E9 good file -> file that parses but defines nothing extractable (docstring only, comment only, `LIMIT: int = 5`,
   `pass`): 0 ops, nodes foo and Bar stay in the graph. Same when old content is unknown (E9b, :807-808).
E11 - `logger = logging.getLogger(__name__)` then `logger.info()` in a function -> calls
     ['getLogger.info', 'getLogger.custom'] (module type context takes any call's name, :283-293).
   - `x = make(); x.run()` -> ['make', 'make.run'] (`_constructed_type` accepts lowercase Name calls, :101-102).
   - nested `def g` called inside f -> call name `g`, entity name `f.g`.
   - string annotations `'Foo'` -> type_refs [] (`_collect_names` has no Constant branch, :559-584).
   - `except E as send: send()` and function-local `import helper; helper()` -> calls ['helper', 'send'].
   - `def f(x: Foo): x = Bar(); x.go()` -> 'Bar.go' (last assignment wins, :706-711).
   - `class C(Base[T])`, `y: Dep`, method calling super().m(), self.y.z(), self.q.w() -> ['Base.m', 'Dep.z', 'w'].
   - `@app.route('/x') def h()` -> calls ['app.route'] and decorators ['app.route'] (decorator counted twice).
E12 `uses` is not de-duplicated and a class repeats all of its methods' names: class A ['x','x','x'], A.m same.
E13 ScopeAwareExtractor output for a small file: import, variable, class, class variable, function, parameters,
   local variable. kw-only parameter `k` missing.
E14 streamrag/bridge/_original.py (2,253 lines): ASTExtractor 233 ms, ast.parse alone 53 ms, ScopeAwareExtractor
   including its own parse 162 ms; 120 entities; 5,291 `uses` entries of which 1,161 unique per entity; 567 paths.
E15 `from .b import c` with an absolute file_path -> module `home.u.proj.src.pkg.b`; with `src/pkg/a.py` ->
   `src.pkg.b` (no src stripping here, while note_local_package strips src/lib/python, _original.py:788-790).

## 3. Problems, with evidence

P1 (high) "Parsed but empty" is indistinguishable from "failed to parse". extract returns [] for both
   (extractor.py:179-185) and the bridge infers failure from emptiness (_original.py:330, :381-382, :807-808).
   E9: a file reduced to a docstring/comment/annotated constants keeps its old functions in the graph forever.
P2 (high) ShadowAST is dead in the live pipeline. process_change only reaches compute_delta when the gate says
   "semantic change", and the gate returns False whenever the new text yields no entities (E1). The `shadow:` tag
   written at _original.py:356-358 has no reader anywhere (repo-wide grep). tests/test_shadow_integration.py:44-62
   passes vacuously (no nodes are ever created from the broken text). IncrementalShadowAST has no caller outside
   tests and v2/__init__.py.
P3 (medium) SemanticPath is computed for every Python extraction, including the OLD content on every edit
   (_original.py:333-340 runs in both calls at :373-374), costs about the same as the main extraction (E14), is held
   in an unbounded dict that is not persisted, and is consulted only as `resolve_name(name, (), paths)`
   (_original.py:1676): a linear scan for a module-level name in the same file. Scope chains, parameters, nested
   variables, fqn, unique_id and find_entity_at_position have no production reader. After a restart from the saved
   graph unchanged files have no paths, so the same question can resolve differently before and after a restart
   (`if self._semantic_paths:` :1670).
P4 (medium) Variable naming: `a, b = ...` becomes one node named "a, b" (extractor.py:450; E8). Nested tuple and
   starred targets are dropped (:439-445). Annotated module assignments `x: T = v` produce no node (no visit_AnnAssign;
   E8), though the type pre-pass reads them (:294-297). Class attributes produce no node (:435-436).
P5 (medium) Type inference accepts any call as a constructor: module pre-pass (:283-293) and `_constructed_type`
   Name branch (:101-102) give `getLogger.info`, `make.run` (E11). `_receiver_type` requires a capital for
   `Foo().m()` (:786) but not for assigned names. Three different conflict policies: attributes drop conflicts (:431),
   locals last-wins regardless of order (:706-715), module last-wins (:286-297).
P6 (medium) Only SyntaxError is caught (:182-185). RecursionError from ast.dump escapes (E10) and the bridge has no
   guard; only the daemon's blanket except saves it (daemon.py:542). Any other caller of the bridge (CLI, tests,
   scripts) crashes. No size or depth limit in this module; the 1 MB limit lives in daemon.py:526 only.
P7 (medium) Duplicate (name, type) pairs: redefinitions, if/else definitions, `*` imports, the same import in two
   scopes (E8). compute_delta keeps the last one silently (_original.py:409-414); node id is hash(file, kind, name).
   Function-local imports are named without their scope while nested functions are scoped.
P8 (medium) Nested function calls: call name `g`, entity `f.g` (E11). `_local_bindings` does not count nested def
   names, `except ... as x`, function-local imports or match captures (:118-133), so those calls can link to an
   unrelated project function of the same name.
P9 (low) type_refs ignore string annotations (:559-584) while `_annotation_type` parses them (:82-86). Only function
   signatures contribute; variable and class-attribute annotations do not. `_TYPE_BUILTINS` (:544-551) is a fourth
   hand-kept builtin list next to BUILTINS, COMMON_ATTR_METHODS, STDLIB_MODULES in models.py.
P10 (low) `ASTEntity.type_context` is filled for every function (:341) and never read: not copied to node properties
   (_original.py:544-552) and no other consumer (grep). The docstring at :674-698 describes behaviour that does not
   exist ("self.field", "List[str]").
P11 (low) `uses` is unfiltered and not de-duplicated, and each class repeats its methods' names (:790-797 uses `_walk`
   not `_walk_excluding_nested`; E12, E14: 5,291 entries where 1,161 are distinct). It is stored on every node.
P12 (low) Fragile coupling: bridge sets `local_packages` through `getattr(ext, "_extractor", None)`
   (_original.py:326-328) and calls `take_tree()` on it (:338). One shared mutable ASTExtractor per registry
   (python.py:15); `_external_type_names` and `_module_type_context` are created in extract, not __init__
   (:202-204). Not re-entrant.
P13 (low) Duplicated logic: `_sha256_short` twice with different default lengths (extractor.py:10, semantic_path.py:13);
   base-name extraction three ways (extractor.py:359-369, :646-651, semantic_path.py:154-157); decorator dotted-name
   code twice (:612-620, :625-633); `_collect_module_type_context` re-implements `_constructed_type`/`_annotation_type`;
   ShadowAST parses then extracts (two parses, shadow_ast.py:53-55, :78-80).
   ScopeAwareExtractor's docstring says "Calls de-duplicated" (:60) but it extracts no calls.
P14 (low) `_absolute_module` depends on file_path being project-relative and does not strip `src/`, `lib/`,
   `python/` the way `note_local_package` does (E15).
P15 (low) Decorator calls are also listed in the function's `calls` (E11), so one `@retry` gives both a
   `decorated_by` and a `calls` link candidate. `__module__` always reports line 1-1 and only exists when the module
   makes a call; its hash only changes when the list of call names changes (:535).
P16 (low) The parser is the interpreter the daemon runs under (`ast.parse`, no feature_version). pyproject says
   requires-python >=3.10 (pyproject.toml:9). A project using newer syntax than that interpreter contributes nothing
   for those files, silently (same path as a syntax error).
P17 (low) Untested: take_tree, local_packages, tuple/annotated variable naming, RecursionError, the "parsed but empty"
   case, restart behaviour of semantic paths (key-word scan of tests/test_extractor.py, tests/v2/*.py,
   tests/test_bridge_semantic.py, tests/test_languages.py). tests/test_bridge_semantic.py:62-75
   "test_enhanced_resolution_disambiguates" only asserts that paths exist.

## 4. Contracts others rely on
- `LanguageExtractor.extract(source, file_path) -> List[ASTEntity]`; [] means "nothing" and currently also "failed".
- ASTEntity fields read by the bridge: entity_type, name, line_start, line_end, signature_hash, structure_hash,
  calls, uses, inherits, imports, type_refs, params, decorators; old_name is written by the bridge.
- Name formats: methods `Class.method`, nested `outer.inner`; calls as bare `name`, `Type.method`, `receiver.method`;
  imports as `(absolute.dotted.module, name)` with "" module for `import x`; `__all__` variable carries exports in
  `uses` (read at _original.py:2204-2209); `__module__` / `module_code`.
- (name, entity_type) unique per file is assumed by compute_delta and by node ids.
- signature_hash equality = "nothing changed in this entity" (gate at :384-386, modification at :452).
- structure_hash equality + line overlap = rename (:430-434).
- `ASTExtractor.local_packages` (set, assigned by bridge) and `take_tree()`.
- `StatementVisitor`, `_body_digest` imported by semantic_path.py:8.
- `ScopeAwareExtractor(file).extract(source, file, tree)`, `resolve_name(name, scope, paths)`.
- `ShadowAST().parse(source) -> List[ParseRegion]` with `.entities`.
- file_path must be project-relative with forward or back slashes.

## 5. Ambiguities (each needs a decision)
A1 What does an empty result mean? -> return an explicit outcome (ok / empty / syntax_error / too_deep).
A2 ShadowAST: finish or remove? -> remove from the live path; keep-last-good is the rule.
A3 A file that never parsed: nothing, or partial entities? -> nothing, but reported as "unparsed" in answers.
A4 SemanticPath: second model or delete? -> delete; fold the one useful rule into resolution.
A5 Who owns the parsed tree / is the extractor stateful? -> one pure function returning a result object.
A6 Who owns local_packages? -> passed in as an argument (context object), not poked into a private attribute.
A7 Variable nodes: one per bound name? annotated? class attributes? -> one per name; include annotated; class
   attributes as `Class.attr` only if a query needs them (recommend: yes for annotated ones, they carry types).
A8 Duplicate (name, kind) in one file -> last definition wins, documented, and the count reported.
A9 Scope of import entities inside functions -> keep unscoped name but mark; or scope them. Recommend scoping
   consistently (`f.os`) is wrong for resolution; keep file-level and de-duplicate.
A10 Is a docstring/decorator/annotation edit a "semantic change"? -> yes for decorators and annotations (they make
   links), no for docstrings.
A11 Constructor heuristic: any call or capitalised only? -> capitalised or known project class; one conflict policy
   (drop on conflict).
A12 Where are limits enforced (size, depth, time)? -> in the extractor, as a named failure.
A13 Which Python grammar? -> the daemon's interpreter; report files it cannot parse.
A14 .pyi stubs: index alongside .py? -> index, but prefer the .py definition when both exist.
A15 `uses`: raw list or set of project-relevant names? -> de-duplicated, scope-local.
A16 type_context on the entity: keep or drop? -> drop from the public entity.
A17 Rename detection for variables/imports where structure_hash is a constant -> restrict renames to functions and
   classes.
A18 Decorator both in calls and decorators -> decorators only.
A19 Nested function calls `g()` -> emit the scoped name `f.g` when g is defined in an enclosing function.
A20 Hash width and sharing (12 vs 16 hex) -> one helper.
A21 Unknown extension falling back to the Python extractor (_original.py:342-346) -> return nothing.

## 6. Upgrades
U1 ExtractionResult(status, entities, error, tree-free) replacing the bare list. Fixes P1, P6. Small/medium.
U2 Delete ShadowAST from the live path, delete IncrementalShadowAST, drop the `shadow:` tag. Small.
U3 Delete ScopeAwareExtractor/SemanticPath; same-file module-level lookup uses graph.get_nodes_by_file. Small.
U4 Diff new entities against the graph's stored hashes instead of re-extracting old content: halves parse work
   per edit and removes the need for old text. Medium (touches bridge).
U5 One-name-per-variable, AnnAssign, nested/starred targets. Small, but changes node names (re-index).
U6 One type-inference helper with one conflict rule; capitalised constructors only. Small/medium; run accuracy bench.
U7 Scope-correct locals: nested defs, except-as, local imports, match captures; scoped call names. Small.
U8 Pure function + ExtractionContext(file_path, local_packages); drop shared mutable instance. Medium.
U9 Limits inside the extractor: byte size, AST depth (iterative digest or guarded), named failure. Small.
U10 De-duplicate `uses`, drop type_context, single builtin tables. Small.
