<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/images/banner-dark.webp">
  <img alt="StreamRAG: A live code graph that gives AI coding tools the structure of your codebase." src=".github/images/banner-light.webp" width="100%">
</picture>

<br/><br/>

**Real-time code graph with native MCP tools that gives Claude Code structural superpowers.**

<br/>

[![Python 3.9+](https://img.shields.io/badge/python-%3E%3D3.9-3776ab?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![MIT License](https://img.shields.io/badge/license-MIT-22c55e?style=for-the-badge)](LICENSE)
[![1700+ Tests](https://img.shields.io/badge/tests-1700+_passing-8b5cf6?style=for-the-badge)](tests/)
[![7 Languages](https://img.shields.io/badge/languages-7-ec4899?style=for-the-badge)](#-supported-languages)
[![Native Parsers](https://img.shields.io/badge/native_parsers-3_daemons-06b6d4?style=for-the-badge)](#-three-tier-extraction)
[![15 MCP Tools](https://img.shields.io/badge/MCP_tools-15-f97316?style=for-the-badge)](#-mcp-tools)
[![Claude Code Plugin](https://img.shields.io/badge/claude_code-plugin-a855f7?style=for-the-badge&logo=data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iMjQiIGhlaWdodD0iMjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0ibm9uZSIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48Y2lyY2xlIGN4PSIxMiIgY3k9IjEyIiByPSIxMCIgZmlsbD0id2hpdGUiLz48L3N2Zz4=)](#quick-install)

<br/>

<h3>
<code>15</code> MCP tools &nbsp;&bull;&nbsp; <code>0.05ms</code> per update &nbsp;&bull;&nbsp; <code>1700+</code> tests passing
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

If you want to add StreamRAG as a standalone MCP server (without the plugin), add the config below to your tool's MCP configuration file.

**Claude Code** — add to your project's `.mcp.json`:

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

**Cursor** — add to `~/.cursor/mcp.json` (global) or `.cursor/mcp.json` (per-project):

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
User: "What depends on contextManager?"

Claude: Let me explore the codebase...
  → Read files one by one
  → Trace imports across modules
  → 14 turns, 486K tokens, 83s
  → 100% accuracy after exhaustive search
```

<br/>

> **14 turns** &bull; **486K tokens** &bull; Burns context exploring blindly

</td>
<td width="50%">

### &check; With StreamRAG

```
User: "What depends on contextManager?"

Claude: [get_callers → instant graph query]
  → get_callers("contextManager")
  → Dependency chain returned instantly
  → 13 turns, 232K tokens, 56s
  → 100% accuracy with half the tokens
```

> **13 turns** &bull; **52% fewer tokens** &bull; **33% faster** &bull; MCP tools eliminate blind exploration

</td>
</tr>
</table>

> *Real Sonnet benchmark on [Incredible-Voice](https://github.com) (18K LOC, TypeScript + Rust, Tauri 2) — see full report below.*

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
<h2>20K+</h2>
<sub><b>Lines of<br/>Production Code</b></sub>
<br/><br/>
</td>
<td align="center" width="16%">
<br/>
<h2>1700+</h2>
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

> Benchmark details in [Results](#benchmark-results) below | Research paper: [`paper/streamragd.tex`](paper/streamragd.tex)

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
| **PostToolUse** | `Edit` `Write` `MultiEdit` | Semantic gating → silent graph update (skips whitespace/comment-only changes) |
| **Stop** | Session end | Serialize graph summary for context survival |

**Design principle**: Pull, not push. Claude decides when it needs structural data — no auto-injection, no noise.

<br/>

---

<br/>

<div align="center">

## Architecture

</div>

```
streamrag/
├── mcp_server.py          # ── MCP Server ── stdin/stdout JSON-RPC for Claude Code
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
├── bridge/                # ── Incremental Graph Engine ──
│   ├── _original.py       #   DeltaGraphBridge — core incremental maintenance engine
│   ├── processor.py       #   Graph processing pipeline
│   ├── constants.py       #   Bridge constants
│   ├── edge_creator.py    #   Edge creation logic
│   ├── edge_resolver.py   #   Edge resolution logic
│   ├── external_detector.py   # External name detection
│   └── node_finder.py     #   Node finding logic
│
├── graph.py               # LiquidGraph — node/edge storage, traversal, cycle detection
├── extractor.py           # ASTExtractor — full Python AST entity extraction
├── models.py              # Core data models (ASTEntity, GraphNode, GraphEdge, CodeChange)
├── smart_query.py         # Natural language → command router (70+ regex patterns)
├── daemon.py              # Persistent asyncio daemon (Unix domain socket IPC)
├── daemon_client.py       # Synchronous client for hooks and MCP server
├── formatting.py          # Output formatting utilities
│
├── gating/                # ── Semantic Gating ──
│   ├── injection_gate.py  #   Skip whitespace/comment-only changes (zero false updates)
│   └── feedback.py        #   Feedback mechanism for gate decisions
│
├── agent/                 # ── Agent Integration ──
│   └── context_builder.py #   Context building for agent operations
│
├── embeddings/            # ── Vector Search ──
│   ├── model.py           #   Embedding model (fastembed)
│   ├── index.py           #   Embedding index
│   ├── cluster.py         #   Embedding clustering
│   └── scorer.py          #   Similarity scoring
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
│   ├── builtins.py        # Per-language builtin/stdlib filter sets
│   ├── regex_base.py      # Base regex extractor class
│   ├── python.py          # Python (stdlib ast)
│   ├── typescript.py      # TypeScript / TSX (regex fallback)
│   ├── javascript.py      # JavaScript (regex fallback)
│   ├── react.py / react_ast.py   # React/JSX (regex + tree-sitter)
│   ├── rust.py / rust_ast.py     # Rust (regex + tree-sitter)
│   ├── cpp.py / c.py      # C++ / C (regex)
│   └── java.py            # Java (regex)
│
└── v2/
    ├── operations.py           # Graph operations
    ├── versioned_graph.py      # Version tracking + conflict detection
    ├── bounded_propagator.py   # Priority-queue cascade prevention
    ├── shadow_ast.py           # Binary-search partial parser for broken code
    ├── debouncer.py            # Adaptive keystroke classification
    ├── semantic_path.py        # FQN addressing (LEGB-like scope resolution)
    ├── context_stabilizer.py   # Context window compression handling
    └── hierarchical_graph.py   # Hierarchical scope tracking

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

## Benchmark Results

</div>

<br/>

Evaluated on [Incredible-Voice](https://github.com) — an 18K LOC production app (TypeScript + Rust, Tauri 2) — across 10 cross-language code understanding tasks spanning dependency analysis, impact analysis, architecture tracing, and cross-module understanding. Model: **Claude Sonnet 4.5**.

<div align="center">
<table>
<tr>
<th>Metric</th>
<th>Without StreamRAG</th>
<th>With StreamRAG</th>
<th>Delta</th>
</tr>
<tr>
<td><b>Accuracy</b></td>
<td align="center">73%</td>
<td align="center">78%</td>
<td align="center"><b>+5.0pp</b></td>
</tr>
<tr>
<td><b>Total Time</b></td>
<td align="center">966s</td>
<td align="center">821s</td>
<td align="center"><b>15% faster</b></td>
</tr>
<tr>
<td><b>Total Cost</b></td>
<td align="center">$6.64</td>
<td align="center">$5.87</td>
<td align="center"><b>11.6% saved</b></td>
</tr>
<tr>
<td><b>Tests at 100%</b></td>
<td align="center">3/10</td>
<td align="center">5/10</td>
<td align="center"><b>+2</b></td>
</tr>
</table>
</div>

**Best improvements by category:**

| Category | Accuracy Delta | Standout |
|:---------|:---:|:---|
| Cross-Module Understanding | **+25pp** | 75% → 100% — found all persistence mechanisms & Tauri IPC bridges |
| Impact Analysis | +0pp | Matched accuracy; LLM refactor impact +20pp on individual test |
| Dependency Analysis | +0pp | context_manager_chain: **52% fewer tokens**, 33% faster at 100% |
| Architecture Tracing | +0pp | voice_pipeline: 20% faster, 21% fewer tokens |

> Full benchmark data: [`benchmarks/`](benchmarks/) | Research paper: [`paper/streamragd.tex`](paper/streamragd.tex)

<br/>

---

<br/>

<div align="center">

## Research Paper

An IEEE-format research paper is included in [`paper/streamragd.tex`](paper/streamragd.tex) covering the full architecture, native parser daemons, three-tier extraction, MCP tools, real-world benchmarks (10 tasks across 4 categories), and formal definitions with diagrams.

<br/>

## License

[MIT](LICENSE) — Built by [Krrish Choudhary](https://github.com/Krrish109)

<br/>

**If StreamRAG helps you, give it a ⭐**

</div>
