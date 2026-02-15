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

All 715 tests should pass.

## Architecture: Language Extractors

- **Base class**: `streamrag/languages/base.py` — `LanguageExtractor` ABC
- **Registry**: `streamrag/languages/registry.py` — factory functions prefer tree-sitter AST extractors, fall back to regex
- **Builtins**: `streamrag/languages/builtins.py` — per-language builtin/common-method filter sets

### Extractor hierarchy

| Language   | AST (preferred)              | Regex (fallback)         |
|------------|------------------------------|--------------------------|
| Python     | `ast` module (built-in)      | —                        |
| React/TSX  | `react_ast.py` (tree-sitter) | `react.py`               |
| Rust       | `rust_ast.py` (tree-sitter)  | `rust.py`                |
| TypeScript | —                            | `typescript.py` (regex)  |
| JavaScript | —                            | `javascript.py` (regex)  |
| C/C++/Java | —                            | regex-based              |

The registry uses `_create_react_extractor()` and `_create_rust_extractor()` to auto-detect tree-sitter availability and fall back gracefully.
