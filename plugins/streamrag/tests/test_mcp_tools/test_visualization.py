"""Tests for the visualize_deps MCP tool.

Test graphs:
1. Chain graph: main.py -> api.py -> auth.py -> db.py
2. Star graph: api.py depends on auth.py, db.py, cache.py

Tests verify Mermaid and DOT output, BFS depth limits,
file vs entity resolution, and edge cases.
"""

import pytest

from streamrag.graph import LiquidGraph
from streamrag.models import GraphEdge, GraphNode
from streamrag.mcp_tools.visualization import (
    _bfs_entity_deps,
    _bfs_file_deps,
    _render_dot,
    _render_mermaid,
    _sanitize_mermaid_id,
    _short_label,
    tool_visualize_deps,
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
    def __init__(self, graph: LiquidGraph) -> None:
        self.graph = graph


class FakeServer:
    def __init__(self, graph: LiquidGraph) -> None:
        self._bridge = FakeBridge(graph)

    def _ensure_graph_loaded(self):
        return self._bridge


# ---------------------------------------------------------------------------
# Graph builders
# ---------------------------------------------------------------------------


def _build_chain_graph() -> LiquidGraph:
    """main.py::startup -> api.py::handle -> auth.py::validate -> db.py::query"""
    graph = LiquidGraph()

    startup = _make_node("startup", "function", "src/main.py", 5, 15)
    handle = _make_node("handle", "function", "src/api.py", 10, 30)
    validate = _make_node("validate", "function", "src/auth.py", 5, 20)
    query = _make_node("query", "function", "src/db.py", 1, 10)

    for n in [startup, handle, validate, query]:
        graph.add_node(n)

    graph.add_edge(GraphEdge(
        source_id=startup.id, target_id=handle.id, edge_type="calls",
    ))
    graph.add_edge(GraphEdge(
        source_id=handle.id, target_id=validate.id, edge_type="calls",
    ))
    graph.add_edge(GraphEdge(
        source_id=validate.id, target_id=query.id, edge_type="calls",
    ))

    return graph


def _build_star_graph() -> LiquidGraph:
    """api.py has 3 deps: auth.py, db.py, cache.py"""
    graph = LiquidGraph()

    api_fn = _make_node("handler", "function", "src/api.py", 1, 20)
    auth_fn = _make_node("check_auth", "function", "src/auth.py", 1, 10)
    db_fn = _make_node("get_data", "function", "src/db.py", 1, 10)
    cache_fn = _make_node("cached", "function", "src/cache.py", 1, 10)

    for n in [api_fn, auth_fn, db_fn, cache_fn]:
        graph.add_node(n)

    graph.add_edge(GraphEdge(
        source_id=api_fn.id, target_id=auth_fn.id, edge_type="calls",
    ))
    graph.add_edge(GraphEdge(
        source_id=api_fn.id, target_id=db_fn.id, edge_type="calls",
    ))
    graph.add_edge(GraphEdge(
        source_id=api_fn.id, target_id=cache_fn.id, edge_type="calls",
    ))

    return graph


@pytest.fixture
def chain_graph() -> LiquidGraph:
    return _build_chain_graph()


@pytest.fixture
def chain_server(chain_graph) -> FakeServer:
    return FakeServer(chain_graph)


@pytest.fixture
def star_graph() -> LiquidGraph:
    return _build_star_graph()


@pytest.fixture
def star_server(star_graph) -> FakeServer:
    return FakeServer(star_graph)


# ===================================================================
# _sanitize_mermaid_id
# ===================================================================


class TestSanitizeMermaidId:
    def test_simple_name(self):
        assert _sanitize_mermaid_id("auth") == "auth"

    def test_dot_replacement(self):
        assert _sanitize_mermaid_id("auth.py") == "auth_py"

    def test_slash_replacement(self):
        assert _sanitize_mermaid_id("src/auth.py") == "src_auth_py"

    def test_hyphen_replacement(self):
        assert _sanitize_mermaid_id("my-module") == "my_module"

    def test_multiple_special_chars(self):
        result = _sanitize_mermaid_id("src/auth/validate.py")
        assert "." not in result
        assert "/" not in result
        assert result == "src_auth_validate_py"

    def test_already_clean(self):
        assert _sanitize_mermaid_id("validate_token") == "validate_token"


# ===================================================================
# _short_label
# ===================================================================


class TestShortLabel:
    def test_file_path(self):
        assert _short_label("src/auth/validate.py") == "validate.py"

    def test_entity_name(self):
        assert _short_label("validate_token") == "validate_token"

    def test_simple_file(self):
        assert _short_label("auth.py") == "auth.py"

    def test_deep_path(self):
        assert _short_label("a/b/c/d/file.py") == "file.py"

    def test_backslash_path(self):
        assert _short_label("src\\auth\\validate.py") == "validate.py"


# ===================================================================
# _render_mermaid
# ===================================================================


class TestRenderMermaid:
    def test_basic_output(self):
        nodes = ["src/auth.py", "src/db.py"]
        edges = [("src/auth.py", "src/db.py", "calls")]
        result = _render_mermaid(nodes, edges, is_file_graph=True)
        assert "flowchart LR" in result
        assert "src_auth_py" in result
        assert "src_db_py" in result
        assert "-->" in result

    def test_labels_are_short(self):
        nodes = ["src/auth/validate.py"]
        edges = []
        result = _render_mermaid(nodes, edges, is_file_graph=True)
        assert '"validate.py"' in result

    def test_entity_labels_unchanged(self):
        nodes = ["validate_token", "hash_password"]
        edges = [("validate_token", "hash_password", "calls")]
        result = _render_mermaid(nodes, edges, is_file_graph=False)
        assert '"validate_token"' in result
        assert '"hash_password"' in result

    def test_multiple_edges(self):
        nodes = ["a.py", "b.py", "c.py"]
        edges = [("a.py", "b.py", "calls"), ("a.py", "c.py", "calls")]
        result = _render_mermaid(nodes, edges, is_file_graph=True)
        assert result.count("-->") == 2


# ===================================================================
# _render_dot
# ===================================================================


class TestRenderDot:
    def test_basic_output(self):
        nodes = ["src/auth.py", "src/db.py"]
        edges = [("src/auth.py", "src/db.py", "calls")]
        result = _render_dot(nodes, edges, is_file_graph=True)
        assert "digraph deps" in result
        assert "rankdir=LR" in result
        assert "->" in result
        assert result.strip().endswith("}")

    def test_node_labels(self):
        nodes = ["src/auth/validate.py"]
        edges = []
        result = _render_dot(nodes, edges, is_file_graph=True)
        assert 'label="validate.py"' in result

    def test_entity_labels(self):
        nodes = ["validate_token"]
        edges = []
        result = _render_dot(nodes, edges, is_file_graph=False)
        assert 'label="validate_token"' in result

    def test_multiple_edges(self):
        nodes = ["a", "b", "c"]
        edges = [("a", "b", "calls"), ("a", "c", "calls")]
        result = _render_dot(nodes, edges, is_file_graph=False)
        assert result.count("->") == 2


# ===================================================================
# _bfs_file_deps
# ===================================================================


class TestBfsFileDeps:
    def test_depth_1(self, chain_graph):
        """Depth 1 from api.py should find auth.py and main.py."""
        nodes, edges = _bfs_file_deps(chain_graph, "src/api.py", 1)
        assert "src/api.py" in nodes
        assert "src/auth.py" in nodes  # outgoing
        assert "src/main.py" in nodes  # incoming
        # api -> auth edge (3-element tuple with edge_type)
        assert ("src/api.py", "src/auth.py", "calls") in edges
        # main -> api edge
        assert ("src/main.py", "src/api.py", "calls") in edges

    def test_depth_2_reaches_further(self, chain_graph):
        """Depth 2 from api.py should also find db.py."""
        nodes, edges = _bfs_file_deps(chain_graph, "src/api.py", 2)
        assert "src/db.py" in nodes

    def test_start_always_included(self, chain_graph):
        """Start file is always in the result."""
        nodes, edges = _bfs_file_deps(chain_graph, "src/db.py", 1)
        assert "src/db.py" in nodes

    def test_no_deps_returns_start_only(self):
        """File with no edges returns just itself."""
        graph = LiquidGraph()
        n = _make_node("alone", "function", "solo.py", 1, 5)
        graph.add_node(n)
        nodes, edges = _bfs_file_deps(graph, "solo.py", 2)
        assert nodes == ["solo.py"]
        assert edges == []

    def test_no_duplicate_edges(self, star_graph):
        """Edges should not be duplicated."""
        nodes, edges = _bfs_file_deps(star_graph, "src/api.py", 1)
        # Check no duplicate edge tuples
        assert len(edges) == len(set(edges))

    def test_edges_have_edge_type(self, chain_graph):
        """All edges should be 3-element tuples with edge_type."""
        nodes, edges = _bfs_file_deps(chain_graph, "src/api.py", 2)
        for edge in edges:
            assert len(edge) == 3, f"Edge should be 3-tuple, got {edge}"
            assert edge[2] == "calls"


# ===================================================================
# _bfs_entity_deps
# ===================================================================


class TestBfsEntityDeps:
    def test_basic(self, chain_graph):
        """BFS from handle -> finds validate (outgoing) and startup (incoming)."""
        handle_id = "src/api.py:function:handle"
        entities, edges = _bfs_entity_deps(chain_graph, handle_id, 1)
        entity_names = [info[0] for info in entities]
        assert "handle" in entity_names
        assert "validate" in entity_names
        assert "startup" in entity_names
        assert ("handle", "validate", "calls") in edges
        assert ("startup", "handle", "calls") in edges

    def test_entity_info_tuples(self, chain_graph):
        """Entity info should be (name, type, file_path) tuples."""
        handle_id = "src/api.py:function:handle"
        entities, edges = _bfs_entity_deps(chain_graph, handle_id, 1)
        for info in entities:
            assert len(info) == 3, f"Entity info should be 3-tuple, got {info}"
            name, node_type, file_path = info
            assert isinstance(name, str)
            assert isinstance(node_type, str)
            assert isinstance(file_path, str)

    def test_depth_limits(self, chain_graph):
        """Depth 1 from handle should not reach query."""
        handle_id = "src/api.py:function:handle"
        entities, edges = _bfs_entity_deps(chain_graph, handle_id, 1)
        entity_names = [info[0] for info in entities]
        assert "query" not in entity_names

    def test_depth_2_reaches_further(self, chain_graph):
        """Depth 2 from handle should reach query."""
        handle_id = "src/api.py:function:handle"
        entities, edges = _bfs_entity_deps(chain_graph, handle_id, 2)
        entity_names = [info[0] for info in entities]
        assert "query" in entity_names

    def test_nonexistent_node(self, chain_graph):
        """Nonexistent node ID -> empty results."""
        entities, edges = _bfs_entity_deps(chain_graph, "nonexistent", 2)
        assert entities == []
        assert edges == []


# ===================================================================
# tool_visualize_deps -- file target
# ===================================================================


class TestVisualizeDepsFile:
    def test_mermaid_output(self, chain_server):
        result = tool_visualize_deps(chain_server, "src/api.py")
        assert "flowchart LR" in result
        assert "-->" in result
        # Should have nodes for api.py and its neighbors
        assert "api_py" in result or "api" in result

    def test_dot_output(self, chain_server):
        result = tool_visualize_deps(chain_server, "src/api.py", format="dot")
        assert "digraph deps" in result
        assert "->" in result
        assert "rankdir=LR" in result

    def test_suffix_resolution(self, chain_server):
        """'api.py' resolves to 'src/api.py'."""
        result = tool_visualize_deps(chain_server, "api.py")
        assert "flowchart LR" in result
        assert "-->" in result

    def test_depth_1_limits_traversal(self, chain_server):
        """Depth 1 should only show immediate neighbors."""
        result = tool_visualize_deps(chain_server, "src/api.py", depth=1)
        assert "flowchart LR" in result
        # api.py connects to auth.py (outgoing) and main.py (incoming)
        # But db.py should NOT appear at depth 1 from api.py
        # (db.py is 2 hops away via auth.py)
        assert "auth" in result
        assert "main" in result

    def test_depth_2_reaches_further(self, chain_server):
        """Depth 2 should reach db.py."""
        result = tool_visualize_deps(chain_server, "src/api.py", depth=2)
        assert "db" in result

    def test_star_graph_all_deps(self, star_server):
        """Star graph from api.py should show all 3 dependencies."""
        result = tool_visualize_deps(star_server, "src/api.py")
        assert "auth" in result
        assert "db" in result
        assert "cache" in result


# ===================================================================
# tool_visualize_deps -- entity target
# ===================================================================


class TestVisualizeDepsEntity:
    def test_entity_mermaid(self, chain_server):
        """Entity target should produce Mermaid with entity names."""
        result = tool_visualize_deps(chain_server, "handle")
        assert "flowchart LR" in result
        assert "validate" in result
        assert "startup" in result

    def test_entity_dot(self, chain_server):
        """Entity target with DOT format."""
        result = tool_visualize_deps(chain_server, "handle", format="dot")
        assert "digraph deps" in result
        assert "validate" in result

    def test_entity_depth(self, chain_server):
        """Depth control works for entity targets too."""
        result_d1 = tool_visualize_deps(chain_server, "handle", depth=1)
        result_d2 = tool_visualize_deps(chain_server, "handle", depth=2)
        # At depth 1, query should not appear
        assert "query" not in result_d1
        # At depth 2, query should appear
        assert "query" in result_d2


# ===================================================================
# tool_visualize_deps -- edge cases
# ===================================================================


class TestVisualizeDepsEdgeCases:
    def test_not_found(self, chain_server):
        """Nonexistent target -> error message."""
        result = tool_visualize_deps(chain_server, "nonexistent")
        assert "not found" in result.lower()

    def test_isolated_node_file(self):
        """File with no cross-file deps -> 'no dependencies' message."""
        graph = LiquidGraph()
        n = _make_node("alone", "function", "solo.py", 1, 5)
        graph.add_node(n)
        srv = FakeServer(graph)
        result = tool_visualize_deps(srv, "solo.py")
        assert "no dependencies" in result.lower()

    def test_isolated_entity(self):
        """Entity with no edges -> 'no dependencies' message."""
        graph = LiquidGraph()
        n = _make_node("alone", "function", "solo.py", 1, 5)
        graph.add_node(n)
        srv = FakeServer(graph)
        result = tool_visualize_deps(srv, "alone")
        assert "no dependencies" in result.lower()

    def test_invalid_format_defaults_to_mermaid(self, chain_server):
        """Invalid format falls back to mermaid."""
        result = tool_visualize_deps(chain_server, "src/api.py", format="xml")
        assert "flowchart LR" in result

    def test_depth_clamped_min(self, chain_server):
        """Depth < 1 is clamped to 1."""
        result = tool_visualize_deps(chain_server, "src/api.py", depth=0)
        assert "flowchart LR" in result

    def test_depth_clamped_max(self, chain_server):
        """Depth > 10 is clamped to 10."""
        result = tool_visualize_deps(chain_server, "src/api.py", depth=100)
        assert "flowchart LR" in result

    def test_empty_graph(self):
        """Empty graph -> not found."""
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_visualize_deps(srv, "any.py")
        assert "not found" in result.lower()

    def test_format_case_insensitive(self, chain_server):
        """Format parameter should be case insensitive."""
        result = tool_visualize_deps(chain_server, "src/api.py", format="DOT")
        assert "digraph deps" in result

    def test_format_whitespace_trimmed(self, chain_server):
        """Format parameter whitespace should be trimmed."""
        result = tool_visualize_deps(chain_server, "src/api.py", format=" mermaid ")
        assert "flowchart LR" in result


# ===================================================================
# Enhanced tests -- _render_mermaid
# ===================================================================


class TestRenderMermaidEnhanced:
    def test_edge_labels(self):
        nodes = ["src/auth.py", "src/db.py"]
        edges = [("src/auth.py", "src/db.py", "calls")]
        result = _render_mermaid(nodes, edges, is_file_graph=True)
        assert "|calls|" in result

    def test_target_highlighting(self):
        nodes = ["src/auth.py", "src/db.py"]
        edges = [("src/auth.py", "src/db.py", "calls")]
        result = _render_mermaid(nodes, edges, is_file_graph=True, target_node="src/auth.py")
        assert "stroke:#f66" in result
        assert "[[" in result

    def test_subgraph_grouping(self):
        nodes = ["src/auth.py", "src/db.py", "lib/utils.py"]
        edges = [("src/auth.py", "lib/utils.py", "imports")]
        result = _render_mermaid(nodes, edges, is_file_graph=True)
        assert "subgraph" in result

    def test_multiple_edge_types_combined(self):
        nodes = ["a", "b"]
        edges = [("a", "b", "calls"), ("a", "b", "imports")]
        result = _render_mermaid(nodes, edges, is_file_graph=False)
        assert "calls" in result
        assert "imports" in result


# ===================================================================
# Enhanced tests -- _render_dot
# ===================================================================


class TestRenderDotEnhanced:
    def test_edge_labels(self):
        nodes = ["src/auth.py", "src/db.py"]
        edges = [("src/auth.py", "src/db.py", "calls")]
        result = _render_dot(nodes, edges, is_file_graph=True)
        assert 'label="calls"' in result

    def test_target_highlighting(self):
        nodes = ["src/auth.py", "src/db.py"]
        edges = [("src/auth.py", "src/db.py", "calls")]
        result = _render_dot(nodes, edges, is_file_graph=True, target_node="src/auth.py")
        assert "bold" in result or "red" in result


# ===================================================================
# Enhanced tests -- tool_visualize_deps
# ===================================================================


class TestVisualizeDepsEnhanced:
    def test_stats_appended(self, chain_server):
        result = tool_visualize_deps(chain_server, "src/api.py")
        assert "files" in result
        assert "edges" in result
        assert "depth=" in result

    def test_target_highlighted_in_output(self, chain_server):
        result = tool_visualize_deps(chain_server, "src/api.py")
        assert "stroke:#f66" in result or "[[" in result
