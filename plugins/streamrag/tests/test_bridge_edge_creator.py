"""Tests for first-pass edge creation."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.models import GraphNode, GraphEdge
from streamrag.bridge.edge_creator import EdgeCreator
from streamrag.bridge.node_finder import NodeFinder
from streamrag.bridge.external_detector import ExternalDetector


class TestEdgeCreator:
    """Test first-pass edge creation."""

    def test_create_call_edge(self):
        """Create edge for function call."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        creator = EdgeCreator(graph, finder)

        # Add nodes
        caller = GraphNode(
            id="test.py::caller",
            name="caller",
            type="function",
            file_path="test.py",
            line_start=10,
            line_end=15
        )
        callee = GraphNode(
            id="test.py::callee",
            name="callee",
            type="function",
            file_path="test.py",
            line_start=20,
            line_end=25
        )
        graph.add_node(caller)
        graph.add_node(callee)

        # Create edge
        calls = [{"name": "callee", "line": 12}]
        creator.create_edges_for_node(caller, calls, edge_type="calls")

        # Verify edge
        edges = graph.get_outgoing_edges(caller.id)
        assert len(edges) == 1
        assert edges[0].target_id == "test.py::callee"
        assert edges[0].edge_type == "calls"

    def test_skip_external_calls(self):
        """Don't create edges for external (builtin) calls."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        creator = EdgeCreator(graph, finder)

        # Add caller
        caller = GraphNode(
            id="test.py::func",
            name="func",
            type="function",
            file_path="test.py",
            line_start=10,
            line_end=15
        )
        graph.add_node(caller)

        # Try to create edge to builtin
        calls = [{"name": "len", "line": 12}]
        creator.create_edges_for_node(caller, calls, edge_type="calls")

        # Should have no edges (len is external)
        edges = graph.get_outgoing_edges(caller.id)
        assert len(edges) == 0

    def test_defer_unresolved_edges(self):
        """Defer edges when target not found (forward reference)."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        creator = EdgeCreator(graph, finder)

        # Add caller (but not callee yet)
        caller = GraphNode(
            id="test.py::func",
            name="func",
            type="function",
            file_path="test.py",
            line_start=10,
            line_end=15
        )
        graph.add_node(caller)

        # Try to create edge to unknown function
        calls = [{"name": "future_func", "line": 12}]
        creator.create_edges_for_node(caller, calls, edge_type="calls")

        # Should have pending edge
        pending = creator.get_pending_edges()
        assert len(pending) > 0
        assert pending[0]["source_id"] == "test.py::func"
        assert pending[0]["target_name"] == "future_func"
