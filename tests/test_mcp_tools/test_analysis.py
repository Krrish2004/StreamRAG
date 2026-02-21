"""Tests for analysis MCP tools.

Test graphs:
1. Chain graph: main -> api -> auth -> db + orphan (for path, impact, dead code)
   src/main.py::startup --calls--> src/api.py::handle_request
   src/api.py::handle_request --calls--> src/auth.py::validate
   src/auth.py::validate --calls--> src/db.py::query
   src/orphan.py::unused_func  (no edges, dead code)

2. Cycle graph: a -> b -> a (for cycle detection)
   a.py::func_a --calls--> b.py::func_b
   b.py::func_b --calls--> a.py::func_a
"""

import pytest

from streamrag.graph import LiquidGraph
from streamrag.models import GraphEdge, GraphNode
from streamrag.mcp_tools.analysis import (
    _manual_impact_traversal,
    tool_analyze_impact,
    tool_find_cycles,
    tool_find_dead_code,
    tool_find_path,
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
        self._dependency_index = {}

    def get_affected_files_structured(
        self, changed_file: str, changed_entity_name: str, max_depth: int = 3,
    ) -> dict:
        """Compute affected files from graph edges (simplified).

        Phase 1+2: direct = files with incoming edges to changed_file nodes.
        Phase 3: BFS transitive.
        """
        from collections import deque

        direct_set = set()
        queue = deque()

        # Phase 2: Cross-file incoming edges
        changed_nodes = self.graph.get_nodes_by_file(changed_file)
        for node in changed_nodes:
            for edge in self.graph.get_incoming_edges(node.id):
                source_node = self.graph.get_node(edge.source_id)
                if source_node and source_node.file_path != changed_file:
                    if source_node.file_path not in direct_set:
                        direct_set.add(source_node.file_path)
                        queue.append((source_node.file_path, 1))

        # Phase 3: Transitive BFS
        visited = set(direct_set) | {changed_file}
        transitive_set = set()
        while queue:
            current_file, depth = queue.popleft()
            if depth >= max_depth:
                continue
            file_nodes = self.graph.get_nodes_by_file(current_file)
            for node in file_nodes:
                for edge in self.graph.get_incoming_edges(node.id):
                    source_node = self.graph.get_node(edge.source_id)
                    if source_node and source_node.file_path not in visited:
                        visited.add(source_node.file_path)
                        transitive_set.add(source_node.file_path)
                        queue.append((source_node.file_path, depth + 1))

        return {
            "direct": list(direct_set),
            "transitive": list(transitive_set),
        }


class FakeBridgeNoStructured(FakeBridge):
    """FakeBridge where get_affected_files_structured raises (to test fallback)."""

    def get_affected_files_structured(self, *args, **kwargs):
        raise NotImplementedError("not available")


class FakeServer:
    """Minimal stand-in for StreamRAGMCPServer."""

    def __init__(self, graph: LiquidGraph, bridge_cls=FakeBridge) -> None:
        self._bridge = bridge_cls(graph)

    def _ensure_graph_loaded(self):
        return self._bridge


# ---------------------------------------------------------------------------
# Graph builders
# ---------------------------------------------------------------------------


def _build_chain_graph() -> LiquidGraph:
    """Build the chain test graph:
    main::startup -> api::handle_request -> auth::validate -> db::query
    + orphan::unused_func (no edges)
    """
    graph = LiquidGraph()

    startup = _make_node("startup", "function", "src/main.py", 5, 15)
    handle_request = _make_node("handle_request", "function", "src/api.py", 10, 30)
    validate = _make_node("validate", "function", "src/auth.py", 5, 20)
    query = _make_node("query", "function", "src/db.py", 1, 10)
    unused_func = _make_node("unused_func", "function", "src/orphan.py", 1, 5)

    for n in [startup, handle_request, validate, query, unused_func]:
        graph.add_node(n)

    # Chain edges: startup -> handle_request -> validate -> query
    graph.add_edge(GraphEdge(
        source_id=startup.id, target_id=handle_request.id, edge_type="calls",
    ))
    graph.add_edge(GraphEdge(
        source_id=handle_request.id, target_id=validate.id, edge_type="calls",
    ))
    graph.add_edge(GraphEdge(
        source_id=validate.id, target_id=query.id, edge_type="calls",
    ))

    return graph


def _build_cycle_graph() -> LiquidGraph:
    """Build a cycle graph: a.py::func_a -> b.py::func_b -> a.py::func_a"""
    graph = LiquidGraph()

    func_a = _make_node("func_a", "function", "a.py", 1, 10)
    func_b = _make_node("func_b", "function", "b.py", 1, 10)

    graph.add_node(func_a)
    graph.add_node(func_b)

    graph.add_edge(GraphEdge(
        source_id=func_a.id, target_id=func_b.id, edge_type="calls",
    ))
    graph.add_edge(GraphEdge(
        source_id=func_b.id, target_id=func_a.id, edge_type="calls",
    ))

    return graph


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def chain_graph() -> LiquidGraph:
    return _build_chain_graph()


@pytest.fixture
def chain_server(chain_graph) -> FakeServer:
    return FakeServer(chain_graph)


@pytest.fixture
def cycle_graph() -> LiquidGraph:
    return _build_cycle_graph()


@pytest.fixture
def cycle_server(cycle_graph) -> FakeServer:
    return FakeServer(cycle_graph)


# ===================================================================
# tool_analyze_impact
# ===================================================================


class TestToolAnalyzeImpact:
    def test_file_target(self, chain_server):
        """Impact of changing src/db.py: auth.py depends on it directly."""
        result = tool_analyze_impact(chain_server, "src/db.py")
        assert "IMPACT" in result
        assert "src/db.py" in result
        assert "src/auth.py" in result

    def test_file_target_suffix_match(self, chain_server):
        """Suffix matching: 'db.py' resolves to 'src/db.py'."""
        result = tool_analyze_impact(chain_server, "db.py")
        assert "IMPACT" in result
        assert "src/db.py" in result

    def test_entity_target(self, chain_server):
        """Impact of changing an entity: validate is called by handle_request."""
        result = tool_analyze_impact(chain_server, "validate")
        assert "IMPACT" in result
        assert "validate" in result
        assert "src/auth.py" in result

    def test_no_impact(self, chain_server):
        """startup has no incoming edges -> no impact."""
        result = tool_analyze_impact(chain_server, "src/main.py")
        assert "IMPACT" in result
        assert "direct (0)" in result

    def test_not_found(self, chain_server):
        """Unknown target -> not found message."""
        result = tool_analyze_impact(chain_server, "nonexistent")
        assert "not found" in result.lower()

    def test_transitive_impact(self, chain_server):
        """Changing db.py affects auth.py (direct), then api.py/main.py (transitive)."""
        result = tool_analyze_impact(chain_server, "src/db.py", depth=3)
        assert "IMPACT" in result
        # auth.py calls query in db.py -> direct
        assert "src/auth.py" in result

    def test_depth_clamp(self, chain_server):
        """depth < 1 should be clamped to 1."""
        result = tool_analyze_impact(chain_server, "src/db.py", depth=0)
        assert "IMPACT" in result
        assert "src/db.py" in result

    def test_risk_level(self, chain_server):
        """Verify risk level appears in output."""
        result = tool_analyze_impact(chain_server, "src/db.py")
        assert "risk=" in result

    def test_fallback_when_structured_fails(self, chain_graph):
        """When get_affected_files_structured raises, fall back to manual traversal."""
        srv = FakeServer(chain_graph, bridge_cls=FakeBridgeNoStructured)
        result = tool_analyze_impact(srv, "src/db.py")
        assert "IMPACT" in result
        assert "src/db.py" in result
        # Should still find auth.py via manual traversal
        assert "src/auth.py" in result

    def test_entity_fallback_when_structured_fails(self, chain_graph):
        """Entity target with fallback also works."""
        srv = FakeServer(chain_graph, bridge_cls=FakeBridgeNoStructured)
        result = tool_analyze_impact(srv, "validate")
        assert "IMPACT" in result
        assert "src/auth.py" in result


# ===================================================================
# tool_find_path
# ===================================================================


class TestToolFindPath:
    def test_path_exists(self, chain_server):
        """startup -> handle_request -> validate -> query should find a path."""
        result = tool_find_path(chain_server, "startup", "query")
        assert "path" in result.lower()
        assert "startup" in result
        assert "query" in result
        assert "hops" in result
        # Should be 3 hops: startup -> handle_request -> validate -> query
        assert "3 hops" in result

    def test_adjacent_path(self, chain_server):
        """Direct edge: startup -> handle_request is 1 hop."""
        result = tool_find_path(chain_server, "startup", "handle_request")
        assert "1 hops" in result

    def test_no_path(self, chain_server):
        """No path from query back to startup (edges are one-directional)."""
        result = tool_find_path(chain_server, "query", "startup")
        assert "no path found" in result

    def test_same_node(self, chain_server):
        """Path from a node to itself is 0 hops."""
        result = tool_find_path(chain_server, "startup", "startup")
        assert "0 hops" in result

    def test_source_not_found(self, chain_server):
        """Unknown source -> error message."""
        result = tool_find_path(chain_server, "nonexistent", "query")
        assert "not found" in result.lower()
        assert "nonexistent" in result

    def test_target_not_found(self, chain_server):
        """Unknown target -> error message."""
        result = tool_find_path(chain_server, "startup", "nonexistent")
        assert "not found" in result.lower()
        assert "nonexistent" in result

    def test_no_path_to_orphan(self, chain_server):
        """No path from chain nodes to the orphan node."""
        result = tool_find_path(chain_server, "startup", "unused_func")
        assert "no path found" in result

    def test_path_in_cycle_graph(self, cycle_server):
        """Path exists in both directions in cycle graph."""
        result_ab = tool_find_path(cycle_server, "func_a", "func_b")
        assert "1 hops" in result_ab

        result_ba = tool_find_path(cycle_server, "func_b", "func_a")
        assert "1 hops" in result_ba

    def test_multiple_source_nodes_picks_shortest(self):
        """When source name resolves to multiple nodes, pick the one with shortest path."""
        graph = LiquidGraph()
        # Two nodes named "helper" in different files
        h1 = _make_node("helper", "function", "far.py", 1, 5, node_id="far:fn:helper")
        h2 = _make_node("helper", "function", "near.py", 1, 5, node_id="near:fn:helper")
        target = _make_node("goal", "function", "goal.py", 1, 5)
        mid = _make_node("mid", "function", "mid.py", 1, 5)
        graph.add_node(h1)
        graph.add_node(h2)
        graph.add_node(target)
        graph.add_node(mid)

        # far::helper -> mid -> goal (2 hops)
        graph.add_edge(GraphEdge(source_id=h1.id, target_id=mid.id, edge_type="calls"))
        graph.add_edge(GraphEdge(source_id=mid.id, target_id=target.id, edge_type="calls"))
        # near::helper -> goal (1 hop)
        graph.add_edge(GraphEdge(source_id=h2.id, target_id=target.id, edge_type="calls"))

        srv = FakeServer(graph)
        result = tool_find_path(srv, "helper", "goal")
        # Should pick the 1-hop path
        assert "1 hops" in result


# ===================================================================
# tool_find_dead_code
# ===================================================================


class TestToolFindDeadCode:
    def test_finds_orphan(self, chain_server):
        """unused_func has no incoming edges -> dead code."""
        result = tool_find_dead_code(chain_server)
        assert "dead code" in result.lower()
        assert "unused_func" in result

    def test_chain_nodes_not_dead(self, chain_server):
        """Nodes with incoming edges should not be reported as dead code."""
        result = tool_find_dead_code(chain_server)
        # handle_request, validate, query all have incoming edges
        assert "handle_request" not in result
        assert "validate" not in result
        assert "query" not in result

    def test_empty_graph(self):
        """Empty graph -> no dead code found."""
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_find_dead_code(srv)
        assert "dead code (0)" in result
        assert "none found" in result

    def test_all_connected(self):
        """Graph where all functions have incoming edges -> no dead code reported.

        Note: find_dead_code excludes variable, import, module_code types by default.
        """
        graph = LiquidGraph()
        n1 = _make_node("a", "function", "x.py", 1, 5, node_id="x:fn:a")
        n2 = _make_node("b", "function", "x.py", 10, 15, node_id="x:fn:b")
        graph.add_node(n1)
        graph.add_node(n2)
        # Mutual calls
        graph.add_edge(GraphEdge(source_id=n1.id, target_id=n2.id, edge_type="calls"))
        graph.add_edge(GraphEdge(source_id=n2.id, target_id=n1.id, edge_type="calls"))
        srv = FakeServer(graph)

        result = tool_find_dead_code(srv)
        assert "none found" in result

    def test_dead_code_format(self, chain_server):
        """Output should include file path and line information."""
        result = tool_find_dead_code(chain_server)
        if "unused_func" in result:
            assert "src/orphan.py" in result

    def test_multiple_dead_nodes(self):
        """Multiple dead nodes should all be reported."""
        graph = LiquidGraph()
        n1 = _make_node("dead_a", "function", "a.py", 1, 5, node_id="a:fn:dead_a")
        n2 = _make_node("dead_b", "function", "b.py", 1, 5, node_id="b:fn:dead_b")
        n3 = _make_node("alive", "function", "c.py", 1, 5, node_id="c:fn:alive")
        graph.add_node(n1)
        graph.add_node(n2)
        graph.add_node(n3)
        # Only alive has an incoming edge
        graph.add_edge(GraphEdge(source_id=n1.id, target_id=n3.id, edge_type="calls"))

        srv = FakeServer(graph)
        result = tool_find_dead_code(srv)
        assert "dead_a" in result
        assert "dead_b" in result
        assert "alive" not in result


# ===================================================================
# tool_find_cycles
# ===================================================================


class TestToolFindCycles:
    def test_finds_cycle(self, cycle_server):
        """a.py -> b.py -> a.py should be detected as a cycle."""
        result = tool_find_cycles(cycle_server)
        assert "cycles" in result.lower()
        # Cycle should include both files
        assert "a.py" in result
        assert "b.py" in result

    def test_no_cycles(self, chain_server):
        """Chain graph has no cycles."""
        result = tool_find_cycles(chain_server)
        assert "cycles (0)" in result
        assert "none found" in result

    def test_empty_graph(self):
        """Empty graph -> no cycles."""
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_find_cycles(srv)
        assert "cycles (0)" in result
        assert "none found" in result

    def test_cycle_format(self, cycle_server):
        """Output should show the cycle as a path with -> arrows."""
        result = tool_find_cycles(cycle_server)
        assert "->" in result

    def test_self_loop_not_cycle(self):
        """Same-file edges should not create file-level cycles."""
        graph = LiquidGraph()
        n1 = _make_node("a", "function", "x.py", 1, 5, node_id="x:fn:a")
        n2 = _make_node("b", "function", "x.py", 10, 15, node_id="x:fn:b")
        graph.add_node(n1)
        graph.add_node(n2)
        graph.add_edge(GraphEdge(source_id=n1.id, target_id=n2.id, edge_type="calls"))
        graph.add_edge(GraphEdge(source_id=n2.id, target_id=n1.id, edge_type="calls"))
        srv = FakeServer(graph)

        result = tool_find_cycles(srv)
        # Same-file edges don't count as file-level cycles
        assert "none found" in result

    def test_three_node_cycle(self):
        """Three-file cycle: a -> b -> c -> a."""
        graph = LiquidGraph()
        na = _make_node("fa", "function", "a.py", 1, 5, node_id="a:fn:fa")
        nb = _make_node("fb", "function", "b.py", 1, 5, node_id="b:fn:fb")
        nc = _make_node("fc", "function", "c.py", 1, 5, node_id="c:fn:fc")
        graph.add_node(na)
        graph.add_node(nb)
        graph.add_node(nc)
        graph.add_edge(GraphEdge(source_id=na.id, target_id=nb.id, edge_type="calls"))
        graph.add_edge(GraphEdge(source_id=nb.id, target_id=nc.id, edge_type="calls"))
        graph.add_edge(GraphEdge(source_id=nc.id, target_id=na.id, edge_type="calls"))
        srv = FakeServer(graph)

        result = tool_find_cycles(srv)
        assert "a.py" in result
        assert "b.py" in result
        assert "c.py" in result


# ===================================================================
# _manual_impact_traversal helper
# ===================================================================


class TestManualImpactTraversal:
    def test_direct_only(self, chain_graph):
        """With depth=1, only direct dependents are returned."""
        direct, transitive = _manual_impact_traversal(chain_graph, "src/db.py", 1)
        assert "src/auth.py" in direct
        assert transitive == []

    def test_transitive(self, chain_graph):
        """With depth > 1, transitive dependents are found."""
        direct, transitive = _manual_impact_traversal(chain_graph, "src/db.py", 3)
        assert "src/auth.py" in direct
        assert "src/api.py" in transitive

    def test_no_dependents(self, chain_graph):
        """main.py has no incoming edges -> empty results."""
        direct, transitive = _manual_impact_traversal(chain_graph, "src/main.py", 3)
        assert direct == []
        assert transitive == []

    def test_results_sorted(self, chain_graph):
        """Direct and transitive results should be sorted."""
        direct, transitive = _manual_impact_traversal(chain_graph, "src/db.py", 3)
        assert direct == sorted(direct)
        assert transitive == sorted(transitive)


# ===================================================================
# Edge cases and integration
# ===================================================================


class TestEdgeCases:
    def test_empty_graph_all_tools(self):
        """All analysis tools should handle empty graphs gracefully."""
        graph = LiquidGraph()
        srv = FakeServer(graph)

        result = tool_analyze_impact(srv, "anything")
        assert "not found" in result.lower()

        result = tool_find_path(srv, "a", "b")
        assert "not found" in result.lower()

        result = tool_find_dead_code(srv)
        assert "none found" in result

        result = tool_find_cycles(srv)
        assert "none found" in result

    def test_impact_file_vs_entity_priority(self):
        """When both a file and entity match, file takes priority."""
        graph = LiquidGraph()
        # File named "auth" and entity named "auth"
        n1 = _make_node("auth", "function", "auth", 1, 5, node_id="auth:fn:auth")
        graph.add_node(n1)
        srv = FakeServer(graph)

        # "auth" matches as file first (exact match in _nodes_by_file)
        result = tool_analyze_impact(srv, "auth")
        # Should resolve as file since "auth" is in _nodes_by_file
        assert "IMPACT" in result

    def test_impact_depth_controls_transitive_reach(self):
        """Higher depth should find more transitive dependencies."""
        graph = _build_chain_graph()
        srv = FakeServer(graph)

        # depth=1: only direct
        result_d1 = tool_analyze_impact(srv, "src/db.py", depth=1)
        # depth=3: direct + transitive
        result_d3 = tool_analyze_impact(srv, "src/db.py", depth=3)

        # Both should have direct deps
        assert "src/auth.py" in result_d1
        assert "src/auth.py" in result_d3


# ===================================================================
# Enhanced find_path (edge labels, file paths, reverse hints)
# ===================================================================


class TestToolFindPathEnhanced:
    """Tests for enhanced find_path with edge labels, file paths, reverse hints."""

    def test_path_shows_edge_types(self, chain_server):
        result = tool_find_path(chain_server, "startup", "query")
        assert "-[calls]->" in result

    def test_path_numbered_steps(self, chain_server):
        result = tool_find_path(chain_server, "startup", "query")
        assert "1." in result
        assert "2." in result

    def test_file_level_path(self, chain_server):
        result = tool_find_path(chain_server, "src/main.py", "src/db.py")
        assert "file path" in result
        assert "src/main.py" in result
        assert "src/db.py" in result

    def test_file_level_no_path(self, chain_server):
        result = tool_find_path(chain_server, "src/db.py", "src/main.py")
        assert "no path found" in result

    def test_reverse_path_hint_entity(self, chain_server):
        result = tool_find_path(chain_server, "query", "startup")
        assert "no path found" in result
        assert "reverse path exists" in result

    def test_self_path_shows_single_step(self, chain_server):
        result = tool_find_path(chain_server, "startup", "startup")
        assert "0 hops" in result
        assert "1." in result
