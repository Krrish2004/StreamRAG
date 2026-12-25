# StreamRAG

## Layout

| Path | What |
|---|---|
| `streamrag/daemon.py` | One background process per project; owns the graph, answers everything |
| `streamrag/mcp_server.py`, `mcp_tools/` | MCP tools; they run inside the daemon through `mcp_tools/host.py` |
| `streamrag/bridge/_original.py` | Turns file changes into graph changes and resolves names |
| `streamrag/bridge/js_modules.py` | Follows JavaScript and TypeScript imports |
| `streamrag/extractor.py` | Python extraction |
| `streamrag/tui/` | Dashboard: `data` → `layout` → `scene` (3D) → `picture` → `views`, driven by `app` |
| `streamrag/cli.py`, `scripts/launch.py`, `bin/streamrag` | Commands, and the launcher that installs dependencies |

How the parts work together: `docs/architecture/README.md`. Its figures come from `figures/build.py` there.

The plugin runs straight from this repository (`source: "./"` in the marketplace file): there is no second copy.

## Testing

```bash
python -m pytest tests/ -q
python benchmarks/accuracy/run.py    # after changing extraction or resolution
```

Tests use a temporary home folder and never touch `~/.claude`. After changing `parsers/typescript/src`, run
`npm run build` there and commit `dist/server.js`: users have no build step.

Keep the version equal in `streamrag/__init__.py`, `pyproject.toml` and both files in `.claude-plugin/`.

## Architecture: Language Extractors

- **Base class**: `streamrag/languages/base.py` — `LanguageExtractor` ABC
- **Registry**: `streamrag/languages/registry.py` — factory functions prefer native parser daemons, fall back to tree-sitter or regex
- **Builtins**: `streamrag/languages/builtins.py` — per-language builtin/common-method filter sets
- **Native parsers**: `streamrag/parsers/` — protocol, bridge, wrapper, and daemon manager for native AST parser daemons

### Extractor hierarchy

| Language   | Native daemon (preferred)        | AST (fallback)               | Regex (fallback)         |
|------------|----------------------------------|------------------------------|--------------------------|
| Python     | —                                | `ast` module (built-in)      | —                        |
| React/TSX  | `typescript.sock` (Node.js)      | `react_ast.py` (tree-sitter) | `react.py`               |
| TypeScript | `typescript.sock` (Node.js)      | —                            | `typescript.py` (regex)  |
| JavaScript | `typescript.sock` (Node.js)      | —                            | `javascript.py` (regex)  |
| Rust       | `rust.sock` (Rust binary)        | `rust_ast.py` (tree-sitter)  | `rust.py`                |
| C++        | `rust.sock` (Rust binary)        | —                            | `cpp.py` (regex)         |
| C          | `rust.sock` (Rust binary)        | —                            | `c.py` (regex)           |
| Java       | `java.sock` (JVM)               | —                            | `java.py` (regex)        |

The registry wraps each extractor in a `NativeExtractor` (from `streamrag/parsers/wrapper.py`) that delegates to a native parser daemon via `NativeParserBridge`, falling back to the tree-sitter or regex extractor when the daemon is unavailable. The `ParserDaemonManager` (from `streamrag/parsers/manager.py`) handles daemon lifecycle. Python stays with stdlib `ast` (no native daemon needed).

### Native parser daemons

| Daemon       | Socket                                      | Languages                     | Source                    |
|--------------|---------------------------------------------|-------------------------------|---------------------------|
| Node.js      | `~/.claude/streamrag/parsers/typescript.sock`| TS, TSX, JSX, JS, MJS, CJS   | `parsers/typescript/`     |
| Rust binary  | `~/.claude/streamrag/parsers/rust.sock`      | RS, C, CPP, CC, CXX, H, HPP  | `parsers/rust/`           |
| JVM          | `~/.claude/streamrag/parsers/java.sock`      | JAVA                          | `parsers/java/`           |
