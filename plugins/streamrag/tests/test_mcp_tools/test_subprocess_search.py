"""Tests for subprocess_search: rg/grep wrapper."""

import os
import pytest
from streamrag.mcp_tools.subprocess_search import (
    grep_content,
    grep_in_file,
    find_rg_binary,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Use streamrag/ subdir for broad searches to avoid scanning .git/paper/binary files
STREAMRAG_DIR = os.path.join(PROJECT_ROOT, "streamrag")


class TestFindRgBinary:
    def test_returns_string_or_none(self):
        result = find_rg_binary()
        assert result is None or isinstance(result, str)

    def test_grep_always_available(self):
        import shutil
        assert shutil.which("grep") is not None


class TestGrepContent:
    def test_search_known_pattern(self):
        results = grep_content(
            "DeltaGraphBridge", STREAMRAG_DIR,
            max_results=30, file_types=["py"],
        )
        assert len(results) > 0
        files = {r["file"] for r in results}
        # Should find references in bridge/, daemon.py, mcp_server.py, etc.
        assert any("bridge" in f or "daemon" in f for f in files)

    def test_results_structure(self):
        results = grep_content(
            "class.*Bridge", STREAMRAG_DIR,
            max_results=5, file_types=["py"],
        )
        for r in results:
            assert "file" in r
            assert "line_number" in r
            assert "text" in r
            assert isinstance(r["line_number"], int)

    def test_max_results_respected(self):
        results = grep_content(
            "def ", STREAMRAG_DIR,
            max_results=3, file_types=["py"],
        )
        assert len(results) <= 3

    def test_no_matches_returns_empty(self):
        results = grep_content("XYZZY_NONEXISTENT_TOKEN_42", STREAMRAG_DIR)
        assert results == []

    def test_file_type_filter(self):
        results = grep_content("import", STREAMRAG_DIR, file_types=["py"], max_results=20)
        for r in results:
            assert r["file"].endswith(".py")

    def test_timeout_does_not_crash(self):
        results = grep_content("def", STREAMRAG_DIR, timeout=0.001)
        assert isinstance(results, list)


class TestGrepInFile:
    def test_search_in_specific_file(self):
        target = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        results = grep_in_file("StreamRAGMCPServer", target)
        assert len(results) > 0
        assert all(r["file"] == target for r in results)

    def test_context_lines(self):
        target = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        results = grep_in_file("def _get_socket_path", target, context=2)
        assert len(results) > 0
        assert any(len(r["text"]) > 20 for r in results)
