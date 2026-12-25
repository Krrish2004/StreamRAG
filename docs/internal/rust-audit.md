# StreamRAG Rust Implementation Audit

**Date:** 2026-02-15
**Compilation:** Clean (zero errors)
**Tests:** 616/616 passing
**Clippy warnings:** 37

## Summary

| Crate | Errors | Warnings | Tests |
|-------|--------|----------|-------|
| streamrag-core | 0 | 8 | 62 |
| streamrag-extract | 0 | 20 | 156 |
| streamrag-query | 0 | 6 | 69 |
| streamrag-v2 | 0 | 3 | 222 |
| streamrag-daemon | 0 | 0 | 31 |
| streamrag-hooks | 0 | 0 | 60 |
| streamrag-storage | 0 | 0 | 16 |
| streamrag (binary) | 0 | 0 | 0 |
| **Total** | **0** | **37** | **616** |

---

## Warnings by Category

### 1. `unnecessary_map_or` (8 instances)
Use `is_some_and()` or `is_none_or()` instead of `map_or(false/true, ...)`.

- `streamrag-core/src/graph.rs:237` — `.map_or(false, |e| !e.is_empty())`
- `streamrag-core/src/bridge.rs:1348-1350` — nested boolean with map_or
- `streamrag-extract/src/regex_base.rs:204` — `.map_or(false, |c| c.is_uppercase())`
- `streamrag-extract/src/rust_lang.rs:792-797` — `.map_or(true, |s| s.ident != "macro_rules")`
- `streamrag-query/src/commands.rs:713-715` — `.map_or(false, |src| ...)`
- `streamrag-query/src/commands.rs:733-735` — `.map_or(false, |tgt| ...)`
- `streamrag-query/src/commands.rs:754-756` — `.map_or(false, |tgt| ...)`
- `streamrag-query/src/commands.rs:763-765` — `.map_or(false, |src| ...)`
- `streamrag-v2/src/shadow_ast.rs:477` — `.map_or(false, |s| s.contains(':'))`

### 2. `type_complexity` (10 instances)
Complex generic types in DECL_PATTERNS/DECL_SLICE statics. Structural pattern used consistently across all regex extractors.

- `streamrag-extract/src/javascript.rs:79,86`
- `streamrag-extract/src/cpp.rs:119,127`
- `streamrag-extract/src/c_lang.rs:68,76`
- `streamrag-extract/src/java.rs:135,151`
- `streamrag-query/src/visualize.rs:91`

### 3. `collapsible_if` (4 instances)
Nested `if` statements that can be merged with `&&`.

- `streamrag-core/src/bridge.rs:446-453`
- `streamrag-extract/src/rust_lang.rs:210-214`
- `streamrag-extract/src/python.rs:1028-1032`
- `streamrag-extract/src/python.rs:1171-1175`

### 4. `derivable_impls` (3 instances)
Manual `Default` impls that can use `#[derive(Default)]`.

- `streamrag-core/src/models.rs:65-69` — `EntityType::default()`
- `streamrag-v2/src/context_stabilizer.rs:45-55` — `StableContext::default()`
- `streamrag-v2/src/context_stabilizer.rs:95-103` — `FullContext::default()`

### 5. `needless_borrow` (3 instances)
Unnecessary `&` reference that gets immediately dereferenced.

- `streamrag-core/src/bridge.rs:1226` — `&nid` should be `nid`
- `streamrag-extract/src/regex_base.rs:308` — `&builtins` and `&common`

### 6. `collapsible_str_replace` (2 instances)
Consecutive `.replace()` calls that can use a char array.

- `streamrag-core/src/bridge.rs:1448` — `.replace('/', ".").replace('\\', ".")`
- `streamrag-query/src/visualize.rs:16-19` — four chained `.replace()` calls

### 7. `nonminimal_bool` (2 instances)
Boolean expressions that can be simplified.

- `streamrag-core/src/bridge.rs:1348-1350` — `!((!x) && y)` → `x || !y`

### 8. `manual_pattern_char_comparison` (2 instances)
Manual `|c| c == 'a' || c == 'b'` that can use `['a', 'b']`.

- `streamrag-extract/src/python.rs:501-502` — trim matches for quotes

### 9. `needless_lifetimes` (1 instance)
Explicit lifetime that can be elided.

- `streamrag-core/src/classify.rs:139` — `<'a>` on `command_description`

### 10. `ptr_arg` (1 instance)
`&mut Vec<T>` where `&mut [T]` would suffice.

- `streamrag-extract/src/regex_base.rs:130` — `apply_scoping` takes `&mut Vec<ASTEntity>`

### 11. `needless_range_loop` (1 instance)
Loop with index used only for indexing.

- `streamrag-extract/src/regex_base.rs:49` — `for i in start_line..`

### 12. `manual_find` (1 instance)
Manual loop that can be replaced with `.find()`.

- `streamrag-extract/src/python.rs:169-174` — child_by_kind loop

---

## Fix Strategy

- **Auto-fixable (27):** Categories 1, 3, 4, 5, 6, 7, 8, 9, 12 — use `cargo clippy --fix`
- **Suppress (10):** Category 2 (type_complexity) — add `#[allow(clippy::type_complexity)]`
- **Manual fix (1):** Category 10 (ptr_arg) — change signature from `&mut Vec<T>` to `&mut [T]`
- **Manual fix (1):** Category 11 (needless_range_loop) — this one needs the index for the return value, so suppress with `#[allow()]`
