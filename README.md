<div align="center">

<img src="assets/logo.svg" alt="StreamRAG" width="700"/>

<br/><br/>

**Real-time incremental code graph that gives Claude Code structural superpowers.**

<br/>

[![Python 3.9+](https://img.shields.io/badge/python-%3E%3D3.9-3776ab?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![MIT License](https://img.shields.io/badge/license-MIT-22c55e?style=for-the-badge)](LICENSE)
[![897 Tests](https://img.shields.io/badge/tests-897_passing-8b5cf6?style=for-the-badge)](tests/)
[![7 Languages](https://img.shields.io/badge/languages-7-ec4899?style=for-the-badge)](#-supported-languages)
[![Native Parsers](https://img.shields.io/badge/native_parsers-3_daemons-06b6d4?style=for-the-badge)](#-three-tier-extraction)
[![Claude Code Plugin](https://img.shields.io/badge/claude_code-plugin-f97316?style=for-the-badge&logo=data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iMjQiIGhlaWdodD0iMjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0ibm9uZSIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48Y2lyY2xlIGN4PSIxMiIgY3k9IjEyIiByPSIxMCIgZmlsbD0id2hpdGUiLz48L3N2Zz4=)](#quick-install)

<br/>

<h3>
<code>0.05ms</code> per update &nbsp;&bull;&nbsp; <code>47%</code> fewer tokens &nbsp;&bull;&nbsp; <code>892</code> tests passing
</h3>

</div>

<br/>

---

<br/>

<div align="center">

## Quick Install

</div>

```bash
claude plugin marketplace add Krrish109/StreamRAG
claude plugin install streamrag@streamrag
```

> **That's it.** Restart Claude Code — StreamRAG activates automatically on every session. No config needed.

<br/>

---

<br/>

## The Problem

Claude Code is powerful but **flies blind on code structure**. It greps for callers, guesses at dependencies, and can't reliably answer *"what breaks if I change this?"*

For large codebases, this means wasted context window on exploration and missed dependencies on refactors.

## The Solution

StreamRAG maintains a **live dependency graph** that updates incrementally on every edit. Instead of re-scanning the whole project, it computes the minimal AST diff and surgically patches only the changed nodes and edges. **Native parser daemons** (Node.js, Rust, JVM) provide full AST parsing for 7 languages via a three-tier extraction hierarchy.

<br/>

<table>
<tr>
<td width="50%">

### &cross; Without StreamRAG

```
User: "How does the integration registry work?"

Claude: Let me search for that...
  → 28 turns of file exploration
  → 1.47M tokens consumed
  → Reads 11 files manually
  → Takes 136 seconds
  → 100% accuracy (eventually)
```

<br/>

> **28 turns** &bull; **1.47M tokens** &bull; Burns context window on file-by-file exploration

</td>
<td width="50%">

### &check; With StreamRAG v2

```
User: "How does the integration registry work?"

Claude: [graph lookup + trace]
  → 2 turns, instant dependency map
  → 65K tokens consumed (96% less)
  → References 18 files from graph
  → Takes ~4 seconds
  → 100% accuracy
```

> **2 turns** &bull; **96% fewer tokens** &bull; Graph provides cross-file deps directly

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
<h2>0.05ms</h2>
<sub><b>Per Incremental<br/>Update</b></sub>
<br/><br/>
</td>
<td align="center" width="16%">
<br/>
<h2>47%</h2>
<sub><b>Fewer Tokens<br/>vs No Plugin</b></sub>
<br/><br/>
</td>
<td align="center" width="16%">
<br/>
<h2>96%</h2>
<sub><b>Token Reduction<br/>on Arch Traces</b></sub>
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
<h2>892</h2>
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

### Real-World Benchmark (8 code understanding tasks, Claude CLI)

| Metric | No Plugin | StreamRAG v1 | StreamRAG v2 |
|:-------|:---------:|:------------:|:------------:|
| **Avg Accuracy** | **95%** | 72% | 88% |
| **Total Tokens** | 2.76M | 3.10M | **1.47M** |
| **Total Turns** | 85 | 105 | **69** |
| **Total Cost** | **$3.46** | $3.93 | $4.00 |

**v2 vs v1**: +16pp accuracy, 2.3x faster, 53% fewer tokens, 34% fewer turns.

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
<h3 align="center">Three-Tier Extraction</h3>
<p align="center">Native parser daemons → tree-sitter AST → regex fallback. Each language gets the best available parser with automatic degradation.</p>
</td>
<td width="33%" valign="top">
<h3 align="center">Native Parser Daemons</h3>
<p align="center">Persistent Node.js, Rust, and JVM processes provide full AST parsing over msgpack Unix sockets — crash-isolated and independently upgradable.</p>
</td>
<td width="33%" valign="top">
<h3 align="center">7 Languages</h3>
<p align="center">Python (stdlib AST), TypeScript/JSX (Node.js daemon), Rust/C/C++ (Rust daemon), Java (JVM daemon), with regex fallback for all.</p>
</td>
</tr>
<tr>
<td width="33%" valign="top">
<h3 align="center">Incremental Updates</h3>
<p align="center">Every <code>Edit</code>/<code>Write</code> triggers a surgical graph patch. Semantic gating skips whitespace/comment changes — <b>0.05ms per update</b>.</p>
</td>
<td width="33%" valign="top">
<h3 align="center">16 Query Commands</h3>
<p align="center">Callers, callees, impact analysis, dead code, cycles, shortest path, exports, natural language queries, and more.</p>
</td>
<td width="33%" valign="top">
<h3 align="center">Proactive Intelligence</h3>
<p align="center">Automatic cycle detection, dead code warnings, and breaking change alerts on every edit — <b>before you ask</b>.</p>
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

```bash
# Check graph status
/streamrag

# Ask about code relationships
/streamrag-ask what calls process_change

# Get context for a specific file (auto-invoked by Claude)
/streamrag-context
```

<br/>

---

<br/>

<div align="center">

## Query Reference

</div>

<br/>

| Command | Description | Example |
|:--------|:-----------|:--------|
| `callers <name>` | Who calls / imports / inherits this | `callers validate` |
| `callees <name>` | What does this entity call / import | `callees AuthService` |
| `deps <file>` | Forward file dependencies | `deps auth/service.py` |
| `rdeps <file>` | Reverse deps (what depends on this) | `rdeps models.py` |
| `impact <file>` | Transitive impact analysis | `impact core/auth.py` |
| `dead` | Find unused functions and classes | `dead --all` |
| `cycles` | Detect circular file dependencies | `cycles` |
| `path <src> <dst>` | Shortest dependency chain | `path UserModel validate` |
| `file <file>` | All entities in a file | `file server.py` |
| `entity <name>` | Full detail for an entity | `entity DeltaGraphBridge` |
| `search <regex>` | Find entities by pattern | `search "test_.*"` |
| `exports <file>` | Module exports (`__all__`) | `exports utils.py` |
| `stats` | Graph statistics | `stats` |
| `ask "<question>"` | Natural language query | `ask "what calls foo"` |
| `visualize <file>` | Generate Mermaid / DOT diagrams | `visualize --format mermaid` |
| `summary` | Architecture overview | `summary` |

> **Name resolution** is progressive: exact match → suffix match → regex fallback.
> Use bare names (`callers foo`), qualified names (`callers Bar.foo`), or patterns (`search "test_.*"`).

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

## Hook Integration

</div>

<br/>

StreamRAG plugs into Claude Code via four transparent hooks:

| Hook | Trigger | Action |
|:-----|:--------|:-------|
| **PostToolUse** | `Edit` `Write` `MultiEdit` | Incremental graph update + proactive warnings |
| **PreToolUse** | `Read` | Inject callers, deps, affected files into context |
| **PreToolUse** | `Task` `Grep` | Redirect relationship queries to graph |
| **Stop** | Session end | Serialize graph summary for persistence |

<br/>

---

<br/>

<div align="center">

## Architecture

</div>

```
streamrag/
├── bridge.py              # DeltaGraphBridge — incremental graph maintenance engine
├── graph.py               # CodeGraph — node/edge storage, traversal, cycle detection
├── extractor.py           # ASTExtractor — full Python AST entity extraction
├── models.py              # Core data models (ASTEntity, GraphNode, GraphEdge, CodeChange)
├── smart_query.py         # Natural language → command router (30+ regex patterns)
├── daemon.py              # Persistent asyncio daemon (Unix domain socket IPC)
├── daemon_client.py       # Synchronous client for hook scripts
│
├── storage/
│   └── memory.py          # JSON serialization, persistence at ~/.claude/streamrag/
│
├── agent/
│   └── context_builder.py # Rich context formatting for pre-read hook injection
│
├── parsers/                    # ── Native Parser Infrastructure (v2) ──
│   ├── protocol.py             # Length-prefixed msgpack wire protocol
│   ├── bridge.py               # NativeParserBridge — async socket client
│   ├── wrapper.py              # NativeExtractor — sync wrapper with tier fallback
│   └── manager.py              # ParserDaemonManager — daemon lifecycle management
│
├── languages/
│   ├── base.py            # LanguageExtractor ABC
│   ├── registry.py        # ExtractorRegistry — three-tier: native → tree-sitter → regex
│   ├── regex_base.py      # RegexExtractor — shared infrastructure for non-Python
│   ├── python.py          # Python (stdlib ast)
│   ├── typescript.py      # TypeScript / TSX (regex fallback)
│   ├── javascript.py      # JavaScript (regex fallback)
│   ├── react_ast.py       # React/JSX (tree-sitter, 1063 LOC)
│   ├── rust.py            # Rust (regex fallback)
│   ├── rust_ast.py        # Rust (tree-sitter, 387 LOC)
│   ├── cpp.py             # C++
│   ├── c.py               # C
│   └── java.py            # Java
│
└── v2/
    ├── versioned_graph.py      # Version tracking + conflict detection
    ├── hierarchical_graph.py   # HOT/WARM/COLD zone management
    ├── bounded_propagator.py   # Priority-queue cascade prevention
    ├── shadow_ast.py           # Binary-search partial parser for broken code
    ├── operations.py           # Fine-grained invertible operations (8 types)
    ├── debouncer.py            # Adaptive keystroke classification (9 rules)
    ├── context_stabilizer.py   # Flicker prevention for rapid edits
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

| Task | StreamRAG | Grep/Glob |
|:-----|:---------:|:---------:|
| "What calls this function?" | **`callers <name>`** | &#10007; |
| "What files break if I change this?" | **`impact <file>`** | &#10007; |
| "Show dependency chain A → B" | **`path <src> <dst>`** | &#10007; |
| "What does this class inherit?" | **`callees <name>`** | &#10007; |
| "Find dead code" | **`dead`** | &#10007; |
| "Circular dependencies?" | **`cycles`** | &#10007; |
| "Architecture overview" | **`summary`** | &#10007; |
| "Find a file by name" | &#10007; | **`glob`** |
| "Search for a string literal" | &#10007; | **`grep`** |
| "Find a TODO comment" | &#10007; | **`grep`** |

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
