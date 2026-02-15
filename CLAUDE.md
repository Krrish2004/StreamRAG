# StreamRAG

## Important: Working Directory

All changes must be made in `/Users/krrish/StreamRAG/` only. Do not modify files in the plugin folder (`~/.claude/streamrag/StreamRAG/`) or anywhere else outside this directory.

## Deployment: Copying to Claude Code Plugin Directory

StreamRAG source lives at `/Users/krrish/StreamRAG/` but the Claude Code plugin runs from a separate copy at `/Users/krrish/.claude/streamrag/StreamRAG/`. After modifying any source files, you **must** copy the changed files to the plugin directory for changes to take effect:

```bash
cp /Users/krrish/StreamRAG/<changed-file> /Users/krrish/.claude/streamrag/StreamRAG/<changed-file>
```

Common files that need copying after changes:

```bash
# Language extractors
cp streamrag/languages/rust_ast.py   ~/.claude/streamrag/StreamRAG/streamrag/languages/rust_ast.py
cp streamrag/languages/react_ast.py  ~/.claude/streamrag/StreamRAG/streamrag/languages/react_ast.py
cp streamrag/languages/registry.py   ~/.claude/streamrag/StreamRAG/streamrag/languages/registry.py

# Core modules
cp streamrag/models.py               ~/.claude/streamrag/StreamRAG/streamrag/models.py
cp streamrag/languages/builtins.py   ~/.claude/streamrag/StreamRAG/streamrag/languages/builtins.py
cp streamrag/languages/base.py       ~/.claude/streamrag/StreamRAG/streamrag/languages/base.py
```

Or to copy everything at once:

```bash
rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' \
  /Users/krrish/StreamRAG/streamrag/ /Users/krrish/.claude/streamrag/StreamRAG/streamrag/
```

## Testing

```bash
cd /Users/krrish/StreamRAG
python -m pytest tests/ -x -q
```

All 868 tests should pass.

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
