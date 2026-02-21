"""Tests for navigation MCP tools.

Build a test graph with known relationships:
    src/api.py::login   --calls--> src/auth.py::validate
    src/api.py::register --calls--> src/auth.py::validate
    src/auth.py::validate --calls--> src/auth.py::hash_pw
    src/main.py::app     (variable, no edges)

Additional edges for depth/rdeps testing:
    src/main.py::startup --calls--> src/api.py::login
"""

import pytest

from streamrag.graph import LiquidGraph
from streamrag.models import GraphEdge, GraphNode
from streamrag.mcp_tools.navigation import (
    _get_callers_for_node,
    _get_callees_for_node,
    _resolve_file,
    _resolve_nodes,
    tool_find_symbol,
    tool_get_callers,
    tool_get_callees,
    tool_get_file_deps,
    tool_get_file_rdeps,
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
    properties: dict = None,
) -> GraphNode:
    """Create a GraphNode with a deterministic ID."""
    if not node_id:
        node_id = f"{file_path}:{node_type}:{name}"
    return GraphNode(
        id=node_id,
        type=node_type,
        name=name,
        file_path=file_path,
        line_start=line_start,
        line_end=line_end,
        properties=properties or {},
    )


class FakeBridge:
    """Minimal stand-in for DeltaGraphBridge with a pre-built graph."""

    def __init__(self, graph: LiquidGraph) -> None:
        self.graph = graph


class FakeServer:
    """Minimal stand-in for StreamRAGMCPServer."""

    def __init__(self, graph: LiquidGraph) -> None:
        self._bridge = FakeBridge(graph)

    def _ensure_graph_loaded(self):
        return self._bridge


def _build_test_graph() -> LiquidGraph:
    """Build the canonical test graph described in the docstring."""
    graph = LiquidGraph()

    # Nodes
    login = _make_node("login", "function", "src/api.py", 10, 20)
    register = _make_node("register", "function", "src/api.py", 25, 40)
    validate = _make_node("validate", "function", "src/auth.py", 5, 15)
    hash_pw = _make_node("hash_pw", "function", "src/auth.py", 20, 30)
    app = _make_node("app", "variable", "src/main.py", 1, 1)
    startup = _make_node("startup", "function", "src/main.py", 5, 15)

    for n in [login, register, validate, hash_pw, app, startup]:
        graph.add_node(n)

    # Edges
    graph.add_edge(GraphEdge(source_id=login.id, target_id=validate.id, edge_type="calls"))
    graph.add_edge(GraphEdge(source_id=register.id, target_id=validate.id, edge_type="calls"))
    graph.add_edge(GraphEdge(source_id=validate.id, target_id=hash_pw.id, edge_type="calls"))
    graph.add_edge(GraphEdge(source_id=startup.id, target_id=login.id, edge_type="calls"))

    return graph


@pytest.fixture
def graph() -> LiquidGraph:
    return _build_test_graph()


@pytest.fixture
def server(graph) -> FakeServer:
    return FakeServer(graph)


# ===================================================================
# Helper: _resolve_nodes
# ===================================================================


class TestResolveNodes:
    def test_exact_match(self, server):
        nodes = _resolve_nodes(server, "validate")
        assert len(nodes) == 1
        assert nodes[0].name == "validate"

    def test_not_found(self, server):
        nodes = _resolve_nodes(server, "nonexistent")
        assert nodes == []

    def test_type_filter(self, server):
        # "app" is a variable
        nodes = _resolve_nodes(server, "app", type_filter="function")
        assert nodes == []

        nodes = _resolve_nodes(server, "app", type_filter="variable")
        assert len(nodes) == 1
        assert nodes[0].name == "app"

    def test_multiple_matches_same_name(self):
        """Two nodes with the same name in different files."""
        graph = LiquidGraph()
        n1 = _make_node("helper", "function", "a.py", 1, 5, node_id="a:fn:helper")
        n2 = _make_node("helper", "function", "b.py", 1, 5, node_id="b:fn:helper")
        graph.add_node(n1)
        graph.add_node(n2)
        srv = FakeServer(graph)

        nodes = _resolve_nodes(srv, "helper")
        assert len(nodes) == 2
        names = {n.file_path for n in nodes}
        assert names == {"a.py", "b.py"}


# ===================================================================
# Helper: _resolve_file
# ===================================================================


class TestResolveFile:
    def test_exact_match(self, server):
        assert _resolve_file(server, "src/api.py") == "src/api.py"

    def test_suffix_match(self, server):
        assert _resolve_file(server, "api.py") == "src/api.py"

    def test_not_found(self, server):
        assert _resolve_file(server, "nonexistent.py") is None

    def test_suffix_with_subpath(self, server):
        # "auth.py" should match "src/auth.py"
        assert _resolve_file(server, "auth.py") == "src/auth.py"

    def test_ambiguous_suffix_picks_shortest(self):
        """When multiple files match a suffix, pick the shortest path."""
        graph = LiquidGraph()
        n1 = _make_node("a", "function", "x/utils.py", 1, 1, node_id="x:fn:a")
        n2 = _make_node("b", "function", "y/z/utils.py", 1, 1, node_id="yz:fn:b")
        graph.add_node(n1)
        graph.add_node(n2)
        srv = FakeServer(graph)

        result = _resolve_file(srv, "utils.py")
        assert result == "x/utils.py"  # shorter path


# ===================================================================
# Helper: _get_callers_for_node / _get_callees_for_node
# ===================================================================


class TestCallerCalleeHelpers:
    def test_get_callers(self, server, graph):
        validate = graph.get_node_by_name("validate")
        callers = _get_callers_for_node(server, validate)
        caller_names = {c.name for c, _ in callers}
        assert caller_names == {"login", "register"}

    def test_get_callers_empty(self, server, graph):
        app = graph.get_node_by_name("app")
        callers = _get_callers_for_node(server, app)
        assert callers == []

    def test_get_callees(self, server, graph):
        login = graph.get_node_by_name("login")
        callees = _get_callees_for_node(server, login)
        callee_names = {c.name for c, _ in callees}
        assert callee_names == {"validate"}

    def test_get_callees_empty(self, server, graph):
        hash_pw = graph.get_node_by_name("hash_pw")
        callees = _get_callees_for_node(server, hash_pw)
        assert callees == []

    def test_edge_types_preserved(self, server, graph):
        validate = graph.get_node_by_name("validate")
        callers = _get_callers_for_node(server, validate)
        for _, edge_type in callers:
            assert edge_type == "calls"


# ===================================================================
# tool_find_symbol
# ===================================================================


class TestToolFindSymbol:
    def test_exact_match(self, server):
        result = tool_find_symbol(server, "validate")
        assert "validate" in result
        assert "fn" in result
        assert "src/auth.py" in result

    def test_not_found(self, server):
        result = tool_find_symbol(server, "nonexistent")
        assert result == "Symbol 'nonexistent' not found in graph"

    def test_multiple_matches(self):
        """Two functions with the same name should both appear."""
        graph = LiquidGraph()
        n1 = _make_node("process", "function", "a.py", 1, 5, node_id="a:fn:process")
        n2 = _make_node("process", "function", "b.py", 10, 20, node_id="b:fn:process")
        graph.add_node(n1)
        graph.add_node(n2)
        srv = FakeServer(graph)

        result = tool_find_symbol(srv, "process")
        assert "a.py" in result
        assert "b.py" in result
        # Two lines of output
        lines = result.strip().split("\n")
        assert len(lines) == 2

    def test_type_filter(self, server):
        # "app" exists as variable
        result = tool_find_symbol(server, "app", type="variable")
        assert "app" in result
        assert "var" in result

        # Should not find "app" as a function
        result = tool_find_symbol(server, "app", type="function")
        assert "not found" in result

    def test_type_filter_none_returns_all(self, server):
        result = tool_find_symbol(server, "app", type=None)
        assert "app" in result


# ===================================================================
# tool_get_callers
# ===================================================================


class TestToolGetCallers:
    def test_has_callers(self, server):
        result = tool_get_callers(server, "validate")
        assert "<-" in result
        assert "login" in result
        assert "register" in result

    def test_no_callers(self, server):
        result = tool_get_callers(server, "startup")
        # startup has no incoming edges
        assert "<- (none)" in result

    def test_not_found(self, server):
        result = tool_get_callers(server, "nonexistent")
        assert "not found" in result

    def test_depth_1_default(self, server):
        # validate has login and register as direct callers
        result = tool_get_callers(server, "validate", depth=1)
        assert "login" in result
        assert "register" in result
        # startup calls login, which calls validate, but at depth=1
        # startup should NOT appear
        assert "startup" not in result

    def test_depth_2(self, server):
        # At depth=2: validate <- login <- startup
        result = tool_get_callers(server, "validate", depth=2)
        assert "login" in result
        assert "register" in result
        assert "startup" in result  # transitive caller at depth 2

    def test_depth_clamped_to_1(self, server):
        # depth=0 or negative should be clamped to 1
        result = tool_get_callers(server, "validate", depth=0)
        assert "login" in result

    def test_variable_node_no_callers(self, server):
        result = tool_get_callers(server, "app")
        assert "<- (none)" in result


# ===================================================================
# tool_get_callees
# ===================================================================


class TestToolGetCallees:
    def test_has_callees(self, server):
        result = tool_get_callees(server, "login")
        assert "->" in result
        assert "validate" in result

    def test_no_callees(self, server):
        result = tool_get_callees(server, "hash_pw")
        assert "-> (none)" in result

    def test_not_found(self, server):
        result = tool_get_callees(server, "nonexistent")
        assert "not found" in result

    def test_multiple_callees(self, server):
        result = tool_get_callees(server, "validate")
        assert "hash_pw" in result

    def test_variable_no_callees(self, server):
        result = tool_get_callees(server, "app")
        assert "-> (none)" in result


# ===================================================================
# tool_get_file_deps
# ===================================================================


class TestToolGetFileDeps:
    def test_has_deps(self, server):
        # src/api.py has edges to src/auth.py (via login->validate, register->validate)
        result = tool_get_file_deps(server, "src/api.py")
        assert "src/api.py imports:" in result
        assert "src/auth.py" in result

    def test_no_cross_file_deps(self, server):
        # src/auth.py: validate->hash_pw is same-file, no cross-file deps
        result = tool_get_file_deps(server, "src/auth.py")
        assert "(none)" in result

    def test_not_found(self, server):
        result = tool_get_file_deps(server, "nonexistent.py")
        assert "not found" in result

    def test_suffix_matching(self, server):
        result = tool_get_file_deps(server, "api.py")
        assert "src/api.py imports:" in result
        assert "src/auth.py" in result

    def test_deps_are_sorted(self, server):
        """Dependencies should be sorted alphabetically."""
        # Build a graph where a file depends on multiple others
        graph = LiquidGraph()
        n1 = _make_node("a", "function", "main.py", 1, 1, node_id="m:fn:a")
        n2 = _make_node("b", "function", "zlib.py", 1, 1, node_id="z:fn:b")
        n3 = _make_node("c", "function", "alpha.py", 1, 1, node_id="a:fn:c")
        graph.add_node(n1)
        graph.add_node(n2)
        graph.add_node(n3)
        graph.add_edge(GraphEdge(source_id=n1.id, target_id=n2.id, edge_type="calls"))
        graph.add_edge(GraphEdge(source_id=n1.id, target_id=n3.id, edge_type="calls"))
        srv = FakeServer(graph)

        result = tool_get_file_deps(srv, "main.py")
        lines = result.strip().split("\n")
        # Should be sorted: alpha.py before zlib.py
        assert "alpha.py" in lines[1]
        assert "zlib.py" in lines[2]

    def test_main_py_has_dep_on_api(self, server):
        # src/main.py::startup -> src/api.py::login
        result = tool_get_file_deps(server, "src/main.py")
        assert "src/api.py" in result


# ===================================================================
# tool_get_file_rdeps
# ===================================================================


class TestToolGetFileRdeps:
    def test_has_rdeps(self, server):
        # src/auth.py is called from src/api.py (login->validate, register->validate)
        result = tool_get_file_rdeps(server, "src/auth.py")
        assert "src/auth.py imported-by" in result
        assert "src/api.py" in result

    def test_no_rdeps(self, server):
        # src/main.py has no incoming cross-file edges (startup is only outgoing)
        result = tool_get_file_rdeps(server, "src/main.py")
        assert "(none)" in result

    def test_not_found(self, server):
        result = tool_get_file_rdeps(server, "nonexistent.py")
        assert "not found" in result

    def test_suffix_matching(self, server):
        result = tool_get_file_rdeps(server, "auth.py")
        assert "src/auth.py imported-by" in result
        assert "src/api.py" in result

    def test_depth_1_default(self, server):
        result = tool_get_file_rdeps(server, "src/auth.py", depth=1)
        assert "depth=1" in result
        assert "src/api.py" in result
        # main.py depends on api.py which depends on auth.py, but at depth=1
        # we should NOT see main.py
        assert "src/main.py" not in result

    def test_depth_2(self, server):
        # At depth=2: auth.py <- api.py <- main.py (startup->login)
        result = tool_get_file_rdeps(server, "src/auth.py", depth=2)
        assert "depth=2" in result
        assert "src/api.py" in result
        assert "src/main.py" in result  # transitive rdep

    def test_depth_clamped_to_1(self, server):
        result = tool_get_file_rdeps(server, "src/auth.py", depth=0)
        assert "src/api.py" in result

    def test_rdeps_are_sorted(self, server):
        """Reverse dependencies should be sorted."""
        result = tool_get_file_rdeps(server, "src/auth.py")
        # Only one rdep in this case, but check format
        assert "src/auth.py imported-by (depth=1):" in result


# ===================================================================
# Edge cases and integration
# ===================================================================


class TestEdgeCases:
    def test_empty_graph(self):
        graph = LiquidGraph()
        srv = FakeServer(graph)

        assert tool_find_symbol(srv, "anything") == "Symbol 'anything' not found in graph"
        assert "not found" in tool_get_callers(srv, "anything")
        assert "not found" in tool_get_callees(srv, "anything")
        assert "not found" in tool_get_file_deps(srv, "any.py")
        assert "not found" in tool_get_file_rdeps(srv, "any.py")

    def test_self_loop_excluded_from_file_deps(self):
        """Edges within the same file should not appear in file deps."""
        graph = LiquidGraph()
        n1 = _make_node("a", "function", "x.py", 1, 5, node_id="x:fn:a")
        n2 = _make_node("b", "function", "x.py", 10, 15, node_id="x:fn:b")
        graph.add_node(n1)
        graph.add_node(n2)
        graph.add_edge(GraphEdge(source_id=n1.id, target_id=n2.id, edge_type="calls"))
        srv = FakeServer(graph)

        result = tool_get_file_deps(srv, "x.py")
        assert "(none)" in result

    def test_self_loop_excluded_from_file_rdeps(self):
        """Same-file edges should not appear in file rdeps."""
        graph = LiquidGraph()
        n1 = _make_node("a", "function", "x.py", 1, 5, node_id="x:fn:a")
        n2 = _make_node("b", "function", "x.py", 10, 15, node_id="x:fn:b")
        graph.add_node(n1)
        graph.add_node(n2)
        graph.add_edge(GraphEdge(source_id=n1.id, target_id=n2.id, edge_type="calls"))
        srv = FakeServer(graph)

        result = tool_get_file_rdeps(srv, "x.py")
        assert "(none)" in result

    def test_find_symbol_truncation(self):
        """Verify that > 30 matches get truncated."""
        graph = LiquidGraph()
        for i in range(35):
            n = _make_node(
                "dup", "function", f"f{i}.py", 1, 1,
                node_id=f"f{i}:fn:dup",
            )
            graph.add_node(n)
        srv = FakeServer(graph)

        result = tool_find_symbol(srv, "dup")
        lines = result.strip().split("\n")
        assert len(lines) == 31  # 30 results + "... and 5 more"
        assert "... and 5 more" in lines[-1]

    def test_callers_depth_no_cycle(self):
        """BFS should not loop on cycles."""
        graph = LiquidGraph()
        n1 = _make_node("a", "function", "a.py", 1, 5, node_id="a:fn:a")
        n2 = _make_node("b", "function", "b.py", 1, 5, node_id="b:fn:b")
        graph.add_node(n1)
        graph.add_node(n2)
        # a -> b -> a (cycle)
        graph.add_edge(GraphEdge(source_id=n1.id, target_id=n2.id, edge_type="calls"))
        graph.add_edge(GraphEdge(source_id=n2.id, target_id=n1.id, edge_type="calls"))
        srv = FakeServer(graph)

        # Should not infinite-loop; depth=10 to stress the cycle
        result = tool_get_callers(srv, "a", depth=10)
        assert "b" in result  # b calls a
        # Should complete without error

    def test_file_deps_deduplicates(self):
        """Multiple edges to the same file should produce one entry."""
        graph = LiquidGraph()
        n1 = _make_node("a", "function", "main.py", 1, 5, node_id="m:fn:a")
        n2 = _make_node("b", "function", "main.py", 10, 15, node_id="m:fn:b")
        n3 = _make_node("c", "function", "util.py", 1, 5, node_id="u:fn:c")
        n4 = _make_node("d", "function", "util.py", 10, 15, node_id="u:fn:d")
        graph.add_node(n1)
        graph.add_node(n2)
        graph.add_node(n3)
        graph.add_node(n4)
        graph.add_edge(GraphEdge(source_id=n1.id, target_id=n3.id, edge_type="calls"))
        graph.add_edge(GraphEdge(source_id=n2.id, target_id=n4.id, edge_type="calls"))
        srv = FakeServer(graph)

        result = tool_get_file_deps(srv, "main.py")
        # "util.py" should appear exactly once
        assert result.count("util.py") == 1

    def test_rdeps_depth_2_no_duplicate_files(self):
        """BFS should not duplicate files at depth > 1."""
        graph = LiquidGraph()
        n1 = _make_node("a", "function", "core.py", 1, 5, node_id="c:fn:a")
        n2 = _make_node("b", "function", "mid.py", 1, 5, node_id="m:fn:b")
        n3 = _make_node("c", "function", "outer.py", 1, 5, node_id="o:fn:c")
        graph.add_node(n1)
        graph.add_node(n2)
        graph.add_node(n3)
        # outer -> mid -> core
        graph.add_edge(GraphEdge(source_id=n3.id, target_id=n2.id, edge_type="calls"))
        graph.add_edge(GraphEdge(source_id=n2.id, target_id=n1.id, edge_type="calls"))
        srv = FakeServer(graph)

        result = tool_get_file_rdeps(srv, "core.py", depth=2)
        assert "mid.py" in result
        assert "outer.py" in result
        # Each file should appear exactly once in the output
        lines = result.strip().split("\n")
        file_lines = [l.strip() for l in lines[1:]]  # skip header
        assert len(file_lines) == len(set(file_lines))
