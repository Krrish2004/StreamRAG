# StreamRAG v4: MCP-First Graph-Augmented Exploration

**Date:** 2026-02-21
**Status:** Approved
**Approach:** B — Pull-based MCP tools + smart task scoping

---

## Problem Statement

StreamRAG v3 benchmarks show the current hook-based push model **hurts more than it helps**:

| Metric | Without StreamRAG | With StreamRAG | Verdict |
|--------|:-:|:-:|---|
| Accuracy | 90% | 89% | -1.4pp worse |
| Total Time | 1163s | 1307s | 12% slower |
| Total Tokens | 800K | 1.79M | 2.24x more |
| Total Cost | $7.10 | $9.61 | 35% more expensive |

Root cause: auto-injection via hooks floods the model with unrequested context, causing confusion and token bloat. The graph data is good; the delivery mechanism is broken.

---

## Design Principles

1. **Pull, not push** — Claude decides when it needs structural data
2. **Signal over volume** — every output token must earn its place
3. **Native integration** — MCP tools appear alongside Read/Grep/Glob in Claude's tool palette
4. **Zero noise** — no speculative injection, no "just in case" context
5. **Graceful degradation** — every feature works without daemon (fallback to direct graph load)

---

## Architecture

### Current (v3) — Hook-driven push
```
Claude → [any tool call] → Hook fires → Auto-injects graph context → Claude confused
```

### New (v4) — MCP-driven pull
```
Claude → [decides it needs structure info] → Calls MCP tool → Gets precise answer
Claude → [edits a file] → Silent hook updates graph → No output to Claude
```

### Communication Flow
```
Claude Code ←→ MCP Server (stdin/stdout JSON-RPC)
                    ↓
              Daemon Client (Unix socket)
                    ↓
              StreamRAG Daemon (in-memory DeltaGraphBridge)
```

---

## MCP Tools (15 total)

### Tier 1: Navigation

| Tool | Signature | Purpose | Replaces |
|------|-----------|---------|----------|
| `find_symbol` | `(name, [type])` | Where is this defined? | grep for definitions |
| `get_callers` | `(name, [depth=1])` | Who calls/imports this? | Explore agents |
| `get_callees` | `(name)` | What does this call? | Reading function body |
| `get_file_deps` | `(file)` | What does this file import? | grep for imports |
| `get_file_rdeps` | `(file, [depth=1])` | What files import this? | grep across codebase |

### Tier 2: Analysis

| Tool | Signature | Purpose | Replaces |
|------|-----------|---------|----------|
| `analyze_impact` | `(target, [depth=3])` | Blast radius of a change | Multi-step exploration |
| `find_path` | `(from, to)` | How A connects to B | Impossible without graph |
| `find_dead_code` | `()` | Unreachable functions/classes | Impossible without graph |
| `find_cycles` | `()` | Circular dependencies | Impossible without graph |

### Tier 3: Overview

| Tool | Signature | Purpose | Replaces |
|------|-----------|---------|----------|
| `get_file_structure` | `(file)` | Entities + relationships in file | Reading + manual analysis |
| `get_architecture` | `()` | High-level module map | Spawning explore agents |

### Tier 4: Smart Features

| Tool | Signature | Purpose |
|------|-----------|---------|
| `scope_task` | `(task_description, [max_files=10])` | **Killer feature**: relevant files for a task |
| `ask_graph` | `(question)` | NL query → auto-translates to right tool calls |
| `session_changes` | `([since_turn])` | What changed this session, graph diffs |
| `visualize_deps` | `(target, [format=mermaid], [depth=2])` | Mermaid/DOT dependency diagrams |

### scope_task — The Killer Feature

**How it works:**
1. Extract keywords from task description
2. Match against entity names and file names in graph
3. Expand via dependency edges (if file A matches, include direct deps)
4. Score by relevance: exact match (1.0) > partial (0.8) > transitive (0.5)
5. Return ranked file list with brief relationship context

**Example:**
```
Input:  scope_task("fix the login validation bug")
Output:
  Task: "fix the login validation bug"
  Relevant files (5):
  1. src/auth/validate.ts:1-89 — login validation logic, 4 callers
  2. src/auth/middleware.ts:1-120 — calls validate, guards routes
  3. src/api/login.ts:23-45 — login endpoint, uses middleware
  4. src/types/auth.ts:1-30 — AuthRequest type used by validate
  5. tests/auth/validate.test.ts:1-200 — existing tests for validate
```

**Why this matters:** Test 08 in benchmarks spiraled to 30 turns / 863K tokens exploring. `scope_task` could reduce that to 3 turns / ~100K tokens.

---

## Output Format Rules

All tool outputs optimized for LLM consumption:

1. **One entity = one line** — never multi-line descriptions
2. **Format**: `name (type) → file:line` or `name ← caller1:line, caller2:line`
3. **Arrows**: `→` calls/depends-on, `←` called-by, `↔` mutual
4. **Truncation**: Max 30 results per tool, `... and N more` suffix
5. **Confidence**: High-confidence only by default, `?` marker on medium
6. **No prose**: Pure structured data, no explanatory text

**Example — get_callers:**
```
process_change (fn, bridge.py:153) ← daemon.py:handle_process_change:89, on_file_change.py:main:45
```

---

## Hooks (Retained: 2, Removed: 3)

### Retained

**`on-file-change`** (PostToolUse: Edit/Write/MultiEdit)
- Updates in-memory graph via daemon
- Output: `{}` (silent) — UNLESS breaking change detected
- Breaking change output: `StreamRAG: BREAKING — removed validate() called by auth.py:login, api.py:check`

**`pre-compact`** (Stop)
- Generates compact graph summary (~500 tokens)
- Preserves structural understanding through context window compression

### Removed

| Hook | Why removed |
|------|-------------|
| `pre_read_context` | Biggest token waster. Claude calls `get_file_structure` when it wants this. |
| `pre_explore_redirect` | Intercepting exploration confused the model. MCP tools replace this. |
| `pre_user_prompt` | Heavy injection every turn. `scope_task` replaces this entirely. |

---

## System Prompt

~120 tokens, injected via plugin config:

```
You have access to StreamRAG code graph tools for structural code understanding.
These tools query a pre-built dependency graph — faster and more accurate than
grep for relationship questions.

USE graph tools when you need to:
- Find what calls/imports a function (get_callers) — instead of grepping
- Understand impact before refactoring (analyze_impact) — before editing
- Scope which files are relevant to a task (scope_task) — before exploring
- Understand architecture (get_architecture) — instead of reading README

DO NOT use graph tools for:
- Text search (use Grep)
- Reading file contents (use Read)
- Finding files by name pattern (use Glob)

The graph updates automatically when you edit files.
```

---

## Performance Targets

| Tool | Target Latency | Max Output Tokens |
|------|:-:|:-:|
| find_symbol | <50ms | ~20 |
| get_callers / get_callees | <100ms | ~100 |
| get_file_deps / get_file_rdeps | <100ms | ~150 |
| analyze_impact | <200ms | ~200 |
| find_path | <150ms | ~50 |
| find_dead_code / find_cycles | <500ms | ~300 |
| get_file_structure | <100ms | ~200 |
| get_architecture | <300ms | ~500 |
| scope_task | <500ms | ~300 |
| ask_graph | <1s | ~500 |
| session_changes | <100ms | ~200 |
| visualize_deps | <300ms | ~500 |

All served from daemon's in-memory graph. No disk I/O on queries.

---

## Production Optimizations

### Performance
- **In-memory graph**: All queries hit daemon's DeltaGraphBridge — zero disk I/O
- **Query caching**: Cache responses keyed by (query, graph_version), invalidate on mutation
- **Lazy init**: Don't scan project until first tool call or first file edit
- **Batch init**: First scan processes files in parallel batches of 20, max 200 files, 7s timeout
- **Incremental updates**: DeltaGraphBridge processes only changed entities (~26x faster than full reparse)
- **Connection pooling**: MCP server reuses daemon socket connection across tool calls
- **Output truncation**: Hard cap at 30 results per tool call

### Reliability
- **Dual-path execution**: MCP server tries daemon first, falls back to direct graph loading
- **Timeout handling**: 2s per tool call, return partial results if exceeded
- **Graph staleness**: `on_file_change` hook keeps graph current; `session_changes` shows drift
- **Confidence scoring**: All edges include confidence; only high shown by default
- **Error messages**: Actionable ("Graph not initialized. Edit a file to trigger scan.")
- **Logging**: Debug to `~/.claude/streamrag/mcp.log`, never stdout

### Token Efficiency Targets

| Metric | Current (v3 hooks) | Target (v4 MCP) |
|--------|:-:|:-:|
| Overhead per session | ~1M extra tokens | <100K |
| Cost per graph query | N/A (auto-injected) | ~50-300 output tokens |
| Wasted context | ~500K on irrelevant injection | ~0 |
| Exploration savings | 0 (adds noise) | ~300K tokens saved via scope_task |

---

## File Structure

```
streamrag/
├── mcp_server.py              # MCP protocol handler (stdin/stdout JSON-RPC)
├── mcp_tools/
│   ├── __init__.py            # Tool registry + descriptions
│   ├── navigation.py          # find_symbol, get_callers, get_callees, file_deps, file_rdeps
│   ├── analysis.py            # analyze_impact, find_path, find_dead_code, find_cycles
│   ├── overview.py            # get_file_structure, get_architecture, scope_task
│   ├── smart.py               # ask_graph (NL query decomposition)
│   ├── tracking.py            # session_changes
│   ├── visualization.py       # visualize_deps
│   └── formatting.py          # LLM-optimized output formatters
├── daemon.py                  # Existing (add MCP tool command handlers)
├── daemon_client.py           # Existing (reuse for MCP→daemon comms)
├── bridge.py                  # Existing DeltaGraphBridge (unchanged)
├── graph.py                   # Existing LiquidGraph (unchanged)
└── models.py                  # Existing models (unchanged)

hooks/
├── hooks.json                 # Updated: only 2 hooks (on-file-change, pre-compact)
└── scripts/
    ├── on_file_change.py      # Updated: silent by default
    └── pre_compact.py         # Unchanged
```

---

## Success Criteria (Benchmark Targets)

| Metric | v3 Baseline | v4 Target |
|--------|:-:|:-:|
| Accuracy | 89% | >95% |
| Total Time | 1307s | <1000s |
| Total Tokens | 1.79M | <600K |
| Total Cost | $9.61 | <$6.00 |
| Tests at 100% | 3/8 | 6/8 |

The pull-based model should:
1. **Improve accuracy** — Claude gets precise data when it asks, no noise
2. **Reduce time** — `scope_task` eliminates exploration phase
3. **Slash tokens** — no auto-injection means only requested tokens count
4. **Cut cost** — fewer tokens = lower cost, even accounting for tool overhead

---

## Migration Path

1. Build MCP server + all 15 tools
2. Update hooks.json (remove 3 hooks, make on-file-change silent)
3. Add system prompt to plugin config
4. Update daemon to handle MCP tool commands
5. Run benchmarks — compare v3 vs v4
6. Iterate on tool output format based on benchmark results
