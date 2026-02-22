# Native Tool Replacements for StreamRAG Weak Spots

## Problem

StreamRAG's graph excels at structural queries (callers, callees, deps, impact, cycles, dead code) but falls short on 4 task types where native file I/O wins:

| Task | Current (Graph) | Problem |
|------|-----------------|---------|
| Trace call path A -> B | BFS on node graph | Shows node names, not actual call-site code |
| Search for pattern in code | Regex on entity names | Misses file content, string literals, comments |
| What does this file export? | Graph node definitions | Incomplete, misses real signatures/docstrings |
| Explain architecture | Node/edge/file stats | No semantic understanding, just numbers |

## Solution

Replace the internals of 4 existing tools with native implementations using `rg` (ripgrep) subprocess and direct file reads. Tool names and MCP registrations stay the same. No new tools added.

## Design

### Tool 1: `find_path` — Call-path tracer with source

**Input:** source name, target name
**Algorithm:**
1. Use existing graph BFS to find shortest node path A -> B
2. For each hop (node_i -> node_{i+1}):
   - Run `rg -n <callee_name> <caller_file>` to find actual call sites
   - Read surrounding lines for context (3 lines before/after)
3. Format: numbered steps with actual source lines at each hop

**Output example:**
```
path parse_query -> tool_ask_graph (2 hops):
  1. parse_query (fn, smart_query.py:122)
  2. tool_ask_graph (fn, mcp_tools/smart.py:64)
     call site (smart.py:73):
     | parsed = parse_query(question)
  3. ask_graph (fn, mcp_tools/smart.py:219)
     call site (smart.py:222):
     | return tool_ask_graph(server, question)
```

**Fallback:** If `rg` not found, use `grep -rn`. If neither available, fall back to current graph-only output.

### Tool 2: `search` — Native code content search

**Input:** pattern (regex string)
**Algorithm:**
1. Run `rg -n --max-count=5 --max-columns=200 -t py -t ts -t js -t rs <pattern> <project_path>`
2. Group results by file
3. Truncate to 30 results total

**Output example:**
```
search "process_change" (12 matches in 4 files):
  streamrag/bridge.py:
    142: def process_change(self, change: CodeChange) -> None:
    198:     self.process_change(pending_change)
  tests/test_bridge.py:
    55: bridge.process_change(change)
    89: bridge.process_change(CodeChange(...))
```

**Fallback:** If `rg` not available, use `grep -rn --include='*.py' ...`. If no subprocess available, fall back to current graph entity search.

### Tool 3: `get_file_structure` / `get_exports` — Native file reader

**Input:** file path
**Algorithm (get_file_structure):**
1. Resolve file path (existing suffix matching logic stays)
2. Read the actual file from disk
3. Extract structure by language:
   - **Python:** Find class/def/async def lines, `__all__`, decorators
   - **TS/JS:** Find `export` statements, `class`, `function`, `const`/`let`/`var` at module level
   - **Rust:** Find `pub fn`, `pub struct`, `pub enum`, `impl` blocks
   - Generic: fall back to regex for `class`, `function`, `def` patterns
4. Include 1-line signature for each definition
5. Keep graph relationship data (callers/callees) from existing tool as supplementary

**Algorithm (get_exports):**
1. Read file, filter to only exported/public definitions
2. Show actual signatures from source

**Output example:**
```
streamrag/bridge.py structure (8 definitions):
  L1   class DeltaGraphBridge:
       """Main pipeline: processes CodeChanges into graph nodes/edges."""
  L45  def process_change(self, change: CodeChange) -> None:
  L98  def _create_first_pass_edges(self, ...) -> None:
  L142 def _resolve_pending_edges(self) -> None:
  L178 def _find_target_node(self, ...) -> Optional[GraphNode]:
  L210 def _is_external_name(self, name: str) -> bool:
  L245 def _add_node(self, ...) -> GraphNode:
  L280 def _remove_file(self, file_path: str) -> None:
```

### Tool 4: `get_architecture` — Semantic architecture overview

**Input:** none
**Algorithm:**
1. Scan directory tree (exclude `.git`, `node_modules`, `__pycache__`, etc.)
2. Read README.md if present (first 50 lines for project description)
3. Read module docstrings from `__init__.py` / `mod.rs` / `index.ts` files
4. Extract entry points: files named `main.py`, `index.ts`, `lib.rs`, etc.
5. Count files per language/directory for module breakdown
6. Include graph stats (nodes, edges, files) as a summary section

**Output example:**
```
architecture: StreamRAG
  README: Code graph engine for structural code understanding

  modules:
    streamrag/bridge/     - Main pipeline (DeltaGraphBridge)
    streamrag/languages/  - Language extractors (Python, TS, Rust, ...)
    streamrag/mcp_tools/  - MCP tool implementations
    streamrag/parsers/    - Native parser daemon management
    tests/                - Test suite

  entry points:
    streamrag/mcp_server.py  - MCP server entry point
    streamrag/bridge.py      - Core graph processing

  graph stats: 13825 nodes, 16875 edges, 461 files
```

**Fallback:** If file reads fail, return current graph-only stats.

## Implementation Strategy

- New module: `streamrag/mcp_tools/native.py` — contains the 4 native implementations
- Helper: `streamrag/mcp_tools/subprocess_search.py` — `rg`/`grep` subprocess wrapper
- Existing tools in `navigation.py`, `overview.py`, `analysis.py` call into native implementations where appropriate
- Registration unchanged — same tool names, same MCP interface
- `ask_graph` routing unchanged — it already routes to the right tools

## File Changes

| File | Change |
|------|--------|
| `streamrag/mcp_tools/native.py` | NEW — native tool implementations |
| `streamrag/mcp_tools/subprocess_search.py` | NEW — rg/grep subprocess wrapper |
| `streamrag/mcp_tools/analysis.py` | Modify `tool_find_path` to use native call-site lookup |
| `streamrag/mcp_tools/navigation.py` | Modify `tool_search` to use native rg search |
| `streamrag/mcp_tools/overview.py` | Modify `tool_get_file_structure`, `tool_get_exports`, `tool_get_architecture` |
| `tests/test_native_tools.py` | NEW — tests for native implementations |

## Constraints

- `rg` (ripgrep) preferred, `grep -rn` as fallback, graph-only as last resort
- All output stays concise/token-efficient (existing formatting conventions)
- No LLM calls — pure heuristic for architecture explanation
- Project path from `server.project_path`
- Subprocess timeout: 5 seconds max
