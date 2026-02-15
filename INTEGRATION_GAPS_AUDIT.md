# StreamRAG Integration Gaps Audit

> Audited: 2026-02-15 | Branch: `v2` | Tests: 715 passing

---

## Table of Contents

1. [Critical Issues](#1-critical-issues)
2. [High-Priority Issues](#2-high-priority-issues)
3. [Medium-Priority Issues](#3-medium-priority-issues)
4. [Low-Priority Issues](#4-low-priority-issues)
5. [Summary Table](#5-summary-table)

---

## 1. Critical Issues

### 1.1 Undefined Edge Types Never Created

**Files:** `streamrag/models.py:44`, `streamrag/bridge.py`

The `GraphEdge` model declares 7 edge types in its comment:
```
'calls' | 'imports' | 'inherits' | 'uses' | 'uses_type' | 'defines' | 'decorated_by'
```

But only 5 are ever created:

| Edge Type | Created At | Status |
|-----------|-----------|--------|
| `calls` | `bridge.py:464` | Created |
| `imports` | `bridge.py:495` | Created |
| `inherits` | `bridge.py:477` | Created |
| `uses_type` | `bridge.py:509` | Created |
| `decorated_by` | `bridge.py:526` | Created |
| **`uses`** | — | **NEVER CREATED** |
| **`defines`** | — | **NEVER CREATED** |

The stale-edge removal code at `bridge.py:347` filters only `("calls", "inherits", "uses_type", "decorated_by")` — confirming `uses` and `defines` are dead types. Any consumer filtering by these types will silently get zero results.

**Fix:** Either implement edge creation for `uses`/`defines` or remove them from the model comment to prevent confusion.

---

### 1.2 structure_hash Not Persisted in GraphNode

**Files:** `streamrag/models.py:8-24`, `streamrag/bridge.py:259-276`, `streamrag/storage/memory.py`

`ASTEntity.structure_hash` is used for rename detection (`bridge.py:176`) but is never stored in `GraphNode.properties`:

```python
# bridge.py:259-276 — node creation
node = GraphNode(
    properties={
        "signature_hash": entity.signature_hash,  # stored
        "calls": entity.calls,                    # stored
        # structure_hash is MISSING
    },
)
```

When a graph is saved and reloaded, `structure_hash` is lost. This breaks rename detection across daemon restarts or graph persistence cycles.

**Fix:** Add `"structure_hash": entity.structure_hash` to the `properties` dict during node creation.

---

### 1.3 Async/Sync Boundary Violation in Daemon

**Files:** `streamrag/daemon.py:199-203`, `streamrag/storage/memory.py:132-142`

```python
# daemon.py — async context
async def _periodic_save_loop(self) -> None:
    while True:
        await asyncio.sleep(SAVE_INTERVAL_S)
        self._save_if_dirty()  # BLOCKING I/O in async loop!
```

`_save_if_dirty()` calls `save_project_state()` which does synchronous `open()` + `json.dump()`. On large graphs this blocks the entire event loop, freezing all incoming socket requests.

**Fix:** Use `await asyncio.to_thread(self._save_if_dirty)` or run save in a background thread.

---

## 2. High-Priority Issues

### 2.1 Python Extractor Fallback for Non-Python Files

**File:** `streamrag/bridge.py:91-110`

```python
def _extract(self, source, file_path="", shadow_fallback=False):
    if file_path:
        ext = self._extractor_registry.get_extractor(file_path)
        if ext is not None:
            result = ext.extract(source, file_path)
            ...
            return result
    result = extract(source)  # Python-only fallback!
```

If `get_extractor()` returns `None` for a non-Python file (e.g., `.rs`, `.java`, `.cpp`), the code silently falls through to the Python `ast` extractor. This produces zero entities and triggers shadow fallback (also Python-only), silently failing to extract anything.

**Fix:** Return `[]` immediately when no extractor is found for a non-Python file extension.

---

### 2.2 No Logging for Extractor Fallback Degradation

**File:** `streamrag/languages/registry.py:52-79`

```python
def _create_react_extractor():
    try:
        from streamrag.languages.react_ast import ReactASTExtractor, _is_available
        if _is_available():
            return ReactASTExtractor()
    except ImportError:
        pass  # SILENT — no logging
    from streamrag.languages.react import ReactExtractor
    return ReactExtractor()
```

When tree-sitter is unavailable, the registry silently downgrades to regex extraction. Users get reduced accuracy with no indication. Same pattern exists for `_create_rust_extractor()`.

**Fix:** Add logging when falling back from AST to regex extraction.

---

### 2.3 Silent V2 Feature Degradation

**File:** `streamrag/daemon.py:95-112`

```python
try:
    from streamrag.v2.versioned_graph import VersionedGraph
    bridge._versioned = VersionedGraph(bridge.graph)
except ImportError:
    pass  # SILENT — user doesn't know V2 features aren't active
```

All V2 features (VersionedGraph, HierarchicalGraph, BoundedPropagator) silently skip if imports fail. No logging or user feedback.

**Fix:** Log which V2 features are active/inactive at startup.

---

### 2.4 VersionedGraph Thread Safety Gap

**File:** `streamrag/v2/versioned_graph.py:63-90`

`VersionedGraph` uses a `threading.Lock()` to protect `_version`, `_version_vector`, and `_operation_log`, but the underlying `self.graph` (`LiquidGraph`) is NOT protected. If one thread modifies the graph via `bridge.process_change()` while another reads it for queries/snapshots, data races occur.

**Fix:** Either protect `LiquidGraph` with the same lock or document it as single-threaded only.

---

### 2.5 Module File Collisions Not Consulted During Resolution

**File:** `streamrag/bridge.py` — `_find_import_target()` method

The bridge stores `_module_file_collisions` when multiple files map to the same module name, but the import resolution code doesn't consult this set to disambiguate. This creates false edges when two modules share a name.

**Evidence:** Listed as bug H1 in `FIX_ALL_BUGS_PROMPT.md:27`.

**Fix:** Check `_module_file_collisions` during `_find_import_target()` and skip ambiguous matches.

---

## 3. Medium-Priority Issues

### 3.1 Double Extraction (Computation Waste)

**File:** `streamrag/bridge.py:128-144` and `bridge.py:231`

`is_semantic_change()` extracts entities from both old and new content. Then `compute_delta()` immediately re-extracts the same content. Same work done 2x per file change.

**Fix:** Cache extraction results or merge the two methods.

---

### 3.2 No MCP Server Definition

**File:** `.claude-plugin/plugin.json`

```json
{
  "name": "streamrag",
  "version": "0.1.0",
  "description": "...",
  "author": {"name": "Krrish"}
}
```

The plugin manifest has no MCP server definition, no tool definitions, and no resource definitions. StreamRAG operates entirely through hooks and CLI scripts, meaning:

- Users can't call StreamRAG as a direct tool
- Skills invoke scripts rather than MCP calls
- No formal interface contract between the plugin and Claude Code

**Fix:** Define MCP server with tools for `callers`, `callees`, `deps`, `impact`, etc.

---

### 3.3 Skill/Script Graph State Mismatch

**File:** `skills/streamrag-context/SKILL.md`

Skills invoke `scripts/query_graph.py` which loads graph state from disk via `load_project_state()`. The daemon maintains a live in-memory graph. If skills read from disk while the daemon has unsaved changes, they get stale data.

**Fix:** Skills should communicate with the daemon socket instead of loading from disk.

---

### 3.4 Storage Format Version Undocumented

**File:** `streamrag/storage/memory.py:13`

```python
CURRENT_FORMAT_VERSION = 3
```

No changelog exists for format transitions (v1 -> v2 -> v3). If a user downgrades StreamRAG and encounters a v3+ file, they get a cryptic `ValueError`. No migration path exists.

**Fix:** Document format version changes. Add backward-compatible migration code.

---

### 3.5 Rust-Python Implementation Sync

**Directories:** `streamrag/` (Python), `rust/` (Rust)

Two complete independent implementations exist with:
- No shared serialization format spec
- No cross-implementation integration tests
- 100+ known bugs in Rust (per `FIX_ALL_BUGS_PROMPT.md`)

If the Rust binary writes a graph file and Python reads it (or vice versa), incompatibilities in node/edge structure, property keys, or edge types will corrupt the graph.

**Fix:** Add cross-implementation serialization tests. Define a shared format spec.

---

### 3.6 Binary Deployment Path Unclear

**Files:** `CLAUDE.md`, `hooks/hooks.json`, `bin/streamrag`

CLAUDE.md documents Python file copying (`cp streamrag/ → ~/.claude/streamrag/StreamRAG/streamrag/`), but hooks.json references `${CLAUDE_PLUGIN_ROOT}/bin/streamrag` (compiled binary). The deployment docs don't mention building or copying the Rust binary.

**Fix:** Add Rust binary build/deploy instructions to CLAUDE.md.

---

### 3.7 Broad Exception Handling (8 Locations)

**Files:** `bridge.py:125,308,353,575,623,629`, `daemon.py`, `daemon_client.py:79`

All use bare `except Exception:` which swallows everything including `KeyboardInterrupt`-adjacent errors. In recovery/optional feature paths, this masks real bugs.

**Fix:** Replace with specific exception types (`IOError`, `OSError`, `json.JSONDecodeError`, `socket.error`).

---

## 4. Low-Priority Issues

### 4.1 No Dedicated test_rust_ast_extractor.py

**Context:** `streamrag/languages/rust_ast.py` (919 lines)

React has both `test_react_extractor.py` (regex) and `test_react_ast_extractor.py` (AST). Rust has only `test_rust_extractor.py` (regex). The entire 919-line `RustASTExtractor` has no direct test coverage.

**Fix:** Create `tests/test_rust_ast_extractor.py` mirroring the React AST test structure.

---

### 4.2 No Rust Registry Fallback Test

**Context:** `tests/test_react_registry_fallback.py` exists for React but no equivalent for Rust.

**Fix:** Add Rust fallback tests to existing file or create `tests/test_rust_registry_fallback.py`.

---

### 4.3 No test_classify.py

**File:** `streamrag/classify.py` (95 lines)

Functions like `classify_explore_prompt()`, `classify_grep_pattern()`, `_clean_arg()` are only tested indirectly through daemon tests. No unit-level coverage.

**Fix:** Create `tests/test_classify.py`.

---

### 4.4 No test_builtins.py

**File:** `streamrag/languages/builtins.py` (435 lines)

Constant sets (`TS_BUILTINS`, `RUST_BUILTINS`, etc.) are never directly validated for correctness, completeness, or overlap.

**Fix:** Create `tests/test_builtins.py` to validate set properties.

---

### 4.5 Tree-sitter Dependency Not in pyproject.toml for Rust

**File:** `pyproject.toml`

```toml
[project.optional-dependencies]
ast = ["tree-sitter>=0.22,<1.0", "tree-sitter-typescript>=0.23,<1.0"]
```

`tree-sitter-rust` is missing from the optional AST dependencies, even though `rust_ast.py` imports it.

**Fix:** Add `"tree-sitter-rust>=0.23,<1.0"` to `[project.optional-dependencies] ast`.

---

### 4.6 Propagator/Hierarchical Graph Integration Unverified

**Files:** `streamrag/bridge.py:407-430`, V2 modules

The propagator and hierarchical graph are called from the bridge but:
- No integration tests verify they work together
- Return values aren't type-checked
- Errors in propagator are caught but not logged

**Fix:** Add integration tests for V2 features with the main bridge.

---

## 5. Summary Table

| # | Issue | Severity | Category | File(s) |
|---|-------|----------|----------|---------|
| 1.1 | `uses`/`defines` edge types never created | **CRITICAL** | Data Model | `models.py`, `bridge.py` |
| 1.2 | `structure_hash` not persisted in GraphNode | **CRITICAL** | Persistence | `bridge.py`, `storage/memory.py` |
| 1.3 | Blocking I/O in async event loop | **CRITICAL** | Daemon | `daemon.py` |
| 2.1 | Python fallback for non-Python files | HIGH | Extraction | `bridge.py` |
| 2.2 | Silent extractor fallback degradation | HIGH | Registry | `registry.py` |
| 2.3 | Silent V2 feature degradation | HIGH | Daemon | `daemon.py` |
| 2.4 | VersionedGraph thread safety gap | HIGH | Concurrency | `v2/versioned_graph.py` |
| 2.5 | Module collisions not consulted | HIGH | Edge Resolution | `bridge.py` |
| 3.1 | Double extraction per file change | MEDIUM | Performance | `bridge.py` |
| 3.2 | No MCP server definition | MEDIUM | Plugin | `plugin.json` |
| 3.3 | Skill reads stale graph from disk | MEDIUM | Integration | Skills, scripts |
| 3.4 | Storage format undocumented | MEDIUM | Persistence | `storage/memory.py` |
| 3.5 | Rust-Python implementation sync | MEDIUM | Cross-lang | `rust/`, `streamrag/` |
| 3.6 | Binary deployment path unclear | MEDIUM | DevOps | `CLAUDE.md` |
| 3.7 | Broad exception handling (8 locs) | MEDIUM | Error Handling | Multiple |
| 4.1 | No test_rust_ast_extractor.py | LOW | Test Coverage | `rust_ast.py` |
| 4.2 | No Rust registry fallback test | LOW | Test Coverage | `registry.py` |
| 4.3 | No test_classify.py | LOW | Test Coverage | `classify.py` |
| 4.4 | No test_builtins.py | LOW | Test Coverage | `builtins.py` |
| 4.5 | tree-sitter-rust missing from pyproject | LOW | Config | `pyproject.toml` |
| 4.6 | V2 integration tests missing | LOW | Test Coverage | `v2/`, `bridge.py` |

---

**Totals:** 3 Critical, 5 High, 7 Medium, 6 Low = **21 integration gaps identified**
