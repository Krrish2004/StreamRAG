"""Tests for source snippet reading and integration with navigation tools."""

import os
import textwrap

import pytest

from streamrag.graph import LiquidGraph
from streamrag.models import GraphEdge, GraphNode
from streamrag.mcp_tools.snippets import clear_cache, read_snippet
from streamrag.mcp_tools.formatting import fmt_snippet
from streamrag.mcp_tools.navigation import (
    tool_find_symbol,
    tool_get_callers,
    tool_get_callees,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_node(
    name: str,
    node_type: str = "function",
    file_path: str = "src/api.py",
    line_start: int = 1,
    line_end: int = 10,
    node_id: str = "",
) -> GraphNode:
    if not node_id:
        node_id = f"{file_path}:{node_type}:{name}"
    return GraphNode(
        id=node_id,
        type=node_type,
        name=name,
        file_path=file_path,
        line_start=line_start,
        line_end=line_end,
    )


class FakeBridge:
    def __init__(self, graph: LiquidGraph) -> None:
        self.graph = graph


class FakeServer:
    def __init__(self, graph: LiquidGraph, project_path: str = "") -> None:
        self._bridge = FakeBridge(graph)
        self.project_path = project_path

    def _ensure_graph_loaded(self):
        return self._bridge


@pytest.fixture(autouse=True)
def _clear_snippet_cache():
    """Clear file cache before each test to avoid cross-test pollution."""
    clear_cache()
    yield
    clear_cache()


# ===================================================================
# Unit tests: read_snippet
# ===================================================================


class TestReadSnippet:
    def test_reads_lines_from_file(self, tmp_path):
        src = tmp_path / "example.py"
        src.write_text(textwrap.dedent("""\
            import os

            def login(user, pw):
                validated = validate(user)
                token = generate_token(validated)
                return token

            def logout():
                clear_session()
        """))

        node = _make_node("login", "function", "example.py", line_start=3, line_end=6)
        lines = read_snippet(str(tmp_path), node, max_lines=4)
        assert len(lines) == 4
        assert "def login(user, pw):" in lines[0]
        assert "validated = validate(user)" in lines[1]
        assert "token = generate_token(validated)" in lines[2]
        assert "return token" in lines[3]

    def test_respects_line_end(self, tmp_path):
        src = tmp_path / "short.py"
        src.write_text("MAX_RETRIES = 3\nTIMEOUT = 30\n")

        # Single-line variable
        node = _make_node("MAX_RETRIES", "variable", "short.py", line_start=1, line_end=1)
        lines = read_snippet(str(tmp_path), node, max_lines=4)
        assert len(lines) == 1
        assert "MAX_RETRIES = 3" in lines[0]

    def test_respects_max_lines(self, tmp_path):
        src = tmp_path / "long.py"
        src.write_text("\n".join(f"line_{i}" for i in range(50)))

        node = _make_node("big_fn", "function", "long.py", line_start=5, line_end=45)
        lines = read_snippet(str(tmp_path), node, max_lines=3)
        assert len(lines) == 3
        assert lines[0] == "line_4"  # line_start=5 is 0-indexed line_4

    def test_missing_file_returns_empty(self, tmp_path):
        node = _make_node("foo", "function", "nonexistent.py", line_start=1, line_end=5)
        lines = read_snippet(str(tmp_path), node)
        assert lines == []

    def test_max_lines_zero_returns_empty(self, tmp_path):
        src = tmp_path / "x.py"
        src.write_text("content\n")

        node = _make_node("x", "function", "x.py", line_start=1, line_end=1)
        lines = read_snippet(str(tmp_path), node, max_lines=0)
        assert lines == []

    def test_strips_trailing_whitespace(self, tmp_path):
        src = tmp_path / "ws.py"
        src.write_text("def foo():   \n    pass   \n")

        node = _make_node("foo", "function", "ws.py", line_start=1, line_end=2)
        lines = read_snippet(str(tmp_path), node, max_lines=2)
        assert lines[0] == "def foo():"
        assert lines[1] == "    pass"


# ===================================================================
# Unit tests: fmt_snippet
# ===================================================================


class TestFmtSnippet:
    def test_empty_input(self):
        assert fmt_snippet([]) == ""

    def test_single_line(self):
        result = fmt_snippet(["def foo():"])
        assert result == "  | def foo():"

    def test_multi_line(self):
        result = fmt_snippet(["def foo():", "    return 42"])
        assert result == "  | def foo():\n  | return 42" or \
               result == "  | def foo():\n  |     return 42"
        # Actually check exact output
        lines = result.split("\n")
        assert len(lines) == 2
        assert lines[0] == "  | def foo():"
        assert lines[1] == "  |     return 42"

    def test_custom_indent(self):
        result = fmt_snippet(["x = 1"], indent="    ")
        assert result == "    | x = 1"


# ===================================================================
# Integration: tool_find_symbol with snippets
# ===================================================================


class TestFindSymbolSnippets:
    def test_includes_snippet_for_definition(self, tmp_path):
        src = tmp_path / "src" / "auth.py"
        src.parent.mkdir(parents=True)
        src.write_text(textwrap.dedent("""\
            import hashlib

            def validate(user, password):
                hashed = hash_pw(password)
                return check_db(user, hashed)

            def hash_pw(pw):
                return hashlib.sha256(pw.encode()).hexdigest()
        """))

        graph = LiquidGraph()
        validate = _make_node("validate", "function", "src/auth.py", 3, 5)
        graph.add_node(validate)
        srv = FakeServer(graph, project_path=str(tmp_path))

        result = tool_find_symbol(srv, "validate")
        assert "validate (fn, src/auth.py:3)" in result
        # Snippet should be present
        assert "| def validate(user, password):" in result
        assert "| hashed = hash_pw(password)" in result or "hash_pw" in result

    def test_no_snippet_when_file_missing(self):
        graph = LiquidGraph()
        node = _make_node("foo", "function", "missing.py", 1, 5)
        graph.add_node(node)
        srv = FakeServer(graph, project_path="/nonexistent")

        result = tool_find_symbol(srv, "foo")
        assert "foo (fn, missing.py:1)" in result
        # No snippet, but no crash either
        assert "|" not in result

    def test_no_snippet_for_imports(self):
        graph = LiquidGraph()
        node = _make_node("os", "import", "main.py", 1, 1)
        graph.add_node(node)
        srv = FakeServer(graph, project_path="/nonexistent")

        result = tool_find_symbol(srv, "os")
        # Imports don't get snippets
        assert "|" not in result


# ===================================================================
# Integration: tool_get_callers with snippets
# ===================================================================


class TestGetCallersSnippets:
    def test_includes_snippet_for_target(self, tmp_path):
        src = tmp_path / "src" / "auth.py"
        src.parent.mkdir(parents=True)
        src.write_text(textwrap.dedent("""\
            def validate(user, password):
                hashed = hash_pw(password)
                return check_db(user, hashed)
        """))
        (tmp_path / "src" / "api.py").write_text("def login(): pass\n")

        graph = LiquidGraph()
        validate = _make_node("validate", "function", "src/auth.py", 1, 3)
        login = _make_node("login", "function", "src/api.py", 1, 1)
        graph.add_node(validate)
        graph.add_node(login)
        graph.add_edge(GraphEdge(
            source_id=login.id, target_id=validate.id, edge_type="calls",
        ))
        srv = FakeServer(graph, project_path=str(tmp_path))

        result = tool_get_callers(srv, "validate")
        assert "<-" in result
        assert "login" in result
        # Snippet of the TARGET (validate), not the caller
        assert "| def validate(user, password):" in result
        assert "hash_pw" in result


# ===================================================================
# Integration: tool_get_callees with snippets
# ===================================================================


class TestGetCalleesSnippets:
    def test_includes_snippet_for_target(self, tmp_path):
        src = tmp_path / "src" / "api.py"
        src.parent.mkdir(parents=True)
        src.write_text(textwrap.dedent("""\
            def login(user, pw):
                result = validate(user, pw)
                return make_token(result)
        """))
        (tmp_path / "src" / "auth.py").write_text("def validate(): pass\n")

        graph = LiquidGraph()
        login = _make_node("login", "function", "src/api.py", 1, 3)
        validate = _make_node("validate", "function", "src/auth.py", 1, 1)
        graph.add_node(login)
        graph.add_node(validate)
        graph.add_edge(GraphEdge(
            source_id=login.id, target_id=validate.id, edge_type="calls",
        ))
        srv = FakeServer(graph, project_path=str(tmp_path))

        result = tool_get_callees(srv, "login")
        assert "->" in result
        assert "validate" in result
        # Snippet of the TARGET (login), not the callee
        assert "| def login(user, pw):" in result
        assert "make_token" in result
