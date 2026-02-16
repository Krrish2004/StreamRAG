"""Tests for Fix #4: Confidence-Filtered Cycle Detection."""

import io
import contextlib

import pytest

from streamrag.graph import LiquidGraph, CONFIDENCE_ORDER
from streamrag.models import GraphNode, GraphEdge


def _make_node(id, name, file_path, node_type="function"):
    return GraphNode(id=id, type=node_type, name=name, file_path=file_path,
                     line_start=1, line_end=10, properties={})


class TestConfidenceFilteredCycles:
    """Test that find_cycles respects min_confidence filtering."""

    def test_low_confidence_edge_no_cycle_at_medium(self):
        """Two files with shared type name via 'low' confidence edge → no cycle at default."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "TypeA", "file_a.py", "class"))
        graph.add_node(_make_node("n2", "TypeA", "file_b.py", "class"))
        # Low-confidence edge from a to b
        graph.add_edge(GraphEdge(source_id="n1", target_id="n2", edge_type="calls",
                                  properties={"confidence": "low"}))
        # Low-confidence edge from b to a (would create a cycle)
        graph.add_edge(GraphEdge(source_id="n2", target_id="n1", edge_type="calls",
                                  properties={"confidence": "low"}))

        cycles = graph.find_cycles(exclude_tests=False, min_confidence="medium")
        assert len(cycles) == 0

    def test_low_confidence_cycle_found_at_low(self):
        """Same setup with min_confidence='low' → cycle found."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "TypeA", "file_a.py", "class"))
        graph.add_node(_make_node("n2", "TypeA", "file_b.py", "class"))
        graph.add_edge(GraphEdge(source_id="n1", target_id="n2", edge_type="calls",
                                  properties={"confidence": "low"}))
        graph.add_edge(GraphEdge(source_id="n2", target_id="n1", edge_type="calls",
                                  properties={"confidence": "low"}))

        cycles = graph.find_cycles(exclude_tests=False, min_confidence="low")
        assert len(cycles) >= 1

    def test_real_import_backed_cycle_found_at_all_levels(self):
        """Real import-backed cycle (A imports B, B imports A) → found at all levels."""
        graph = LiquidGraph()
        graph.add_node(_make_node("a_imp", "b_mod", "file_a.py", "import"))
        graph.add_node(_make_node("a_fn", "func_a", "file_a.py", "function"))
        graph.add_node(_make_node("b_imp", "a_mod", "file_b.py", "import"))
        graph.add_node(_make_node("b_fn", "func_b", "file_b.py", "function"))

        # A imports from B (high confidence import edge)
        graph.add_edge(GraphEdge(source_id="a_imp", target_id="b_fn", edge_type="imports",
                                  properties={"confidence": "high"}))
        # B imports from A (high confidence import edge)
        graph.add_edge(GraphEdge(source_id="b_imp", target_id="a_fn", edge_type="imports",
                                  properties={"confidence": "high"}))

        for level in ("high", "medium", "low", "none"):
            cycles = graph.find_cycles(exclude_tests=False, min_confidence=level)
            assert len(cycles) >= 1, f"Expected cycle at min_confidence={level}"

    def test_import_backed_only_filters_name_coincidence(self):
        """import_backed_only=True filters out cycles from name-only coincidence."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "helper", "file_a.py", "function"))
        graph.add_node(_make_node("n2", "helper", "file_b.py", "function"))
        # Medium-confidence "calls" edges (name coincidence, no actual import)
        graph.add_edge(GraphEdge(source_id="n1", target_id="n2", edge_type="calls",
                                  properties={"confidence": "medium"}))
        graph.add_edge(GraphEdge(source_id="n2", target_id="n1", edge_type="calls",
                                  properties={"confidence": "medium"}))

        # Without import_backed_only: cycle found
        cycles = graph.find_cycles(exclude_tests=False, min_confidence="medium",
                                    import_backed_only=False)
        assert len(cycles) >= 1

        # With import_backed_only: no cycle (no imports edges between them)
        cycles = graph.find_cycles(exclude_tests=False, min_confidence="medium",
                                    import_backed_only=True)
        assert len(cycles) == 0


class TestEdgesWithNoConfidence:
    """Edges with properties={} (no confidence key) should default to medium."""

    def test_missing_confidence_defaults_to_medium(self):
        """Edges without a 'confidence' property → treated as medium → found at min_confidence=medium."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "fn_a", "file_a.py"))
        graph.add_node(_make_node("n2", "fn_b", "file_b.py"))
        # Edges with empty properties (no confidence key at all)
        graph.add_edge(GraphEdge(source_id="n1", target_id="n2", edge_type="calls",
                                  properties={}))
        graph.add_edge(GraphEdge(source_id="n2", target_id="n1", edge_type="calls",
                                  properties={}))

        # At medium (default) → should be found (defaults to medium)
        cycles = graph.find_cycles(exclude_tests=False, min_confidence="medium")
        assert len(cycles) >= 1

        # At high → should NOT be found (medium < high)
        cycles = graph.find_cycles(exclude_tests=False, min_confidence="high")
        assert len(cycles) == 0

    def test_none_confidence_string(self):
        """Edges with confidence='none' → only found at min_confidence='none'."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "fn_a", "file_a.py"))
        graph.add_node(_make_node("n2", "fn_b", "file_b.py"))
        graph.add_edge(GraphEdge(source_id="n1", target_id="n2", edge_type="calls",
                                  properties={"confidence": "none"}))
        graph.add_edge(GraphEdge(source_id="n2", target_id="n1", edge_type="calls",
                                  properties={"confidence": "none"}))

        cycles = graph.find_cycles(exclude_tests=False, min_confidence="none")
        assert len(cycles) >= 1

        cycles = graph.find_cycles(exclude_tests=False, min_confidence="low")
        assert len(cycles) == 0


class TestCmdCyclesFlags:
    """Test cmd_cycles with --strict and --min-confidence flags."""

    def test_cmd_cycles_strict_flag(self):
        import sys
        import os
        scripts_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import query_graph

        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "fn_a", "file_a.py"))
        graph.add_node(_make_node("n2", "fn_b", "file_b.py"))
        graph.add_edge(GraphEdge(source_id="n1", target_id="n2", edge_type="calls",
                                  properties={"confidence": "medium"}))
        graph.add_edge(GraphEdge(source_id="n2", target_id="n1", edge_type="calls",
                                  properties={"confidence": "medium"}))

        from streamrag.bridge import DeltaGraphBridge
        bridge = DeltaGraphBridge(graph=graph)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            query_graph.cmd_cycles(bridge, ["--strict"])
        output = buf.getvalue()
        # Strict mode requires high confidence + import backed — medium edges filtered
        assert "none found" in output


    def test_cmd_cycles_min_confidence_flag(self):
        """--min-confidence <level> works as standalone flag."""
        import sys
        import os
        scripts_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import query_graph

        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "fn_a", "file_a.py"))
        graph.add_node(_make_node("n2", "fn_b", "file_b.py"))
        # Low-confidence cycle
        graph.add_edge(GraphEdge(source_id="n1", target_id="n2", edge_type="calls",
                                  properties={"confidence": "low"}))
        graph.add_edge(GraphEdge(source_id="n2", target_id="n1", edge_type="calls",
                                  properties={"confidence": "low"}))

        from streamrag.bridge import DeltaGraphBridge
        bridge = DeltaGraphBridge(graph=graph)

        # --min-confidence low → should find the cycle
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            query_graph.cmd_cycles(bridge, ["--min-confidence", "low"])
        assert "none found" not in buf.getvalue()

        # --min-confidence high → should NOT find it
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            query_graph.cmd_cycles(bridge, ["--min-confidence", "high"])
        assert "none found" in buf.getvalue()


class TestConfidenceOrderConstant:
    def test_confidence_order_values(self):
        assert CONFIDENCE_ORDER["high"] > CONFIDENCE_ORDER["medium"]
        assert CONFIDENCE_ORDER["medium"] > CONFIDENCE_ORDER["low"]
        assert CONFIDENCE_ORDER["low"] > CONFIDENCE_ORDER["none"]
        assert CONFIDENCE_ORDER[""] == 0


class TestRegressionExistingCycles:
    """Regression: legitimate cycles with medium+ confidence still found."""

    def test_medium_confidence_cycle_found_by_default(self):
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "fn_a", "file_a.py"))
        graph.add_node(_make_node("n2", "fn_b", "file_b.py"))
        graph.add_edge(GraphEdge(source_id="n1", target_id="n2", edge_type="calls",
                                  properties={"confidence": "medium"}))
        graph.add_edge(GraphEdge(source_id="n2", target_id="n1", edge_type="calls",
                                  properties={"confidence": "medium"}))

        # Default min_confidence is "medium", so this should be found
        cycles = graph.find_cycles(exclude_tests=False)
        assert len(cycles) >= 1
