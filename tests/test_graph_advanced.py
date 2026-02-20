"""Advanced tests for LiquidGraph operations."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.models import GraphNode, GraphEdge


class TestGraphEdgeCases:
    """Test edge cases and error conditions."""

    def test_add_duplicate_node(self):
        """Verify behavior when adding duplicate node IDs."""
        graph = LiquidGraph()

        node1 = GraphNode(
            id="test_id",
            name="original",
            type="function",
            file_path="test.py",
            line_start=1,
            line_end=5
        )

        node2 = GraphNode(
            id="test_id",  # Same ID
            name="duplicate",
            type="function",
            file_path="test.py",
            line_start=10,
            line_end=15
        )

        graph.add_node(node1)
        graph.add_node(node2)

        # Should have only one node (latest one)
        assert graph.node_count == 1
        node = graph.get_node("test_id")
        assert node.name == "duplicate"  # Latest wins

    def test_add_edge_to_nonexistent_nodes(self):
        """Verify edge addition when nodes don't exist."""
        graph = LiquidGraph()

        edge = GraphEdge(
            source_id="nonexistent_source",
            target_id="nonexistent_target",
            edge_type="calls"
        )

        # Adding edge with nonexistent nodes should work
        # (forward references are common)
        graph.add_edge(edge)

        # Edge should be stored
        edges = graph.get_outgoing_edges("nonexistent_source")
        assert len(edges) == 1

    def test_remove_nonexistent_node(self):
        """Verify removing node that doesn't exist."""
        graph = LiquidGraph()

        # Should not raise error
        graph.remove_node("nonexistent")

        assert graph.node_count == 0

    def test_get_nonexistent_node(self):
        """Verify getting node that doesn't exist returns None."""
        graph = LiquidGraph()

        node = graph.get_node("nonexistent")
        assert node is None


class TestGraphQueryPerformance:
    """Test query performance with large graphs."""

    def test_query_with_many_nodes(self):
        """Verify queries work efficiently with 1000+ nodes."""
        graph = LiquidGraph()

        # Add 1000 nodes
        for i in range(1000):
            node = GraphNode(
                id=f"node_{i}",
                name=f"function_{i}",
                type="function",
                file_path=f"file_{i // 10}.py",
                line_start=i,
                line_end=i + 5
            )
            graph.add_node(node)

        # Should have 1000 nodes
        assert graph.node_count == 1000

        # Query by name should work
        node = graph.get_node_by_name("function_500")
        assert node is not None
        assert node.id == "node_500"

        # Query by file should work
        nodes = graph.get_nodes_by_file("file_50.py")
        assert len(nodes) == 10  # 10 nodes per file

    def test_query_with_many_edges(self):
        """Verify edge queries work with many edges."""
        graph = LiquidGraph()

        # Add nodes
        for i in range(100):
            node = GraphNode(
                id=f"node_{i}",
                name=f"function_{i}",
                type="function",
                file_path="test.py",
                line_start=i,
                line_end=i + 5
            )
            graph.add_node(node)

        # Add edges (each node calls next 5 nodes)
        for i in range(95):
            for j in range(5):
                edge = GraphEdge(
                    source_id=f"node_{i}",
                    target_id=f"node_{i+j+1}",
                    edge_type="calls"
                )
                graph.add_edge(edge)

        # Should have 475 edges (95 * 5)
        assert graph.edge_count == 475

        # Query outgoing edges for node_0
        edges = graph.get_outgoing_edges("node_0")
        assert len(edges) == 5

        # Query incoming edges for node_50 (called by node_45-49)
        edges = graph.get_incoming_edges("node_50")
        assert len(edges) == 5


class TestGraphIntegrity:
    """Test graph data integrity."""

    def test_remove_node_removes_edges(self):
        """Verify removing node also removes associated edges."""
        graph = LiquidGraph()

        # Add nodes
        for i in range(3):
            node = GraphNode(
                id=f"node_{i}",
                name=f"function_{i}",
                type="function",
                file_path="test.py",
                line_start=i,
                line_end=i + 5
            )
            graph.add_node(node)

        # Add edges: node_0 -> node_1 -> node_2
        graph.add_edge(GraphEdge("node_0", "node_1", "calls"))
        graph.add_edge(GraphEdge("node_1", "node_2", "calls"))

        assert graph.edge_count == 2

        # Remove node_1
        graph.remove_node("node_1")

        # Both edges should be gone
        assert graph.edge_count == 0
        assert len(graph.get_outgoing_edges("node_0")) == 0
        assert len(graph.get_incoming_edges("node_2")) == 0

    def test_graph_statistics(self):
        """Verify graph can calculate basic statistics."""
        graph = LiquidGraph()

        # Add nodes of different types
        for i in range(10):
            node = GraphNode(
                id=f"func_{i}",
                name=f"function_{i}",
                type="function",
                file_path=f"file_{i % 3}.py",
                line_start=i,
                line_end=i + 5
            )
            graph.add_node(node)

        for i in range(5):
            node = GraphNode(
                id=f"class_{i}",
                name=f"Class_{i}",
                type="class",
                file_path=f"file_{i % 3}.py",
                line_start=i * 10,
                line_end=i * 10 + 20
            )
            graph.add_node(node)

        # Check counts
        assert graph.node_count == 15

        # Get unique files
        files = set(n.file_path for n in graph._nodes.values())
        assert len(files) == 3  # file_0.py, file_1.py, file_2.py

        # Get nodes by type
        functions = [n for n in graph._nodes.values() if n.type == "function"]
        classes = [n for n in graph._nodes.values() if n.type == "class"]
        assert len(functions) == 10
        assert len(classes) == 5
