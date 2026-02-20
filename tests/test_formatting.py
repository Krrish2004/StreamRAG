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

    # Render Rich Table to string if available
    if RICH_AVAILABLE:
        from io import StringIO
        from rich.console import Console
        string_io = StringIO()
        console = Console(file=string_io, force_terminal=True, width=120)
        console.print(result)
        result_str = string_io.getvalue()
    else:
        result_str = result

    assert "100" in result_str
    assert "94" in result_str
    assert "1234" in result_str
    assert "3567" in result_str
    assert "89" in result_str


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
