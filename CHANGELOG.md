# Changelog

## v3.0.0

### Added
- Dashboard: `streamrag tui`, with a 3D map of the project, hotspots, risks and a live feed of agent activity
- Codex and Antigravity CLI support, `install.sh`, and `streamrag setup | status | doctor | split`
- Reproducible accuracy and speed benchmarks in `benchmarks/`
- Architecture guide in `docs/architecture/`, with figures modelled in Sculta
- Works out of the box: dependencies install themselves into a private environment on first start

### Fixed
- The MCP server failed to start from a plugin install, and with version 2 of the `mcp` package
- Answers could be stale: files are now compared with the graph before every answer
- JavaScript and TypeScript imports were matched by name instead of followed. F1 on hono rose from .75 to .98
- `new X()`, `this.method()`, inherited methods and script-level calls were missed in TypeScript
- Python: imports, annotated and assigned types, `self` attributes and `super()` now lead to the right method
- Import lines crowded real callers out of `get_callers`
- A restarting daemon could delete its successor's socket, leaving it unreachable
- The bundled agent guidance pointed at a script that read an outdated graph

### Changed
- Python 3.10 or newer is required, as the `mcp` package does
- A 1,002-file project answers its first question in milliseconds instead of seconds
- Compiled Rust output, macOS-only binaries, `node_modules` and a duplicate copy of the plugin are no longer
  in the repository. The TypeScript parser ships as one file

## v2.1.0 (unreleased)

### Added
- Colorful terminal output using Rich library
- Category-based color scheme for nodes, edges, files, and stats
- Rich Table formatting for stats and summary displays
- Rich Tree formatting for callers/callees relationships
- Rich Panel formatting for entity details and impact analysis
- Graceful fallback to plain text when Rich unavailable
- `--no-color` flag to disable colored output
- `STREAMRAG_NO_COLOR` and `NO_COLOR` environment variable support

### Changed
- `scripts/query_graph.py` commands now use Rich formatters for better visual output
- Test assertions updated to match new Rich panel format

## v2.0.0

**83 files changed, 11,491 insertions, 288 deletions | 1,020 tests (up from ~870)**

### Native AST Parser Daemons

Replaced tree-sitter and regex fallbacks with native AST parser daemons that run as persistent Unix socket services, providing faster and more accurate entity extraction.

| Daemon | Socket | Languages | Source |
|--------|--------|-----------|--------|
| Node.js (TypeScript Compiler API) | `typescript.sock` | TS, TSX, JSX, JS, MJS, CJS | `parsers/typescript/` |
| Rust (syn + libclang) | `rust.sock` | Rust, C, C++ (.rs, .c, .cpp, .cc, .cxx, .h, .hpp, .hh) | `parsers/rust/` |
| JVM (JavaParser) | `java.sock` | Java | `parsers/java/` |

- **msgpack IPC protocol** (`streamrag/parsers/protocol.py`) for fast serialization over Unix sockets
- **`NativeParserBridge`** (`streamrag/parsers/bridge.py`) — socket client with content-hash caching; skips re-parsing unchanged files
- **`NativeExtractor`** wrapper (`streamrag/parsers/wrapper.py`) — delegates to native daemon, falls back to tree-sitter/regex when daemon is unavailable
- **`ParserDaemonManager`** (`streamrag/parsers/manager.py`) — lifecycle management: auto-start, health checks, graceful shutdown
- **Registry integration** (`streamrag/languages/registry.py`) — `create_default_registry()` now wraps every extractor in `NativeExtractor` with the appropriate daemon socket

### React/TSX Full AST Extractor

- **`streamrag/languages/react_ast.py`** — 934-line tree-sitter-based extractor for React/TSX with:
  - JSX component usage tracking (detects `<Component />` as calls)
  - Hook dependency extraction (`useState`, `useEffect`, `useMemo`, etc.)
  - Higher-order component and `forwardRef`/`memo` pattern detection
  - Proper scope nesting for arrow functions, class methods, and nested components
- **`streamrag/languages/react.py`** — regex-based React extractor as fallback

### Rust Full AST Extractor

- **`streamrag/languages/rust_ast.py`** — 922-line tree-sitter-based extractor for Rust with:
  - `impl` block method scoping (`StructName::method`)
  - Trait implementation detection and `inherits` edges
  - Macro invocation tracking (`vec!`, `println!`, etc.)
  - Attribute/decorator extraction (`#[derive(...)]`, `#[command]`, etc.)
  - Generic type reference resolution

### Daemon Enhancements

#### File Watcher (mtime-based polling)
- **`_file_watch_loop`** — polls filesystem every 2s with exponential backoff on errors
- **`_scan_for_file_changes`** — detects new, modified, and deleted files; caps at 20 changes per cycle to avoid blocking; sorts by mtime descending so most recent changes are processed first; overflow files are re-detected on the next cycle
- **`handle_rescan`** command — loops until all files are processed (not limited by per-cycle cap); clears workspace cache on rescan
- **Debounce flush loop** — 500ms inactivity buffer for rapid successive edits

#### Session Management
- Multi-session daemon support with per-session bridge snapshots
- Session state persistence and restore across daemon restarts

#### Change Propagation
- Bounded propagation queue with depth-limited BFS for transitive impact
- Context stabilizer for filtering low-signal edges

### Accuracy Improvements

#### Convention Resolvers (`streamrag/convention_resolvers.py`)
- **`TauriCommandResolver`** — resolves TS `invoke('get_users')` to Rust `#[command] fn get_users` with camelCase-to-snake_case conversion
- **`BarrelReExportResolver`** — resolves imports from barrel files (`index.ts`, `__init__.py`, `mod.rs`) to actual definitions; uses trailing `/` in directory matching to prevent partial name collisions
- **`ConventionResolverRegistry`** — chains resolvers, first match wins; integrated into `DeltaGraphBridge._find_target_node()`

#### LLM Query Fallback (`streamrag/smart_query.py`)
- When regex patterns don't match a natural language query, falls back to Claude API to translate the query into graph operations
- **System prompt** separation for better instruction following
- **Prompt injection prevention** — XML tag sanitization on user input
- **10s timeout** on API calls; hidden error details in user-facing messages
- **`_ensure_query_graph()`** DRY helper eliminates 5 duplicated sys.path blocks
- **`_strip_code_fences()`** — only strips first/last fence lines (preserves inner content)
- **Empty response guard** — handles `response.content = []` without IndexError
- **`STREAMRAG_LLM_MODEL`** env var for model override

#### Confidence-Filtered Cycle Detection (`streamrag/graph.py`)
- **`CONFIDENCE_ORDER`** — `{high: 3, medium: 2, low: 1, none: 0}`
- **`find_cycles(min_confidence=, import_backed_only=)`** — filters edges below confidence threshold; `import_backed_only=True` requires actual import edges between files (not just name coincidence)
- **`--strict` mode** in `cmd_cycles` — sets `min_confidence="high"` + `import_backed_only=True`
- **`--min-confidence <level>`** flag for manual threshold control
- Warning when `--strict` and `--min-confidence` are used together (strict overrides)
- Edges without a `confidence` property default to `"medium"` for backward compatibility

#### Direct vs Transitive Impact Separation (`streamrag/bridge.py`)
- **`_collect_direct_dependents()`** — Phase 1+2: dependency index + cross-file edge lookup; returns `(direct_set, queue)` pre-seeded for BFS
- **`_transitive_bfs()`** — Phase 3: follows incoming edges (callers of callers) up to `max_depth`
- **`get_affected_files(direct_only=True)`** — returns only immediate dependents
- **`get_affected_files_structured()`** — returns `{"direct": [...], "transitive": [...]}`
- **`cmd_impact --direct-only`** flag in query_graph
- Warning when `--max-depth` used with `--direct-only` (depth is ignored in direct-only mode)

#### Dead Code False Positive Reduction

- **Framework entry decorators** (`FRAMEWORK_ENTRY_DECORATORS` in models.py) — 20+ decorator suffixes across Python, Rust, Java, JS frameworks; suffix-matched so `@app.route` matches `route`; `entry_decorators=set()` disables exclusion
- **Workspace boundaries** (`streamrag/workspace.py`) — detects monorepo workspace roots via manifest files (`package.json`, `Cargo.toml`, `pyproject.toml`, `go.mod`, `pom.xml`, `build.gradle`); dead code analysis scoped to workspace; 30s TTL cache invalidated on rescan
- **Glob exclude patterns** — `find_dead_code(exclude_patterns=["public/*.js", "vendor/**"])` skips matching files; multiple patterns supported

#### Similarity & LLM Resolution (`streamrag/similarity.py`)
- Structural similarity scoring for entity matching across files
- LLM-assisted resolution for ambiguous cross-file references

### Command Enhancements (`scripts/query_graph.py`)

- **`cmd_impact`** — structured output with separate Direct/Transitive sections; `--direct-only` and `--max-depth N` flags
- **`cmd_cycles`** — `--strict`, `--min-confidence <level>`, `--include-tests` flags
- **`cmd_dead`** — workspace-aware, decorator-aware, glob exclusion support
- **`cmd_rescan`** — path normalization with `os.path.abspath()`; daemon-based rescan
- **`cmd_summary`** — architecture overview with file counts, hot spots, cross-file edge analysis
- **`cmd_visualize`** — dependency graph visualization

### New Modules

| Module | Lines | Purpose |
|--------|-------|---------|
| `streamrag/convention_resolvers.py` | 226 | Cross-language edge resolution |
| `streamrag/workspace.py` | 93 | Monorepo workspace detection |
| `streamrag/similarity.py` | 216 | Structural similarity scoring |
| `streamrag/languages/react_ast.py` | 934 | React/TSX tree-sitter extractor |
| `streamrag/languages/rust_ast.py` | 922 | Rust tree-sitter extractor |
| `streamrag/languages/react.py` | 186 | React regex fallback extractor |
| `streamrag/parsers/bridge.py` | 118 | Native parser socket client |
| `streamrag/parsers/wrapper.py` | 149 | NativeExtractor with fallback |
| `streamrag/parsers/manager.py` | 214 | Daemon lifecycle management |
| `streamrag/parsers/protocol.py` | 39 | msgpack IPC protocol |
| `parsers/typescript/` | — | Node.js TS compiler daemon |
| `parsers/rust/` | — | Rust syn + libclang daemon |
| `parsers/java/` | — | JVM JavaParser daemon |

### Test Coverage

40 new test files, 1,020 total tests (up from ~870):

- Native parser integration: `test_typescript_native.py`, `test_rust_native.py`, `test_c_native.py`, `test_cpp_native.py`, `test_java_native.py`
- Parser infrastructure: `test_parser_bridge.py`, `test_parser_cache.py`, `test_parser_manager.py`, `test_parser_protocol.py`, `test_native_wrapper.py`, `test_native_wiring.py`
- React/TSX: `test_react_ast_extractor.py`, `test_react_ast_accuracy.py`, `test_react_extractor.py`, `test_react_registry_fallback.py`
- Accuracy features: `test_convention_resolvers.py`, `test_cycle_confidence.py`, `test_dead_code_v3.py`, `test_impact_structured.py`, `test_workspace.py`, `test_similarity.py`, `test_llm_query.py`, `test_llm_resolution.py`
- Daemon features: `test_file_watcher.py`, `test_daemon_debouncer.py`, `test_daemon_propagation.py`, `test_daemon_sessions.py`, `test_daemon_stabilizer.py`
- Bridge/operations: `test_bridge_op_batch.py`, `test_bridge_semantic.py`
