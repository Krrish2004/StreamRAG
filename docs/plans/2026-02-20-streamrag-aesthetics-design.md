# StreamRAG Aesthetics Enhancement Design

**Date:** 2026-02-20
**Status:** Approved
**Goal:** Improve the visual aesthetics of StreamRAG output in Claude Code with colors and better formatting

## Overview

StreamRAG currently outputs plain monochrome text via Python `print()` statements. This design adds colorful, well-formatted output using the Rich library for terminal rendering, making StreamRAG more visually appealing and easier to read in Claude Code.

## User Requirements

Based on user preferences:
- **Priority:** Improve both stats displays and query results equally
- **Color scheme:** Category-based (different colors for nodes, edges, files, stats)
- **Icons:** No icons - color and formatting only
- **Format:** Mix of tables for stats, tree structures for relationships, inline for queries

## Approach: Rich Library

Selected **Rich** Python library for terminal formatting over alternatives (raw ANSI, Colorama) because:
- Professional, polished output that looks great in Claude Code
- Handles tables, trees, and color themes automatically
- Easy to maintain with declarative API
- Worth the ~500KB dependency for the value it provides

## Color Scheme & Theme

**Category-Based Color Palette:**
- **Nodes** (functions, classes, variables): `cyan` - code entities
- **Edges** (calls, imports, inherits): `yellow` - relationships
- **Files** (file paths): `green` - file system
- **Stats** (numbers, percentages): `bright_blue` - metrics
- **Success/OK**: `bright_green` - positive indicators
- **Warnings**: `bright_yellow` - caution messages
- **Errors**: `bright_red` - error messages
- **Headers**: `bold magenta` - section titles
- **Metadata** (line numbers, IDs): `dim white` - secondary info

**Rich Components:**
- `Table` for stats displays (node/edge counts, resolution rates)
- `Tree` for hierarchical relationships (call graphs, dependency trees)
- `Panel` for command results with borders and titles
- `Syntax` for code snippets (if showing source code)
- `Text` with inline markup for regular query output

**Consistency:**
Same color palette used across all commands. A file path is always green whether in `deps`, `impact`, or `entity` output.

## Architecture & Implementation

### Module Structure

```
streamrag/
  formatting.py          # New: Rich-based formatters
  query_graph.py         # Modified: Use formatters instead of plain print()
  rust/crates/streamrag-query/
    src/formatter.rs     # New: Rust side formatting (outputs Rich-compatible markup)
```

### Key Design Decisions

1. **Centralized formatting**: All Rich formatting logic in `streamrag/formatting.py`
2. **Backwards compatibility**: Falls back to plain text if Rich unavailable
3. **Consistent API**: Each formatter takes data, returns Rich renderable objects
4. **Lazy import**: Only import Rich when actually formatting (fast startup)

### Formatter Functions

- `format_stats()` → Rich Table (for `/streamrag stats`)
- `format_entity()` → Rich Panel with Tree (for entity queries)
- `format_callers()` / `format_callees()` → Rich Tree (for relationship queries)
- `format_file_deps()` → Rich Table or Tree (for deps/rdeps)
- `format_impact()` → Rich Panel with colored lists (for impact analysis)
- `format_summary()` → Rich Panel with multiple Tables (for summary)
- `format_error()` → Rich Panel in red (for errors)

### Integration Points

- Modify `scripts/query_graph.py` to use formatters instead of `print()`
- Keep existing command structure - just swap output formatting
- Python and Rust implementations can differ (Rust outputs JSON, Python formats it)

## Data Flow & Formatting Pipeline

### Current Flow
```
Command → query_graph.py → format with print() → stdout → Claude Code
```

### New Flow
```
Command → query_graph.py → formatting.py (Rich) → Console.print() → stdout → Claude Code
```

### Detailed Pipeline

1. **Command Execution** (`query_graph.py`)
   - Parse command and arguments
   - Execute graph query (unchanged)
   - Collect result data (unchanged)

2. **Format Decision** (new)
   - Check if Rich is available
   - If yes: use Rich formatters
   - If no: fall back to plain text (existing format)

3. **Rich Formatting** (`formatting.py`)
   - Convert data to Rich objects (Table, Tree, Panel)
   - Apply color scheme
   - Return renderable object

4. **Output** (modified)
   - Use Rich Console to print instead of plain `print()`
   - Rich handles terminal capabilities automatically
   - Output still goes to stdout for Claude Code to capture

### Example Transformation

**Before:**
```python
print(f"Resolution Statistics:")
print(f"  Total attempted:    {total}")
print(f"  Resolved:           {resolved}/{total} ({rate:.1f}%)")
```

**After:**
```python
from streamrag.formatting import format_stats, get_console
console = get_console()
table = format_stats(stats_data)
console.print(table)
```

### Environment Detection

- Check `NO_COLOR` environment variable (respect user preference)
- Detect if running in CI/non-TTY (auto-disable colors)
- Provide `--no-color` flag for manual override

## Error Handling & Fallback Strategy

### Graceful Degradation

1. **Rich Import Failure**
   - If Rich not installed, fall back to existing plain text output
   - No errors - just works without colors
   - Log one-time warning to stderr (optional)

2. **Terminal Compatibility**
   - Rich auto-detects terminal capabilities
   - Falls back to plain text on dumb terminals
   - Respects `NO_COLOR` environment variable

3. **Encoding Issues**
   - Rich handles Unicode gracefully
   - Falls back to ASCII box-drawing if Unicode not supported
   - Existing plain text is always a safe fallback

### Implementation Pattern

```python
# formatting.py
try:
    from rich.console import Console
    from rich.table import Table
    from rich.tree import Tree
    from rich.panel import Panel
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False

def format_stats(data):
    if RICH_AVAILABLE:
        return _format_stats_rich(data)
    else:
        return _format_stats_plain(data)  # Existing format
```

### Error Display

- Errors/exceptions get Rich Panel with red border
- Stack traces get syntax highlighting
- Error messages include helpful context
- Never crash due to formatting - always fall back

### Configuration

- Optional `~/.streamrag/config.json` to disable colors globally
- Command-line flag `--no-color` for one-off plain output
- Environment variable `STREAMRAG_NO_COLOR=1` for CI/scripts

## Testing Strategy

### Test Coverage

1. **Unit Tests** (`tests/test_formatting.py`)
   - Test each formatter function with sample data
   - Verify color assignments match the palette
   - Test fallback behavior when Rich unavailable
   - Verify Table/Tree/Panel structure is correct

2. **Integration Tests** (extend existing `test_integration.py`)
   - Run each query command and verify Rich output
   - Test with and without Rich installed
   - Verify output is valid (no crashes, proper encoding)
   - Compare formatted vs plain text content (same data, different presentation)

3. **Visual Tests** (manual)
   - Run each command in Claude Code and verify aesthetics
   - Check color contrast and readability
   - Verify tables align properly
   - Test with different terminal sizes

### Testing Approach

```python
# tests/test_formatting.py
def test_format_stats_with_rich():
    data = {"total_attempted": 100, "resolved": 94, ...}
    result = format_stats(data)
    assert isinstance(result, Table)  # Rich Table object
    # Verify content without checking exact formatting
    assert "100" in str(result)
    assert "94" in str(result)

def test_format_stats_without_rich(monkeypatch):
    # Simulate Rich not available
    monkeypatch.setattr('streamrag.formatting.RICH_AVAILABLE', False)
    data = {"total_attempted": 100, "resolved": 94, ...}
    result = format_stats(data)
    assert isinstance(result, str)  # Plain text fallback
    assert "100" in result
```

### Deployment Testing

- After implementing, copy to plugin directory and test with `/streamrag stats`
- Verify colors appear correctly in Claude Code terminal
- Test all major commands (stats, callers, callees, impact, summary)

### Backwards Compatibility

- Ensure existing tests still pass (same data, just different presentation)
- Verify plain text fallback produces same information as before
- No breaking changes to command-line interface

## Implementation Phases

### Phase 1: Foundation
- Install Rich dependency
- Create `streamrag/formatting.py` module
- Implement basic formatters (stats, entity)
- Add fallback mechanism

### Phase 2: Query Commands
- Implement formatters for callers/callees (Tree structure)
- Implement formatters for deps/rdeps (Table or Tree)
- Implement formatter for impact analysis (Panel with lists)

### Phase 3: Advanced Features
- Implement formatter for summary (multi-Table Panel)
- Implement error formatting (red Panels)
- Add visualize output formatting (code blocks with syntax highlighting)

### Phase 4: Polish & Testing
- Write unit tests for all formatters
- Add integration tests
- Manual visual testing in Claude Code
- Update documentation

## Dependencies

**New Dependency:**
- `rich >= 13.0.0` - Terminal formatting library (~500KB)

**Installation:**
```bash
pip install rich
```

**Plugin Distribution:**
Include Rich in plugin requirements or bundle it with the plugin.

## Success Criteria

- All StreamRAG commands produce colorful, well-formatted output
- Tables are aligned and use box-drawing characters
- Trees show hierarchical relationships clearly
- Colors are consistent across all commands
- Falls back gracefully to plain text if Rich unavailable
- All existing tests pass
- Visual inspection in Claude Code confirms improved aesthetics
- No performance degradation (Rich is fast enough for our use case)

## Future Enhancements

- Progress bars for long-running operations (e.g., `dead` code analysis)
- Interactive tree navigation (if Claude Code supports it)
- Export formatted output to HTML for reports
- Configurable themes (dark mode, light mode, custom)
- Emoji support as optional enhancement (disabled by default per user preference)
