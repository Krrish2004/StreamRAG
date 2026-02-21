# StreamRAG v4 Production Readiness Verification Prompt

> Copy-paste this entire document as a prompt into a fresh Claude Code session opened at `/Users/krrish/StreamRAG/`.

---

## Context

StreamRAG v4 is a complete redesign from push-based hook injection (v3) to pull-based MCP tools. The work lives on branch `feat/v4-mcp-tools` (24 commits ahead of `main`). Your job is to verify production readiness by checking for logical bugs, wiring gaps, missing error handling, and integration issues.

## What Was Built

**MCP Server** (`streamrag/mcp_server.py`):
- `StreamRAGMCPServer` class with lazy bridge loading, daemon socket communication, graph state persistence loading
- `create_mcp_app()` creates FastMCP instance, registers all tools
- `main()` entry point with argparse, stdio transport, stderr-only logging

**15 MCP Tools** across 7 modules in `streamrag/mcp_tools/`:

| Module | Tools | File |
|--------|-------|------|
| `navigation.py` | `find_symbol`, `get_callers`, `get_callees`, `get_file_deps`, `get_file_rdeps` | ~270 lines |
| `analysis.py` | `analyze_impact`, `find_path`, `find_dead_code`, `find_cycles` | ~200 lines |
| `overview.py` | `get_file_structure`, `get_architecture`, `scope_task` | ~320 lines |
| `smart.py` | `ask_graph` | ~100 lines |
| `tracking.py` | `session_changes` | ~40 lines |
| `visualization.py` | `visualize_deps` | ~120 lines |
| `formatting.py` | (13 LLM-optimized formatters used by all tools) | ~295 lines |

**Registry** (`streamrag/mcp_tools/__init__.py`): `register_all_tools()` imports and calls `register()` from each module.

**Hooks** (`hooks/hooks.json`): Reduced from 5 to 2 hooks:
- Kept: `PostToolUse(Edit|Write|MultiEdit|NotebookEdit)` → silent graph update
- Kept: `Stop` → context survival (pre-compact)
- Removed: `PreToolUse(Read)`, `PreToolUse(Task|Grep)`, `UserPromptSubmit`

**Hook change** (`hooks/scripts/on_file_change.py`): Now returns `{}` (silent) by default; only returns `systemMessage` for breaking changes (removed entities with callers).

**MCP config** (`.mcp.json`): Points to `python3 -m streamrag.mcp_server`.

**Tests**: 380+ tests across 10 test files in `tests/test_mcp_tools/`.

## Verification Checklist

Please perform ALL of the following checks and report findings:

### 1. Run Full Test Suite
```bash
python -m pytest tests/ -x -q
```
All tests should pass. Note: `tests/test_hooks.py::TestPreUserPrompt::test_rdeps_passes_depth_2` has a pre-existing failure (expects `[StreamRAG]` prefix but hook outputs `[SR]`). This is NOT caused by v4 changes.

### 2. Tool Registration Completeness
Read `streamrag/mcp_tools/__init__.py` and verify:
- All 7 modules are imported and their `register()` functions called
- Each module's `register()` function actually registers tools on the `mcp` instance
- All 15 tools end up in the FastMCP registry (check via `create_mcp_app` + inspecting `app._tool_manager._tools`)
- No tool name conflicts or duplicates

### 3. MCP Server Wiring
Read `streamrag/mcp_server.py` and verify:
- `StreamRAGMCPServer.__init__` properly initializes all fields
- `_query_daemon()` handles all failure modes (socket missing, connection refused, timeout, invalid JSON)
- `_get_bridge()` lazy-creates correctly and caches
- `_ensure_graph_loaded()` tries persisted state correctly, handles missing/corrupt files
- `create_mcp_app()` wires server → tools correctly
- `main()` handles argparse defaults correctly
- ALL logging goes to stderr (no stdout leaks — critical for JSON-RPC protocol)

### 4. Each Tool's Logic (Read All 7 Tool Modules)
For EACH tool, verify:
- **Input validation**: What happens with empty strings, None, nonexistent symbols/files?
- **Graph access**: Does it use `server._ensure_graph_loaded()` or `server._get_bridge()`? Should it always be `_ensure_graph_loaded()` to trigger lazy loading.
- **Error messages**: Are they helpful? Do they return strings (not exceptions)?
- **Formatter usage**: Does each tool use the correct formatter from `formatting.py`?
- **Edge cases**: Empty graph, file not in graph, symbol with no callers/callees, cycles in dependencies
- **Result truncation**: Large results should be capped (check `truncate_results()` usage)

### 5. Formatting Module
Read `streamrag/mcp_tools/formatting.py` and verify:
- `truncate_results()` works correctly and applies the right cap
- Type abbreviation map covers all node types in `streamrag/models.py`
- Formatters produce one-entity-per-line output (not prose)
- Arrow direction is correct: `←` for incoming (callers), `→` for outgoing (callees/deps)
- No f-string bugs or missing fields

### 6. scope_task Algorithm
Read `streamrag/mcp_tools/overview.py`, specifically `tool_scope_task` and helpers:
- `_extract_keywords()`: Does it correctly split camelCase and snake_case? Are stop words comprehensive?
- Scoring tiers (exact 1.0, contains 0.6, part 0.5, stem 0.4, file path 0.3): Are weights reasonable?
- `_fuzzy_stem_match()`: Does the 4-char prefix matching work correctly? Any false positives?
- Dependency expansion: Top 5 files boost callers 0.3x, callees 0.2x — is this wired correctly?
- Does it handle empty task descriptions, single-word tasks, very long descriptions?

### 7. ask_graph Smart Routing
Read `streamrag/mcp_tools/smart.py`:
- Does `smart_query.parse_query()` exist and route correctly?
- Fallback chain: parse fails → keyword extraction → scope_task → helpful message
- What happens if the imported `smart_query` module doesn't exist or fails?

### 8. Hook Cleanup Verification
- Read `hooks/hooks.json` — confirm only 2 hooks remain
- Read `hooks/scripts/on_file_change.py` — confirm it returns `{}` by default
- Check that backup files exist: `hooks/hooks.json.v3.bak`, `hooks/scripts/on_file_change.py.v3.bak`
- Verify no other hook scripts reference the removed hooks

### 9. Integration Gaps
Check for these specific wiring issues:
- Does `.mcp.json` correctly invoke the MCP server? Does the PYTHONPATH make `streamrag` importable?
- Does `tracking.py`'s `session_changes` tool actually have a way to get data? (It reads `server._session_changes` — is this attribute set anywhere?)
- Does `visualization.py` handle both file-level and entity-level correctly?
- Do navigation tools handle the case where `_find_target_node` returns None?
- Does `analyze_impact` work for both file paths and entity names?

### 10. Import Chain
Verify the full import chain works:
```
mcp_server.py → create_mcp_app() → register_all_tools()
  → navigation.register() → formatting.fmt_*
  → analysis.register() → formatting.fmt_*
  → overview.register() → formatting.fmt_*
  → smart.register() → smart_query (from streamrag/)
  → tracking.register()
  → visualization.register()
```
Check that all imports resolve. Check that `smart_query` module exists and has `parse_query()`.

### 11. Error Handling Gaps
Look for:
- Unhandled exceptions that could crash the MCP server
- Missing try/except around graph operations that could raise
- Any tool that could return None instead of a string
- Division by zero in scoring/ranking code

### 12. Performance Concerns
- Any tools doing O(n²) or worse on the full graph?
- Any tools that load the full graph when they only need a subset?
- Memory leaks (growing lists/dicts that never get cleared)?

## Output Format

For each check, report:
- **PASS**: What you verified
- **ISSUE [severity]**: Description + exact file:line + suggested fix
  - Severity: CRITICAL (will crash/break), IMPORTANT (wrong behavior), MINOR (cosmetic/improvement)

End with a summary table of all issues found, sorted by severity.
