# Prompt: Fix All 100 Rust Bugs with Parallel Subagents

Copy-paste this entire prompt into a new Claude Code session.

---

## Objective

Fix all 100 bugs documented in `/Users/krrish/StreamRAG/RUST_CODE_REVIEW.md` across the Rust implementation at `/Users/krrish/StreamRAG/rust/`. The bugs span 7 crates + root binary (~23K LOC, 45 `.rs` files).

## Instructions

1. **Read `/Users/krrish/StreamRAG/RUST_CODE_REVIEW.md`** fully to understand all 100 bugs (7 Critical, 20 High, 42 Medium, 31 Low).

2. **Launch 7 parallel subagents** (one per crate), each fixing bugs in their assigned crate. Each subagent should:
   - Read the full review document to understand its assigned bugs
   - Read the relevant source files
   - Fix each bug following the fix guidance in the review
   - NOT break existing tests
   - NOT introduce new public API changes unless necessary
   - Add `// Fixed: <BUG_ID>` comments only where the fix is non-obvious

3. **Subagent assignments** (by crate → bug IDs):

### Agent 1: `streamrag-core` (bridge.rs, graph.rs, builtins.rs, classify.rs, models.rs)
**Bugs:** H1, H2, H3, H4, H20, M1, M2, M3, M4, M5, M6, M28, M29, M30, L1, L2, L3, L4, L28, L29
- H1: Make `module_file_collisions` consulted during resolution; remove ambiguous suffix from `module_file_index`
- H2: Add `pub fn set_extractor()` to `DeltaGraphBridge`, or return error from `process_change` when extractor is None
- H3: When extractor fails to parse `new_content`, return `true` (treat as semantic change) to force graph update
- H4: Remove `models::Confidence` enum (dead code), keep `bridge::Confidence`
- H20: Either add `Uses`/`Defines` edge creation to `create_first_pass_edges`/`resolve_pending_edges`, OR remove them from the stale-edge filter
- M1: Cache extraction results from `is_semantic_change` and pass them to `compute_delta`
- M2: Return deterministic result from `get_node_by_name` (sort by ID or use `BTreeSet`)
- M3: Don't remove larger cycles as "supersets" of smaller ones in `find_cycles`
- M4: Replace alphabetical eviction with random or LRU eviction in `evict_file_cache`
- M5: Add indexes (e.g., `HashMap<EntityType, HashSet<String>>`) to avoid full `get_all_nodes()` scans
- M6: Add missing Python builtins: `bytes`, `bytearray`, `frozenset`, `SyntaxError`, `ConnectionError`, `TimeoutError`, `PermissionError`, `FileExistsError`, `ModuleNotFoundError`, etc.
- M28: In `find_reverse_import_links`, check import node's `imports` property to verify module resolves to the correct file
- M29: In `is_nested_in_override`, add `parent.file_path == node.file_path` check
- M30: Call `create_first_pass_edges` for renamed entities after creating the new node
- L1: Remove redundant `if e1.line_start == e2.line_start` early return in `positions_overlap`
- L2: Remove `propagating` field and its `#[allow(dead_code)]`
- L3: Split on both `'/'` and `'\\'` in `path_similarity`
- L4: Use `std::env::var("CLAUDE_PLUGIN_ROOT")` instead of shell literal in `build_command_str`
- L28: Change `name.len() > 2` to `name.len() >= 2` in ALL_CAPS filter
- L29: Filter `get_affected_files` Phases 2/3 by `changed_entity_name`

### Agent 2: `streamrag-extract` — Regex extractors (c_lang.rs, cpp.rs, java.rs, javascript.rs, typescript.rs, regex_base.rs, registry.rs, builtins.rs, traits.rs)
**Bugs:** C4, C5, H5, H6, H7, H8, H9, H10, H17, H18, M7, M8, M10, M13, M32, M33, M34, M35, M36, M42, L6, L8, L23, L24
- C4: Add negative lookahead or post-match filter for `if|else|while|for|switch|do|return|case` in C function regex
- C5: Add class-context requirement to C++ constructor regex (e.g., only match inside class body, or require `ClassName::` prefix)
- H5: Use `file_path.ends_with(ext)` or proper extension parsing in registry instead of `contains`
- H6: Handle `${...}` interpolation in template literal stripping state machine
- H7: Change `[A-Z]\w*` to `[A-Za-z_]\w*` in C++ struct/class/enum patterns
- H8: Remove duplicate `TS_BUILTINS`/`TS_COMMON_METHODS` from `typescript.rs`, import from `builtins.rs`
- H9: Register `.h` with both C and C++ extractors, or use heuristics to detect C vs C++ headers
- H10: Remove uppercase-first requirement from `extract_inherits`
- H17: Handle multi-line decorator arguments by continuing to walk upward past blank lines between `@` and declaration
- H18: Start `find_body_end` brace counting from the regex match position, not position 0 of the start line
- M7: Run import patterns on stripped source instead of original
- M8: Add pattern for combined default+named imports: `import Default, { Named } from 'module'`
- M10: Prevent `[^=]+?` in TS arrow pattern from matching across newlines (add `(?m)` or `[^=\n]+?`)
- M13: Add deduplication step after regex extraction (by name + line range)
- M32: Make `JSX_PATTERN` more specific than `GENERIC_REF_PATTERN` (e.g., require `/>` or `>` after name, or exclude function signature contexts)
- M33: Require at least one modifier keyword in `METHOD_PATTERN`, or require `(params) {` not just `(`
- M34: Add negative lookahead for `new\s+` before Java constructor pattern
- M35: Add negative lookahead for `typedef\s+(struct|enum|union)` in `TYPEDEF_PATTERN`
- M36: Make `TYPE_REF_PATTERN` more specific (require preceding context like parameter declaration, return type, generic, etc.)
- M42: Anchor `ARROW_PATTERN` more tightly to avoid matching across `=` signs in nested contexts
- L6: Use `Lazy<Regex>` for the regex in `extract_inherits`
- L8: Use proper extension parsing instead of `contains('"')` for include type detection
- L23: When no closing brace found, set `line_end = line_start` instead of EOF
- L24: Allow multiple dot levels in `QUALIFIED_CALL_PATTERN`: `(?:\.[A-Za-z_]\w*)*` instead of `?`

### Agent 3: `streamrag-extract` — Python + Rust extractors (python.rs, rust_lang.rs)
**Bugs:** H11, M9, M11, M12, M31, L5, L7, L9, L30
- H11: Import `RUST_BUILTINS` and `RUST_COMMON_METHODS` from `builtins.rs` and filter calls through them in `rust_lang.rs`
- M9: Use `source.get(start..end)` with UTF-8 boundary check instead of direct `&source[start..end]`
- M11: Fix fallback to use line counting instead of misusing `start.column` as byte offset
- M12: Use `<Type as Trait>.method` format for trait impl scope chains
- M31: Parse `Expr::Macro` token streams in `collect_calls` to extract nested function calls
- L5: Remove unused `_is_async` parameter from Python extractor
- L7: Remove dead `children_by_kind` function and `#[allow(dead_code)]`
- L9: Store `Parser` in struct with `RefCell` or `Cell` instead of creating per `extract` call
- L30: Handle nested `decorated_definition` in `visit_decorated`

### Agent 4: `streamrag-v2` (all files in crates/streamrag-v2/src/)
**Bugs:** C6, C7, H19, M14, M15, M16, M17, M18, M19, M20, M21, M37, M38, M39, M40, L10, L11, L12, L13, L14, L20, L21, L22
- C6: Calculate `line_delta = new_total_lines - old_total_lines` and adjust `start_line`/`end_line` of all regions after `affected_end`
- C7: Acquire both locks atomically in `start_session` (always in same order)
- H19: Use `token.chars().skip(1).any(|c| c.is_uppercase())` instead of `token[1..]`
- M14: Use `.unwrap_or(std::cmp::Ordering::Equal)` on `partial_cmp`
- M15: Parse the calls JSON array and do exact element matching instead of `contains`
- M16: Track escape characters (`\"`) in debouncer string tracking
- M17: Add early termination heuristic or max recursion depth to `binary_search_regions`
- M18/M19: Store `None`/absent instead of `Null` in `UpdateNode::inverse` and `SetNodeProperty::inverse`
- M20: Use `f64::total_cmp` for `PendingPropagation` ordering; include file path in `PartialEq`
- M21: Capture `now = monotonic_secs()` once at start of `propagate`
- M37: Make `try_parse_source` return `None` for non-Rust files when extracted entities are suspiciously few relative to source size
- M38: Deduplicate conflicts in `detect_conflicts` by `(node_id, conflict_type)` before returning
- M39: Validate source/target node existence in `AddEdge::apply`; return `false` if missing
- M40: Log or propagate rollback failures instead of silently ignoring
- L10: Either use the computed confidence scores or remove the dead computation
- L11: Create `FileState` entry in `promote_to_zone`
- L12: Enforce `max_warm_files` in the warm zone management
- L13: Skip empty scope segments when building FQN to avoid double `::`
- L14: Guard against division by zero when `fast_threshold == slow_threshold`
- L20: Use `Instant` (truly monotonic) instead of `SystemTime` in `monotonic_secs`
- L21: Add a hard cap on HOT files even when all are open (evict LRU open file)
- L22: Call `determine_tier` BEFORE updating `bracket_depth`

### Agent 5: `streamrag-query` (commands.rs, smart_query.rs, visualize.rs)
**Bugs:** M22, M23, M27, M41, L16, L17, L25 (query-side)
- M22: Parse NL query through `classify_query` before sending to daemon; send structured command
- M23: Update `files` set in `generate_dot` when filtering by target (match `generate_mermaid` logic)
- M27: Add recursion guard counter to `cmd_ask`
- M41: Dispatch to `generate_entity_*` and `generate_inheritance_*` based on `args.viz_type`
- L16: Use `BTreeSet` or sort results for deterministic `resolve_file_path`
- L17: Escape special characters in names for Mermaid (`]`) and DOT (`"`)
- L25 (query side): Rename `"dead"` command result to match daemon's `"dead_code"` or vice versa

### Agent 6: `streamrag-storage` + `streamrag-daemon` (all files in both crates)
**Bugs:** C1, C2, C3, H12, H15, H16, M24, L15, L18, L19, L25 (daemon-side), L26
- C1: Don't construct full `StreamRAGDaemon` in spawned tasks; pass only `bridge` and `shutdown_signal`, or gate `Drop` to only run on owner instance (use `Arc<AtomicBool>` flag)
- C2: Use `tokio::sync::watch` channel instead of `notify_one` for shutdown
- C3: Implement actual liveness check (try connecting to socket, or use PID file with process existence check)
- H12: Call `serialize::save()` in the shutdown handler before signaling stop
- H15: Add minimum length check; reject/default empty session IDs
- H16: Use sanitized session ID for temp file path too
- M24: Remove unnecessary `.clone()` in `save()` -- compute `len()` first, then move
- L15: Check socket path length against OS limit (104 macOS, 108 Linux) and error if exceeded
- L18: Route "deps" through file-level logic (use `get_nodes_by_file` instead of `get_node_by_name`)
- L19: Delegate to `streamrag_query::commands::execute` for all query commands instead of reimplementing subset
- L25 (daemon side): Use `"dead"` instead of `"dead_code"` to match query crate
- L26: Add size limit to `read_line` (use `take()` adapter or manual limit)

### Agent 7: `streamrag-hooks` + root `main.rs`
**Bugs:** H13, H14, M25, M26, L27, L31
- H13: Either implement `get_read_context` and `scan_entities` in daemon, or have hooks use direct bridge queries when daemon is unavailable
- H14: Add `files`, `entity_counts`, `cross_file_deps` to daemon's compact response
- M25: Use `project_path` to construct absolute path: `Path::new(project_path).join(file_path)`
- M26: Add `output` key to daemon query responses
- L27: Remove dead `starts_with("..")` check in `normalize_paths`
- L31: Replace find-then-recapture with `captures_iter` in Java `extract_type_refs`

## Important Constraints

- **Do NOT change public API signatures** unless the bug fix requires it
- **Run `cargo check` in `/Users/krrish/StreamRAG/rust/`** after all fixes to ensure compilation
- **Run `cargo test` in `/Users/krrish/StreamRAG/rust/`** to verify no regressions
- Each agent should fix bugs **in the order listed** (Critical → High → Medium → Low)
- If a fix in one crate depends on a fix in another (e.g., daemon needing query crate changes), note the dependency and implement both sides
- Prefer minimal, targeted fixes over refactors
- When two bugs have the same root cause, fix them together

## Verification

After all agents complete, run:
```bash
cd /Users/krrish/StreamRAG/rust
cargo check 2>&1
cargo test 2>&1
```

Then create a single commit with message: `fix: resolve 100 bugs from full code review`
