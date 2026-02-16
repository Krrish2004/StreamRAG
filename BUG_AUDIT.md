# StreamRAG Codebase Bug Audit

**Date**: 2026-02-16
**Audited by**: Parallel Claude subagents

---

## 2. Language Extractors

### Bug 1: Java text block regex is ordered after regular string literal, will never match
- **File**: `streamrag/languages/java.py:31-32`
- **Severity**: Medium
- **Description**: In `_JAVA_STRIP_PATTERN`, the regular string literal pattern `"(?:[^"\\]|\\.)*"` appears at line 31 before the text block pattern `"""[\s\S]*?"""` at line 32. Since regex alternation tries alternatives left-to-right and the regular string pattern will match the first `""` of a text block as an empty string `""`, the text block pattern is effectively dead code. Given input `"""hello"""`, the regex engine matches `""` (empty string), then `"hello"` (regular string), then `""` (empty string) -- the text block content `hello` leaks through as unstripped source.
- **Impact**: Java text block contents (Java 13+) will not be stripped, causing false call/declaration extraction from string content inside text blocks. For example, a text block containing `myFunction(` would be falsely detected as a function call.
- **Fix**: Move the text block pattern `|"""[\s\S]*?"""` before the regular string literal pattern `|"(?:[^"\\]|\\.)*"` so the longer triple-quote match is attempted first.

### Bug 2: Rust raw string regex does not correctly match closing delimiter hash count
- **File**: `streamrag/languages/rust.py:30`
- **Severity**: Medium
- **Description**: The raw string regex `r#+"[\s\S]*?"#+\s` has two problems: (1) It does not ensure the number of `#` in the opening delimiter matches the closing delimiter. The opening `#+` matches one or more `#` and the closing `"#+` independently matches one or more `#`. So `r##"hello"#` (which requires `"##` to close) could be incorrectly matched at the `"#` boundary, and `r#"hello"##` would match consuming an extra `#`. (2) It requires a trailing whitespace character `\s` after the closing `"#+`, which means a raw string at the very end of a file (no trailing whitespace/newline) will not match and its content will leak into call/declaration extraction.
- **Impact**: Raw strings with different numbers of `#` in opening vs closing could be incorrectly stripped (wrong boundary), and raw strings at end-of-file will not be stripped at all.
- **Fix**: Use a backreference to match the same number of `#` characters: `r(#+)"[\s\S]*?"\1` and remove the trailing `\s` requirement.

### Bug 3: _extract_imports receives original source but parameters are named "stripped"
- **File**: `streamrag/languages/regex_base.py:228,240-241`
- **Severity**: Medium
- **Description**: The `_extract_imports` method has parameter names `stripped` and `stripped_lines` (line 240-241), but `extract()` calls it at line 228 with `self._extract_imports(source, lines)` -- passing the *original* unstripped source and lines. The comment says "use original source so string literals are intact", confirming this is intentional for import path matching. However, since the original source (not stripped) is searched, import statements that appear inside comments or multi-line string literals will produce false import entities. For example, a block comment containing `import { Foo } from 'bar'` in TypeScript will be extracted as a real import.
- **Impact**: False import entities are created from commented-out or string-embedded import statements, creating phantom edges in the code graph. The misleading parameter names also make it likely a future developer will "fix" the call site to pass stripped source, which would break legitimate import extraction (since stripped source has module path strings replaced with spaces).
- **Fix**: Rename parameters from `stripped`/`stripped_lines` to `source`/`lines` to match what is actually passed. To also fix the false-positive issue, strip only comments (not strings) before searching for imports, or run import extraction on original source but deduplicate against the stripped version.

### Bug 4: Extension cache lookup uses endswith causing potential false substring matches
- **File**: `streamrag/languages/registry.py:38-40`
- **Severity**: Medium
- **Description**: `get_extractor()` iterates the extension cache and uses `file_path.endswith(ext)` to match. Since `ext` values include the dot (e.g., `.c`, `.h`), this is mostly correct. However, consider: the C extractor claims `.c`, so a file like `foo.objc` would match `.c` via `endswith`, returning the C extractor for an Objective-C file. The iteration order matters: if `.mjs` is tested after `.js`, then `"app.mjs".endswith(".js")` is False so this case works. But the linear scan through all extensions and reliance on insertion order makes the matching fragile. Additionally, this approach is O(n) per lookup instead of O(1).
- **Impact**: Unusual file extensions that happen to end with a registered extension suffix (e.g., `.objc` matching `.c`, or `.xjs` matching `.js`) could be routed to the wrong extractor. Low probability in practice but a latent correctness issue.
- **Fix**: Extract the actual file extension using `os.path.splitext(file_path)[1]` and do an exact dict lookup instead of iterating with `endswith`.

### Bug 5: TypeScript _ARROW_PATTERN has catastrophic backtracking potential
- **File**: `streamrag/languages/typescript.py:32-38`
- **Severity**: Medium
- **Description**: The arrow function pattern contains `(?::\s*[^=]+?)?\s*=\s*` and `(?::\s*[^=]*?)?\s*=>`. The `[^=]+?` non-greedy quantifier followed by `?\s*=` creates ambiguity: when the optional group tries to match, `[^=]+?` expands character-by-character, and at each expansion point the group can end and `\s*=` can attempt to match. Combined with the second instance `[^=]*?` and two target `=` characters (`=` for assignment and `=>` for arrow), the regex engine tries many backtracking paths. On input with long type annotations like `const fn: (a: SomeVeryLongType<A, B, C>) => ReturnType = async (a) => { ... }`, the engine must explore quadratic paths.
- **Impact**: Extraction can become slow on TypeScript files with complex type annotations on arrow function declarations, potentially causing noticeable delays during file indexing.
- **Fix**: Replace `[^=]+?` with a more precise non-backtracking pattern such as `[^=\n]+` (greedy, single line), or restructure to avoid the ambiguity between `=` (assignment) and `=>` (arrow).

### Bug 6: _RETURNS_JSX regex with re.DOTALL and greedy .* scans entire function body
- **File**: `streamrag/languages/react_ast.py:843` and `streamrag/languages/react.py:136`
- **Severity**: Low
- **Description**: The pattern `r'return\s*\(?.*<[A-Z]'` with `re.DOTALL` uses greedy `.*` which matches the entire remaining text of a function body, then backtracks character-by-character looking for `<[A-Z]`. For large function bodies that do not contain JSX, this means scanning the full body with no match. Applied to every function entity during component classification.
- **Impact**: Component classification performance degrades linearly with function body size for non-component functions.
- **Fix**: Use non-greedy `.*?` instead of `.*`: `r'return\s*\(?.*?<[A-Z]'`. This finds the first `<[A-Z]` after `return` rather than the last, which is also more semantically correct.

### Bug 7: Tree-sitter Parser instances are not thread-safe
- **File**: `streamrag/languages/react_ast.py:80` and `streamrag/languages/rust_ast.py:99`
- **Severity**: Medium
- **Description**: Both `ReactASTExtractor` and `RustASTExtractor` create a single `tree_sitter.Parser` instance in `__init__` and reuse it across all calls to `extract()`. Tree-sitter parsers are mutable stateful objects and are not designed for concurrent use from multiple threads. If `extract()` is called concurrently (e.g., parallel file indexing), the parser's internal C state could become corrupted.
- **Impact**: In multi-threaded environments, concurrent calls to `extract()` could produce corrupted parse trees, leading to incorrect entity extraction or segfaults from native code corruption.
- **Fix**: Create a new parser per `extract()` call, use `threading.local()` for per-thread parser instances, or protect parser access with a `threading.Lock`.

### Bug 8: C++ and C function patterns only match lowercase function names
- **File**: `streamrag/languages/cpp.py:49` and `streamrag/languages/c.py:50`
- **Severity**: Low
- **Description**: The C++ function pattern `(?P<name>[a-z_]\w*)` and C function pattern `(?P<name>[a-z_]\w*)` only match function names beginning with a lowercase letter or underscore. Functions using PascalCase naming (e.g., `CreateWindow`, `GetMessage`, `ProcessInput`) -- common in Win32 API, Qt, game engines, and many C/C++ projects -- will not be extracted.
- **Impact**: Functions following PascalCase naming conventions are silently ignored by the regex extractors. This could miss significant portions of a codebase.
- **Fix**: Change `[a-z_]` to `[A-Za-z_]` in both patterns. For C++, manage overlap with `_CTOR_PATTERN` (which matches `[A-Z]` names) via deduplication.

### Bug 9: Regex extractors can produce duplicate entities for overlapping patterns
- **File**: `streamrag/languages/regex_base.py:271-273`
- **Severity**: Low
- **Description**: In `_extract_declarations`, the method iterates all entity types and all patterns, running `finditer` independently on each. If two patterns match the same source region (e.g., C++ `_CTOR_PATTERN` matching `MyClass(...)` where `_CLASS_PATTERN` also matches `class MyClass ... {`, or Java `_CONSTRUCTOR_PATTERN` overlapping with `_CLASS_PATTERN`), duplicate entities with overlapping line ranges are created. No deduplication is performed.
- **Impact**: Duplicate entities at the same source location inflate the code graph with redundant nodes and edges.
- **Fix**: After collecting all declaration entities, deduplicate by checking for overlapping `(name, line_start)` pairs and keeping the most specific match.

### Bug 10: _apply_scoping does not push "module_code" entities as scope containers
- **File**: `streamrag/languages/regex_base.py:144-146`
- **Severity**: Low
- **Description**: The scoping logic only pushes `entity_type == "class"` entities onto the scope stack. For Rust, `mod` items are extracted as `entity_type="module_code"`, so they never become scope containers. Functions inside a Rust module block (e.g., `mod foo { fn bar() {} }`) will be named `bar` instead of `foo.bar` when using the regex fallback extractor.
- **Impact**: Rust functions inside inline modules will have incorrect (unscoped) names via the regex fallback path. The tree-sitter AST extractor handles this correctly through recursive walking.
- **Fix**: Change line 145 to: `if entity.entity_type in ("class", "module_code"):`.

### Bug 11: Java _extract_decorators stops scanning on multi-line annotation continuation lines
- **File**: `streamrag/languages/java.py:144-162`
- **Severity**: Low
- **Description**: The `_extract_decorators` method scans upward from the declaration line looking for `@Annotation` patterns. It uses `self._ANNOTATION_PATTERN.match(line)` which only matches lines starting with `@`. When a Java annotation spans multiple lines (e.g., `@Query(value = "SELECT ...",\n    nativeQuery = true)`), the continuation lines (like `    nativeQuery = true)`) do not start with `@`, causing the scanner to stop. Annotations above the multi-line annotation are then missed.
- **Impact**: If a method has `@Transactional` above `@Query(value = "...",\nnativeQuery = true)`, only `@Query` is found. `@Transactional` is missed because the scanner stops at the `)` continuation line.
- **Fix**: After encountering a non-matching, non-empty line during upward scanning, check if it could be a continuation of a multi-line annotation (e.g., does not start with a keyword or modifier), and continue scanning.

### Bug 12: Java _METHOD_PATTERN has overlapping character classes causing excess backtracking
- **File**: `streamrag/languages/java.py:87`
- **Severity**: Medium
- **Description**: The method pattern `(?:[\w<>\[\],.\s]+?\s+)` for matching the return type has `\s` inside the character class `[\w<>\[\],.\s]` AND `\s+` immediately following the group. Whitespace can be matched by either position, creating ambiguity. Combined with the non-greedy `+?`, the regex engine must explore many paths for each whitespace character it encounters. On long lines that don't match (e.g., long field declarations or complex generics), this can cause significant slowdown.
- **Impact**: Extraction can be noticeably slow on Java files with long non-method lines that partially match the pattern prefix.
- **Fix**: Remove `\s` from the character class and handle whitespace separately: `(?:[\w<>\[\],.]+(?:\s+[\w<>\[\],.]+)*\s+)`, or use a more specific return type pattern.

## 4. V2 Modules (hierarchical graph, versioned graph, operations, propagator, stabilizer, debouncer)

### Bug 1: BoundedPropagator uses `self.graph` instead of local `g` for incoming edges
- **File**: `streamrag/v2/bounded_propagator.py:121`
- **Severity**: High
- **Description**: In `find_affected_files`, the parameter `graph` is accepted and aliased to `g = graph or self.graph` on line 109. Lines 119 and 122 correctly use `g`, but line 121 uses `self.graph.get_incoming_edges(node.id)` instead of `g.get_incoming_edges(node.id)`. When a different graph is passed via the `graph` parameter (and also via `propagate()` which forwards it), the BFS queries incoming edges from the wrong graph instance.
- **Impact**: When callers pass a custom graph (e.g., a snapshot or filtered graph), the propagation finds affected files based on edges from the default graph instead of the provided one, producing incorrect or missing results.
- **Fix**: Change line 121 from `self.graph.get_incoming_edges(node.id)` to `g.get_incoming_edges(node.id)`.

### Bug 2: Debouncer tier_triggers stats are incorrect when force_flush overrides tier
- **File**: `streamrag/v2/debouncer.py:93-96`
- **Severity**: Medium
- **Description**: On line 93, `self.tier_triggers[tier] += 1` increments the counter for the originally determined tier (e.g., `BUFFER_ONLY`). Then on lines 95-96, if `force_flush` is true and the tier was `BUFFER_ONLY`, the tier is overridden to `TOKEN`. The returned tier is `TOKEN` but the stats already counted it as `BUFFER_ONLY`. The `TOKEN` counter is never incremented for these force-flushed keystrokes.
- **Impact**: The `tier_triggers` statistics are inaccurate: `BUFFER_ONLY` count is inflated and `TOKEN` count is deflated. The `semantic_update_rate` property (which sums `STATEMENT` and `SEMANTIC` triggers) is unaffected, but any code or dashboards relying on per-tier counts will see wrong data.
- **Fix**: Move the `self.tier_triggers[tier] += 1` line to after the force_flush override (after line 96), so the final tier is what gets counted.

### Bug 3: detect_conflicts uses substring match on stringified list, causing false positives
- **File**: `streamrag/v2/versioned_graph.py:162`
- **Severity**: High
- **Description**: Line 162 checks `old_name in str(proposed.properties.get("calls", []))`. This converts the calls list to its Python string representation (e.g., `"['add_user', 'remove']"`) and then does a substring search. A short `old_name` like `"add"` would match inside `"add_user"`, `"['add_user']"`, or even inside the list delimiter characters in edge cases. This produces false conflict detections.
- **Impact**: Legitimate proposed changes are flagged as conflicts when any call name happens to contain a renamed entity's old name as a substring, blocking valid operations.
- **Fix**: Replace substring check with proper membership test: `if old_name and old_name in (proposed.properties.get("calls", []))` (remove the `str()` wrapper so it tests list membership instead of substring containment).

### Bug 4: detect_conflicts can produce duplicate rename conflicts for same-node operations
- **File**: `streamrag/v2/versioned_graph.py:159-170`
- **Severity**: Medium
- **Description**: The inner loop on lines 159-170 iterates over ALL `recent_ops` (not just ops matching the proposed node's ID). If a rename operation was already detected as a conflict at lines 137-146 (the per-node loop), the same operation will be examined again in the lines 159-170 loop, potentially creating a duplicate `RENAME` conflict for the same proposed change and existing operation pair.
- **Impact**: Conflict lists may contain duplicate entries, leading to confusing error reports and potentially double-counting in conflict resolution logic.
- **Fix**: Either (a) deduplicate by skipping ops that were already matched in the per-node loop, or (b) track seen `(proposed.node_id, existing.node_id)` pairs to avoid duplicate conflicts.

### Bug 5: RenameNode.inverse() does not clean up the `renamed_from` property
- **File**: `streamrag/v2/operations.py:117-121`
- **Severity**: Medium
- **Description**: `RenameNode.apply()` sets `node.properties["renamed_from"] = self.old_name` on line 117. The `inverse()` method returns a `RenameNode` that swaps `old_name` and `new_name`. When the inverse is applied, it sets `node.properties["renamed_from"]` to the "new" old_name (which is the original new_name). After an undo, the node retains a `renamed_from` property pointing to the wrong name instead of having the property removed or restored to its prior state.
- **Impact**: After undoing a rename (e.g., via `OperationBatch.rollback`), the node has an incorrect `renamed_from` property. This corrupts rename conflict detection in `VersionedGraph.detect_conflicts`, which checks `existing.properties.get("renamed_from")`, and can trigger false rename conflicts on subsequent operations.
- **Fix**: Either (a) capture the previous `renamed_from` value in `apply()` and restore it in `inverse()`, or (b) have the inverse remove the `renamed_from` property entirely.

### Bug 6: IncrementalShadowAST does not adjust cached region line numbers after insertions/deletions
- **File**: `streamrag/v2/shadow_ast.py:196-213`
- **Severity**: High
- **Description**: When `update()` is called with `changed_lines`, it keeps cached regions that don't overlap with the changed range (line 199). However, if lines were inserted or deleted (changing the total line count), all cached regions AFTER the change point will have stale `start_line` and `end_line` values. The code makes no attempt to shift line numbers for regions below the edit.
- **Impact**: After an insertion or deletion, the cached regions below the change point have incorrect line numbers. This causes entities in those regions to report wrong source positions, and subsequent incremental updates will use wrong ranges to determine overlap, leading to compounding errors.
- **Fix**: Calculate the line delta (new total lines minus old total lines, or from the changed_lines range vs actual change), then shift `start_line` and `end_line` of all cached regions after `affected_end` by that delta.

### Bug 7: SemanticPath.fqn produces double separator when scope_chain is empty
- **File**: `streamrag/v2/semantic_path.py:29-30`
- **Severity**: Low
- **Description**: When `scope_chain` is empty, `scope` is `""` (line 29), and the FQN becomes `"file.py::::function::foo"` with four consecutive colons between `file_path` and `entity_type` (line 30). This creates inconsistent FQN strings compared to when `scope_chain` is non-empty (e.g., `"file.py::MyClass::function::foo"`).
- **Impact**: Any code that parses or compares FQN strings (e.g., for cache keys, equality checks, or deduplication) may fail due to the inconsistent separator pattern. The `unique_id` (a hash) is unaffected, but string-based FQN usage is unreliable.
- **Fix**: Conditionally include the scope segment: `parts = [self.file_path] + list(self.scope_chain) + [self.entity_type, self.name]; return "::".join(parts)`.

### Bug 8: Completed AI sessions hold graph snapshots in memory until next start_session call
- **File**: `streamrag/v2/versioned_graph.py:257,278-292`
- **Severity**: Medium
- **Description**: In `complete_session()`, the session is marked as `completed = True` (line 257) but the session object (including its `snapshot` -- a full deep copy of the `LiquidGraph`) remains in `_sessions`. The snapshot is only freed when `_cleanup_stale()` runs, which is only triggered by the next call to `start_session()` (line 234). If no new sessions are started, completed sessions and their snapshots remain in memory indefinitely.
- **Impact**: Each snapshot is a deep copy of the entire graph. In a long-running process with large graphs, completed sessions accumulate memory proportional to the graph size times the number of completed sessions, creating a memory leak.
- **Fix**: In `complete_session()`, after marking the session as completed, clear the snapshot: `session.snapshot = None` or delete the session from `_sessions` immediately.

### Bug 9: AISessionManager is not thread-safe despite wrapping a thread-safe VersionedGraph
- **File**: `streamrag/v2/versioned_graph.py:213-293`
- **Severity**: Medium
- **Description**: `VersionedGraph` protects its state with `threading.Lock`, but `AISessionManager` has no synchronization. The `_sessions` dict, `_next_id` counter, and the `_cleanup_stale` method are all accessed without locks. If `start_session()` and `complete_session()` are called concurrently from different threads (which is likely given that the underlying `VersionedGraph` is explicitly thread-safe), data races can corrupt the sessions dict or produce duplicate session IDs.
- **Impact**: Concurrent session operations can cause lost sessions, duplicate session IDs, or dictionary mutation during iteration in `_cleanup_stale`.
- **Fix**: Add a `threading.Lock` to `AISessionManager` and acquire it in `start_session`, `complete_session`, `get_session`, and `_cleanup_stale`.

## 5. Test Suite Issues (tests that may mask bugs)

### Issue 1: Java type_refs tests use fabricated syntax instead of real Java, masking a regex gap
- **File**: `tests/test_java_extractor.py:372`
- **Severity**: Critical
- **Description**: `test_extract_type_refs` uses `<UserRequest req, <AppConfig cfg` as the method signature. This is not valid Java syntax. Real Java would be `handle(UserRequest req, AppConfig cfg)`. The `<` characters were inserted to force-match the `_TYPE_REF_PATTERN` regex `(?::\s*|<\s*|,\s*)([A-Z][A-Za-z0-9_]*)`. With real Java syntax, the regex does not match the first parameter type because `(` is not in the pattern's lookbehind alternatives. Verified by running the regex against both inputs: real Java only matches `AppConfig` (preceded by `, `), not `UserRequest` (preceded by `(`). The assertion `assert "UserRequest" in type_refs or "AppConfig" in type_refs` further weakens the check by using `or` instead of `and`.
- **Impact**: Masks a real production bug: the Java extractor's type_ref regex fails to capture the first parameter type in method signatures like `handle(UserRequest req, ...)` because `(` is not a recognized prefix in the pattern. This means the first parameter type is silently dropped from the graph for every Java method.
- **Fix**: (1) Change the type_ref regex to also match types preceded by `(` -- e.g., `(?::\s*|<\s*|,\s*|\(\s*)([A-Z][A-Za-z0-9_]*)`. (2) Rewrite the test to use valid Java syntax: `public void handle(UserRequest req, AppConfig cfg)`. (3) Change the assertion to `assert "UserRequest" in type_refs and "AppConfig" in type_refs`.

### Issue 2: Java type_refs builtin exclusion test also uses fabricated syntax
- **File**: `tests/test_java_extractor.py:391`
- **Severity**: Medium
- **Description**: `test_type_refs_exclude_java_builtins` uses `<String input, <Integer count` in the method signature. Same fabricated syntax issue as Issue 1. With real Java syntax `convert(String input, Integer count)`, the first type `String` would not even be matched by the regex (preceded by `(`), so the test would pass vacuously for the wrong reason.
- **Impact**: The test appears to verify that builtins are filtered, but with real Java syntax, the first type simply would not be extracted at all, which is a different (worse) failure mode that the test cannot detect.
- **Fix**: Fix the regex as described in Issue 1, then rewrite this test with valid Java syntax.

### Issue 3: Tautological assertion in test_hot_eviction
- **File**: `tests/v2/test_hierarchical_graph.py:55`
- **Severity**: Medium
- **Description**: `test_hot_eviction` opens 3 files with `max_hot_files=2`, then asserts `len(hot_files) <= 3`. Since all 3 files are marked as open, eviction cannot remove any of them (eviction only removes non-open files). The assertion `<= 3` always passes regardless of implementation behavior. The comment even acknowledges "all are marked open so eviction can't happen", making this test a documented no-op that verifies nothing about the eviction mechanism.
- **Impact**: If the eviction logic were completely broken (e.g., evicting open files, or not evicting at all when it should), this test would still pass. It provides false confidence that the eviction path is tested.
- **Fix**: Restructure the test to actually trigger eviction: open 3 files, close 1, then open another file to exceed the limit. Assert that the closed file was evicted to WARM zone and that the HOT count equals `max_hot_files`. The existing `test_hot_eviction_with_close` partially covers this but only checks the demoted file, not the count.

### Issue 4: Tautological assertion in test_propagate_async_queue
- **File**: `tests/v2/test_bounded_propagator.py:80`
- **Severity**: Medium
- **Description**: `test_propagate_async_queue` asserts `bp.async_queue_size >= 0` which is always true (a list length is never negative). The subsequent assertion is wrapped in `if result.total_affected > 1:` making it conditional. If `total_affected` happens to be 0 or 1, no meaningful assertion executes.
- **Impact**: The test could pass even if the async queueing mechanism is completely broken. The tautological assertion provides zero value.
- **Fix**: Remove the `>= 0` assertion. Assert concrete expected values: with `max_sync_updates=1` and the chain graph having affected files, assert `result.total_affected > 0` unconditionally and verify that some items were queued asynchronously.

### Issue 5: Conditional assertion in test_process_async_queue makes test a silent pass
- **File**: `tests/v2/test_bounded_propagator.py:91`
- **Severity**: Medium
- **Description**: `test_process_async_queue` guards its real assertion with `if bp.async_queue_size > 0:`. If `propagate()` fails to populate the async queue (e.g., due to a regression in the BFS or priority logic), the test passes silently without verifying anything. With `max_sync_updates=0`, the propagation should queue all affected files asynchronously, so the guard should not be needed.
- **Impact**: If the async queuing path in `propagate()` regresses, this test will still pass green, masking the bug.
- **Fix**: Remove the `if` guard and assert directly: `assert bp.async_queue_size > 0` before calling `process_async_queue`.

### Issue 6: Bounded propagator chain graph has misleading comment (edge direction inverted from documentation)
- **File**: `tests/v2/test_bounded_propagator.py:9,18-19`
- **Severity**: Low
- **Description**: The docstring says "Create a chain: a.py -> b.py -> c.py -> d.py" and the inline comment says "a calls b, b calls c, c calls d". But the actual edge creation `GraphEdge(source_id=f"n{i+1}", target_id=f"n{i}", ...)` creates edges in the reverse direction: b->a, c->b, d->c (meaning b calls a, c calls b, d calls c). The propagator uses `get_incoming_edges` to find affected files, so functionally the test works: when a.py changes, it finds b.py via the incoming edge b->a. However, the misleading comment could cause future test modifications to break by changing edge direction to match the documentation.
- **Impact**: A developer trusting the comment might change the edge direction to match, breaking the test logic. The mismatch between documentation and code makes the test harder to reason about correctly.
- **Fix**: Update the comment to accurately reflect the edge direction: "b calls a, c calls b, d calls c" or change the docstring to "d.py -> c.py -> b.py -> a.py (d depends on c, c on b, b on a)".

### Issue 7: C extractor local include test only tests regex in isolation, not the full pipeline
- **File**: `tests/test_c_extractor.py:138-150`
- **Severity**: Medium
- **Description**: `test_local_include_pattern_and_parse` explicitly notes in its docstring that the full `extract()` pipeline blanks quoted strings (including `#include "file.h"` paths), so local includes are NOT extracted end-to-end. The test works around this by testing the regex pattern and `_parse_import_match` method in isolation against raw (un-stripped) input. This means there are NO tests verifying that `#include "file.h"` actually produces import entities through the real `extract()` method.
- **Impact**: The C extractor has a known bug where local `#include "file.h"` directives are blanked by the comment/string-stripping phase, preventing them from being extracted. This bug is documented in the test docstring but has no corresponding regression test that would fail when the bug is eventually fixed (or if it regresses). The test gives a false sense of coverage for local includes.
- **Fix**: Add a separate end-to-end test that calls `ext.extract()` with `#include "file.h"` and marks it `xfail` to document the known limitation: `@pytest.mark.xfail(reason="local includes blanked by string stripping")`.

### Issue 8: Integration test for C imports uses overly loose assertion that cannot distinguish local from system includes
- **File**: `tests/test_multilang_integration.py:297-298`
- **Severity**: Medium
- **Description**: `test_c_function_and_struct` feeds code with both `#include <stdio.h>` and `#include "myheader.h"`, then asserts `len(import_names) > 0`. This passes even if only the system include is extracted (which it is, since angle brackets survive string stripping). The test's comment says '#include "myheader.h" should produce an import node' but the assertion does not specifically verify this.
- **Impact**: The test provides false confidence that local includes work in the integration pipeline. Since the C extractor's string-stripping phase blanks the quoted path in `#include "..."`, the local include is silently dropped, but the test passes because the system include `<stdio.h>` satisfies the `> 0` check.
- **Fix**: Change the assertion to specifically check for the local include: `assert "myheader.h" in import_names` (which would currently fail, exposing the known bug). Or separate the test into two: one for system includes (should pass) and one for local includes (should be marked `xfail`).

### Issue 9: test_daemon.py modifies sys.path and os.environ at module level without cleanup
- **File**: `tests/test_daemon.py:14-21`
- **Severity**: Medium
- **Description**: At module import time (not in a fixture or setUp), `test_daemon.py` inserts paths into `sys.path` on lines 17-19 and sets `os.environ["CLAUDE_PLUGIN_ROOT"]` on line 21. These side effects persist for the entire test session and affect all subsequently-imported modules and tests. There is no cleanup or teardown to restore the original values.
- **Impact**: These global mutations can mask import resolution bugs. If a module only imports correctly because of the polluted `sys.path`, the real import path is never tested. It can also cause test order dependencies: tests running after this module silently benefit from the modified path. Conversely, if import order changes, tests could break unpredictably.
- **Fix**: Move the `sys.path` and `os.environ` modifications into a session-scoped fixture with proper teardown that restores the original values. Use `monkeypatch` or save/restore the original state.

### Issue 10: test_react_ast_extractor.py entire file silently skipped when tree-sitter unavailable
- **File**: `tests/test_react_ast_extractor.py:11`
- **Severity**: Medium
- **Description**: The entire test file uses `pytestmark = pytest.mark.skipif(not ts_available, reason="tree-sitter not installed")`. In CI or environments without tree-sitter, ALL 20+ tests in this file are silently skipped, including the registry integration tests in Group 6 which do not depend on tree-sitter at all. The "868 tests pass" count includes these skipped tests, giving false confidence about coverage.
- **Impact**: If tree-sitter becomes unavailable in a CI environment (e.g., dependency update, build environment change), all parity tests are silently skipped. Bugs in the AST extractor could ship undetected. The skip count is not prominently reported, so developers may not notice the coverage drop.
- **Fix**: At minimum, separate tree-sitter-dependent tests from tree-sitter-independent tests (like the registry tests). Use `pytest.importorskip` per-test where possible. Add a CI check that fails if the skip count exceeds a threshold.

### Issue 11: Registry integration tests duplicated across test_react_extractor.py and test_react_ast_extractor.py
- **File**: `tests/test_react_extractor.py:275-304` and `tests/test_react_ast_extractor.py:278-307`
- **Severity**: Low
- **Description**: Both `test_react_extractor.py` and `test_react_ast_extractor.py` contain identical registry integration tests (Test Group 6: `test_tsx_uses_react_extractor`, `test_jsx_uses_react_extractor`, `test_ts_still_uses_typescript_extractor`, `test_js_still_uses_javascript_extractor`). These tests verify registry behavior, not extractor behavior. They call `create_default_registry()` which returns the same result regardless of which extractor file the test lives in. When tree-sitter is unavailable, the copies in `test_react_ast_extractor.py` are unnecessarily skipped.
- **Impact**: Redundant test execution when tree-sitter IS available. Missing coverage when it is NOT available (the registry tests are skipped even though they would pass). Maintenance burden of keeping two identical copies in sync.
- **Fix**: Move registry integration tests to a single dedicated location (e.g., `test_react_registry_fallback.py` which already tests registry behavior) and remove the duplicates.

### Issue 12: test_debouncer.py test_structural_char_is_token has dead code branch and unused variable
- **File**: `tests/v2/test_debouncer.py:29-39`
- **Severity**: Low
- **Description**: The test iterates over `"()[]{}=,;"` but includes a branch `if char == ":"` on line 34 which can never execute because `:` is not in the iteration string. Additionally, `d` (the AdaptiveDebouncer created on line 30) is never used -- only `d2` is used inside the loop. The dead branch gives the false appearance that colon is being tested within this test.
- **Impact**: A developer reading this test might believe colon behavior is verified here and skip writing additional colon tests. The dead code misleads about what the test actually covers.
- **Fix**: Remove the dead `if char == ":"` branch and the unused `d` variable. Either add `:` to the iteration string or add a comment noting that colon is tested separately in `test_colon_outside_string_is_statement`.

### Issue 13: test_daemon.py TestDaemonClient.test_cleanup_stale uses bare open() without context manager
- **File**: `tests/test_daemon.py:342-343`
- **Severity**: Low
- **Description**: `test_cleanup_stale` creates files with `open(pid_path, "w").close()` and `open(sock_path, "w").close()`. While `.close()` is called immediately on the method chain, if `.close()` raises an exception (unlikely but possible), the file object could leak. This is also flagged by linters as a pattern that should use context managers.
- **Impact**: Minor. On CPython with reference counting this is not a practical issue, but it represents poor practice.
- **Fix**: Use context managers: `with open(pid_path, "w"): pass`.

### Issue 14: _extract_imports parameter names are misleading in regex_base.py
- **File**: `streamrag/languages/regex_base.py:240-241`
- **Severity**: Low
- **Description**: The `_extract_imports` method declares parameters named `stripped` and `stripped_lines`, but it is called on line 228 with the original (non-stripped) `source` and `lines`. The comment on line 227 correctly explains "use original source so string literals are intact", but the parameter names contradict this. No test catches this because the behavior is correct (imports should be extracted from original source, not stripped source).
- **Impact**: A future developer reading the method signature would assume stripped source is expected and might "fix" the caller to pass the stripped version, which would break import extraction for patterns that match inside strings (e.g., `#include "file.h"`). While not a test bug per se, the misleading names in the implementation could lead to test changes that introduce real bugs.
- **Fix**: Rename the parameters to `source` and `source_lines` to match the actual data being passed.

### Issue 15: test_context_stabilizer.py test_context_stabilizer_within_window relies on wall-clock timing
- **File**: `tests/v2/test_context_stabilizer.py:64-74`
- **Severity**: Low
- **Description**: `test_context_stabilizer_within_window` creates a ContextStabilizer with a 10000ms stability window and calls `get_context` twice in immediate succession, asserting the second call is "within window." This relies on `time.monotonic()` returning two values less than 10000ms apart. While this will virtually always hold, the test uses wall-clock time rather than controlled timestamps (unlike the AdaptiveContextStabilizer tests which use explicit timestamps).
- **Impact**: Extremely unlikely to be flaky, but inconsistent with the testing approach used for AdaptiveContextStabilizer. If the ContextStabilizer is refactored to accept injectable time sources, these tests would need updating.
- **Fix**: Mock `time.monotonic` for deterministic timing control, consistent with the approach used in AdaptiveContextStabilizer tests.

## 1. Core Modules (graph, models, extractor, classify, bridge, daemon, storage, agent)

### Bug 1: Non-atomic state file writes risk data corruption on crash
- **File**: `streamrag/storage/memory.py:190-191`
- **Severity**: High
- **Description**: `save_project_state` writes directly to the target state file via `json.dump`. If the daemon process is killed (SIGKILL, OOM, power loss) during the write, the state file will be left in a partially-written, corrupt state. On next load, `load_project_state` catches the `JSONDecodeError` and deletes the corrupt file, causing complete loss of the persisted graph state. The same issue exists in `save_state` at line 139-140.
- **Impact**: A daemon crash during periodic save (which runs every 60 seconds via `_periodic_save_loop`) or shutdown save can permanently destroy the accumulated code graph for a project, forcing a full re-index. The larger the graph, the longer the write takes, and the wider the corruption window.
- **Fix**: Write to a temporary file in the same directory, then atomically rename it to the target path:
  ```python
  import tempfile
  fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(state_file), suffix=".tmp")
  try:
      with os.fdopen(fd, "w") as f:
          json.dump(data, f)
      os.replace(tmp_path, state_file)  # atomic on POSIX
  except:
      os.unlink(tmp_path)
      raise
  ```

### Bug 2: `handle_shutdown` via socket stops event loop, preventing cleanup
- **File**: `streamrag/daemon.py:290`
- **Severity**: High
- **Description**: `handle_shutdown` calls `loop.call_soon(loop.stop)` to stop the event loop. This prevents the `finally` block at line 866 (`await self._cleanup(sock_path, pid_path)`) from completing, because `_cleanup` is an async coroutine that requires the event loop to be running to await task cancellation. As a result, when shutdown is triggered via the socket protocol (as opposed to SIGTERM/SIGINT signals), the Unix socket file and PID file are not removed, and background tasks (periodic save, propagation, debounce flush) are not properly cancelled.
- **Impact**: After a socket-based shutdown (`{"cmd": "shutdown"}`), stale socket and PID files remain on disk. Background tasks may still have pending work (e.g., dirty debounce buffers not flushed). The signal-based shutdown path (`_shutdown` at line 868) correctly calls `self._server.close()` without stopping the loop, allowing `serve_forever()` to exit and `_cleanup` to run. The socket-based path bypasses this clean flow.
- **Fix**: Replace `loop.call_soon(loop.stop)` with `self._server.close()`, matching the signal handler approach:
  ```python
  def handle_shutdown(self, _req: dict) -> dict:
      self._save_if_dirty()
      if self._server:
          self._server.close()
      return {"ok": True}
  ```

### Bug 3: `self`/`cls` resolution in nested functions uses wrong enclosing class
- **File**: `streamrag/extractor.py:479`
- **Severity**: Medium
- **Description**: `_extract_calls` resolves `self.method()` and `cls.method()` calls by using `enclosing_class = self._current_scope[-1]`, which takes the last element of the scope stack. The scope stack can contain both class names and function names. For a nested function inside a method (e.g., `class Foo` -> `def method` -> `def helper`), when `helper` is visited, `self._current_scope = ["Foo", "method"]`, so `enclosing_class = "method"`. Any `self.bar()` call inside `helper` is then resolved as `"method.bar"` instead of the correct `"Foo.bar"`. Specifically: `_visit_function` calls `_extract_calls(node)` at line 147 before pushing onto the scope (line 158), so when processing `helper`, the scope contains `["Foo", "method"]` and the last element is `"method"`.
- **Impact**: Nested functions (closures, decorators, callbacks) that reference `self` or `cls` produce incorrect call targets in the graph. This creates phantom edges to non-existent methods (e.g., `method.bar`) and misses real edges (to `Foo.bar`), degrading call graph accuracy for any class that uses nested functions.
- **Fix**: Maintain a separate `_enclosing_class` attribute that is only updated when entering a `ClassDef`:
  ```python
  # In __init__:
  self._enclosing_class: Optional[str] = None

  # In visit_ClassDef, before generic_visit:
  old_class = self._enclosing_class
  self._enclosing_class = node.name
  # ... generic_visit ...
  self._enclosing_class = old_class

  # In _extract_calls:
  enclosing_class = self._enclosing_class
  ```

### Bug 4: `_extract_calls` double-counts calls from nested function bodies
- **File**: `streamrag/extractor.py:147,481`
- **Severity**: Medium
- **Description**: `_extract_calls(node)` uses `ast.walk(node)` which recursively walks the entire AST subtree of the function, including nested `FunctionDef`/`AsyncFunctionDef`/`ClassDef` nodes. When processing an outer function `method` that contains a nested function `helper`, `_extract_calls` on `method`'s AST node captures ALL calls from `helper`'s body as calls made by `method`. Later, when `helper` is visited separately by `_visit_function`, those same calls are extracted again as calls made by `helper`. This means every call inside a nested function appears in both the parent function's and the nested function's call lists.
- **Impact**: The graph has extraneous call edges from outer functions to targets that are only called by nested inner functions. This inflates caller counts, pollutes dead code analysis (entities appear to have more callers than they actually do), and makes impact analysis over-broad. While `_edge_exists` in `bridge.py` prevents duplicate edges in the graph itself, the `calls` list in the node properties is inflated, and the outer function is incorrectly linked to all calls within nested functions.
- **Fix**: Replace `ast.walk(node)` with a shallow walk that skips nested function/class bodies:
  ```python
  def _walk_excluding_nested(node):
      """Walk AST nodes but skip bodies of nested functions/classes."""
      from collections import deque
      queue = deque([node])
      while queue:
          current = queue.popleft()
          yield current
          for child in ast.iter_child_nodes(current):
              if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                  continue  # skip nested definitions
              queue.append(child)
  ```

### Bug 5: `classify_explore_prompt` loses entity name casing in fallback path
- **File**: `streamrag/classify.py:52-58`
- **Severity**: Medium
- **Description**: When `smart_query.parse_query` is unavailable (ImportError at line 12-13) or does not match, the fallback `EXPLORE_PATTERNS` regex matching is performed against `text_lower = text.lower()` (line 52). The captured group at line 58 (`m.group(1)`) returns the lowercased entity name. For case-sensitive entity names like `MyClass` or `DeltaGraphBridge`, the lowercased name `myclass` or `deltagraphbridge` will fail to match any node in the graph during subsequent lookup because node name comparisons are case-sensitive.
- **Impact**: When `smart_query` is not importable, all relationship queries through the EXPLORE_PATTERNS fallback path fail to find entities with mixed-case names, silently returning empty results. This affects all Explore prompts and grep-redirected queries when the `smart_query` module is missing.
- **Fix**: After matching on `text_lower`, re-match on the original `text` to preserve the original casing (similar to how `smart_query.parse_query` handles it at `smart_query.py:87-89`):
  ```python
  text_lower = text.lower()
  for pattern, command in EXPLORE_PATTERNS:
      m = re.search(pattern, text_lower)
      if m:
          m_orig = re.search(pattern, text, re.IGNORECASE)
          args: List[str] = []
          if m_orig and m_orig.lastindex and m_orig.lastindex >= 1:
              args = [_clean_arg(m_orig.group(1))]
          elif m.lastindex and m.lastindex >= 1:
              args = [_clean_arg(m.group(1))]
          return (command, args)
  ```

### Bug 6: `_find_in_parent_classes` only checks the first matching class node
- **File**: `streamrag/bridge.py:1077-1099`
- **Severity**: Medium
- **Description**: When resolving `ChildClass.method` through inheritance, the outer loop `for node in self.graph._nodes.values()` at line 1077 finds the first class node with `node.name == class_name` and performs BFS up its inheritance chain. If the method is not found in that chain, the function immediately returns `None` at line 1099 without checking other class nodes with the same name (which could exist in different files). The iteration order depends on dict insertion order (graph build order), so it might check a class in the wrong file first.
- **Impact**: When two classes share the same name in different files and one inherits a method from a parent while the other does not, the resolution may fail if the wrong class is examined first. This causes missing call edges for inherited method calls.
- **Fix**: Do not return inside the outer for-loop after the first class fails. Collect all class nodes matching the name and try BFS on each:
  ```python
  class_nodes = [n for n in self.graph._nodes.values()
                 if n.type == "class" and n.name == class_name]
  for class_node in class_nodes:
      # BFS up inheritance chain from class_node...
      result = self._bfs_inherit(class_node, method)
      if result:
          return result
  return None
  ```

### Bug 7: Debounce flush uses captured `old_content` that may be stale
- **File**: `streamrag/daemon.py:343-346,755-758`
- **Severity**: Low
- **Description**: When a TOKEN-tier change is buffered at lines 343-346, the `old_content` is captured from `bridge._file_contents` at that moment. If the graph is later re-initialized for the same file (e.g., via `_maybe_auto_init` processing it during another request), `bridge._file_contents` is updated but the debounce buffer still holds the stale `old_content`. When `_debounce_flush_loop` flushes the buffer at lines 755-758, it uses `buf["old_content"]` which no longer matches `bridge._file_contents`. The resulting delta computation may include changes that were already applied.
- **Impact**: In rare timing conditions, the delta computation during debounce flush could produce incorrect added/removed entities, leading to inconsistent graph state. The impact is mitigated by three factors: (1) STATEMENT and SEMANTIC changes clear the buffer at line 353, (2) TOKEN changes are single-character edits unlikely to cause major entity changes, and (3) `add_node` is idempotent for nodes, and `_edge_exists` prevents duplicate edges.
- **Fix**: In `_debounce_flush_loop`, re-read `old_content` from `bridge._file_contents` at flush time:
  ```python
  bridge = self._ensure_bridge()
  old_content = bridge._file_contents.get(fp, buf["old_content"])
  change = CodeChange(file_path=fp, old_content=old_content, new_content=buf["new_content"])
  ```

### Bug 8: `_extract_type_context` walks entire function subtree including nested definitions
- **File**: `streamrag/extractor.py:455`
- **Severity**: Low
- **Description**: `_extract_type_context` uses `ast.walk(node)` at line 455 to collect variable-to-type mappings from constructor assignments (`x = SomeClass()`) and annotated assignments (`x: SomeClass = ...`). This walks the entire function subtree including nested function/class bodies. As a result, local variables defined inside nested functions leak into the outer function's type context, potentially causing incorrect type-qualified call resolution in `_extract_calls`.
- **Impact**: If a nested function has `y = SomeOtherClass()` and the outer function has `y.method()`, the outer function's call would be resolved using the nested function's type context for `y`, producing `SomeOtherClass.method` instead of leaving it unresolved. In practice, this is uncommon because nested functions rarely define variables with the same names as the enclosing function's variables.
- **Fix**: Use the same shallow-walk approach as suggested for Bug 4, skipping nested function/class bodies when collecting type context.

## 3. Native Parser System (protocol, bridge, wrapper, manager)

### Bug 1: `shutdown_executor` permanently destroys the module-level thread pool with no recovery path
- **File**: `streamrag/parsers/wrapper.py:20,31-33`
- **Severity**: High
- **Description**: The module-level `_executor = ThreadPoolExecutor(max_workers=2)` is created once at import time (line 20). `shutdown_executor()` calls `_executor.shutdown(wait=False)` (line 33), which permanently marks the executor as shut down. After this, any call to `_run_async()` will raise `RuntimeError: cannot schedule new futures after shutdown`. The `stop_all()` method in the manager calls `shutdown_executor()` during daemon teardown (manager.py:179). If daemons are later restarted (e.g., via `ensure_running()`), all native parsing calls will fail because the executor is dead. There is no code to recreate the executor.
- **Impact**: After any call to `stop_all()`, all `NativeExtractor.extract()` calls will immediately fall back to the regex extractor for the rest of the process lifetime, silently degrading parsing quality. Additionally, `ensure_running()` itself uses `_run_async()` (manager.py:163) to ping the daemon, so daemon health checks also break -- `_run_async` raises `RuntimeError` which is caught by `ensure_running`'s broad `except Exception`, causing it to conclude the daemon is unhealthy and attempt a restart loop that can never be verified.
- **Fix**: Replace the module-level singleton with a function that lazily creates or recreates the executor. For example, store the executor in a mutable container and check `_executor._shutdown` before submitting, creating a new `ThreadPoolExecutor` if the old one was shut down. Alternatively, do not call `shutdown_executor()` in `stop_all()` -- only shut it down at true process exit (e.g., via `atexit`).

### Bug 2: `start()` does not detect early daemon crash during socket wait loop
- **File**: `streamrag/parsers/manager.py:95-98`
- **Severity**: High
- **Description**: After launching the daemon subprocess, `start()` polls for the socket file to appear in a loop of 100 iterations with 0.1s sleep (10 seconds total). The loop only checks `os.path.exists(sock)` (line 96) but never checks `proc.poll()` to see if the process has already exited. If the daemon crashes immediately on startup (e.g., missing shared library, invalid JAR, segfault during initialization), the code waits the full 10 seconds before timing out and attempting to kill an already-dead process.
- **Impact**: Daemon startup failures take 10 seconds to detect instead of being caught almost immediately. This adds significant latency to the first parse request when a daemon binary is broken or missing a dependency. In a development workflow, this 10-second hang occurs for every language whose daemon fails to start.
- **Fix**: Add `proc.poll() is not None` as an early-exit check inside the loop:
  ```python
  for _ in range(100):
      if os.path.exists(sock):
          return True
      if proc.poll() is not None:
          logger.warning("Daemon %s exited early with code %d", language, proc.returncode)
          break
      time.sleep(0.1)
  ```

### Bug 3: `_run_async` leaks background threads and coroutines on timeout
- **File**: `streamrag/parsers/wrapper.py:23-28`
- **Severity**: Medium
- **Description**: `_run_async` submits `asyncio.run(coro)` to the thread pool executor and waits for the result with `future.result(timeout=timeout)` (line 28). If the outer timeout fires (raising `concurrent.futures.TimeoutError`), the background thread continues running `asyncio.run(coro)` until the coroutine completes or the inner bridge timeout fires. The `future` object is abandoned but the thread remains occupied in the pool. With `max_workers=2`, two timed-out calls will exhaust the entire thread pool, causing all subsequent `_run_async` calls to also time out while waiting for a free worker thread, even if the daemon is healthy.
- **Impact**: A transient network delay or daemon slowdown that causes two concurrent timeouts can permanently block all native parsing for the rest of the process lifetime. Every subsequent `extract()` call will time out at the `future.result()` level and fall back to regex, even after the daemon recovers. The only recovery is restarting the process.
- **Fix**: Cancel the future when the timeout fires: call `future.cancel()` in a try/except around `future.result()`. While this will not interrupt an already-running thread, it prevents queued futures from starting. For a more robust fix, increase `max_workers` to a higher value (e.g., 4), or use `asyncio.wait_for` with cancellation inside the submitted coroutine so the inner event loop respects the timeout and releases the thread promptly.

### Bug 4: `unframe_message` silently discards trailing bytes after the declared frame
- **File**: `streamrag/parsers/protocol.py:30-37`
- **Severity**: Medium
- **Description**: `unframe_message(data)` reads the 4-byte length prefix, validates that `data` contains at least `4 + length` bytes, and returns `data[4:4+length]`. If `data` contains additional bytes beyond `4 + length` (e.g., a second concatenated frame, garbage from a protocol mismatch, or leftover data from a previous response), those trailing bytes are silently discarded with no warning or error.
- **Impact**: Protocol bugs on the daemon side (e.g., sending extra data, incorrect length prefix, or two responses concatenated) would be masked by this function. The caller receives what appears to be a valid response while data corruption or protocol desynchronization goes undetected. This makes debugging daemon protocol issues significantly harder. Note: `unframe_message` is currently only used in tests (the bridge reads exact bytes via `readexactly` and never calls `unframe_message`), but because it is the canonical API for frame parsing exported from the protocol module, any future code that uses it for non-streaming reads will inherit this silent data loss behavior.
- **Fix**: Add a strict validation check after extracting the payload:
  ```python
  if len(data) > 4 + length:
      raise ValueError(f"Frame has {len(data) - 4 - length} trailing bytes")
  ```

### Bug 5: `stop()` graceful shutdown swallows all exceptions including non-communication errors
- **File**: `streamrag/parsers/manager.py:129-133`
- **Severity**: Medium
- **Description**: The `stop()` method wraps the graceful shutdown call `_run_async(bridge.shutdown())` in a bare `except Exception` (line 132). This catches and silently discards every possible exception type, including: `RuntimeError` from a dead executor (see Bug 1), unexpected `TypeError` from code bugs, and other non-communication errors. The only diagnostic is a debug-level log message "Graceful shutdown failed for {language}" with no exception details.
- **Impact**: When Bug 1 is triggered, every `stop()` call silently fails its graceful shutdown attempt and falls through to `SIGTERM`. This means daemons never get a chance to clean up gracefully (flush buffers, release resources, etc.) after the first `stop_all()` call. The broad exception handling also masks programming errors in the shutdown path, making them invisible during development.
- **Fix**: Narrow the except clause to catch only expected communication and runtime exceptions: `except (OSError, ConnectionError, asyncio.TimeoutError, RuntimeError) as exc:`. Log the exception type and message at debug level to aid diagnosis.

### Bug 6: `ensure_running` calls `stop()` then `start()` non-atomically, risking race with concurrent callers
- **File**: `streamrag/parsers/manager.py:151-169`
- **Severity**: Medium
- **Description**: `ensure_running()` has no synchronization. The `_processes` dict and the stop/start operations are not protected by any lock. If two threads call `ensure_running("typescript")` simultaneously and both find a stale socket, both will call `stop("typescript")` (which deletes the socket and PID files and pops from `_processes`) and then both call `start("typescript")`. The second `start()` will launch a second daemon process while the first is still initializing. The first daemon creates the socket, the second `start()`'s `os.unlink(sock)` at line 71 deletes it, and the first daemon's socket is gone. The second daemon creates a new socket, but `_processes["typescript"]` only references the second process -- the first process becomes an orphan.
- **Impact**: Orphaned daemon processes consume system resources (memory, CPU, file descriptors) and may hold open socket files that conflict with future daemon starts. In a long-running session, repeated concurrent `ensure_running` calls could accumulate orphaned processes.
- **Fix**: Add a `threading.Lock` per language (or a single manager-level lock) to serialize `ensure_running`, `stop`, and `start` calls for the same language.

### Bug 7: PID file is written but never read, leaving orphaned daemons undetectable after manager restart
- **File**: `streamrag/parsers/manager.py:91-92,151-169,181-186`
- **Severity**: Medium
- **Description**: `start()` writes the daemon PID to `{language}.pid` on lines 91-92, but no code in the codebase ever reads this PID file. `is_running()` only checks the in-memory `_processes` dict (line 183). `ensure_running()` only checks the socket file (line 160) and pings the daemon. If the manager process crashes and restarts, the new manager instance has an empty `_processes` dict. A stale socket file might still exist from the old daemon. If the old daemon is dead and the socket is stale, `ensure_running` calls `stop()`, which pops from `_processes` (empty, no-op for process termination) and deletes the socket/PID files. The old daemon's PID from the PID file is never read, so if the old process is still alive but unresponsive to pings, it is never sent a signal and becomes an orphan.
- **Impact**: After a manager process crash and restart, orphaned daemon processes from the previous session are never cleaned up via their PID files. The entire PID file infrastructure is write-only dead code. Orphaned daemons waste system resources until they are manually killed or the system reboots.
- **Fix**: In `stop()` or `ensure_running()`, when a stale socket is found but no process reference exists in `_processes`, read the PID file and attempt `os.kill(pid, signal.SIGTERM)` before unlinking:
  ```python
  pid_file = self.pid_path(language)
  if os.path.exists(pid_file):
      try:
          with open(pid_file) as f:
              old_pid = int(f.read().strip())
          os.kill(old_pid, signal.SIGTERM)
      except (ValueError, ProcessLookupError, PermissionError):
          pass
  ```

## 6. Cross-Cutting Issues (multi-module bugs)

### Bug 1: Module-level ThreadPoolExecutor permanently destroyed after shutdown, breaking all native parsing
- **Files**: `streamrag/parsers/wrapper.py:20,31-33`, `streamrag/parsers/manager.py:171-179`, `streamrag/daemon.py:871,894`
- **Severity**: Critical
- **Description**: The `_executor` in `wrapper.py` is a module-level singleton `ThreadPoolExecutor(max_workers=2)` created at import time (line 20). `shutdown_executor()` (line 31-33) calls `_executor.shutdown(wait=False)`, which permanently marks it as shut down. `ParserDaemonManager.stop_all()` (manager.py:177-179) calls `shutdown_executor()`. In `daemon.py`, `_shutdown()` at line 871 calls `self._daemon_manager.stop_all()`, and then `_cleanup()` at line 894 calls it *again*. After the first `stop_all()`, the executor is dead. Any subsequent call to `_run_async()` -- including `ensure_running()`'s ping check (manager.py:163) and `NativeExtractor.extract()` (wrapper.py:76) -- raises `RuntimeError: cannot schedule new futures after shutdown`. There is no code anywhere in the codebase to recreate the executor.
- **Impact**: After any daemon shutdown/restart cycle, ALL native parser functionality is permanently broken for the rest of the process lifetime. Every `NativeExtractor.extract()` call silently falls back to regex extractors, degrading parse quality. The `ensure_running()` health checks also fail, creating a loop where daemons are restarted but can never be verified as healthy. The double `stop_all()` call in daemon.py makes this happen on every clean shutdown.
- **Fix**: Replace the module-level singleton with a lazily-created executor that can be recreated after shutdown:
  ```python
  _executor: Optional[ThreadPoolExecutor] = None
  _executor_lock = threading.Lock()

  def _get_executor() -> ThreadPoolExecutor:
      global _executor
      with _executor_lock:
          if _executor is None or _executor._shutdown:
              _executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="native-parser")
          return _executor
  ```

### Bug 2: Daemon creates DeltaGraphBridge without passing its registry, causing duplicate registry creation
- **Files**: `streamrag/daemon.py:79,100`, `streamrag/bridge.py:88-92`
- **Severity**: Medium
- **Description**: In `daemon.py` line 79, the daemon creates `self.registry = create_default_registry()`. At line 100, it creates `bridge = DeltaGraphBridge()` without passing the registry. When `bridge._extractor_registry` is first accessed (bridge.py:88-92), the lazy property creates a *second* registry via `create_default_registry()`. This second registry instantiates a completely independent set of `NativeExtractor` wrappers pointing to the same sockets but with separate `NativeParserBridge` instances. Meanwhile, the daemon's own `self.registry` at line 79 is never used for parsing -- it is only used to report `supported_languages` in status responses.
- **Impact**: Two independent registry instances exist with separate extractor objects, doubling memory usage for extractor state. More importantly, the daemon's `self.registry` reports capabilities that may differ from what the bridge actually uses (e.g., if one registry's native bridge connects successfully but the other's doesn't). Any future code that tries to configure extractors via the daemon's registry will have no effect on actual parsing.
- **Fix**: Pass the daemon's registry to the bridge:
  ```python
  bridge = DeltaGraphBridge(registry=self.registry)
  ```
  And update `DeltaGraphBridge.__init__` to accept an optional `registry` parameter that pre-populates `_extractor_registry`.

### Bug 3: _file_contents cache eviction breaks semantic gate for evicted files
- **Files**: `streamrag/bridge.py:16,139-155,231-238,429-436,493`
- **Severity**: High
- **Description**: `DeltaGraphBridge` caps `_file_contents` at `MAX_FILE_CONTENTS = 500` entries (line 16). When the cache exceeds this limit, `_manage_cache()` (lines 231-238, 429-436) evicts the oldest entries. However, `_tracked_files` (set of files with entities in the graph) is not updated during eviction. When an evicted file is next changed, `is_semantic_change()` (lines 139-155) calls `_file_contents.get(file_path)` which returns `None`, causing the method to return `True` (line 147: "Not tracking this file yet, consider it semantic"). This means every change to an evicted file triggers a full re-parse regardless of whether the change was semantic, bypassing the optimization that skips whitespace-only or comment-only changes. Additionally, `_re_parse_file()` at line 493 reads from `self._file_contents[fp]` for evicted files, which raises `KeyError`.
- **Impact**: For projects with more than 500 tracked files, the semantic gate optimization is defeated for the least-recently-used files. Every keystroke in those files triggers full entity extraction instead of being filtered. The `KeyError` in `_re_parse_file` causes edge resolution failures when re-parsing dependencies of changed files.
- **Fix**: Either (a) increase or remove the cap, since file contents are needed for correctness not just performance, or (b) evict from both `_file_contents` and `_tracked_files` together, and handle the `KeyError` in `_re_parse_file` by re-reading the file from disk.

### Bug 4: _op_log grows without bound, consuming unbounded memory
- **Files**: `streamrag/bridge.py:65,259,298,356,357,378,443-449`
- **Severity**: Medium
- **Description**: `_op_log` (line 65) is a list that accumulates `GraphOp` objects from every graph mutation: `update_graph` appends at lines 259, 298; `handle_change` appends at lines 356, 357, 378; `_manage_cache` appends at lines 443-449. The `drain_ops()` method (lines 100-107) creates an `OperationBatch` from entries after `_op_log_mark` and advances the mark, but the entries before the mark are never removed. Additionally, `drain_ops()` is only called if v2 modules are used. If v2 is not active, `_op_log` grows indefinitely for the entire daemon lifetime.
- **Impact**: In a long-running daemon session with frequent file changes, `_op_log` accumulates one or more `GraphOp` objects per change. Each `GraphOp` contains a string operation name and a `GraphNode` or `GraphEdge` object. Over hours of active editing, this can consume significant memory. Even when `drain_ops()` is called, old entries are retained because the list is never trimmed -- only the mark advances.
- **Fix**: In `drain_ops()`, after creating the batch, trim the list: `self._op_log = self._op_log[self._op_log_mark:]` and reset `self._op_log_mark = 0`. If v2 is not used, either disable `_op_log` accumulation or periodically clear it.

### Bug 5: BoundedPropagator stores stale graph reference after bridge graph is replaced
- **Files**: `streamrag/v2/bounded_propagator.py:62-67,109,121`, `streamrag/daemon.py:116-117`, `streamrag/bridge.py:46`
- **Severity**: High
- **Description**: In `daemon.py` lines 116-117, the daemon creates `BoundedPropagator(graph=bridge.graph)`, storing a direct reference to the bridge's `LiquidGraph` instance. If the bridge's graph is ever replaced (e.g., via deserialization in `load_project_state` which creates `DeltaGraphBridge(graph=graph)` with a new graph object, or via `_reset_graph()`), the propagator still holds the old graph reference. In `bounded_propagator.py` line 121, `self.graph.get_incoming_edges(node.id)` uses this stale reference even when a different graph is passed via the `graph` parameter (as noted in Section 4 Bug 1, line 121 uses `self.graph` instead of local `g`).
- **Impact**: After graph deserialization or reset, the propagator queries an outdated graph for incoming edges, producing incorrect impact analysis. Changed files may not propagate to their actual dependents, causing stale graph state in dependent files.
- **Fix**: (a) Fix the `self.graph` vs `g` bug on line 121 as noted in Section 4 Bug 1. (b) Store a reference to the bridge rather than the graph, and access `bridge.graph` dynamically, or have the daemon update the propagator's graph reference after any graph replacement.

### Bug 6: Double stop_all() during daemon shutdown
- **Files**: `streamrag/daemon.py:871,894`, `streamrag/parsers/manager.py:171-179`, `streamrag/parsers/wrapper.py:31-33`
- **Severity**: Medium
- **Description**: The daemon's `_shutdown()` method (line 871) calls `self._daemon_manager.stop_all()`, which stops all daemons and calls `shutdown_executor()`. Then `_cleanup()` (line 894) calls `self._daemon_manager.stop_all()` again. The second call iterates an already-emptied `_processes` dict (stop_all pops each language in `stop()`), so the daemon-stop portion is a no-op. However, `stop_all()` unconditionally calls `shutdown_executor()` again, calling `shutdown()` on an already-shut-down executor. While Python's `ThreadPoolExecutor.shutdown()` is idempotent and does not raise, the pattern indicates a design issue and the double call to `stop()` for each language means the graceful shutdown path runs twice.
- **Impact**: The second `stop_all()` is wasteful but not catastrophic on its own. However, combined with Bug 1 (executor permanently destroyed), the double call ensures that even if Bug 1 were partially fixed (e.g., by making the executor recreatable between the two calls), the second `stop_all()` would immediately destroy it again.
- **Fix**: Remove the duplicate `stop_all()` call. Either call it only in `_shutdown()` or only in `_cleanup()`, not both:
  ```python
  async def _cleanup(self, sock_path, pid_path):
      # Don't call stop_all() again -- already called in _shutdown()
      for path in (sock_path, pid_path):
          ...
  ```

### Bug 7: Deserialized bridge loses registry and has empty _file_contents despite having _tracked_files
- **Files**: `streamrag/storage/memory.py:91,93-95`, `streamrag/bridge.py:45-78,88-92,139-155`
- **Severity**: Medium
- **Description**: In `memory.py` line 91, `load_project_state()` creates `bridge = DeltaGraphBridge(graph=graph)` without passing a registry. Lines 93-95 restore `_tracked_files` from the saved state but leave `_file_contents` as an empty dict. After deserialization: (1) The bridge has no registry, so `_extractor_registry` will lazily create a new one on first access -- this is fine but creates a third registry instance if the daemon already has one (see Bug 2). (2) `_tracked_files` contains files that were previously indexed, but `_file_contents` is empty. When any tracked file changes, `is_semantic_change()` returns `True` because `_file_contents.get(file_path)` returns `None` (line 147), treating the change as "new file" even though entities exist in the graph. This forces a full re-parse of every tracked file on first edit after load.
- **Impact**: After deserializing state, the first edit to any previously-tracked file triggers a full re-parse even for whitespace-only changes. For large projects, this causes a burst of unnecessary parsing on the first editing session after restart. The `_tracked_files`/`_file_contents` inconsistency also means the semantic gate provides no filtering until the cache is repopulated through full re-parses.
- **Fix**: Either (a) also serialize and restore `_file_contents`, or (b) clear `_tracked_files` during deserialization so it is consistent with `_file_contents`, allowing files to be re-tracked naturally as they are edited.

### Bug 8: Registry extension cache uses suffix matching instead of exact extension matching
- **Files**: `streamrag/languages/registry.py:38-40`
- **Severity**: Low
- **Description**: `get_extractor()` iterates `_extension_cache` and uses `file_path.endswith(ext)` to find the right extractor (lines 38-40). Extensions include the dot (e.g., `.c`, `.h`, `.js`), so most paths are fine. However, `endswith(".c")` matches any path ending in `.c`, including hypothetical extensions like `.objc` or `.src`. Similarly, `endswith(".h")` matches `.path`. The iteration order depends on dict insertion order across all registered extractors, making behavior depend on registration sequence.
- **Impact**: Unusual file extensions whose suffixes happen to match a registered extension will be routed to the wrong extractor. Low probability in typical codebases but a latent correctness issue. This is also noted as Section 2 Bug 4 from a different perspective, but the cross-cutting impact is that it affects ALL extractors registered in the system, not just one language.
- **Fix**: Use `os.path.splitext(file_path)[1]` for exact extension matching and do a direct dict lookup:
  ```python
  def get_extractor(self, file_path: str) -> Optional[LanguageExtractor]:
      _, ext = os.path.splitext(file_path)
      if ext in self._extension_cache:
          return self._extension_cache[ext]
      for extractor in self._extractors:
          if extractor.can_handle(file_path):
              return extractor
      return None
  ```

### Bug 9: PythonExtractor.extract() drops file_path parameter
- **Files**: `streamrag/languages/python.py:28`, `streamrag/extractor.py:50-53`
- **Severity**: Low
- **Description**: `PythonExtractor.extract()` at line 28 calls `self._extractor.extract(source)`, passing only `source` and dropping the `file_path` parameter. The underlying `ASTExtractor.extract()` (extractor.py:50-53) accepts `source` and `file_path` parameters, where `file_path` is used at line 51 to set `self._file_path` for error messages and potentially for scope resolution. By dropping `file_path`, error messages in the extractor will reference the default/previous file path instead of the current one.
- **Impact**: When `ASTExtractor` encounters a parse error or logs a warning, the error message references the wrong file path (from a previous call or the default). This makes debugging extraction failures harder because the error points to the wrong file. The actual entity extraction is unaffected because `file_path` is only used for diagnostics and scoping context.
- **Fix**: Pass `file_path` through:
  ```python
  def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
      return self._extractor.extract(source, file_path=file_path)
  ```

### Bug 10: ThreadPoolExecutor with only 2 workers creates bottleneck during bulk operations
- **Files**: `streamrag/parsers/wrapper.py:20`, `streamrag/daemon.py:100-200`
- **Severity**: Medium
- **Description**: The `ThreadPoolExecutor` in `wrapper.py` is created with `max_workers=2` (line 20). Every native parser call goes through `_run_async()`, which submits to this pool. During bulk operations like initial project indexing (daemon.py handles `file_sync` which processes many files), all native parser calls are serialized through just 2 threads. Since each call involves a Unix socket round-trip (connect, send request, wait for response, close), the 2-thread limit means at most 2 files can be parsed concurrently across ALL languages, even though there are 3 independent daemon processes (TypeScript, Rust, Java) that could handle concurrent requests.
- **Impact**: Initial project indexing and bulk file sync operations are artificially throttled. A project with hundreds of files across multiple languages will be parsed at most 2 files at a time, even though the daemon architecture supports higher parallelism. Combined with Bug 3 from Section 3 (timeout-based thread exhaustion), 2 workers provides zero headroom for recovery.
- **Fix**: Increase `max_workers` to at least match the number of daemon processes (3), or better yet use a higher value (e.g., 6-8) to allow concurrent requests to the same daemon while providing headroom for slow responses.

