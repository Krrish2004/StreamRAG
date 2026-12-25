# language-extractors: notes (read-only review, StreamRAG 3.0.0, branch docs/architecture)

Scope: streamrag/languages/ (base, registry, regex_base, typescript, javascript, react, react_ast, rust, rust_ast, c, cpp, java; python.py and builtins.py touched only as neighbours).
Paths are relative to <repo>. "RUN" = I executed a read-only snippet against the code; "READ" = from reading only.
tree-sitter is NOT installed in the system python here (find_spec false for tree_sitter, tree_sitter_typescript, tree_sitter_rust), so everything about react_ast.py / rust_ast.py is READ, never RUN.

## 1. How it works today

### Contract (base.py)
- LanguageExtractor ABC: can_handle(path) (base.py:18), extract(source, file_path) -> List[ASTEntity] (base.py:23), language_id (base.py:33), supported_extensions default [] (base.py:38).
- Stated rule: "Must return empty list on empty content or parse errors. Must not raise exceptions." (base.py:26-27).

### Registry (registry.py)
- ExtractorRegistry keeps a list and an extension->extractor dict (registry.py:23-24); register() overwrites the dict entry, last wins (registry.py:29-30).
- get_extractor: os.path.splitext lookup, then linear can_handle scan (registry.py:39-47). Case-sensitive.
- create_default_registry (registry.py:208-235): Python first, then 7 (native, fallback) pairs: react, typescript, javascript, rust, cpp, c, java. If native_fn raises ImportError the bare fallback is registered (registry.py:229-233).
- Each native factory builds its own NativeParserBridge on a socket under _SOCKET_DIR = expanduser("~/.claude/streamrag/parsers") computed at import (registry.py:100): typescript.sock x3 (109,124,139), rust.sock x3 (154,169,184), java.sock (199).
- Fallback choice: _create_react_extractor / _create_rust_extractor return the tree-sitter class if _is_available() else the regex class (registry.py:70-97). TS, JS, C, C++, Java have regex only.
- RUN routing: a.h -> cpp; a.d.ts -> typescript; a.jsx -> react; a.mts, a.cts, A.C, a.TS -> None. supported_languages = ['python','react','typescript','javascript','rust','cpp','c','java'].

### Regex pipeline (regex_base.py)
- extract(): empty -> []; strip comments/strings to spaces keeping newlines; imports from the ORIGINAL source; declarations from the stripped source; _apply_scoping (regex_base.py:306-331).
- Imports: every pattern over the whole file; one entity per (module,name); signature_hash = sha256("import:module:name")[:12]; structure_hash constant sha256("other:import") (regex_base.py:333-354).
- Declarations: for each entity_type -> patterns, finditer on stripped text; name in _RESERVED_KEYWORDS dropped (regex_base.py:370); line_end by brace counting from the declaration line (_find_body_end, regex_base.py:99-128) except "module_code" ending in ";" (378-379) and one-line "variable" (385-388); calls from stripped body (396), IPC string targets from raw body (399-400), JSX (403), type refs (407), inherits (410), decorators from preceding lines (413); hashes from raw lines (416-418); dedupe by (name, line_start) preferring smaller span then class<module_code<variable<function (433-449).
- Calls: _QUALIFIED_CALL_PATTERN `name(.name)?\s*(` filtered by language builtins/common methods (regex_base.py:142-168).
- Scoping: sort by line; only "class" and multi-line "module_code" are pushed as scopes; imports are never prefixed (regex_base.py:221-243).
- Per-language subclasses supply patterns: typescript.py:44-110 (+imports 114-197, type refs 219-244, JSX 248-271); javascript.py:45-57 (drops interface/enum/type alias and type refs); react.py:53-107 (+memo/forwardRef/lazy/createContext/HOC) and post-passes hook/component/props (react.py:145-226); rust.py:76-149, imports 181-253, attributes 257-275; c.py:78-125, includes 129-169; cpp.py:76-153, includes/using 157-210; java.py:75-146, import 180-212, annotations 216-251, type refs 255-291.

### Tree-sitter pipeline (react_ast.py, rust_ast.py), READ
- Module-level _is_available() import probe (react_ast.py:41-48, rust_ast.py:33-40); parser built in __init__ (react_ast.py:117, rust_ast.py:132) with a threading.Lock around parse only (react_ast.py:142-143, rust_ast.py:151-152).
- React: imports from root children (167-202), require() (283-368), recursive _walk (372-421), then the same three regex post-passes as react.py (159-161, 1321-1420).
- Rust: use declarations from root children only (167-201), _walk over items with pending attributes (364-469); recurses into trait/impl/mod bodies (699-701, 747-752, 910-915), not into function bodies.
- Entity naming: dotted scope (react_ast.py:1469-1483, rust_ast.py:1345-1358).

### Callers
- daemon: self.registry = create_default_registry() (daemon.py:256); file discovery and process_change gate on registry.can_handle (daemon.py:456,465,814); read-context gate uses SUPPORTED_EXTENSIONS instead (daemon.py:989).
- bridge: lazy registry if none injected (bridge/_original.py:173-181); _extract -> get_extractor -> ext.extract (bridge/_original.py:324-329); reaches into the Python extractor's private `_extractor` to set local_packages and take_tree (bridge/_original.py:326-328, 337); batch add gates on can_handle (268); process_directory gates on SUPPORTED_EXTENSIONS (295-307).
- hook: hooks/scripts/on_file_change.py:159-165 builds a registry per invocation, falls back to SUPPORTED_EXTENSIONS on any exception; also line 83.
- scripts/init_graph.py:26,37.
- parsers/wrapper.py NativeExtractor wraps a fallback: native result if bridge.parse returns non-None (wrapper.py:135-141), else fallback.extract inside try/except returning [] at debug level (wrapper.py:151-159). The 10 s timeout covers only the native call (wrapper.py:52-58).
- No caller outside the package reads language_id or supported_languages (grep over streamrag/, hooks/, scripts/).

## 2. Verified problems (RUN unless marked)

P1 TS/JS/React regex: any indented call statement becomes a function entity. typescript.py:88-93 (_METHOD_PATTERN `^\s+ ... name(`).
  Input `function outer() {\n  doThing(1);\n  if (x) {\n    other(2);\n  }\n}` -> entities outer(1-6), doThing(2-5), other(4-7).
P2 C++ regex: `return compute(1);` and `delete make(2);` become function entities compute(2-7) and make(5-7). cpp.py:76-85 (return type is any word run, terminator may be `;`).
P3 Rust regex: every `fn new` is dropped because "new" is in _RESERVED_KEYWORDS (regex_base.py:25) and the filter is applied to all languages (regex_base.py:370). Input struct Foo + `impl Foo { fn new() -> Foo { make() } }` -> no Foo.new. Same list drops fns/methods named default, delete, type, match, move, loop, in, of, as, is, with, self, super.
P4 Rust regex: functions with lifetimes vanish. rust.py:50 treats `'a ... 'a` as a char literal. Input `fn pick<'a>(x: &'a str, y: &'a str) -> &'a str { helper(x) }` -> [] (zero entities).
P5 Rust regex: bodyless struct swallows what follows. rust.py:82-86 has no brace requirement; regex_base.py:382 scans forward to the next brace pair. Input `struct Marker;\n\nfn main() {\n run();\n}` -> class Marker 1-5 with calls [main, run] and function named `Marker.main`.
P6 Same span bug for TS type aliases and C #define: `type Id = string;` then function f -> variable Id spans 1-4 with calls [f, g] (typescript.py:82-86 + regex_base.py:382-388; the one-liner fix only triggers when line_end == line_start). `#define MAX 10` then f -> variable MAX 1-5 calls [f, g] (c.py:105-108).
P7 C regex: function line_start is wrong after a preprocessor line: `#define MAX 10\n\nint f(void) {` -> function f line_start 1 (should be 3), because the return-type run `(?:[\w*]+\s+)+?` crosses newlines (c.py:78-83).
P8 Every regex entity lists itself as a call (`outer` calls `outer`, class A calls A) because the body text starts at the declaration line (regex_base.py:391-396). C also records `if` as a call for `else if (` (calls=['f','if']).
P9 TS/JS/React regex imports: `import React, { useState } from 'react'`, `import type { Foo } from './foo'`, `import './side'`, `export { X } from './x'` all produce nothing; only `import { A as B } from './a'` matched (typescript.py:114-129).
P10 Alias imports disagree between implementations. Regex: name=alias, imports=[(module, alias)] — original name lost (typescript.py:170-172; rust.py:228-231, 244-246; RUN: `use a::b::Orig as Alias` -> ('a::b','Alias')). react_ast: name=local, imports=[(module, original)] (react_ast.py:193-201, 279-281). rust_ast top-level `use a::b::Orig as Alias` -> (module='a::b::Orig', name='Alias') (rust_ast.py:236-240, 341-342) but inside a use list -> (path, alias) (rust_ast.py:303-306). Four shapes for one concept.
P11 React regex: apostrophes in JSX text eat code. regex_base.py:81 single-quote pattern spans lines. Input component A with `<p>don't</p>` then component B with `<p>can't</p>` -> one entity A spanning 1-7; B missing.
P12 TS regex: code inside template literals is blanked (regex_base.py:83): `return `${compute(1)}`` -> no call to compute.
P13 Quadratic regex time, no limit. RUN timings on this machine: CExtractor on 24 KB of whitespace-separated words 22.0 s; CppExtractor same input 23.7 s; JavaExtractor on an 18 KB `int[] x = {1, 1, ...}` (6000 elements) 7.3 s; TypeScript on 24 KB 0.01 s. Patterns: c.py:78-83, cpp.py:76-85, java.py:115-122 (return-type run crosses newlines and, in Java, commas and dots). No timeout or size guard in languages/; the wrapper's fallback call is unbounded (wrapper.py:151-152).
P14 React "component" tag heuristic is wrong both ways (react.py:176, 196-200; identical at react_ast.py:1343, 1376-1380). RUN: `function Load(): Promise<void> { return fetchAll<Item>(); }` -> tagged component; `function Box() { return <div/>; }` -> not tagged.
P15 Synthetic tags "hook", "component", "hoc" are written into entity.decorators (react.py:172-173, 187-188, 193-194, 199-200; react_ast.py:1339-1340, 1367-1368, 1373-1374, 1379-1380). The bridge treats every decorator as a name to resolve into a decorated_by edge (bridge/_original.py:1022-1030) — a project function called `hook` or `component` would be linked. "component" is also in an entry-point decorator set in models.py:293.
P16 Rust (both implementations) emit a "class" entity per impl block with the same name as the struct: regex RUN shows three `class Foo` entities (rust.py:101-106, 145-146); rust_ast.py:735-744 READ. Dedupe key is (name, line_start) so all survive (regex_base.py:437). README says a node id is a hash of file, kind and name (docs/architecture/README.md:89), so they collide downstream.
P17 Extension lists are kept in at least seven places that already disagree: extractor classes, registry.py:112,127,142,157,172,187,202, models.py:306-310 ("Single source of truth" comment at 304-305), daemon.py:121-125, bridge/js_modules.py:16 (includes .mts/.cts which the registry rejects — RUN), convention_resolvers.py:70-71,158-159, mcp_tools/native.py:38-40. Two different gates in the daemon (daemon.py:814 registry vs daemon.py:989 SUPPORTED_EXTENSIONS).
P18 `.h` always goes to C++ (registry.py:172 / cpp.py:29; RUN). c.py:33 claims only `.c`. A C project's headers are parsed with C++ patterns in fallback mode.
P19 The native->bare-fallback branch in create_default_registry is effectively dead: it only fires on ImportError (registry.py:231), and parsers/bridge.py imports only stdlib + protocol (bridge.py:3-10) with msgpack imported lazily (protocol.py:15). Conversely non-ImportError failures while building a tree-sitter parser (react_ast.py:61-62, rust_ast.py:48-49, reached from registry.py:77-78, 92-93) are not caught and would propagate out of create_default_registry into daemon __init__ (daemon.py:256). READ.
P20 "Must not raise" is not enforced by the extractors themselves: no try/except in ReactASTExtractor.extract (react_ast.py:122-163), RustASTExtractor.extract (rust_ast.py:137-163) or RegexExtractor.extract (regex_base.py:306-331). The tree walkers are recursive (react_ast.py:420-421, 955-956, 1114-1115; rust_ast.py:1033-1034, 1224-1225). Only the NativeExtractor wrapper catches, logging at debug and returning [] (wrapper.py:151-159) — i.e. a crash is indistinguishable from an empty file. The daemon raises the recursion limit to 5000 (daemon.py:117, 1944); the hook and scripts do not. READ.
P21 Duplicated code: _sha256_short x3 (regex_base.py:47, react_ast.py:26, rust_ast.py:18); hook/component/props passes copied verbatim (react.py:164-226 vs react_ast.py:1321-1420); combined builtin sets x3 (react.py:111-113, react_ast.py:68-70, bridge/_original.py:36); IPC regex x2 (regex_base.py:138-140, wrapper.py:23-25) plus a third hand-written IPC list (react_ast.py:882) and a fourth for Rust (rust_ast.py:59); can_handle re-implemented in every class; type-builtin sets live inside java.py:257-267 and rust_ast.py:62-93 instead of builtins.py.
P22 Dead code: _CALL_PATTERN (regex_base.py:132) and _TYPE_ANNOTATION_PATTERN (regex_base.py:247) have no user (grep); unused local `name` in cpp.py:201, 205; unused `lines` / `declarator_node` parameters throughout react_ast.py (e.g. 372-374, 536-540); redundant condition react_ast.py:1492; `language_id` / `supported_languages` have no production reader.
P23 Feature parity gaps between regex and tree-sitter for the same language (READ unless noted):
  - nested functions: regex leaves `inner` unscoped (RUN: outer, inner) though the docstring promises ClassName.method.nested (regex_base.py:203-205, 236-239); react_ast names it `outer.inner` (react_ast.py:471-472).
  - params: only AST extractors fill them (react_ast.py:454, rust_ast.py:528); regex never does (regex_base.py:420-431).
  - type refs: rust_ast yes (rust_ast.py:527), rust regex never (no override of regex_base.py:249-251).
  - react_ast does not walk arrow-function bodies or method bodies for nested declarations (react_ast.py:536-579, 705-746) but does for `function` declarations (471-472).
  - react_ast turns every class field (`public_field_definition`) into a "function" entity (react_ast.py:702-746).
  - react_ast methods get no decorators (react_ast.py:736-746) while functions do (455).
  - rust_ast `self.x()` resolves to scope[0] (outermost scope) not the enclosing type (rust_ast.py:1133-1136): wrong inside `mod m { impl Foo {...} }`.
  - rust_ast ignores `use` inside mod/fn (rust_ast.py:181-183, 463-465), unions, extern blocks, top-level macro invocations (else branch 467-469); attributes are dropped if any other node (e.g. a comment) sits between attribute and item (467-469); turbofish calls `foo::<T>()` return None (1102-1145).
  - none of the non-Python extractors emits module_code for top-level statements, so top-level calls are lost (regex: module_code only for Rust `mod`, rust.py:148; AST: no such branch).
P24 Hashes are over raw text including comments and whitespace (regex_base.py:416-418; react_ast.py:462; rust_ast.py:535), so for non-Python fallbacks a comment edit is a signature change — at odds with README step 2 "A new comment only moves line numbers" (docs/architecture/README.md:59). structure_hash replaces the first textual occurrence of the name (regex_base.py:194; react_ast.py:463; rust_ast.py:536), which is the wrong token whenever the name is a substring of earlier text (e.g. name `e` in `export function e`).
P25 Private coupling: the bridge uses getattr(ext, "_extractor") to detect Python and mutates local_packages on a shared extractor (bridge/_original.py:326-328).
P26 Tests: regex extractors each have a file (tests/test_{typescript,javascript,react,rust,c,cpp,java}_extractor.py, test_regex_base.py). react_ast tests are skipped without tree-sitter (tests/test_react_ast_extractor.py:14, test_react_ast_accuracy.py:18). rust_ast.py (1358 lines) is referenced by only four IPC-emit tests, also skipped without tree-sitter (tests/test_rust_extractor.py:332-395). None of P1-P13 is covered (the existing impl test asserts only the class, tests/test_rust_extractor.py:116-126).
P27 CLAUDE.md's hierarchy table and README table say Rust native uses "syn and libclang"/tree-sitter fallback etc.; consistent with registry. But pyproject makes tree-sitter an optional extra `ast` (pyproject.toml:34) while scripts/launch.py installs it always (launch.py:28-30): which fallback a user gets depends on install route.

## 3. Ambiguities (see structured report for options/recommendations)
A1 keep three tiers or two; A2 what the regex tier promises; A3 alias import shape; A4 nested naming; A5 impl blocks; A6 React tags placement; A7 extension source of truth; A8 `.h`; A9 `.mts/.cts`, case; A10 failure signalling; A11 limits; A12 hash definition; A13 who owns registry/bridges; A14 tree-sitter optional or required; A15 module_code for top-level; A16 class fields; A17 reserved keyword filter; A18 language_id; A19 self-calls.
