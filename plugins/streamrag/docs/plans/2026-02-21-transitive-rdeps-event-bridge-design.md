# Transitive rdeps + Cross-language Tauri Event Bridge

**Date:** 2026-02-21
**Status:** Approved

## Problem

Two benchmark test failures remain unfixed:

1. **processAudio (Test 01)** — imports from a file that imports from `useAppStateMachine`, but rdeps only follows 1 hop. 2-hop traversal would surface it.
2. **shortcuts (Test 05)** — Rust `register_escape_shortcut` emits events via CGEvent/Tauri, but TS `listen("event")` → Rust `emit("event")` edges don't exist. SHORTCUT_LABELS is connected, but the actual shortcut trigger path through Tauri events is not.

## Feature 1: Transitive rdeps

### Current state

- `cmd_rdeps()` (Python: `scripts/query_graph.py:241`, Rust: `commands.rs:288`) — strictly 1-hop. Collects incoming edges for all nodes in a file, returns source files.
- `get_affected_files()` (`bridge/_original.py:1634`) — already has multi-hop BFS with configurable `max_depth=3`, using `_transitive_bfs()` with edge type filter `(calls, imports, inherits)`.
- `get_affected_files_structured()` (`bridge/_original.py:1656`) — returns `{"direct": [...], "transitive": [...]}`.

### Design

Reuse `get_affected_files_structured()` inside rdeps.

**`scripts/query_graph.py` `cmd_rdeps()`:**
- Parse `--depth N` flag (default: 1, backward compatible)
- When depth == 1: current behavior (unchanged)
- When depth > 1: for each entity name in file, call `bridge.get_affected_files_structured(file, name, max_depth=depth)`, merge results, display grouped as "Direct" and "Transitive"

**`rust/.../commands.rs` `cmd_rdeps()`:**
- Parse depth argument from command args
- Implement BFS matching Python's `_transitive_bfs`: follow incoming edges with type filter `(calls, imports, inherits)`, capped at max_depth

**`hooks/scripts/pre_user_prompt.py` `_execute_command()`:**
- When executing "rdeps" command, pass `["file", "--depth", "2"]` to include 2-hop results in context injection

## Feature 2: Cross-language Tauri Event Bridge

### Current state

- TS/JS: `listen("event")`, `emit("event")` — string args extracted via `_IPC_CALL_PATTERN` regex and `_extract_ipc_string_target()` in react_ast.py
- Rust: `emit_all("event", payload)`, `window.emit("event")` — NOT extracted. Rust extractors (rust_ast.py, rust.py) have no IPC extraction.
- `TauriCommandResolver` handles `invoke("cmd")` → Rust `#[command]` — works well
- No resolver for Tauri event system (emit↔listen)

### Gap

Both `emit("event")` and `listen("event")` extract the string "event" as a call target. But "event" isn't a function definition — both sides are callers with no matching target. Normal edge resolution fails because there's no node named "event" to connect to.

### Design

**1. Rust AST extractor IPC extraction** (`streamrag/languages/rust_ast.py`):
- In tree-sitter walk, detect `method_call_expression` where method name is `emit`/`emit_all`/`emit_to`
- Extract first `string_literal` argument
- Add to entity's calls list (same pattern as TS/JS extractors)

**2. TauriEventResolver** (`streamrag/convention_resolvers.py`):
- `can_resolve()`: True when `called_name` has no function definition in the graph AND source is Rust or TS/JS
- `resolve()`:
  - Determine opposite language extensions (Rust sources → search TS/JS targets, TS/JS sources → search Rust targets)
  - Scan graph nodes in opposite language
  - Check `node.properties["calls"]` for `called_name`
  - If found: return `ConventionMatch` pointing to that function (the listener/emitter)
  - Confidence: `"low"` (event-based, less certain than invoke→command)

**3. Registry** (`create_default_convention_registry()`):
- Register `TauriEventResolver` after `TauriCommandResolver` (command resolution takes priority)

## Files Changed

| File | Change |
|------|--------|
| `scripts/query_graph.py` | `cmd_rdeps()` — add `--depth N` flag, call `get_affected_files_structured()` when depth > 1 |
| `rust/crates/streamrag-query/src/commands.rs` | `cmd_rdeps()` — add depth arg, implement BFS |
| `hooks/scripts/pre_user_prompt.py` | Pass `--depth 2` when executing rdeps command |
| `streamrag/languages/rust_ast.py` | Add IPC string literal extraction for emit/emit_all/emit_to |
| `streamrag/convention_resolvers.py` | Add `TauriEventResolver`, register in default registry |

## Testing

- Unit tests for `cmd_rdeps` with `--depth 2`
- Unit tests for `TauriEventResolver` with mock Rust emit + TS listen entities
- Unit tests for Rust AST extractor IPC string extraction
- Integration: processAudio reachable via 2-hop rdeps
- Integration: shortcuts connected via event bridge
