"""Tests for pending edge resolution."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.models import GraphNode
from streamrag.bridge.edge_resolver import EdgeResolver
from streamrag.bridge.node_finder import NodeFinder
from streamrag.bridge.external_detector import ExternalDetector


class TestEdgeResolver:
    """Test second-pass edge resolution."""

    def test_resolve_forward_reference(self):
        """Resolve edge to function defined later in file."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        resolver = EdgeResolver(graph, finder)

        # Add caller
        caller = GraphNode(
            id="test.py::func1",
            name="func1",
            type="function",
            file_path="test.py",
            line_start=10,
            line_end=10
        )
        graph.add_node(caller)

        # Add pending edge (callee not found in first pass)
        pending = {
            "source_id": "test.py::func1",
            "target_name": "func2",
            "edge_type": "calls",
            "line_number": 12,
            "context": {}
        }

        # Now add callee (simulating it was added after caller)
        callee = GraphNode(
            id="test.py::func2",
            name="func2",
            type="function",
            file_path="test.py",
            line_start=20,
            line_end=20
        )
        graph.add_node(callee)

        # Resolve pending edge
        resolved = resolver.resolve_pending_edge(pending)

        # Should have created edge
        assert resolved is True
        edges = graph.get_outgoing_edges(caller.id)
        assert len(edges) == 1
        assert edges[0].target_id == "test.py::func2"

    def test_skip_still_unresolved(self):
        """Skip edges that still can't be resolved."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        resolver = EdgeResolver(graph, finder)

        # Add caller
        caller = GraphNode(
            id="test.py::func",
            name="func",
            type="function",
            file_path="test.py",
            line_start=10,
            line_end=10
        )
        graph.add_node(caller)

        # Pending edge to function that doesn't exist
        pending = {
            "source_id": "test.py::func",
            "target_name": "nonexistent",
            "edge_type": "calls",
            "line_number": 12,
            "context": {}
        }

        # Try to resolve (should fail gracefully)
        resolved = resolver.resolve_pending_edge(pending)

        # Should not have created edge
        assert resolved is False
        edges = graph.get_outgoing_edges(caller.id)
        assert len(edges) == 0

    def test_resolve_batch(self):
        """Resolve multiple pending edges."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        resolver = EdgeResolver(graph, finder)

        # Add nodes
        caller = GraphNode(
            id="test.py::func1",
            name="func1",
            type="function",
            file_path="test.py",
            line_start=10,
            line_end=10
        )
        callee1 = GraphNode(
            id="test.py::func2",
            name="func2",
            type="function",
            file_path="test.py",
            line_start=20,
            line_end=20
        )
        callee2 = GraphNode(
            id="test.py::func3",
            name="func3",
            type="function",
            file_path="test.py",
            line_start=30,
            line_end=30
        )
        graph.add_node(caller)
        graph.add_node(callee1)
        graph.add_node(callee2)

        # Pending edges
        pending = [
            {
                "source_id": "test.py::func1",
                "target_name": "func2",
                "edge_type": "calls",
                "line_number": 12,
                "context": {}
            },
            {
                "source_id": "test.py::func1",
                "target_name": "func3",
                "edge_type": "calls",
                "line_number": 14,
                "context": {}
            }
        ]

        # Resolve all
        stats = resolver.resolve_batch(pending)

        # Should have resolved both
        assert stats["resolved"] == 2
        edges = graph.get_outgoing_edges(caller.id)
        assert len(edges) == 2
