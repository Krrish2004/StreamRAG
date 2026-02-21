"""Tests for the session_changes tracking MCP tool.

Tests the tool_session_changes function which reports what files
changed during the current session.
"""

import pytest

from streamrag.graph import LiquidGraph
from streamrag.mcp_tools.tracking import (
    _format_change,
    _get_session_changes,
    tool_session_changes,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class FakeBridge:
    def __init__(self, graph: LiquidGraph) -> None:
        self.graph = graph


class FakeServer:
    """Minimal stand-in for StreamRAGMCPServer."""

    def __init__(self, session_changes=None) -> None:
        self._bridge = FakeBridge(LiquidGraph())
        if session_changes is not None:
            self._session_changes = session_changes

    def _ensure_graph_loaded(self):
        return self._bridge

    def _query_daemon(self, request):
        return None


# ===================================================================
# _get_session_changes
# ===================================================================


class TestGetSessionChanges:
    def test_no_attribute(self):
        """Server without _session_changes -> empty list."""
        srv = FakeServer()
        assert _get_session_changes(srv) == []

    def test_empty_list(self):
        """Server with empty _session_changes -> empty list."""
        srv = FakeServer(session_changes=[])
        assert _get_session_changes(srv) == []

    def test_with_changes(self):
        """Server with changes returns them."""
        changes = [
            {"file": "auth.py", "ops": 3, "type": "modified"},
        ]
        srv = FakeServer(session_changes=changes)
        result = _get_session_changes(srv)
        assert len(result) == 1
        assert result[0]["file"] == "auth.py"


# ===================================================================
# _format_change
# ===================================================================


class TestFormatChange:
    def test_modified_with_ops(self):
        result = _format_change({"file": "auth.py", "ops": 3, "type": "modified"})
        assert "Modified" in result
        assert "auth.py" in result
        assert "3 ops" in result

    def test_added_with_ops(self):
        result = _format_change({"file": "utils.py", "ops": 5, "type": "added"})
        assert "Added" in result
        assert "utils.py" in result
        assert "5 ops" in result

    def test_deleted_no_ops(self):
        result = _format_change({"file": "old.py", "ops": 0, "type": "deleted"})
        assert "Deleted" in result
        assert "old.py" in result
        assert "ops" not in result  # 0 ops not shown

    def test_default_type(self):
        """Missing type defaults to 'modified'."""
        result = _format_change({"file": "test.py"})
        assert "Modified" in result

    def test_default_file(self):
        """Missing file defaults to 'unknown'."""
        result = _format_change({"type": "added"})
        assert "unknown" in result

    def test_missing_ops(self):
        """Missing ops defaults to 0."""
        result = _format_change({"file": "test.py", "type": "added"})
        assert "Added" in result
        assert "ops" not in result


# ===================================================================
# tool_session_changes
# ===================================================================


class TestToolSessionChanges:
    def test_no_changes(self):
        """No changes tracked -> message."""
        srv = FakeServer()
        result = tool_session_changes(srv)
        assert result == "No changes tracked this session"

    def test_empty_changes(self):
        """Empty change list -> message."""
        srv = FakeServer(session_changes=[])
        result = tool_session_changes(srv)
        assert result == "No changes tracked this session"

    def test_single_change(self):
        """One change -> formatted output."""
        changes = [{"file": "auth.py", "ops": 2, "type": "modified"}]
        srv = FakeServer(session_changes=changes)
        result = tool_session_changes(srv)
        assert "Session changes (1 files):" in result
        assert "Modified" in result
        assert "auth.py" in result
        assert "2 ops" in result

    def test_multiple_changes(self):
        """Multiple changes -> all listed."""
        changes = [
            {"file": "auth.py", "ops": 2, "type": "modified"},
            {"file": "utils/hash.py", "ops": 3, "type": "added"},
            {"file": "old_auth.py", "ops": 0, "type": "deleted"},
        ]
        srv = FakeServer(session_changes=changes)
        result = tool_session_changes(srv)
        assert "Session changes (3 files):" in result
        assert "Modified" in result
        assert "auth.py" in result
        assert "Added" in result
        assert "utils/hash.py" in result
        assert "Deleted" in result
        assert "old_auth.py" in result

    def test_change_order_preserved(self):
        """Changes should be listed in the order they were tracked."""
        changes = [
            {"file": "first.py", "ops": 1, "type": "modified"},
            {"file": "second.py", "ops": 2, "type": "added"},
            {"file": "third.py", "ops": 0, "type": "deleted"},
        ]
        srv = FakeServer(session_changes=changes)
        result = tool_session_changes(srv)
        lines = result.strip().split("\n")
        assert "first.py" in lines[1]
        assert "second.py" in lines[2]
        assert "third.py" in lines[3]

    def test_large_ops_count(self):
        """Large ops count is displayed correctly."""
        changes = [{"file": "big.py", "ops": 999, "type": "modified"}]
        srv = FakeServer(session_changes=changes)
        result = tool_session_changes(srv)
        assert "999 ops" in result

    def test_header_count_matches(self):
        """The header count matches the number of change entries."""
        changes = [
            {"file": f"file{i}.py", "ops": i, "type": "modified"}
            for i in range(7)
        ]
        srv = FakeServer(session_changes=changes)
        result = tool_session_changes(srv)
        assert "Session changes (7 files):" in result

    def test_no_session_changes_attribute_at_all(self):
        """Server object without _session_changes attribute at all."""
        srv = FakeServer()
        # Explicitly ensure no attribute
        if hasattr(srv, "_session_changes"):
            delattr(srv, "_session_changes")
        result = tool_session_changes(srv)
        assert result == "No changes tracked this session"
