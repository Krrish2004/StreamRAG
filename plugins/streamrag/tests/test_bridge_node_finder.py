"""Tests for node finding logic."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.models import GraphNode
from streamrag.bridge.node_finder import NodeFinder
from streamrag.bridge.external_detector import ExternalDetector


class TestNodeFinder:
    """Test node finding strategies."""

    def test_find_local_function(self):
        """Find function defined in same file."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)

        # Add a function node
        node = GraphNode(
            id="test.py::func",
            name="func",
            type="function",
            file_path="test.py",
            line_start=10,
            line_end=15,
            properties={}
        )
        graph.add_node(node)

        # Should find it
        found = finder.find_target(
            name="func",
            source_file="test.py",
            context={}
        )
        assert found is not None
        assert found.id == "test.py::func"

    def test_builtin_returns_none(self):
        """Builtin names return None (external)."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)

        # Builtins should not be found
        found = finder.find_target(
            name="len",
            source_file="test.py",
            context={}
        )
        assert found is None

    def test_find_imported_function(self):
        """Find function from imported module."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)

        # Add imported function
        node = GraphNode(
            id="utils.py::helper",
            name="helper",
            type="function",
            file_path="utils.py",
            line_start=5,
            line_end=10,
            properties={}
        )
        graph.add_node(node)

        # Should find via import context
        context = {
            "imports": {"helper": "utils.helper"}
        }
        found = finder.find_target(
            name="helper",
            source_file="test.py",
            context=context
        )
        assert found is not None
        assert found.id == "utils.py::helper"

    def test_find_class_method(self):
        """Find method within class."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)

        # Add class and method
        class_node = GraphNode(
            id="test.py::MyClass",
            name="MyClass",
            type="class",
            file_path="test.py",
            line_start=10,
            line_end=20,
            properties={}
        )
        method_node = GraphNode(
            id="test.py::MyClass::method",
            name="method",
            type="function",
            file_path="test.py",
            line_start=15,
            line_end=18,
            properties={}
        )
        graph.add_node(class_node)
        graph.add_node(method_node)

        # Should find method in class scope
        context = {
            "scope": "test.py::MyClass"
        }
        found = finder.find_target(
            name="method",
            source_file="test.py",
            context=context
        )
        assert found is not None
        assert found.id == "test.py::MyClass::method"
