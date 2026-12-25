# StreamRAG Rust Implementation - Full Code Review

**Reviewed:** 2026-02-15
**Scope:** All 7 crates + root binary (~23,170 lines across 44 `.rs` files)
**Branch:** `v2` @ `61b2329`

---

## Summary

| Severity | Count |
|----------|-------|
| Critical | 7 |
| High | 20 |
| Medium | 42 |
| Low | 31 |
| **Total** | **100** |

The most impactful clusters of bugs are:
1. **Daemon is fundamentally broken** -- socket deletion from spawned handlers, lost shutdown signals, no graph persistence, hook/daemon protocol misalignment, missing most query commands (Bugs C1-C3, H12-H14, M22, M25-M26, M42-M43)
2. **C/C++ extractors produce garbage output** -- control-flow keywords extracted as functions, uppercase-only name patterns, typedef cross-type duplicates (Bugs C4-C5, H7, H10, M35)
3. **Cross-crate data corruption** -- stale cached line numbers in shadow AST, two-mutex TOCTTOU in versioned graph, module collision silent wrong resolution, Uses/Defines edges permanently lost (Bugs C6-C7, H1, H20)
4. **Regex extractors produce false positives across languages** -- METHOD_PATTERN matches indented calls, JSX/generic pattern collision, Java constructor false positives, TypeScript type_refs in object literals (Bugs M32-M34, M36)

---

## CRITICAL (7)

### C1. Daemon `Drop` deletes socket file from spawned connection handler clones
**Crate:** `streamrag-daemon` | **File:** `server.rs:79-84, 340-346`

Every accepted connection spawns a task that constructs a **new** `StreamRAGDaemon` sharing the same `socket_path`. When the handler finishes, `Drop` runs and deletes the socket file the main server is still listening on. After the first client disconnects, no further clients can connect.

```rust
// server.rs:340-346
impl Drop for StreamRAGDaemon {
    fn drop(&mut self) {
        if self.socket_path.exists() {
            let _ = std::fs::remove_file(&self.socket_path);
        }
    }
}
```

**Fix:** Don't construct a full `StreamRAGDaemon` inside spawned tasks. Pass only `bridge` and `shutdown_signal` to the handler, or gate `Drop` to only run on the "owner" instance.

---

### C2. Daemon shutdown signal can be lost -- `notify_one` fires before anyone is waiting
**Crate:** `streamrag-daemon` | **File:** `server.rs:315-318, 95-97`

`notify_one()` only wakes waiters that are *already* waiting. If the `tokio::select!` loop is busy accepting a new connection at the instant `notify_one()` fires, no one is waiting on `notified()`, and the signal is permanently lost. The server loops forever.

**Fix:** Use `notify_waiters()` or a `tokio::sync::watch` channel.

---

### C3. `is_running()` checks file existence, not actual daemon liveness
**Crate:** `streamrag-daemon` | **File:** `client.rs:83-85`

```rust
pub fn is_running(&self) -> bool {
    self.socket_path.exists()
}
```

If the daemon crashes without cleanup, the stale socket file remains. `is_running()` returns `true` but connections fail. Combined with C1 (socket deletion), `is_running()` also returns `false` after first client disconnects even while the daemon is still running.

---

### C4. C/C++ function regex matches `if`, `while`, `for`, `switch` as function declarations
**Crate:** `streamrag-extract` | **File:** `c_lang.rs:18-27`, `cpp.rs:19-32`

The C function pattern has no negative lookahead for control-flow keywords. Every `if (x) {`, `while (cond) {`, `for (;;) {`, and `switch (val) {` in C/C++ source will produce a false `Function` entity. This corrupts the graph for every C/C++ file processed.

```
(?:(?:static|inline|extern|const|unsigned|signed|void|int|...)[ \t]+)*(?P<name>[A-Za-z_]\w*)\s*\([^)]*\)\s*\{
```

**Fix:** Add a negative lookahead or post-match filter for `if|else|while|for|switch|do|return|case`.

---

### C5. C++ constructor regex false-positives on any PascalCase `Name(args) {` pattern
**Crate:** `streamrag-extract` | **File:** `cpp.rs:35-43`

```rust
r"~?(?P<name>[A-Z]\w*)\s*\([^)]*\)\s*(?::\s*[^{;]*?)?\s*\{"
```

Any PascalCase function call followed by a brace block (e.g., `MyMacro(args) { ... }`) will be extracted as a constructor entity.

---

### C6. `IncrementalShadowAST::update` does not adjust cached regions for line offset changes
**Crate:** `streamrag-v2` | **File:** `shadow_ast.rs:250-278`

When lines are inserted or deleted, cached regions after the edit point retain their old line numbers. Functions/classes after the change are referenced by stale line numbers, corrupting position data in the graph.

```rust
if end < affected_start || start > affected_end {
    // Kept with old line numbers -- STALE after insertions/deletions
    new_regions.push(region.clone());
}
```

**Fix:** Calculate `line_delta = new_total_lines - old_total_lines` and adjust `start_line`/`end_line` of all regions after `affected_end`.

---

### C7. Two-mutex TOCTTOU in `AISessionManager::start_session`
**Crate:** `streamrag-v2` | **File:** `versioned_graph.rs:418-419`

```rust
let base_version = self.vg.version();                    // acquires & releases inner lock
let snapshot = self.vg.graph.lock().unwrap().snapshot();  // acquires & releases graph lock
```

Between these two lock acquisitions, another thread can mutate the graph. The session gets a `base_version` that doesn't correspond to its `snapshot`.

**Fix:** Acquire both locks atomically (always in the same order to avoid deadlock).

---

## HIGH (20)

### H1. `module_file_collisions` is write-only -- ambiguous module names silently resolve to wrong file
**Crate:** `streamrag-core` | **File:** `bridge.rs:1502-1510`

When multiple files share a module suffix (e.g., `api/auth/service.py` and `api/billing/service.py`), the collision is recorded in `module_file_collisions` but **never consulted** during resolution. The first-indexed file permanently wins.

**Fix:** When a collision is detected, remove the ambiguous suffix from `module_file_index` so resolution falls through to longer, unambiguous suffixes.

---

### H2. `snapshot()` produces a silently inert `DeltaGraphBridge`
**Crate:** `streamrag-core` | **File:** `bridge.rs:1685-1698`

`snapshot()` sets `extractor: None`. Without an extractor, `is_semantic_change` always returns `false`, and `process_change` silently does nothing. No `set_extractor` method exists.

**Fix:** Add `pub fn set_extractor(&mut self, ext: Box<dyn CodeExtractor>)`, or make `process_change` return an error when `extractor` is `None`.

---

### H3. Parse failures in `is_semantic_change` leave graph in stale state
**Crate:** `streamrag-core` | **File:** `bridge.rs:132-135`

When the extractor fails to parse `new_content` while `old_content` parsed successfully, `is_semantic_change` returns `false`. Graph nodes from the old version remain stale.

---

### H4. Duplicate `Confidence` enum -- `models::Confidence` is dead code
**Crate:** `streamrag-core` | **File:** `models.rs:211-217`, `bridge.rs:18-35`

Two `Confidence` enums exist. `models::Confidence` is public but unused. `bridge::Confidence` is the one actually used. Consumers importing from `models` get a useless type.

---

### H5. Extension cache substring collision (`.c` matches `.cc`, `.ts` matches `.tsx`)
**Crate:** `streamrag-extract` | **File:** `registry.rs:33`

```rust
if file_path.contains(ext) {
```

`contains` does substring matching. A `.cc` file matches the `.c` extension, routing C++ files to the C extractor. Similarly `.tsx` matches `.ts`.

**Fix:** Use `file_path.ends_with(ext)` or proper extension parsing.

---

### H6. Template literal stripping fails on nested backticks/interpolation
**Crate:** `streamrag-extract` | **File:** `regex_base.rs:17-30`

The `strip_comments_and_strings` function uses a simple state machine that doesn't handle `${...}` interpolation inside template literals. Nested backticks or `${`...`}` sequences break the state machine.

---

### H7. C++ struct/class/enum patterns require uppercase names, missing lowercase
**Crate:** `streamrag-extract` | **File:** `cpp.rs:46-83`

Patterns like `class\s+(?P<name>[A-Z]\w*)` require names to start with `[A-Z]`. Misses `struct my_config`, `class connection_pool`, `enum error_code` -- all valid and common C++ patterns.

---

### H8. TypeScript module has duplicate `TS_BUILTINS` and `TS_COMMON_METHODS` shadowing `builtins.rs`
**Crate:** `streamrag-extract` | **File:** `typescript.rs:11-82`

The TS module defines private copies that shadow the shared ones in `builtins.rs`. JavaScript imports from `builtins.rs` correctly. Any future update to `builtins.rs` won't affect the TypeScript extractor -- guaranteed divergence over time.

---

### H9. `.h` header file ownership conflict between C and C++ extractors
**Crate:** `streamrag-extract` | **File:** `cpp.rs:150`, `c_lang.rs:99`

C++ claims `.h`, C only claims `.c`. Pure C headers are processed by C++ patterns that require uppercase names (H7), missing C-style lowercase structs entirely.

---

### H10. `extract_inherits` drops lowercase base class names
**Crate:** `streamrag-extract` | **File:** `regex_base.rs:205`

```rust
if !base.is_empty() && base.chars().next().is_some_and(|c| c.is_uppercase()) {
```

C++ inheritance like `class Foo : public my_base` silently drops `my_base` from the inherits list.

---

### H11. Rust extractor never filters calls through builtin sets
**Crate:** `streamrag-extract` | **File:** `rust_lang.rs` (entire file)

`RUST_BUILTINS` and `RUST_COMMON_METHODS` are defined in `builtins.rs` but never imported by `rust_lang.rs`. Calls to `println!()`, `.unwrap()`, `.clone()`, `.to_string()` all create spurious graph edges. All other language extractors filter through their builtin sets.

---

### H12. Daemon graph state is never saved to disk on shutdown
**Crate:** `streamrag-daemon` | **File:** `server.rs:315-318`

The shutdown handler signals stop but never calls `serialize::save()`. All graph updates accumulated during the session are silently lost. The docstring says "saves state and signals the server to stop" but the code doesn't save.

---

### H13. `pre_read_context` and `pre_user_prompt` hooks query commands the daemon doesn't implement
**Crate:** `streamrag-hooks` | **File:** `pre_read_context.rs:117`, `pre_user_prompt.rs:158`

`"get_read_context"` and `"scan_entities"` are not handled by the daemon server. Both hooks silently fall through to empty output. These hooks are effectively dead code.

---

### H14. `pre_compact` hook expects `"files"` key daemon never sends
**Crate:** `streamrag-hooks` | **File:** `pre_compact.rs:54-56`

The hook looks for `"files"`, `"entity_counts"`, and `"cross_file_deps"` in the daemon response. None are provided. The summary always shows "0 files".

---

### H15. Incomplete session ID sanitization -- empty strings produce hidden `.json` files
**Crate:** `streamrag-storage` | **File:** `paths.rs:12-17`

`sanitize_session("")` returns `""`, producing path `~/.claude/streamrag/.json` -- a hidden file with no meaningful name.

**Fix:** Add minimum length check and reject/default empty sessions.

---

### H16. Temp file in `save()` uses raw session ID, bypassing sanitization
**Crate:** `streamrag-storage` | **File:** `serialize.rs:126`

```rust
let tmp_path = dir.join(format!(".{}.tmp", session));
```

`session` is the raw string, not sanitized. If it contains `/` or `..`, the temp file writes to an unexpected location while the final rename target uses the sanitized path.

---

### H17. Multi-line decorator arguments break decorator collection
**Crate:** `streamrag-extract` | **File:** `regex_base.rs:170-190`

When a decorator has multi-line arguments (e.g., `@decorator(\n    arg\n)`), the stripped lines between the decorator and the next declaration are blank, causing `extract_decorators` to stop walking upward and miss decorators above.

---

### H18. `find_body_end` counts pre-match braces on the start line
**Crate:** `streamrag-extract` | **File:** `regex_base.rs:47-65`

The function scans from position 0 of the start line, counting `{`/`}` that appear before the regex match position. This misattributes braces from other declarations on the same line.

---

### H19. `assess_token_confidence` panics on non-ASCII tokens
**Crate:** `streamrag-v2` | **File:** `context_stabilizer.rs:129`

```rust
if token[1..].chars().any(|c| c.is_uppercase()) {
```

Byte-level slice at position 1. If the first character is multi-byte UTF-8 (emoji, accented character, CJK), this panics with "byte index 1 is not a char boundary."

**Fix:** `token.chars().skip(1).any(|c| c.is_uppercase())`

---

### H20. `Uses` and `Defines` edges permanently deleted on entity modification, never recreated
**Crate:** `streamrag-core` | **File:** `bridge.rs:388-415, 558-690, 693-833`

When an entity is modified (body change), the stale-edge removal at lines 388-415 clears all outgoing edges including `EdgeType::Uses` and `EdgeType::Defines`. However, neither `create_first_pass_edges` (lines 558-690) nor `resolve_pending_edges` (lines 693-833) ever creates `Uses` or `Defines` edges. These edge types appear in the removal filter but have no corresponding creation logic anywhere in the pipeline. Any `Uses` or `Defines` edges are permanently lost the first time their source entity is modified.

```rust
// bridge.rs lines 393-404 -- these edge types are removed:
.filter(|e| {
    matches!(
        e.edge_type,
        EdgeType::Calls
            | EdgeType::Inherits
            | EdgeType::UsesType
            | EdgeType::DecoratedBy
            | EdgeType::Imports
            | EdgeType::Uses      // removed but never recreated
            | EdgeType::Defines   // removed but never recreated
    )
})
```

**Fix:** Add `Uses` and `Defines` edge creation to `create_first_pass_edges` or `resolve_pending_edges`, or remove them from the stale-edge filter if they should be preserved.

---

## MEDIUM (42)

### M1. `process_change` extracts entities redundantly (up to 4 times)
**Crate:** `streamrag-core` | **File:** `bridge.rs:244-261`

`is_semantic_change` parses old+new. If semantic, `compute_delta` parses both again. 2-4 redundant parse operations per `process_change` call.

---

### M2. `get_node_by_name` returns non-deterministic results
**Crate:** `streamrag-core` | **File:** `graph.rs:220-224`

Uses `HashSet::iter().next()` which has no defined iteration order. Multiple nodes with the same name return arbitrary results.

---

### M3. `find_cycles` superset filter removes valid distinct cycles
**Crate:** `streamrag-core` | **File:** `graph.rs:811-830`

A cycle A->B->C->D->A is genuinely distinct from A->B->A. The filter removes the larger one as a "superset."

---

### M4. Cache eviction biased by alphabetical file path ordering
**Crate:** `streamrag-core` | **File:** `bridge.rs:1445-1454`

Files under `api/`, `auth/`, `base/` are always evicted first; files under `utils/`, `views/` are never evicted. Not LRU or random -- just deterministic bias.

---

### M5. O(N) full-graph scans in resolution methods create quadratic complexity
**Crate:** `streamrag-core` | **File:** `bridge.rs` (7+ methods)

Methods like `find_reverse_import_links`, `find_import_target`, `find_target_node`, etc. call `get_all_nodes()` returning all nodes as a `Vec`. For K entities in an N-node graph: O(K * R * N) scans per change.

---

### M6. Missing Python builtins create false cross-file edges
**Crate:** `streamrag-core` | **File:** `builtins.rs:5-27`

Missing: `bytes`, `bytearray`, `frozenset`, `SyntaxError`, `ConnectionError`, `TimeoutError`, `PermissionError`, `FileExistsError`, `ModuleNotFoundError`, `SystemExit`, `KeyboardInterrupt`, `MemoryError`, etc.

---

### M7. Import patterns run on original (unstripped) source
**Crate:** `streamrag-extract` | **File:** `regex_base.rs:252-253`

Imports inside comments or strings are falsely extracted: `// import { unused } from 'old-lib'` is detected as a real import.

---

### M8. Combined default+named JS imports silently missed
**Crate:** `streamrag-extract` | **File:** `javascript.rs:142-147`

`import React, { useState } from 'react'` does not match any of the four import patterns. This common JavaScript pattern is silently dropped.

---

### M9. Python `node_text` byte slicing can panic on non-UTF-8 boundary
**Crate:** `streamrag-extract` | **File:** `python.rs:155-163`

`&source[start..end]` with tree-sitter byte offsets. If an offset lands mid-character (unlikely but possible with parser bugs), runtime panic.

---

### M10. TypeScript arrow pattern type annotation spans multiple lines
**Crate:** `streamrag-extract` | **File:** `typescript.rs:115-120`

`[^=]+?` in the arrow function regex matches across newlines, potentially matching a different `=` further in the file and creating false function declarations.

---

### M11. Rust `span_lines` fallback misuses column as byte offset
**Crate:** `streamrag-extract` | **File:** `rust_lang.rs:38-50`

When span-locations are unavailable, uses `start.column` (a column number) as a source byte offset. All entities would get line 1. The `span-locations` feature is enabled so this rarely triggers, but the fallback is semantically wrong.

---

### M12. Rust impl scope chain uses bare type name for trait implementations
**Crate:** `streamrag-extract` | **File:** `rust_lang.rs:456-493`

`impl Display for MyStruct` methods are scoped as `MyStruct.fmt` instead of `<MyStruct as Display>.fmt`. Two trait impls for the same type with methods of the same name collide.

---

### M13. Duplicate declaration entities when multiple regex patterns match same code
**Crate:** `streamrag-extract` | **File:** `regex_base.rs:278-353`

No deduplication step. A C++ constructor can match both `CTOR_PATTERN` and `FUNC_PATTERN`, producing two entities for the same code region.

---

### M14. `partial_cmp` unwrap on NaN in `cleanup_stale`
**Crate:** `streamrag-v2` | **File:** `versioned_graph.rs:519`

```rust
.min_by(|a, b| a.created_at.partial_cmp(&b.created_at).unwrap())
```

If `created_at` is `NaN`, this panics. **Fix:** Use `.unwrap_or(std::cmp::Ordering::Equal)`.

---

### M15. Rename reference detection uses substring matching on JSON serialization
**Crate:** `streamrag-v2` | **File:** `versioned_graph.rs:269-270`

`calls_val.to_string().contains(old_name)` matches substrings (e.g., `old_func` inside `my_old_func_helper`).

**Fix:** Parse the calls array and do exact element matching.

---

### M16. String tracking in debouncer doesn't handle escape characters
**Crate:** `streamrag-v2` | **File:** `debouncer.rs:141-147`

Escaped quotes (`\"`) toggle `in_string` prematurely, cascading into incorrect bracket depth tracking and tier classification.

---

### M17. Binary search on broken code has O(n log n) parse attempts
**Crate:** `streamrag-v2` | **File:** `shadow_ast.rs:142-199`

For fully invalid Rust code, `binary_search_regions` recursion bottoms out at individual lines, calling `syn::parse_file` for every chunk. Can be slow for large files.

---

### M18. `UpdateNode::inverse` sets `Null` instead of removing non-existent keys
**Crate:** `streamrag-v2` | **File:** `operations.rs:181-201`

After undo, nodes have `"key" => null` instead of the key being absent. Semantic difference from original state -- data corruption on undo.

---

### M19. `SetNodeProperty::inverse` has the same Null-instead-of-remove issue
**Crate:** `streamrag-v2` | **File:** `operations.rs:563-574`

Same as M18 for `SetNodeProperty`.

---

### M20. `PendingPropagation::PartialEq` compares only priority; `Ord` violated by NaN
**Crate:** `streamrag-v2` | **File:** `bounded_propagator.rs:63-83`

Two items with same `f64` priority but different file paths are considered "equal". NaN values violate the `Ord` contract.

**Fix:** Use `f64::total_cmp` (stable since Rust 1.62).

---

### M21. Wall-clock skew across priority computations in propagate loop
**Crate:** `streamrag-v2` | **File:** `bounded_propagator.rs:160-184, 281`

Each affected file calls `monotonic_secs()` independently during the loop. Files near the 300-second "recent edit" threshold get inconsistent priority boosts.

**Fix:** Capture `now` once at the start of `propagate`.

---

### M22. CLI sends full NL query string as daemon command; always fails
**Crate:** root | **File:** `main.rs:137-138`

`client.query("callers of foo", vec![])` won't match the daemon's exact command dispatch (`"callers"`, `"callees"`, etc.). The daemon path is dead code.

---

### M23. DOT generator does not filter files when target is specified (only edges)
**Crate:** `streamrag-query` | **File:** `visualize.rs:146-153`

Compare with Mermaid generator which correctly updates both `files` and `file_edges`. DOT discards filtered `files` with `_f`.

---

### M24. Unnecessary `.clone()` in `save()` doubles memory during serialization
**Crate:** `streamrag-storage` | **File:** `serialize.rs:115-116`

`nodes` and `edges` are already owned `Vec`s, then `.clone()`-ed into `GraphSnapshot`. Doubles memory for large graphs.

---

### M25. `on_file_change` hook uses potentially relative `abs_file_path`
**Crate:** `streamrag-hooks` | **File:** `on_file_change.rs:77-96`

Variable named `abs_file_path` is just `file_path.to_string()` -- may actually be relative. `project_path` is computed but never used to construct the absolute path.

---

### M26. `pre_explore_redirect` hook expects `"output"` key daemon never provides
**Crate:** `streamrag-hooks` | **File:** `pre_explore_redirect.rs:169-179`

Even when the daemon processes a query successfully, the hook falls through to "suggest command" because the expected `"output"` field is absent from daemon responses.

---

### M27. `cmd_ask` can potentially recurse infinitely via `execute`
**Crate:** `streamrag-query` | **File:** `commands.rs:628-636`

`cmd_ask` -> `classify_query` -> `execute` -> `cmd_ask`. Currently `classify_query` never returns `Ask`, but the code structure allows it. No recursion guard.

---

### M28. `find_reverse_import_links` matches by name alone, creating spurious cross-file import edges
**Crate:** `streamrag-core` | **File:** `bridge.rs:472-488`

When a new definition is added, `find_reverse_import_links` scans all import nodes and links any import with a matching `name` to the new definition. It does not verify that the import's module metadata corresponds to the file where the definition lives. If two files each define a function named `process`, an import node `from module_a import process` would be incorrectly linked to the definition in `module_b` if `module_b`'s definition was added last.

```rust
for node in self.graph.get_all_nodes() {
    if node.node_type == EntityType::Import
        && node.name == entity_name           // Name match only -- no module check
        && node.file_path != file_path
        && !self.edge_exists(&node.id, target_id, EdgeType::Imports) {
            links.push((node.id.clone(), target_id.to_string()));
        }
}
```

**Fix:** Also check the import node's `imports` property to verify the module resolves to the file containing the new definition.

---

### M29. `is_nested_in_override` does not scope parent-name lookup to same file
**Crate:** `streamrag-core` | **File:** `graph.rs:568-587`

`is_nested_in_override` extracts a parent name from a dotted entity name (e.g., `"Foo.bar.inner"` yields `"Foo.bar"`) and looks it up in the global `nodes_by_name` index. If an unrelated node with the same parent name in a different file has incoming edges, the function returns `true`, incorrectly marking the nested function as "not dead." This produces false negatives in dead code detection.

```rust
if let Some(parent_ids) = self.nodes_by_name.get(parent_name) {
    for pid in parent_ids {
        if let Some(parent) = self.nodes.get(pid) {
            // No check: parent.file_path == node.file_path
            if self.has_incoming_edges(pid) {
                return true;  // Cross-file name collision causes false negative
            }
        }
    }
}
```

---

### M30. Renamed entity skips first-pass edge creation, outgoing edges temporarily missing
**Crate:** `streamrag-core` | **File:** `bridge.rs:345-378`

When a rename is detected, the code removes the old node, creates a new node, and re-creates incoming edges. However, it never calls `create_first_pass_edges` for the renamed entity. Outgoing edges (calls, inherits, type_refs) are only created later in `resolve_pending_edges` (line 457). Between rename processing and the second pass, any code querying the graph will see the renamed node without its outgoing edges, potentially causing incorrect edge resolution for subsequently processed entities.

---

### M31. Rust `collect_calls` silently skips `Expr::Macro` invocations, missing calls inside macro arguments
**Crate:** `streamrag-extract` | **File:** `rust_lang.rs:57-189`

The `collect_calls` function has an exhaustive match on `syn::Expr` variants but the catch-all `_ => {}` silently skips `Expr::Macro`. Macro invocations like `assert_eq!(process(), expected())` or `vec![compute()]` contain expressions with nested function calls that are completely ignored. Neither `process` nor `expected` will be extracted as calls. This is distinct from H11 (missing builtin filtering) -- this is about losing real function calls hidden inside macro arguments.

```rust
// rust_lang.rs:187
_ => {}  // Silently drops Expr::Macro and others
```

---

### M32. TypeScript `JSX_PATTERN` identical to `GENERIC_REF_PATTERN` -- generic type params false-positive as JSX components
**Crate:** `streamrag-extract` | **File:** `typescript.rs:188-196`

Both `GENERIC_REF_PATTERN` and `JSX_PATTERN` compile to `<\s*([A-Z][A-Za-z0-9_]*)`. This means `extract_jsx_components` extracts generic type parameters as JSX components. In `function transform<UserData>(input: UserData)`, `UserData` appears in both `type_refs` AND `calls` (JSX components are added to calls). Generic type parameters are not JSX component usages.

```rust
static GENERIC_REF_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"<\s*([A-Z][A-Za-z0-9_]*)").unwrap()  // identical
});
static JSX_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"<\s*([A-Z][A-Za-z0-9_]*)").unwrap()  // identical
});
```

**Fix:** Add JSX-specific context to the JSX pattern (e.g., require `/>` or `>` after the name, or exclude function signature contexts).

---

### M33. `METHOD_PATTERN` matches any indented function call, not just class methods
**Crate:** `streamrag-extract` | **File:** `typescript.rs:152-159`, `javascript.js:34-38`

The `METHOD_PATTERN` regex requires the line to start with whitespace (`^\s+`) but all optional modifiers (`public`, `static`, `async`, etc.) are optional. A plain indented identifier followed by `(` matches: `someFunction(arg1, arg2);` produces a false `Function` entity. This creates spurious function entities for every indented function call in TypeScript and JavaScript files.

```rust
static METHOD_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(concat!(
        r"(?m)^\s+(?:public\s+|private\s+|protected\s+)?",
        r"(?:static\s+)?(?:readonly\s+)?(?:async\s+)?(?:get\s+|set\s+)?",
        r"(?P<name>[A-Za-z_$]\w*)\s*(?:<[^>]*>)?\s*\(",
    ))
    .unwrap()
});
```

**Fix:** Require at least one modifier keyword to be present, or require the name to be followed by `) {` (not just `(`).

---

### M34. Java `CONSTRUCTOR_PATTERN` false-positives on any PascalCase identifier followed by parens and brace
**Crate:** `streamrag-extract` | **File:** `java.rs:104-114`

All modifier keywords are optional, so any PascalCase identifier followed by `(args) {` matches. Anonymous inner class instantiation like `new ArrayList(10) {`, builder patterns like `SomeType.Builder(args) {`, and similar constructs produce false constructor entities.

---

### M35. C/C++ `TYPEDEF_PATTERN` creates cross-type duplicate entities
**Crate:** `streamrag-extract` | **File:** `c_lang.rs:45-47`, `cpp.rs:96-98`

`typedef struct Node { ... } Node;` matches both `STRUCT_PATTERN` (creating a `Class` entity) and `TYPEDEF_PATTERN` (creating a `Variable` entity). This is a cross-type duplicate: the same construct is emitted as both a Class AND a Variable. Distinct from M13 (same-type duplicates from overlapping patterns).

```rust
static TYPEDEF_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"typedef\s+.*?\s+(?P<name>[A-Za-z_]\w*)\s*;").unwrap()
});
```

---

### M36. TypeScript `TYPE_REF_PATTERN` matches colons in all contexts, false-positive type refs from object literals and ternaries
**Crate:** `streamrag-extract` | **File:** `typescript.rs:184-186`

The pattern `:\s*([A-Z][A-Za-z0-9_]*)` matches any colon followed by a PascalCase identifier, including object literal values (`{ key: SomeValue }`), ternary expressions (`condition ? value : FallbackValue`), and switch case labels. These are value references incorrectly classified as type references.

---

### M37. ShadowAST binary search never triggered for non-Rust files
**Crate:** `streamrag-v2` | **File:** `shadow_ast.rs:334-347`

`try_parse_source` for non-Rust files always returns `Some(entities)` because regex-based extractors never "fail" -- they just return fewer results. The ShadowAST `parse` method's initial call always succeeds, so the binary search fallback (the core value proposition of ShadowAST) is never triggered for Python, JavaScript, or other non-Rust files. Broken source code is reported as a single VALID region with confidence 1.0.

```rust
} else {
    let registry = create_default_registry();
    if let Some(extractor) = registry.get_extractor(file_path) {
        let entities = extractor.extract(source, file_path);
        Some(entities)    // ALWAYS Some -- binary search never fires
    } else {
        None
    }
}
```

---

### M38. `detect_conflicts` produces duplicate Rename conflicts
**Crate:** `streamrag-v2` | **File:** `versioned_graph.rs:207-286`

The method has two nested loops: the first (lines 207-259) generates a Rename conflict when a proposed change targets a node that has a `renamed_from` property. The second loop (lines 262-286) iterates over ALL recent operations looking for rename references in the proposed operation's `calls` property. If a proposed operation targets the same node that was renamed, both loops generate a Rename conflict for the same issue, producing duplicates.

---

### M39. `AddEdge::apply` always returns `true` without validating node existence
**Crate:** `streamrag-v2` | **File:** `operations.rs:410-412`

The `AddEdge::apply` method unconditionally returns `true` without checking whether the source and target nodes exist. `LiquidGraph::add_edge` does not validate node existence either. This creates dangling edges that reference non-existent nodes and defeats batch rollback safety (which relies on `apply` returning `false` for failures).

```rust
impl GraphOp for AddEdge {
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool {
        graph.add_edge(self.edge.clone());
        true  // Always true, even with dangling references
    }
}
```

---

### M40. `OperationBatch::rollback` silently ignores inverse-operation failures
**Crate:** `streamrag-v2` | **File:** `operations.rs:610-618`

The rollback method applies inverse operations in reverse order but silently ignores failures (`let _ = inv.apply(graph);`). If an inverse operation fails mid-rollback, the graph is left in a partially-rolled-back state with no indication to the caller.

```rust
fn rollback(&mut self, graph: &mut LiquidGraph) {
    for &i in self.applied.iter().rev() {
        let mut inv = self.operations[i].inverse();
        let _ = inv.apply(graph);  // Silently ignores failures
    }
    self.applied.clear();
}
```

---

### M41. `cmd_visualize` ignores `viz_type` and `depth` -- Entity and Inheritance visualizations unreachable
**Crate:** `streamrag-query` | **File:** `commands.rs:656-681`

The `VisualizeArgs` struct carries `viz_type` (File, Entity, Inheritance) and `depth`, but `cmd_visualize` always calls `generate_mermaid` or `generate_dot` (file-level functions). Functions like `generate_entity_mermaid`, `generate_entity_dot`, `generate_inheritance_mermaid`, and `generate_inheritance_dot` exist in `visualize.rs` but are dead code from the query pathway. A user requesting entity or inheritance visualization always gets a file-level diagram.

---

### M42. `ARROW_PATTERN` can false-match variable assignments where RHS contains `=>` in nested context
**Crate:** `streamrag-extract` | **File:** `typescript.ts:115-120`, `javascript.js:26-31`

The arrow pattern `(?::\s*[^=]+?)?\s*=\s*(?:async\s+)?(?:\([^)]*\)|...)\s*(?::\s*[^=]*?)?\s*=>` can match across unrelated `=` signs. For `const x: Record<string, string> = createFn((a) =>`, the pattern matches `x` as an arrow function name because `[^=]+?` (non-greedy) stops at the first `=`. This creates false function entities from variable assignments whose RHS happens to contain arrow functions.

---

## LOW (31)

### L1. `positions_overlap` has redundant early return
**Crate:** `streamrag-core` | **File:** `bridge.rs:69-73`

The `if e1.line_start == e2.line_start { return true; }` check is subsumed by the general range overlap formula.

### L2. `propagating` field is declared with `#[allow(dead_code)]`, never read or modified
**Crate:** `streamrag-core` | **File:** `bridge.rs:91`

### L3. `path_similarity` does not handle Windows backslash paths
**Crate:** `streamrag-core` | **File:** `bridge.rs:54-66`

Splits on `'/'` only.

### L4. `classify.rs` `build_command_str` uses hardcoded `${CLAUDE_PLUGIN_ROOT}` literal
**Crate:** `streamrag-core` | **File:** `classify.rs:125-136`

Relies on shell variable expansion. Won't work with `std::process::Command`.

### L5. Python `_is_async` parameter is unused
**Crate:** `streamrag-extract` | **File:** `python.rs:305`

### L6. `extract_inherits` compiles regex on every call
**Crate:** `streamrag-extract` | **File:** `regex_base.rs:197`

`Regex::new(r"<[^>]*>")` called per class declaration. Should be `Lazy<Regex>`.

### L7. Dead code: `children_by_kind` with `#[allow(dead_code)]`
**Crate:** `streamrag-extract` | **File:** `python.rs:180-190`

### L8. Fragile `contains('"')` check for C/C++ include type detection
**Crate:** `streamrag-extract` | **File:** `c_lang.rs:115`, `cpp.rs:165`

### L9. New `Parser` created on every `extract` call
**Crate:** `streamrag-extract` | **File:** `python.rs:1458-1462`

Could be stored in the struct with interior mutability.

### L10. Confidence scores computed but discarded (dead code)
**Crate:** `streamrag-v2` | **File:** `shadow_ast.rs:375-381, 480-486`

Per-entity confidence heuristics computed but prefixed with `_` and never stored.

### L11. `promote_to_zone` does not create `FileState`, causing zone/state inconsistency
**Crate:** `streamrag-v2` | **File:** `hierarchical_graph.rs:235-257`

File appears in zone set but has no `FileState` entry. `get_zone` returns `Cold` while `hot_files` contains the path.

### L12. `max_warm_files` configuration defined but never enforced
**Crate:** `streamrag-v2` | **File:** `hierarchical_graph.rs:33`

Config field exists with default of 50, but no code checks or enforces this limit.

### L13. FQN for top-level entities produces double `::` separator
**Crate:** `streamrag-v2` | **File:** `semantic_path.rs:55-68`

Produces `src/main.rs::::function::main` instead of `src/main.rs::function::main`.

### L14. Division by zero when `fast_threshold == slow_threshold`
**Crate:** `streamrag-v2` | **File:** `context_stabilizer.rs:282-283`

### L15. Socket path length not checked against OS limit (104 bytes macOS, 108 Linux)
**Crate:** `streamrag-storage` | **File:** `paths.rs:25-27`

### L16. `resolve_file_path` uses `HashSet` with non-deterministic iteration
**Crate:** `streamrag-query` | **File:** `commands.rs:116-128`

Multiple matching files return an arbitrary result that varies between runs.

### L17. Mermaid/DOT output not escaped for special characters in names
**Crate:** `streamrag-query` | **File:** `visualize.rs:131, 160, 214, 279`

`"` in names breaks DOT syntax. `]` breaks Mermaid syntax.

### L18. Daemon "deps" command routed through entity-level logic, broken for file-level deps
**Crate:** `streamrag-daemon` | **File:** `server.rs:229-268`

The daemon's `Query` handler groups `"callers" | "callees" | "deps"` into the same branch. "deps" is a file-level operation (see `commands.rs::cmd_deps`), but the daemon treats the file path argument as an entity name, looks it up via `get_node_by_name`, and returns "entity not found".

### L19. Daemon `Query` handler missing most commands the query crate supports
**Crate:** `streamrag-daemon` | **File:** `server.rs:218-295`

The daemon only supports: `stats`, `callers`, `callees`, `deps`, `dead_code`, `cycles`. It returns "unknown command" for: `rdeps`, `entity`, `file`, `impact`, `search`, `path`, `exports`, `visualize`, `summary`. Related to H13 but broader -- the daemon lacks 10 of 16 commands.

### L20. `monotonic_secs` uses `SystemTime` which is not monotonic
**Crate:** `streamrag-v2` | **File:** `bounded_propagator.rs:108-113`

The function is named `monotonic_secs` but uses `SystemTime::now()`, which is subject to NTP adjustments. If the system clock jumps backward, the "recent edit" check (`monotonic_secs() - edit_time < 300.0`) computes a negative difference, permanently failing the recency check.

```rust
fn monotonic_secs() -> f64 {
    SystemTime::now()                   // NOT monotonic!
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64()
}
```

### L21. `evict_hot_if_needed` cannot evict open files, `max_hot_files` not enforced
**Crate:** `streamrag-v2` | **File:** `hierarchical_graph.rs:260-293`

When all files in the HOT zone are open, the candidates list is empty and eviction breaks out of the loop. `open_file` promotes to HOT *before* calling `evict_hot_if_needed`, so HOT can grow unboundedly while files remain open. The `max_hot_files` config is violated.

### L22. Debouncer bracket depth decremented before `determine_tier` checks it
**Crate:** `streamrag-v2` | **File:** `debouncer.rs:149-156, 195-196`

`process_keystroke` updates `bracket_depth` (line 153, decrementing on closing bracket) *before* calling `determine_tier`. Rule 2 checks `is_closing_bracket(ch) && self.bracket_depth == 0`, but the depth has already been decremented. This works correctly for balanced brackets by coincidence but misclassifies unmatched closing brackets at depth 0 (which should not trigger STATEMENT).

### L23. `find_body_end` returns EOF line when no closing brace found
**Crate:** `streamrag-extract` | **File:** `regex_base.rs:47-65`

When no matching closing brace is found (e.g., forward declarations, pure virtual declarations), `find_body_end` returns the last line of the file. The entity's `line_end` is set to the total number of lines, making it appear to span the entire rest of the file.

### L24. `QUALIFIED_CALL_PATTERN` captures at most one dot level, losing outermost receiver
**Crate:** `streamrag-extract` | **File:** `regex_base.rs:68-70`

The pattern `\b([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)\s*\(` allows at most one dot. For chained calls like `this.service.process()`, the call is captured as `service.process` -- the receiver `this` is lost.

### L25. Inconsistent command naming: "dead_code" in daemon vs "dead" in query crate
**Crate:** `streamrag-daemon` + `streamrag-query` | **File:** `server.rs:270`, `commands.rs:464`

The daemon handles `"dead_code"` but the query crate and NL classifier use `"dead"`. A client sending `"dead"` to the daemon gets "unknown command".

### L26. Unbounded `read_line` in daemon client and server -- no response/request size limit
**Crate:** `streamrag-daemon` | **File:** `client.rs:70-72`, `server.rs:125-126`

Both client and server use `BufReader::read_line` with no size limit. A malicious or buggy peer can send an arbitrarily large line to exhaust memory.

### L27. Dead code: `starts_with("..")` check after `strip_prefix` can never be true
**Crate:** `streamrag-hooks` | **File:** `on_file_change.rs:82-89`

`Path::strip_prefix` either succeeds with a relative path guaranteed not to start with `..`, or returns `Err`. The `starts_with("..")` check is unreachable dead code.

### L28. `classify_grep_pattern` ALL_CAPS filter allows 2-char all-caps names through
**Crate:** `streamrag-core` | **File:** `classify.rs:110-117`

The filter checks `name.len() > 2` for ALL_CAPS skip, but the short-name filter checks `name.len() < 2`. This leaves 2-char ALL_CAPS names like `"IO"` unfiltered -- `IO(` would be classified as a `callers` query when it is likely a constant or type abbreviation.

### L29. `get_affected_files` ignores `changed_entity_name` parameter in Phases 2 and 3
**Crate:** `streamrag-core` | **File:** `bridge.rs:1537-1577`

Phase 1 uses `changed_entity_name` for the dependency index lookup, but Phases 2 and 3 scan ALL nodes in the changed file regardless of the parameter. The result includes files affected by ANY entity in the file, not just the named entity. The function's behavior contradicts what the parameter name suggests.

### L30. Python `visit_decorated` does not recurse into nested `decorated_definition` nodes
**Crate:** `streamrag-extract` | **File:** `python.py:284-303`

The method handles `function_definition` and `class_definition` children but does not handle a `decorated_definition` child. Stacked decorators on nested definitions within other decorated blocks could be missed. Rare in practice since Python's grammar typically wraps multiple decorators into a single node.

### L31. Java `extract_type_refs` uses fragile find-then-recapture pattern
**Crate:** `streamrag-extract` | **File:** `java.rs:204-218`

Uses `TYPE_REF_PATTERN.find_iter(text)` then calls `TYPE_REF_PATTERN.captures(m.as_str())` on each match's text. This double-matching works by coincidence for this regex but is fragile and wasteful. Should use `captures_iter` directly.

---

## Prioritized Fix Order

### Tier 1: Fix immediately (daemon is non-functional)
1. **C1** -- Drop-based socket deletion kills live server after first client
2. **C2** -- Shutdown signal can be lost, leaving daemon running forever
3. **H12** -- No graph persistence on shutdown (all session work lost)
4. **H13-H14, M22, M26, L19, L25** -- Hook/daemon protocol misalignment + missing commands + naming inconsistency

### Tier 2: Fix before using with C/C++ codebases
5. **C4-C5** -- Control-flow keywords extracted as functions
6. **H5** -- Extension cache substring collision routes files to wrong extractor
7. **H7, H10** -- C++ patterns reject lowercase names; `extract_inherits` drops lowercase bases
8. **M35** -- C/C++ typedef cross-type duplicates (Class + Variable for same construct)

### Tier 3: Fix for correctness (data corruption)
9. **H20** -- `Uses`/`Defines` edges permanently lost on entity modification
10. **C6** -- Shadow AST stale line numbers after edits
11. **C7** -- Two-mutex TOCTTOU in versioned graph
12. **H1** -- Module collision silent wrong resolution
13. **H19** -- Non-ASCII token panic in context stabilizer
14. **H11** -- Rust extractor no builtin filtering
15. **M28** -- Import edge resolution by name only (spurious cross-file edges)
16. **M39** -- `AddEdge::apply` allows dangling edges (no node validation)

### Tier 4: Extractor false-positive reduction
17. **M32** -- JSX/generic pattern collision (TypeScript false JSX components)
18. **M33** -- METHOD_PATTERN matches indented function calls (TS/JS false entities)
19. **M34** -- Java constructor PascalCase false-positives
20. **M36** -- TypeScript type_refs from object literals and ternaries
21. **M31** -- Rust calls inside macro arguments lost
22. **M37** -- ShadowAST binary search disabled for non-Rust files

### Tier 5: Performance and quality
23. **M1, M5** -- Redundant extractions and O(N) graph scans
24. **M7** -- Import patterns on unstripped source (false edges from comments)
25. **H8** -- TypeScript duplicate builtin sets (maintenance bomb)
26. **H6** -- Template literal stripping broken on interpolation
27. **M41** -- Visualize command ignores viz_type/depth (Entity/Inheritance dead code)
