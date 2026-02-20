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
