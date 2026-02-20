"""Integration tests for DeltaGraphBridge processor."""
import pytest
from streamrag.bridge import DeltaGraphBridge
from streamrag.graph import LiquidGraph
from streamrag.models import CodeChange


class TestDeltaGraphBridge:
    """Test refactored bridge processor."""

    def test_backward_compatibility(self):
        """Ensure backward compatible import works."""
        # Should be able to import from streamrag.bridge
        graph = LiquidGraph()
        bridge = DeltaGraphBridge(graph)
        assert bridge is not None

    def test_process_simple_change(self):
        """Process a simple code change."""
        graph = LiquidGraph()
        bridge = DeltaGraphBridge(graph)

        code = '''
def hello():
    return "world"
'''

        change = CodeChange(
            file_path="test.py",
            old_content="",
            new_content=code
        )
        bridge.process_change(change)

        # Should have created node
        nodes = graph.get_all_nodes()
        assert len(nodes) > 0
        assert any(n.name == "hello" for n in nodes)

    def test_memory_monitoring(self):
        """Memory monitoring methods work."""
        graph = LiquidGraph()
        bridge = DeltaGraphBridge(graph, memory_limit_mb=2048)

        # Should be able to get memory usage
        memory_mb = bridge.get_memory_usage()
        assert memory_mb > 0
        assert isinstance(memory_mb, float)

    def test_batch_processing(self):
        """Batch processing methods work."""
        graph = LiquidGraph()
        bridge = DeltaGraphBridge(graph, batch_size=10)

        files = [f"test{i}.py" for i in range(5)]
        # Should not crash
        bridge.process_files_batched(files, show_progress=False)
