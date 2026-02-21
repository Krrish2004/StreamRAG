<div align="center">

<img src="assets/logo.svg" alt="StreamRAG" width="700"/>

<br/><br/>

**Real-time code graph with native MCP tools that gives Claude Code structural superpowers.**

<br/>

[![Python 3.9+](https://img.shields.io/badge/python-%3E%3D3.9-3776ab?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![MIT License](https://img.shields.io/badge/license-MIT-22c55e?style=for-the-badge)](LICENSE)
[![1500+ Tests](https://img.shields.io/badge/tests-1500+_passing-8b5cf6?style=for-the-badge)](tests/)
[![7 Languages](https://img.shields.io/badge/languages-7-ec4899?style=for-the-badge)](#-supported-languages)
[![Native Parsers](https://img.shields.io/badge/native_parsers-3_daemons-06b6d4?style=for-the-badge)](#-three-tier-extraction)
[![15 MCP Tools](https://img.shields.io/badge/MCP_tools-15-f97316?style=for-the-badge)](#-mcp-tools)
[![Claude Code Plugin](https://img.shields.io/badge/claude_code-plugin-a855f7?style=for-the-badge&logo=data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iMjQiIGhlaWdodD0iMjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0ibm9uZSIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48Y2lyY2xlIGN4PSIxMiIgY3k9IjEyIiByPSIxMCIgZmlsbD0id2hpdGUiLz48L3N2Zz4=)](#quick-install)

<br/>

<h3>
<code>15</code> MCP tools &nbsp;&bull;&nbsp; <code>0.05ms</code> per update &nbsp;&bull;&nbsp; <code>1500+</code> tests passing
</h3>

</div>

<br/>

---

<br/>

<div align="center">

## Quick Install

</div>

### Option A: Plugin Install (recommended)

```bash
claude plugin marketplace add Krrish109/StreamRAG
claude plugin install streamrag@streamrag
```

> **That's it.** Restart Claude Code — hooks + MCP tools activate automatically. No config needed.

### Option B: Manual MCP Setup

If you want to add StreamRAG as a standalone MCP server (without the plugin), add this to your project's `.mcp.json`:

```json
{
  "mcpServers": {
    "streamrag": {
      "command": "python3",
      "args": ["-m", "streamrag.mcp_server"],
      "env": {
        "PYTHONPATH": "/path/to/StreamRAG"
      }
    }
  }
}
```

Then install dependencies:

```bash
pip install mcp rich psutil
```

<br/>

---

<br/>

## The Problem

Claude Code is powerful but **flies blind on code structure**. It greps for callers, guesses at dependencies, and burns the context window exploring files that turn out to be irrelevant. The question *"what breaks if I change this?"* requires expensive multi-step exploration.

## The Solution

StreamRAG maintains a **live dependency graph** that updates incrementally on every edit and exposes it as **15 native MCP tools** that Claude calls like `Read` or `Grep` — when it decides they're useful. No auto-injection, no noise. Claude **pulls** structural intelligence on demand.

**Native parser daemons** (Node.js, Rust, JVM) provide full AST parsing for 7 languages via a three-tier extraction hierarchy.

<br/>

<table>
<tr>
<td width="50%">

### &cross; Without StreamRAG

```
User: "Fix the login validation bug"

Claude: Let me explore the codebase...
  → grep for "login" (200 results)
  → Spawn explore agent
  → Read 15 files (10 irrelevant)
  → 30 turns, 863K tokens
  → Eventually finds the right files
```

<br/>

> **30 turns** &bull; **863K tokens** &bull; Burns context exploring blindly

</td>
<td width="50%">

### &check; With StreamRAG v4

```
User: "Fix the login validation bug"

Claude: [scope_task → instant file list]
  → scope_task("fix login validation")
  → 5 relevant files returned instantly
  → Read only those 5 files
  → 3 turns, ~100K tokens
  → Fix applied with full impact analysis
```

> **3 turns** &bull; **88% fewer tokens** &bull; MCP tools provide instant structural context

</td>
</tr>
</table>

<br/>

---

<br/>

<div align="center">

## Performance

</div>

<br/>

<div align="center">
<table>
<tr>
<td align="center" width="16%">
<br/>
<h2>15</h2>
<sub><b>Native MCP<br/>Tools</b></sub>
<br/><br/>
</td>
<td align="center" width="16%">
<br/>
<h2>0.05ms</h2>
<sub><b>Per Incremental<br/>Update</b></sub>
<br/><br/>
</td>
<td align="center" width="16%">
<br/>
<h2>&lt;100ms</h2>
<sub><b>Per Graph<br/>Query</b></sub>
<br/><br/>
</td>
<td align="center" width="16%">
<br/>
<h2>15K+</h2>
<sub><b>Lines of<br/>Production Code</b></sub>
<br/><br/>
</td>
<td align="center" width="16%">
<br/>
<h2>1500+</h2>
<sub><b>Tests<br/>Passing</b></sub>
<br/><br/>
</td>
<td align="center" width="16%">
<br/>
<h2>3</h2>
<sub><b>Native Parser<br/>Daemons</b></sub>
<br/><br/>
</td>
</tr>
</table>
</div>

> Full benchmark report: [`benchmarks/BENCHMARK_REPORT.md`](benchmarks/BENCHMARK_REPORT.md) | Research paper: [`paper/streamrag.tex`](paper/streamrag.tex)

<br/>

---

<br/>

<div align="center">

## Key Features

</div>

<br/>

<table>
<tr>
<td width="33%" valign="top">
<h3 align="center">15 Native MCP Tools</h3>
<p align="center">Claude calls graph tools like <code>Read</code> or <code>Grep</code> — when it decides they're useful. Pull-based, zero noise. Includes <code>scope_task</code> for instant file scoping.</p>
</td>
<td width="33%" valign="top">
<h3 align="center">Three-Tier Extraction</h3>
<p align="center">Native parser daemons → tree-sitter AST → regex fallback. Each language gets the best available parser with automatic degradation.</p>
</td>
<td width="33%" valign="top">
<h3 align="center">7 Languages</h3>
<p align="center">Python (stdlib AST), TypeScript/JSX (Node.js daemon), Rust/C/C++ (Rust daemon), Java (JVM daemon), with regex fallback for all.</p>
</td>
</tr>
<tr>
<td width="33%" valign="top">
<h3 align="center">Incremental Updates</h3>
<p align="center">Every <code>Edit</code>/<code>Write</code> triggers a silent graph patch. Semantic gating skips whitespace/comment changes — <b>0.05ms per update</b>.</p>
</td>
<td width="33%" valign="top">
<h3 align="center">Impact Analysis</h3>
<p align="center">Full blast radius of any change — direct and transitive dependents, risk scoring, breaking change detection. Before you ask.</p>
</td>
<td width="33%" valign="top">
<h3 align="center">Context Survival</h3>
<p align="center">When Claude's context window compresses, StreamRAG preserves the structural understanding. No re-exploration needed.</p>
</td>
</tr>
</table>

<br/>

---

<br/>

<div align="center">

## Quick Start

</div>

StreamRAG activates **automatically**. On your first file edit, it scans the project (up to 200 files, <7s) and builds the initial graph. After that, every edit updates incrementally.

**Claude uses graph tools automatically** — they appear in its tool palette alongside `Read`, `Grep`, and `Glob`. You can also invoke them directly:

```bash
# Check graph status
/streamrag

# Ask about code relationships
/streamrag-ask what calls process_change
```

<br/>

---

<br/>

<div align="center">

## MCP Tools

</div>

<br/>

StreamRAG exposes **15 native MCP tools** that Claude calls on demand — like any other tool in its palette.

### Navigation

| Tool | Description | Example |
|:-----|:-----------|:--------|
| `find_symbol` | Find where a function/class is defined | `find_symbol("validate")` |
| `get_callers` | Who calls / imports this | `get_callers("AuthService")` |
| `get_callees` | What does this call / import | `get_callees("login")` |
| `get_file_deps` | Forward file dependencies | `get_file_deps("auth/service.py")` |
| `get_file_rdeps` | Reverse deps (who depends on this) | `get_file_rdeps("models.py", depth=2)` |

### Analysis

| Tool | Description | Example |
|:-----|:-----------|:--------|
| `analyze_impact` | Full blast radius of a change | `analyze_impact("core/auth.py")` |
| `find_path` | Shortest dependency chain | `find_path("UserModel", "validate")` |
| `find_dead_code` | Unreachable functions and classes | `find_dead_code()` |
| `find_cycles` | Circular file dependencies | `find_cycles()` |

### Overview

| Tool | Description | Example |
|:-----|:-----------|:--------|
| **`scope_task`** | **Relevant files for a task** | `scope_task("fix login validation bug")` |
| `get_file_structure` | All entities in a file + relationships | `get_file_structure("server.py")` |
| `get_architecture` | High-level module map | `get_architecture()` |

### Smart

| Tool | Description | Example |
|:-----|:-----------|:--------|
| `ask_graph` | Natural language query | `ask_graph("how does auth connect to billing?")` |
| `session_changes` | What changed this session | `session_changes()` |
| `visualize_deps` | Mermaid / DOT dependency diagrams | `visualize_deps("auth.py", format="mermaid")` |

> **`scope_task`** is the standout feature — given a task description, it returns the exact set of relevant files with reasons. Eliminates blind exploration.

> **Name resolution** is progressive: exact match → suffix match → regex fallback.

<br/>

---

<br/>

<div align="center">

## Supported Languages

</div>

<br/>

### Three-Tier Extraction

Each language is served by the best available parser, with automatic fallback:

<div align="center">
<table>
<tr>
<th>Language</th>
<th>Tier 1: Native Daemon</th>
<th>Tier 2: Tree-sitter</th>
<th>Tier 3: Regex</th>
<th>Extensions</th>
</tr>
<tr>
<td><b>Python</b></td>
<td align="center">—</td>
<td align="center">stdlib <code>ast</code></td>
<td align="center">—</td>
<td><code>.py</code></td>
</tr>
<tr>
<td><b>TypeScript</b></td>
<td align="center">Node.js daemon</td>
<td align="center">—</td>
<td align="center">&#10003;</td>
<td><code>.ts .tsx</code></td>
</tr>
<tr>
<td><b>React/JSX</b></td>
<td align="center">Node.js daemon</td>
<td align="center">tree-sitter</td>
<td align="center">&#10003;</td>
<td><code>.jsx .tsx</code></td>
</tr>
<tr>
<td><b>JavaScript</b></td>
<td align="center">Node.js daemon</td>
<td align="center">—</td>
<td align="center">&#10003;</td>
<td><code>.js .mjs .cjs</code></td>
</tr>
<tr>
<td><b>Rust</b></td>
<td align="center">Rust daemon</td>
<td align="center">tree-sitter</td>
<td align="center">&#10003;</td>
<td><code>.rs</code></td>
</tr>
<tr>
<td><b>C++</b></td>
<td align="center">Rust daemon</td>
<td align="center">—</td>
<td align="center">&#10003;</td>
<td><code>.cpp .cc .cxx .hpp</code></td>
</tr>
<tr>
<td><b>C</b></td>
<td align="center">Rust daemon</td>
<td align="center">—</td>
<td align="center">&#10003;</td>
<td><code>.c .h .hh</code></td>
</tr>
<tr>
<td><b>Java</b></td>
<td align="center">JVM daemon</td>
<td align="center">—</td>
<td align="center">&#10003;</td>
<td><code>.java</code></td>
</tr>
</table>
</div>

**Native daemons** communicate via length-prefixed msgpack over Unix domain sockets (`~/.claude/streamrag/parsers/*.sock`). They start lazily on first use and are managed by `ParserDaemonManager` with health monitoring, PID tracking, and graceful shutdown.

<br/>

---

<br/>

<div align="center">

## How It Works

</div>

<br/>

<p align="center">
  <img src="assets/pipeline.svg" alt="StreamRAG Pipeline" width="800"/>
</p>

### The Incremental Pipeline

Traditional code intelligence rebuilds the entire index on every change. StreamRAG takes a fundamentally different approach:

```
  Edit file  →  Extract AST  →  Compute Delta  →  Patch Graph  →  Resolve Edges  →  Propagate
     │              │                │                 │                │                │
   0.00ms        0.02ms           0.01ms            0.01ms          0.01ms           0.00ms
```

1. **Extract** — Parse old and new file into entity lists (functions, classes, imports, variables)
2. **Diff** — Compute minimal delta: added, removed, modified, or renamed entities
3. **Patch** — Surgically update only affected nodes and edges
4. **Resolve** — Two-pass edge resolution links calls, imports, and inheritance across files
5. **Propagate** — Bounded propagation re-parses affected dependent files

### Edge Types

| Edge | Meaning | Example |
|:-----|:--------|:--------|
| `calls` | Function/method call | `login()` → `validate()` |
| `imports` | Import linked to definition | `from auth import validate` → `def validate` |
| `inherits` | Class inheritance | `class Admin(User)` → `class User` |
| `uses_type` | Type annotation reference | `def foo(u: User)` → `class User` |
| `decorated_by` | Decorator relationship | `@cache` → `def cache` |

### Semantic Intelligence

- **Rename detection** — Distinguishes renames from delete + add pairs using position overlap + structure hash
- **Semantic diffing** — Ignores whitespace-only and comment-only changes (zero false updates)
- **ShadowAST** — Binary-search partial parser recovers entities from broken mid-edit code
- **Confidence scoring** — Every edge gets `high` / `medium` / `low` based on resolution certainty

<br/>

---

<br/>

<div align="center">

## Integration

</div>

<br/>

StreamRAG integrates with Claude Code via an **MCP server** (15 pull-based tools) and **2 minimal hooks** (silent graph updates):

| Component | Trigger | Action |
|:----------|:--------|:-------|
| **MCP Server** | Claude calls a tool | Returns graph query results on demand |
| **PostToolUse** | `Edit` `Write` `MultiEdit` | Silent graph update (no output unless breaking change) |
| **Stop** | Session end | Serialize graph summary for context survival |

**v4 design principle**: Pull, not push. Claude decides when it needs structural data — no auto-injection, no noise.

<br/>

---

<br/>

<div align="center">

## Architecture

</div>

```
streamrag/
├── mcp_server.py          # ── MCP Server (v4) ── stdin/stdout JSON-RPC for Claude Code
├── mcp_tools/             # ── 15 Native MCP Tools ──
│   ├── __init__.py        #   Tool registry + registration
│   ├── formatting.py      #   LLM-optimized output formatters (minimal tokens)
│   ├── navigation.py      #   find_symbol, get_callers, get_callees, file_deps, file_rdeps
│   ├── analysis.py        #   analyze_impact, find_path, find_dead_code, find_cycles
│   ├── overview.py        #   get_file_structure, get_architecture, scope_task
│   ├── smart.py           #   ask_graph (NL query → tool routing)
│   ├── tracking.py        #   session_changes
│   └── visualization.py   #   visualize_deps (Mermaid/DOT)
│
├── bridge.py              # DeltaGraphBridge — incremental graph maintenance engine
├── graph.py               # LiquidGraph — node/edge storage, traversal, cycle detection
├── extractor.py           # ASTExtractor — full Python AST entity extraction
├── models.py              # Core data models (ASTEntity, GraphNode, GraphEdge, CodeChange)
├── smart_query.py         # Natural language → command router (70+ regex patterns)
├── daemon.py              # Persistent asyncio daemon (Unix domain socket IPC)
├── daemon_client.py       # Synchronous client for hooks and MCP server
│
├── storage/
│   └── memory.py          # JSON serialization, persistence at ~/.claude/streamrag/
│
├── parsers/                    # ── Native Parser Infrastructure ──
│   ├── protocol.py             # Length-prefixed msgpack wire protocol
│   ├── bridge.py               # NativeParserBridge — async socket client
│   ├── wrapper.py              # NativeExtractor — sync wrapper with tier fallback
│   └── manager.py              # ParserDaemonManager — daemon lifecycle management
│
├── languages/
│   ├── base.py            # LanguageExtractor ABC
│   ├── registry.py        # ExtractorRegistry — three-tier: native → tree-sitter → regex
│   ├── python.py          # Python (stdlib ast)
│   ├── typescript.py      # TypeScript / TSX (regex fallback)
│   ├── javascript.py      # JavaScript (regex fallback)
│   ├── react_ast.py       # React/JSX (tree-sitter)
│   ├── rust.py / rust_ast.py  # Rust (regex + tree-sitter)
│   ├── cpp.py / c.py      # C++ / C
│   └── java.py            # Java
│
└── v2/
    ├── versioned_graph.py      # Version tracking + conflict detection
    ├── bounded_propagator.py   # Priority-queue cascade prevention
    ├── shadow_ast.py           # Binary-search partial parser for broken code
    ├── debouncer.py            # Adaptive keystroke classification
    └── semantic_path.py        # FQN addressing (LEGB-like scope resolution)

parsers/                        # ── Native Parser Daemon Source ──
├── typescript/                 # Node.js daemon (TS, JSX, JS)
├── rust/                       # Rust daemon (Rust, C, C++)
└── java/                       # JVM daemon (Java, via JavaParser)
```

<br/>

---

<br/>

<div align="center">

## StreamRAG vs Grep

</div>

<br/>

| Task | StreamRAG MCP Tool | Grep/Glob |
|:-----|:------------------:|:---------:|
| "What calls this function?" | **`get_callers`** | &#10007; |
| "What files break if I change this?" | **`analyze_impact`** | &#10007; |
| "What files do I need for this task?" | **`scope_task`** | &#10007; |
| "Show dependency chain A → B" | **`find_path`** | &#10007; |
| "What does this class call?" | **`get_callees`** | &#10007; |
| "Find dead code" | **`find_dead_code`** | &#10007; |
| "Circular dependencies?" | **`find_cycles`** | &#10007; |
| "Architecture overview" | **`get_architecture`** | &#10007; |
| "Generate dependency diagram" | **`visualize_deps`** | &#10007; |
| "Find a file by name" | &#10007; | **`Glob`** |
| "Search for a string literal" | &#10007; | **`Grep`** |
| "Find a TODO comment" | &#10007; | **`Grep`** |

<br/>

---

<br/>

<div align="center">

## Research Paper

A comprehensive IEEE-format research paper is included in [`paper/streamrag.tex`](paper/streamrag.tex).

Covers the full v2 architecture, native parser daemons, three-tier extraction, real-world benchmarks (8 tasks, 3-way comparison), synthetic engine benchmarks, and formal definitions with TikZ diagrams. The v1 paper is preserved at [`paper/streamrag_v1.tex`](paper/streamrag_v1.tex).

<br/>

## License

[MIT](LICENSE) — Built by [Krrish Choudhary](https://github.com/Krrish109)

<br/>

**If StreamRAG helps you, give it a ⭐**

</div>
