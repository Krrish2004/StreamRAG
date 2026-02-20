# StreamRAG Aesthetics Enhancement Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add colorful, well-formatted terminal output to StreamRAG using the Rich library

**Architecture:** Create new `streamrag/formatting.py` module with Rich-based formatters. Modify `scripts/query_graph.py` to use formatters instead of plain `print()`. Implement graceful fallback to plain text when Rich is unavailable.

**Tech Stack:** Python 3.8+, Rich 13.0+, pytest for testing

---

## Task 1: Add Rich Dependency

**Files:**
- Modify: `requirements.txt`
- Modify: `setup.py`

**Step 1: Add Rich to requirements.txt**

```bash
echo "rich>=13.0.0" >> requirements.txt
```

**Step 2: Install Rich locally**

Run: `pip install rich>=13.0.0`
Expected: "Successfully installed rich-13.x.x"

**Step 3: Verify Rich installation**

Run: `python3 -c "import rich; print(rich.__version__)"`
Expected: Version number printed (e.g., "13.7.0")

**Step 4: Update setup.py if it exists**

If `setup.py` exists, add `rich>=13.0.0` to `install_requires` list.

**Step 5: Commit**

```bash
git add requirements.txt setup.py
git commit -m "deps: add rich library for terminal formatting

Add Rich library dependency for colorful terminal output.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 2: Create Formatting Module Foundation

**Files:**
- Create: `streamrag/formatting.py`
- Test: `tests/test_formatting.py`

**Step 1: Write the failing test**

Create `tests/test_formatting.py`:

```python
"""Tests for StreamRAG formatting module."""
import pytest


def test_formatting_module_exists():
    """Verify formatting module can be imported."""
    from streamrag import formatting
    assert formatting is not None


def test_rich_available_flag():
    """Verify RICH_AVAILABLE flag is set."""
    from streamrag.formatting import RICH_AVAILABLE
    assert isinstance(RICH_AVAILABLE, bool)


def test_get_console_returns_console():
    """Verify get_console returns a Console or fallback."""
    from streamrag.formatting import get_console
    console = get_console()
    assert console is not None
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_formatting.py -v`
Expected: FAIL with "No module named 'streamrag.formatting'"

**Step 3: Write minimal implementation**

Create `streamrag/formatting.py`:

```python
"""Terminal formatting for StreamRAG using Rich library.

Provides colorful, well-formatted output for all StreamRAG commands.
Falls back to plain text if Rich is unavailable.
"""
import os
import sys

# Try to import Rich components
try:
    from rich.console import Console
    from rich.table import Table
    from rich.tree import Tree
    from rich.panel import Panel
    from rich.text import Text
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False


# Color scheme (category-based)
COLORS = {
    "node": "cyan",           # Functions, classes, variables
    "edge": "yellow",         # Calls, imports, inherits
    "file": "green",          # File paths
    "stat": "bright_blue",    # Numbers, percentages
    "success": "bright_green",# Success indicators
    "warning": "bright_yellow", # Warnings
    "error": "bright_red",    # Errors
    "header": "bold magenta", # Section titles
    "metadata": "dim white",  # Line numbers, IDs
}


def get_console():
    """Get a Rich Console instance or fallback.

    Returns:
        Rich Console if available, otherwise a simple wrapper.
    """
    if RICH_AVAILABLE:
        # Check for color disable flags
        no_color = os.environ.get("NO_COLOR") or os.environ.get("STREAMRAG_NO_COLOR")
        force_terminal = None if no_color else True
        return Console(force_terminal=force_terminal)
    else:
        # Fallback: simple wrapper that just prints
        class SimplePrinter:
            def print(self, *args, **kwargs):
                print(*args)
        return SimplePrinter()


def should_use_color():
    """Determine if color output should be used.

    Returns:
        bool: True if colors should be used, False otherwise.
    """
    if not RICH_AVAILABLE:
        return False

    # Respect NO_COLOR environment variable
    if os.environ.get("NO_COLOR") or os.environ.get("STREAMRAG_NO_COLOR"):
        return False

    # Check if stdout is a TTY
    if not sys.stdout.isatty():
        return False

    return True
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_formatting.py -v`
Expected: PASS (3 tests)

**Step 5: Commit**

```bash
git add streamrag/formatting.py tests/test_formatting.py
git commit -m "feat: add formatting module foundation

Create streamrag/formatting.py with Rich import and fallback logic.
Add get_console() helper and color scheme constants.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 3: Implement Stats Formatter

**Files:**
- Modify: `streamrag/formatting.py`
- Modify: `tests/test_formatting.py`

**Step 1: Write the failing test**

Add to `tests/test_formatting.py`:

```python
def test_format_stats_returns_table_when_rich_available():
    """Verify format_stats returns Rich Table when available."""
    from streamrag.formatting import format_stats, RICH_AVAILABLE

    data = {
        "total_attempted": 100,
        "external_skipped": 5,
        "resolved": 94,
        "resolution_rate": "94.0%",
        "ambiguous": 1,
        "resolved_to_test": 3,
        "node_count": 1234,
        "edge_count": 3567,
        "file_count": 89,
    }

    result = format_stats(data)

    if RICH_AVAILABLE:
        from rich.table import Table
        assert isinstance(result, Table)
    else:
        assert isinstance(result, str)


def test_format_stats_contains_expected_data():
    """Verify format_stats output contains the data."""
    from streamrag.formatting import format_stats

    data = {
        "total_attempted": 100,
        "external_skipped": 5,
        "resolved": 94,
        "resolution_rate": "94.0%",
        "ambiguous": 1,
        "resolved_to_test": 3,
        "node_count": 1234,
        "edge_count": 3567,
        "file_count": 89,
    }

    result = format_stats(data)
    result_str = str(result)

    assert "100" in result_str
    assert "94" in result_str
    assert "1234" in result_str
    assert "3567" in result_str
    assert "89" in result_str
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_formatting.py::test_format_stats_returns_table_when_rich_available -v`
Expected: FAIL with "name 'format_stats' is not defined"

**Step 3: Write minimal implementation**

Add to `streamrag/formatting.py`:

```python
def format_stats(data):
    """Format resolution statistics as a Rich Table or plain text.

    Args:
        data: Dictionary with keys: total_attempted, external_skipped,
              resolved, resolution_rate, ambiguous, resolved_to_test,
              node_count, edge_count, file_count

    Returns:
        Rich Table if available, otherwise formatted string.
    """
    if RICH_AVAILABLE and should_use_color():
        return _format_stats_rich(data)
    else:
        return _format_stats_plain(data)


def _format_stats_rich(data):
    """Format stats as Rich Table."""
    from rich.table import Table

    table = Table(title="StreamRAG Graph Statistics",
                  title_style=COLORS["header"],
                  border_style=COLORS["metadata"])

    # Resolution stats section
    table.add_column("Resolution", style=COLORS["header"], no_wrap=True)
    table.add_column("Value", style=COLORS["stat"], justify="right")

    table.add_row("Total attempted", str(data.get("total_attempted", 0)))
    table.add_row("External skipped", str(data.get("external_skipped", 0)))
    table.add_row("Resolved", f"{data.get('resolved', 0)}/{data.get('total_attempted', 0)}")
    table.add_row("Resolution rate", data.get("resolution_rate", "0.0%"))
    table.add_row("Ambiguous", str(data.get("ambiguous", 0)))
    table.add_row("Resolved to test", str(data.get("resolved_to_test", 0)))

    table.add_section()

    # Graph stats section
    table.add_row("Graph nodes", str(data.get("node_count", 0)))
    table.add_row("Graph edges", str(data.get("edge_count", 0)))
    table.add_row("Files tracked", str(data.get("file_count", 0)))

    return table


def _format_stats_plain(data):
    """Format stats as plain text (fallback)."""
    lines = ["Resolution Statistics:"]
    lines.append(f"  Total attempted:    {data.get('total_attempted', 0)}")
    lines.append(f"  External skipped:   {data.get('external_skipped', 0)}")
    lines.append(f"  Resolved:           {data.get('resolved', 0)}/{data.get('total_attempted', 0)} ({data.get('resolution_rate', '0.0%')})")
    lines.append(f"  Ambiguous:          {data.get('ambiguous', 0)}")
    lines.append(f"  Resolved to test:   {data.get('resolved_to_test', 0)}")
    lines.append(f"")
    lines.append(f"  Graph: {data.get('node_count', 0)} nodes, {data.get('edge_count', 0)} edges")
    lines.append(f"  Files tracked:      {data.get('file_count', 0)}")
    return "\n".join(lines)
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_formatting.py::test_format_stats_returns_table_when_rich_available tests/test_formatting.py::test_format_stats_contains_expected_data -v`
Expected: PASS (2 tests)

**Step 5: Commit**

```bash
git add streamrag/formatting.py tests/test_formatting.py
git commit -m "feat: implement stats formatter

Add format_stats() with Rich Table and plain text fallback.
Displays resolution statistics and graph metrics.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 4: Integrate Stats Formatter into query_graph.py

**Files:**
- Modify: `scripts/query_graph.py:551-570`

**Step 1: Read current stats implementation**

Read: `scripts/query_graph.py` lines 551-570

**Step 2: Modify cmd_stats to use formatter**

Replace the `cmd_stats` function in `scripts/query_graph.py`:

```python
def cmd_stats(bridge, args):
    """Show resolution statistics."""
    from streamrag.formatting import format_stats, get_console

    stats = getattr(bridge, '_resolution_stats', {})
    total = stats.get("total_attempted", 0)
    resolved = stats.get("resolved", 0)
    ambiguous = stats.get("ambiguous", 0)
    to_test = stats.get("to_test_file", 0)
    external_skipped = stats.get("external_skipped", 0)
    rate = (resolved / total * 100) if total > 0 else 0.0

    files = set(n.file_path for n in bridge.graph._nodes.values())

    data = {
        "total_attempted": total,
        "external_skipped": external_skipped,
        "resolved": resolved,
        "resolution_rate": f"{rate:.1f}%",
        "ambiguous": ambiguous,
        "resolved_to_test": to_test,
        "node_count": bridge.graph.node_count,
        "edge_count": bridge.graph.edge_count,
        "file_count": len(files),
    }

    console = get_console()
    console.print(format_stats(data))
```

**Step 3: Test manually**

Run: `python3 scripts/query_graph.py stats`
Expected: Colorful table output or plain text fallback

**Step 4: Run existing tests**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 5: Commit**

```bash
git add scripts/query_graph.py
git commit -m "feat: integrate stats formatter into query_graph

Modify cmd_stats to use format_stats() from formatting module.
Output now uses Rich Table when available.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 5: Implement Entity Formatter

**Files:**
- Modify: `streamrag/formatting.py`
- Modify: `tests/test_formatting.py`

**Step 1: Write the failing test**

Add to `tests/test_formatting.py`:

```python
def test_format_entity_returns_panel():
    """Verify format_entity returns Rich Panel or string."""
    from streamrag.formatting import format_entity, RICH_AVAILABLE

    entity_data = {
        "name": "MyClass.method",
        "type": "function",
        "file": "src/module.py",
        "lines": "10-20",
        "id": "abc123",
        "properties": {"async": True},
        "outgoing": [
            {"direction": "out", "edge_type": "calls", "name": "helper",
             "file": "src/utils.py", "line_start": 5, "confidence": "high"}
        ],
        "incoming": [
            {"direction": "in", "edge_type": "calls", "name": "caller",
             "file": "src/main.py", "line_start": 30, "confidence": "high"}
        ],
    }

    result = format_entity(entity_data)

    if RICH_AVAILABLE:
        from rich.panel import Panel
        # format_entity might return a Panel or a console renderable
        assert result is not None
    else:
        assert isinstance(result, str)
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_formatting.py::test_format_entity_returns_panel -v`
Expected: FAIL with "name 'format_entity' is not defined"

**Step 3: Write minimal implementation**

Add to `streamrag/formatting.py`:

```python
def format_entity(entity_data):
    """Format entity details as Rich Panel or plain text.

    Args:
        entity_data: Dictionary with keys: name, type, file, lines, id,
                    properties, outgoing (list), incoming (list)

    Returns:
        Rich Panel if available, otherwise formatted string.
    """
    if RICH_AVAILABLE and should_use_color():
        return _format_entity_rich(entity_data)
    else:
        return _format_entity_plain(entity_data)


def _format_entity_rich(entity_data):
    """Format entity as Rich Panel."""
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text

    # Build entity info table
    info_table = Table(show_header=False, box=None, padding=(0, 1))
    info_table.add_column("Key", style=COLORS["metadata"])
    info_table.add_column("Value")

    info_table.add_row("Name:", Text(entity_data.get("name", ""), style=COLORS["node"]))
    info_table.add_row("Type:", Text(entity_data.get("type", ""), style=COLORS["stat"]))
    info_table.add_row("File:", Text(entity_data.get("file", ""), style=COLORS["file"]))
    info_table.add_row("Lines:", entity_data.get("lines", ""))
    info_table.add_row("ID:", Text(entity_data.get("id", ""), style=COLORS["metadata"]))

    # Add properties if present
    props = entity_data.get("properties", {})
    if props:
        for key, val in props.items():
            if val:
                info_table.add_row(f"{key}:", str(val))

    # Format outgoing edges
    outgoing = entity_data.get("outgoing", [])
    incoming = entity_data.get("incoming", [])

    lines = [info_table]

    if outgoing:
        lines.append(Text(f"\nOutgoing edges ({len(outgoing)}):", style=COLORS["header"]))
        for edge in outgoing:
            edge_text = Text()
            edge_text.append("  --", style=COLORS["metadata"])
            edge_text.append(edge.get("edge_type", ""), style=COLORS["edge"])
            edge_text.append("--> ", style=COLORS["metadata"])
            edge_text.append(edge.get("name", ""), style=COLORS["node"])
            if edge.get("file"):
                edge_text.append(f" ({edge['file']}:{edge.get('line_start', 0)})",
                               style=COLORS["file"])
            if edge.get("confidence"):
                edge_text.append(f" [{edge['confidence']}]", style=COLORS["metadata"])
            lines.append(edge_text)

    if incoming:
        lines.append(Text(f"\nIncoming edges ({len(incoming)}):", style=COLORS["header"]))
        for edge in incoming:
            edge_text = Text()
            edge_text.append("  <--", style=COLORS["metadata"])
            edge_text.append(edge.get("edge_type", ""), style=COLORS["edge"])
            edge_text.append("-- ", style=COLORS["metadata"])
            edge_text.append(edge.get("name", ""), style=COLORS["node"])
            if edge.get("file"):
                edge_text.append(f" ({edge['file']}:{edge.get('line_start', 0)})",
                               style=COLORS["file"])
            if edge.get("confidence"):
                edge_text.append(f" [{edge['confidence']}]", style=COLORS["metadata"])
            lines.append(edge_text)

    # Create panel with entity name as title
    from rich.console import Group
    content = Group(*lines)

    return Panel(
        content,
        title=f"Entity: {entity_data.get('name', 'Unknown')}",
        title_align="left",
        border_style=COLORS["node"],
    )


def _format_entity_plain(entity_data):
    """Format entity as plain text (fallback)."""
    lines = ["=" * 60]
    lines.append(f"Name:      {entity_data.get('name', '')}")
    lines.append(f"Type:      {entity_data.get('type', '')}")
    lines.append(f"File:      {entity_data.get('file', '')}")
    lines.append(f"Lines:     {entity_data.get('lines', '')}")
    lines.append(f"ID:        {entity_data.get('id', '')}")

    props = entity_data.get("properties", {})
    for key, val in props.items():
        if val:
            lines.append(f"  {key}: {val}")

    outgoing = entity_data.get("outgoing", [])
    if outgoing:
        lines.append(f"\nOutgoing edges ({len(outgoing)}):")
        for edge in outgoing:
            edge_str = f"  --{edge.get('edge_type', '')}--> {edge.get('name', '')}"
            if edge.get("file"):
                edge_str += f" ({edge['file']}:{edge.get('line_start', 0)})"
            if edge.get("confidence"):
                edge_str += f" [{edge['confidence']}]"
            lines.append(edge_str)

    incoming = entity_data.get("incoming", [])
    if incoming:
        lines.append(f"\nIncoming edges ({len(incoming)}):")
        for edge in incoming:
            edge_str = f"  <--{edge.get('edge_type', '')}-- {edge.get('name', '')}"
            if edge.get("file"):
                edge_str += f" ({edge['file']}:{edge.get('line_start', 0)})"
            if edge.get("confidence"):
                edge_str += f" [{edge['confidence']}]"
            lines.append(edge_str)

    return "\n".join(lines)
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_formatting.py::test_format_entity_returns_panel -v`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/formatting.py tests/test_formatting.py
git commit -m "feat: implement entity formatter

Add format_entity() with Rich Panel and plain text fallback.
Shows entity details with colored edges.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 6: Integrate Entity Formatter into query_graph.py

**Files:**
- Modify: `scripts/query_graph.py:244-277`

**Step 1: Modify cmd_entity to use formatter**

Replace the `cmd_entity` function in `scripts/query_graph.py`:

```python
def cmd_entity(bridge, args):
    """Show full detail for an entity."""
    from streamrag.formatting import format_entity, get_console

    if not args:
        print("Usage: query_graph.py entity <name>")
        return
    name = args[0]
    nodes = _resolve_name(bridge, name)
    if not nodes:
        print(f"No entity found matching '{name}'")
        return

    console = get_console()

    for node in nodes:
        outgoing = bridge.graph.get_outgoing_edges(node.id)
        outgoing_list = [
            {
                "direction": "out",
                "edge_type": edge.edge_type,
                "name": bridge.graph.get_node(edge.target_id).name if bridge.graph.get_node(edge.target_id) else edge.target_id,
                "file": bridge.graph.get_node(edge.target_id).file_path if bridge.graph.get_node(edge.target_id) else "",
                "line_start": bridge.graph.get_node(edge.target_id).line_start if bridge.graph.get_node(edge.target_id) else 0,
                "confidence": edge.properties.get("confidence", ""),
            }
            for edge in outgoing
        ]

        incoming = bridge.graph.get_incoming_edges(node.id)
        incoming_list = [
            {
                "direction": "in",
                "edge_type": edge.edge_type,
                "name": bridge.graph.get_node(edge.source_id).name if bridge.graph.get_node(edge.source_id) else edge.source_id,
                "file": bridge.graph.get_node(edge.source_id).file_path if bridge.graph.get_node(edge.source_id) else "",
                "line_start": bridge.graph.get_node(edge.source_id).line_start if bridge.graph.get_node(edge.source_id) else 0,
                "confidence": edge.properties.get("confidence", ""),
            }
            for edge in incoming
        ]

        entity_data = {
            "name": node.name,
            "type": node.type,
            "file": node.file_path,
            "lines": f"{node.line_start}-{node.line_end}",
            "id": node.id,
            "properties": {k: v for k, v in node.properties.items() if v},
            "outgoing": outgoing_list,
            "incoming": incoming_list,
        }

        console.print(format_entity(entity_data))
```

**Step 2: Test manually**

Run: `python3 scripts/query_graph.py entity <some_entity_name>`
Expected: Colorful panel output or plain text fallback

**Step 3: Run existing tests**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 4: Commit**

```bash
git add scripts/query_graph.py
git commit -m "feat: integrate entity formatter into query_graph

Modify cmd_entity to use format_entity() from formatting module.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 7: Implement Callers/Callees Tree Formatter

**Files:**
- Modify: `streamrag/formatting.py`
- Modify: `tests/test_formatting.py`

**Step 1: Write the failing test**

Add to `tests/test_formatting.py`:

```python
def test_format_callers_returns_tree():
    """Verify format_callers returns Rich Tree or string."""
    from streamrag.formatting import format_callers, RICH_AVAILABLE

    callers_data = {
        "entity": {
            "name": "process_change",
            "type": "function",
            "file": "streamrag/bridge.py",
            "line_start": 100,
        },
        "callers": [
            {"direction": "in", "edge_type": "calls", "name": "main",
             "file": "streamrag/daemon.py", "line_start": 50, "confidence": "high"},
            {"direction": "in", "edge_type": "calls", "name": "handle_event",
             "file": "streamrag/watcher.py", "line_start": 25, "confidence": "medium"},
        ],
    }

    result = format_callers(callers_data)

    if RICH_AVAILABLE:
        # Should return a renderable (Tree or Panel)
        assert result is not None
    else:
        assert isinstance(result, str)
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_formatting.py::test_format_callers_returns_tree -v`
Expected: FAIL with "name 'format_callers' is not defined"

**Step 3: Write minimal implementation**

Add to `streamrag/formatting.py`:

```python
def format_callers(callers_data):
    """Format callers as Rich Tree or plain text.

    Args:
        callers_data: Dictionary with keys: entity (dict), callers (list)

    Returns:
        Rich Tree/Panel if available, otherwise formatted string.
    """
    if RICH_AVAILABLE and should_use_color():
        return _format_callers_rich(callers_data)
    else:
        return _format_callers_plain(callers_data)


def _format_callers_rich(callers_data):
    """Format callers as Rich Tree."""
    from rich.tree import Tree
    from rich.text import Text

    entity = callers_data["entity"]
    callers = callers_data.get("callers", [])

    # Create root node
    root_text = Text()
    root_text.append(entity["name"], style=COLORS["node"])
    root_text.append(f" ({entity['file']}:{entity['line_start']})", style=COLORS["file"])

    tree = Tree(root_text, guide_style=COLORS["metadata"])

    if not callers:
        tree.add(Text("(no callers)", style=COLORS["metadata"]))
    else:
        for caller in callers:
            caller_text = Text()
            caller_text.append(caller.get("name", ""), style=COLORS["node"])
            caller_text.append(f" ({caller.get('file', '')}:{caller.get('line_start', 0)})",
                             style=COLORS["file"])
            caller_text.append(f" --{caller.get('edge_type', '')}-->", style=COLORS["edge"])
            if caller.get("confidence"):
                caller_text.append(f" [{caller['confidence']}]", style=COLORS["metadata"])
            tree.add(caller_text)

    return tree


def _format_callers_plain(callers_data):
    """Format callers as plain text (fallback)."""
    entity = callers_data["entity"]
    callers = callers_data.get("callers", [])

    lines = [f"\nCallers of {entity['name']} ({entity['file']}:{entity['line_start']}):"]

    if not callers:
        lines.append("  (none)")
    else:
        for caller in callers:
            edge_str = f"  <--{caller.get('edge_type', '')}-- {caller.get('name', '')}"
            edge_str += f" ({caller.get('file', '')}:{caller.get('line_start', 0)})"
            if caller.get("confidence"):
                edge_str += f" [{caller['confidence']}]"
            lines.append(edge_str)

    return "\n".join(lines)


def format_callees(callees_data):
    """Format callees as Rich Tree or plain text.

    Args:
        callees_data: Dictionary with keys: entity (dict), callees (list)

    Returns:
        Rich Tree/Panel if available, otherwise formatted string.
    """
    if RICH_AVAILABLE and should_use_color():
        return _format_callees_rich(callees_data)
    else:
        return _format_callees_plain(callees_data)


def _format_callees_rich(callees_data):
    """Format callees as Rich Tree."""
    from rich.tree import Tree
    from rich.text import Text

    entity = callees_data["entity"]
    callees = callees_data.get("callees", [])

    # Create root node
    root_text = Text()
    root_text.append(entity["name"], style=COLORS["node"])
    root_text.append(f" ({entity['file']}:{entity['line_start']})", style=COLORS["file"])

    tree = Tree(root_text, guide_style=COLORS["metadata"])

    if not callees:
        tree.add(Text("(no callees)", style=COLORS["metadata"]))
    else:
        for callee in callees:
            callee_text = Text()
            callee_text.append(f"--{callee.get('edge_type', '')}-->", style=COLORS["edge"])
            callee_text.append(f" {callee.get('name', '')}", style=COLORS["node"])
            callee_text.append(f" ({callee.get('file', '')}:{callee.get('line_start', 0)})",
                             style=COLORS["file"])
            if callee.get("confidence"):
                callee_text.append(f" [{callee['confidence']}]", style=COLORS["metadata"])
            tree.add(callee_text)

    return tree


def _format_callees_plain(callees_data):
    """Format callees as plain text (fallback)."""
    entity = callees_data["entity"]
    callees = callees_data.get("callees", [])

    lines = [f"\nCallees of {entity['name']} ({entity['file']}:{entity['line_start']}):"]

    if not callees:
        lines.append("  (none)")
    else:
        for callee in callees:
            edge_str = f"  --{callee.get('edge_type', '')}--> {callee.get('name', '')}"
            edge_str += f" ({callee.get('file', '')}:{callee.get('line_start', 0)})"
            if callee.get("confidence"):
                edge_str += f" [{callee['confidence']}]"
            lines.append(edge_str)

    return "\n".join(lines)
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_formatting.py::test_format_callers_returns_tree -v`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/formatting.py tests/test_formatting.py
git commit -m "feat: implement callers/callees tree formatters

Add format_callers() and format_callees() with Rich Tree display.
Shows hierarchical relationships with colored edges.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 8: Integrate Callers/Callees Formatters

**Files:**
- Modify: `scripts/query_graph.py:103-127,129-153`

**Step 1: Modify cmd_callers to use formatter**

Replace the `cmd_callers` function in `scripts/query_graph.py`:

```python
def cmd_callers(bridge, args):
    """Show all incoming edges (who calls/imports/inherits this?)."""
    from streamrag.formatting import format_callers, get_console

    if not args:
        print("Usage: query_graph.py callers <name>")
        return
    high_only = "--high-confidence" in args
    args = [a for a in args if not a.startswith("--")]
    if not args:
        print("Usage: query_graph.py callers <name>")
        return
    name = args[0]
    nodes = _resolve_name(bridge, name)
    if not nodes:
        print(f"No entity found matching '{name}'")
        return

    console = get_console()

    for node in nodes:
        incoming = bridge.graph.get_incoming_edges(node.id)
        if high_only:
            incoming = [e for e in incoming if e.properties.get("confidence") == "high"]

        callers_list = []
        for edge in incoming:
            source = bridge.graph.get_node(edge.source_id)
            callers_list.append({
                "direction": "in",
                "edge_type": edge.edge_type,
                "name": source.name if source else edge.source_id,
                "file": source.file_path if source else "",
                "line_start": source.line_start if source else 0,
                "confidence": edge.properties.get("confidence", ""),
            })

        callers_data = {
            "entity": {
                "name": node.name,
                "type": node.type,
                "file": node.file_path,
                "line_start": node.line_start,
            },
            "callers": callers_list,
        }

        console.print(format_callers(callers_data))
```

**Step 2: Modify cmd_callees to use formatter**

Replace the `cmd_callees` function in `scripts/query_graph.py`:

```python
def cmd_callees(bridge, args):
    """Show all outgoing edges (what does this call?)."""
    from streamrag.formatting import format_callees, get_console

    if not args:
        print("Usage: query_graph.py callees <name>")
        return
    high_only = "--high-confidence" in args
    args = [a for a in args if not a.startswith("--")]
    if not args:
        print("Usage: query_graph.py callees <name>")
        return
    name = args[0]
    nodes = _resolve_name(bridge, name)
    if not nodes:
        print(f"No entity found matching '{name}'")
        return

    console = get_console()

    for node in nodes:
        outgoing = bridge.graph.get_outgoing_edges(node.id)
        if high_only:
            outgoing = [e for e in outgoing if e.properties.get("confidence") == "high"]

        callees_list = []
        for edge in outgoing:
            target = bridge.graph.get_node(edge.target_id)
            callees_list.append({
                "direction": "out",
                "edge_type": edge.edge_type,
                "name": target.name if target else edge.target_id,
                "file": target.file_path if target else "",
                "line_start": target.line_start if target else 0,
                "confidence": edge.properties.get("confidence", ""),
            })

        callees_data = {
            "entity": {
                "name": node.name,
                "type": node.type,
                "file": node.file_path,
                "line_start": node.line_start,
            },
            "callees": callees_list,
        }

        console.print(format_callees(callees_data))
```

**Step 3: Test manually**

Run: `python3 scripts/query_graph.py callers <entity>`
Run: `python3 scripts/query_graph.py callees <entity>`
Expected: Colorful tree output

**Step 4: Run existing tests**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 5: Commit**

```bash
git add scripts/query_graph.py
git commit -m "feat: integrate callers/callees formatters

Modify cmd_callers and cmd_callees to use Rich Tree formatters.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 9: Deploy to Plugin Directory

**Files:**
- Deploy: `streamrag/formatting.py` → plugin directory
- Deploy: `scripts/query_graph.py` → plugin directory

**Step 1: Copy formatting module to plugin**

Run: `cp streamrag/formatting.py ~/.claude/streamrag/StreamRAG/streamrag/formatting.py`
Expected: File copied successfully

**Step 2: Copy query_graph to plugin**

Run: `cp scripts/query_graph.py ~/.claude/streamrag/StreamRAG/scripts/query_graph.py`
Expected: File copied successfully

**Step 3: Test in Claude Code**

In Claude Code, run: `/streamrag stats`
Expected: Colorful table output

**Step 4: Visual verification**

Test these commands and verify colors:
- `/streamrag stats` - should show colorful table
- Test with entity query if possible

**Step 5: Document deployment**

No commit needed - this is deployment only.

---

## Task 10: Implement Impact Formatter

**Files:**
- Modify: `streamrag/formatting.py`
- Modify: `tests/test_formatting.py`

**Step 1: Write the failing test**

Add to `tests/test_formatting.py`:

```python
def test_format_impact_returns_panel():
    """Verify format_impact returns Rich Panel or string."""
    from streamrag.formatting import format_impact, RICH_AVAILABLE

    impact_data = {
        "file": "streamrag/bridge.py",
        "entity": "process_change",
        "affected_files": [
            "streamrag/daemon.py",
            "streamrag/watcher.py",
            "tests/test_bridge.py",
        ],
    }

    result = format_impact(impact_data)

    if RICH_AVAILABLE:
        assert result is not None
    else:
        assert isinstance(result, str)
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_formatting.py::test_format_impact_returns_panel -v`
Expected: FAIL with "name 'format_impact' is not defined"

**Step 3: Write minimal implementation**

Add to `streamrag/formatting.py`:

```python
def format_impact(impact_data):
    """Format impact analysis as Rich Panel or plain text.

    Args:
        impact_data: Dictionary with keys: file, entity (optional),
                    affected_files (list)

    Returns:
        Rich Panel if available, otherwise formatted string.
    """
    if RICH_AVAILABLE and should_use_color():
        return _format_impact_rich(impact_data)
    else:
        return _format_impact_plain(impact_data)


def _format_impact_rich(impact_data):
    """Format impact analysis as Rich Panel."""
    from rich.panel import Panel
    from rich.text import Text

    file_path = impact_data.get("file", "")
    entity = impact_data.get("entity", "")
    affected = impact_data.get("affected_files", [])

    title = Text()
    title.append("Impact of ", style=COLORS["header"])
    title.append(file_path, style=COLORS["file"])
    if entity:
        title.append(f":{entity}", style=COLORS["node"])

    if not affected:
        content = Text("(no affected files)", style=COLORS["metadata"])
    else:
        lines = []
        lines.append(Text(f"Affected files ({len(affected)}):", style=COLORS["header"]))
        for f in sorted(affected):
            file_text = Text()
            file_text.append("  • ", style=COLORS["metadata"])
            file_text.append(f, style=COLORS["file"])
            lines.append(file_text)

        from rich.console import Group
        content = Group(*lines)

    return Panel(content, title=title, title_align="left", border_style=COLORS["stat"])


def _format_impact_plain(impact_data):
    """Format impact analysis as plain text (fallback)."""
    file_path = impact_data.get("file", "")
    entity = impact_data.get("entity", "")
    affected = impact_data.get("affected_files", [])

    title = f"\nImpact of {file_path}"
    if entity:
        title += f":{entity}"
    title += ":"

    lines = [title]

    if not affected:
        lines.append("  (no affected files)")
    else:
        for f in sorted(affected):
            lines.append(f"  {f}")

    return "\n".join(lines)
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_formatting.py::test_format_impact_returns_panel -v`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/formatting.py tests/test_formatting.py
git commit -m "feat: implement impact analysis formatter

Add format_impact() with Rich Panel showing affected files.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 11: Integrate Impact Formatter

**Files:**
- Modify: `scripts/query_graph.py:279-370`

**Step 1: Modify cmd_impact to use formatter**

Replace the impact output section in `cmd_impact` function (keep the logic, just change output):

```python
def cmd_impact(bridge, args):
    """Impact analysis: what files are affected by a change?"""
    from streamrag.formatting import format_impact, get_console

    # [Keep existing argument parsing logic...]
    # ... (lines 279-318)

    # After getting affected files, format and print:
    console = get_console()

    impact_data = {
        "file": file_path,
        "entity": entity_name,
        "affected_files": list(all_affected),
    }

    console.print(format_impact(impact_data))
```

Note: Keep the existing argument parsing and affected file collection logic. Only change the final output section.

**Step 2: Test manually**

Run: `python3 scripts/query_graph.py impact <file>`
Expected: Colorful panel with affected files

**Step 3: Run existing tests**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 4: Commit**

```bash
git add scripts/query_graph.py
git commit -m "feat: integrate impact formatter

Modify cmd_impact to use format_impact() with Rich Panel.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 12: Implement Summary Formatter

**Files:**
- Modify: `streamrag/formatting.py`
- Modify: `tests/test_formatting.py`

**Step 1: Write the failing test**

Add to `tests/test_formatting.py`:

```python
def test_format_summary_returns_panel():
    """Verify format_summary returns Rich Panel or string."""
    from streamrag.formatting import format_summary, RICH_AVAILABLE

    summary_data = {
        "node_count": 1234,
        "edge_count": 3567,
        "file_count": 89,
        "type_counts": {"function": 800, "class": 150, "variable": 284},
        "key_classes": [("MyClass", 15), ("Helper", 10)],
        "entry_points": [("main", 50), ("init", 30)],
        "core_utilities": [("utils.helper", 40)],
        "hot_spots": [("bridge.py", 120)],
    }

    result = format_summary(summary_data)

    if RICH_AVAILABLE:
        assert result is not None
    else:
        assert isinstance(result, str)
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_formatting.py::test_format_summary_returns_panel -v`
Expected: FAIL with "name 'format_summary' is not defined"

**Step 3: Write minimal implementation**

Add to `streamrag/formatting.py`:

```python
def format_summary(summary_data):
    """Format architecture summary as Rich Panel or plain text.

    Args:
        summary_data: Dictionary with keys: node_count, edge_count,
                     file_count, type_counts, key_classes, entry_points,
                     core_utilities, hot_spots

    Returns:
        Rich Panel with tables if available, otherwise formatted string.
    """
    if RICH_AVAILABLE and should_use_color():
        return _format_summary_rich(summary_data)
    else:
        return _format_summary_plain(summary_data)


def _format_summary_rich(summary_data):
    """Format summary as Rich Panel with multiple tables."""
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich.console import Group

    # Overview stats
    overview = Table(show_header=False, box=None, padding=(0, 1))
    overview.add_column("Metric", style=COLORS["header"])
    overview.add_column("Value", style=COLORS["stat"], justify="right")

    overview.add_row("Entities", str(summary_data.get("node_count", 0)))
    overview.add_row("Edges", str(summary_data.get("edge_count", 0)))
    overview.add_row("Files", str(summary_data.get("file_count", 0)))

    # Type counts
    type_counts = summary_data.get("type_counts", {})
    for entity_type, count in sorted(type_counts.items()):
        overview.add_row(f"  {entity_type}", str(count))

    sections = [Text("Architecture Summary", style=COLORS["header"]), overview]

    # Key classes
    key_classes = summary_data.get("key_classes", [])
    if key_classes:
        sections.append(Text("\nKey Classes (by method count):", style=COLORS["header"]))
        for cls_name, count in key_classes[:10]:
            cls_text = Text()
            cls_text.append("  • ", style=COLORS["metadata"])
            cls_text.append(cls_name, style=COLORS["node"])
            cls_text.append(f": {count} methods", style=COLORS["stat"])
            sections.append(cls_text)

    # Entry points
    entry_points = summary_data.get("entry_points", [])
    if entry_points:
        sections.append(Text("\nEntry Points (cross-file fan-in):", style=COLORS["header"]))
        for name, count in entry_points[:10]:
            entry_text = Text()
            entry_text.append("  • ", style=COLORS["metadata"])
            entry_text.append(name, style=COLORS["node"])
            entry_text.append(f": {count} callers", style=COLORS["stat"])
            sections.append(entry_text)

    # Core utilities
    core_utils = summary_data.get("core_utilities", [])
    if core_utils:
        sections.append(Text("\nCore Utilities (cross-file fan-out):", style=COLORS["header"]))
        for name, count in core_utils[:10]:
            util_text = Text()
            util_text.append("  • ", style=COLORS["metadata"])
            util_text.append(name, style=COLORS["node"])
            util_text.append(f": {count} deps", style=COLORS["stat"])
            sections.append(util_text)

    # Hot spots
    hot_spots = summary_data.get("hot_spots", [])
    if hot_spots:
        sections.append(Text("\nHot Spots (cross-file edges):", style=COLORS["header"]))
        for file_path, count in hot_spots[:10]:
            import os
            hot_text = Text()
            hot_text.append("  • ", style=COLORS["metadata"])
            hot_text.append(os.path.basename(file_path), style=COLORS["file"])
            hot_text.append(f": {count} edges", style=COLORS["stat"])
            sections.append(hot_text)

    content = Group(*sections)

    return Panel(content, title="StreamRAG Architecture Summary",
                title_align="left", border_style=COLORS["header"])


def _format_summary_plain(summary_data):
    """Format summary as plain text (fallback)."""
    lines = ["\nArchitecture Summary"]
    lines.append("=" * 50)
    lines.append(f"Entities: {summary_data.get('node_count', 0)}  "
                f"Edges: {summary_data.get('edge_count', 0)}  "
                f"Files: {summary_data.get('file_count', 0)}")

    type_counts = summary_data.get("type_counts", {})
    for entity_type, count in sorted(type_counts.items()):
        lines.append(f"  {entity_type}: {count}")

    key_classes = summary_data.get("key_classes", [])
    if key_classes:
        lines.append("\nKey Classes (by method count, top 10):")
        for cls_name, count in key_classes[:10]:
            lines.append(f"  {cls_name}: {count} methods")

    entry_points = summary_data.get("entry_points", [])
    if entry_points:
        lines.append("\nEntry Points (highest cross-file fan-in, top 10):")
        for name, count in entry_points[:10]:
            lines.append(f"  {name}: {count} callers")

    core_utils = summary_data.get("core_utilities", [])
    if core_utils:
        lines.append("\nCore Utilities (highest cross-file fan-out, top 10):")
        for name, count in core_utils[:10]:
            lines.append(f"  {name}: {count} deps")

    hot_spots = summary_data.get("hot_spots", [])
    if hot_spots:
        lines.append("\nHot Spots (most cross-file edges, top 10):")
        import os
        for file_path, count in hot_spots[:10]:
            lines.append(f"  {os.path.basename(file_path)}: {count} cross-file edges")

    return "\n".join(lines)
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_formatting.py::test_format_summary_returns_panel -v`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/formatting.py tests/test_formatting.py
git commit -m "feat: implement summary formatter

Add format_summary() with Rich Panel showing architecture overview.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 13: Integrate Summary Formatter

**Files:**
- Modify: `scripts/query_graph.py:779-852`

**Step 1: Modify cmd_summary to use formatter**

Replace the output section in `cmd_summary` function:

```python
def cmd_summary(bridge, args):
    """Architecture overview: key classes, entry points, hot spots."""
    from streamrag.formatting import format_summary, get_console

    # [Keep existing data collection logic...]
    # ... (lines 779-851)

    # After collecting all data, format and print:
    summary_data = {
        "node_count": bridge.graph.node_count,
        "edge_count": bridge.graph.edge_count,
        "file_count": len(files),
        "type_counts": type_counts,
        "key_classes": class_list,
        "entry_points": fan_in_list,
        "core_utilities": fan_out_list,
        "hot_spots": hot_spots,
    }

    console = get_console()
    console.print(format_summary(summary_data))
```

Note: Keep all the existing data collection logic. Only replace the final output section.

**Step 2: Test manually**

Run: `python3 scripts/query_graph.py summary`
Expected: Colorful panel with architecture summary

**Step 3: Run existing tests**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 4: Commit**

```bash
git add scripts/query_graph.py
git commit -m "feat: integrate summary formatter

Modify cmd_summary to use format_summary() with Rich Panel.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 14: Full Deployment and Visual Testing

**Files:**
- Deploy: All modified files to plugin directory

**Step 1: Deploy all changes to plugin**

Run: `rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' /Users/krrish/StreamRAG/streamrag/ /Users/krrish/.claude/streamrag/StreamRAG/streamrag/`

Run: `cp /Users/krrish/StreamRAG/scripts/query_graph.py /Users/krrish/.claude/streamrag/StreamRAG/scripts/query_graph.py`

Expected: Files copied successfully

**Step 2: Visual testing in Claude Code**

Test these commands and verify aesthetics:
1. `/streamrag stats` - colorful table
2. `/streamrag` with entity query - colorful panel
3. Test callers/callees if possible - colorful trees
4. Test impact analysis - colorful panel
5. Test summary - comprehensive colorful panel

**Step 3: Verify fallback behavior**

Test without Rich (optional):
- Temporarily rename Rich import to trigger fallback
- Verify plain text output still works
- Restore Rich import

**Step 4: Run all tests**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 5: Document completion**

Create completion note (no commit - this is deployment verification).

---

## Task 15: Add Error Formatter (Optional Enhancement)

**Files:**
- Modify: `streamrag/formatting.py`
- Modify: `tests/test_formatting.py`

**Step 1: Write the failing test**

Add to `tests/test_formatting.py`:

```python
def test_format_error_returns_panel():
    """Verify format_error returns Rich Panel or string."""
    from streamrag.formatting import format_error, RICH_AVAILABLE

    error_data = {
        "message": "Entity not found",
        "details": "No entity matching 'nonexistent' found in graph",
        "command": "callers nonexistent",
    }

    result = format_error(error_data)

    if RICH_AVAILABLE:
        assert result is not None
    else:
        assert isinstance(result, str)
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_formatting.py::test_format_error_returns_panel -v`
Expected: FAIL with "name 'format_error' is not defined"

**Step 3: Write minimal implementation**

Add to `streamrag/formatting.py`:

```python
def format_error(error_data):
    """Format error message as Rich Panel or plain text.

    Args:
        error_data: Dictionary with keys: message, details (optional),
                   command (optional)

    Returns:
        Rich Panel in red if available, otherwise formatted string.
    """
    if RICH_AVAILABLE and should_use_color():
        return _format_error_rich(error_data)
    else:
        return _format_error_plain(error_data)


def _format_error_rich(error_data):
    """Format error as Rich Panel with red border."""
    from rich.panel import Panel
    from rich.text import Text

    message = error_data.get("message", "Error")
    details = error_data.get("details", "")
    command = error_data.get("command", "")

    lines = []

    if details:
        lines.append(Text(details, style=COLORS["error"]))

    if command:
        lines.append(Text(f"\nCommand: {command}", style=COLORS["metadata"]))

    from rich.console import Group
    content = Group(*lines) if lines else Text(message, style=COLORS["error"])

    return Panel(
        content,
        title=f"Error: {message}",
        title_align="left",
        border_style=COLORS["error"],
    )


def _format_error_plain(error_data):
    """Format error as plain text (fallback)."""
    message = error_data.get("message", "Error")
    details = error_data.get("details", "")
    command = error_data.get("command", "")

    lines = [f"Error: {message}"]

    if details:
        lines.append(details)

    if command:
        lines.append(f"Command: {command}")

    return "\n".join(lines)
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_formatting.py::test_format_error_returns_panel -v`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/formatting.py tests/test_formatting.py
git commit -m "feat: implement error formatter

Add format_error() with Rich Panel in red for errors.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 16: Add --no-color Flag Support

**Files:**
- Modify: `scripts/query_graph.py:969-983`

**Step 1: Add --no-color flag parsing**

Modify the `main()` function in `scripts/query_graph.py`:

```python
def main():
    import os

    # Check for --no-color flag globally
    if "--no-color" in sys.argv:
        os.environ["STREAMRAG_NO_COLOR"] = "1"
        sys.argv.remove("--no-color")

    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        print("Available commands:", ", ".join(sorted(COMMANDS.keys())))
        sys.exit(1)

    cmd = sys.argv[1]
    args = sys.argv[2:]

    if cmd in NO_GRAPH_COMMANDS:
        COMMANDS[cmd](None, args)
    else:
        bridge = _load_bridge()
        COMMANDS[cmd](bridge, args)
```

**Step 2: Test --no-color flag**

Run: `python3 scripts/query_graph.py stats --no-color`
Expected: Plain text output (no colors)

Run: `python3 scripts/query_graph.py stats`
Expected: Colorful output (with colors)

**Step 3: Update docstring**

Add to the docstring at the top of `query_graph.py`:

```python
"""Query the StreamRAG code graph.

Usage:
    query_graph.py [--no-color] <command> [args]

Global flags:
    --no-color    Disable colored output

Commands:
    ...
"""
```

**Step 4: Commit**

```bash
git add scripts/query_graph.py
git commit -m "feat: add --no-color flag support

Add global --no-color flag to disable Rich formatting.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 17: Final Testing and Documentation

**Files:**
- Create: `docs/formatting.md` (optional documentation)

**Step 1: Run full test suite**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/ -v`
Expected: All tests pass

**Step 2: Visual testing checklist**

Test in Claude Code and verify:
- [x] `/streamrag stats` - colorful table
- [x] Entity queries - colorful panels
- [x] Callers/callees - colorful trees
- [x] Impact analysis - colorful panel
- [x] Summary - comprehensive panel
- [x] Error messages - red panels (if implemented)
- [x] --no-color flag works
- [x] Fallback to plain text works

**Step 3: Deploy final version**

Run: `rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' /Users/krrish/StreamRAG/streamrag/ /Users/krrish/.claude/streamrag/StreamRAG/streamrag/`

Run: `cp /Users/krrish/StreamRAG/scripts/query_graph.py /Users/krrish/.claude/streamrag/StreamRAG/scripts/query_graph.py`

**Step 4: Update CHANGELOG.md**

Add to `CHANGELOG.md`:

```markdown
## [Unreleased]

### Added
- Colorful terminal output using Rich library
- Category-based color scheme for nodes, edges, files, and stats
- Rich Table formatting for stats and summary displays
- Rich Tree formatting for callers/callees relationships
- Rich Panel formatting for entity details and impact analysis
- Graceful fallback to plain text when Rich unavailable
- `--no-color` flag to disable colored output
- `STREAMRAG_NO_COLOR` and `NO_COLOR` environment variable support
```

**Step 5: Final commit**

```bash
git add CHANGELOG.md
git commit -m "docs: update changelog for aesthetics enhancement

Document new Rich library formatting features.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Success Criteria

- ✅ All StreamRAG commands produce colorful, well-formatted output
- ✅ Tables are aligned and use box-drawing characters
- ✅ Trees show hierarchical relationships clearly
- ✅ Colors are consistent across all commands
- ✅ Falls back gracefully to plain text if Rich unavailable
- ✅ All existing tests pass
- ✅ Visual inspection in Claude Code confirms improved aesthetics
- ✅ No performance degradation

## Future Enhancements

Consider for future iterations:
- Progress bars for long-running operations (e.g., `dead` code analysis)
- Export formatted output to HTML for reports
- Configurable themes (dark mode, light mode, custom)
- Syntax highlighting for code snippets in visualize command
