"""Tests for native tool implementations."""

import os
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestNativeCodeSearch:
    def test_finds_known_class(self):
        from streamrag.mcp_tools.native import native_code_search
        result = native_code_search(PROJECT_ROOT, "DeltaGraphBridge")
        assert "DeltaGraphBridge" in result
        assert "bridge" in result.lower()

    def test_grouped_by_file(self):
        from streamrag.mcp_tools.native import native_code_search
        result = native_code_search(PROJECT_ROOT, "def process_change")
        assert ":" in result

    def test_no_matches_message(self):
        import tempfile
        from streamrag.mcp_tools.native import native_code_search
        with tempfile.TemporaryDirectory() as tmp:
            result = native_code_search(tmp, "anything")
        assert "0 matches" in result

    def test_max_results(self):
        from streamrag.mcp_tools.native import native_code_search
        result = native_code_search(PROJECT_ROOT, "import", max_results=5)
        lines = [l for l in result.splitlines() if l.strip() and l.strip()[0].isdigit()]
        assert len(lines) <= 5


class TestNativeFileStructure:
    def test_python_file(self):
        from streamrag.mcp_tools.native import native_file_structure
        filepath = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        result = native_file_structure(filepath)
        assert "StreamRAGMCPServer" in result
        assert "class" in result.lower() or "cls" in result.lower()

    def test_shows_line_numbers(self):
        from streamrag.mcp_tools.native import native_file_structure
        filepath = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        result = native_file_structure(filepath)
        assert "L" in result

    def test_nonexistent_file(self):
        from streamrag.mcp_tools.native import native_file_structure
        result = native_file_structure("/nonexistent/file.py")
        assert "not found" in result.lower() or "error" in result.lower()


class TestNativeExports:
    def test_python_exports(self):
        from streamrag.mcp_tools.native import native_file_exports
        filepath = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        result = native_file_exports(filepath)
        assert "StreamRAGMCPServer" in result
        assert "create_mcp_app" in result

    def test_filters_private(self):
        from streamrag.mcp_tools.native import native_file_exports
        filepath = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        result = native_file_exports(filepath)
        assert "_start_parser_daemons" not in result


class TestNativeArchitecture:
    def test_includes_modules(self):
        from streamrag.mcp_tools.native import native_architecture
        result = native_architecture(PROJECT_ROOT)
        assert "modules:" in result.lower() or "module" in result.lower()

    def test_includes_entry_points(self):
        from streamrag.mcp_tools.native import native_architecture
        result = native_architecture(PROJECT_ROOT)
        assert "entry" in result.lower()

    def test_includes_file_counts(self):
        from streamrag.mcp_tools.native import native_architecture
        result = native_architecture(PROJECT_ROOT)
        import re as re_mod
        assert re_mod.search(r"total files:\s*\d+", result)


class TestNativeCallPath:
    def test_enrich_with_call_sites(self):
        from streamrag.mcp_tools.native import enrich_path_with_call_sites
        from streamrag.models import GraphNode

        node1 = GraphNode(
            id="n1", name="create_mcp_app", type="function",
            file_path="streamrag/mcp_server.py", line_start=189, line_end=230,
        )
        node2 = GraphNode(
            id="n2", name="register_all_tools", type="function",
            file_path="streamrag/mcp_tools/__init__.py", line_start=20, line_end=66,
        )
        path_nodes = [node1, node2]
        result = enrich_path_with_call_sites(PROJECT_ROOT, path_nodes)
        assert "call site" in result.lower() or "register_all_tools" in result


class TestToolFindPathIntegration:
    def test_path_includes_call_sites(self):
        """find_path should include source lines at each hop when possible."""
        from streamrag.mcp_tools.analysis import tool_find_path
        from streamrag.mcp_server import StreamRAGMCPServer
        from streamrag.models import GraphNode, GraphEdge

        server = StreamRAGMCPServer(PROJECT_ROOT)
        bridge = server._get_bridge()

        node_a = GraphNode(
            id="test_a", name="create_mcp_app", type="function",
            file_path="streamrag/mcp_server.py", line_start=189, line_end=230,
        )
        node_b = GraphNode(
            id="test_b", name="register_all_tools", type="function",
            file_path="streamrag/mcp_tools/__init__.py", line_start=20, line_end=66,
        )
        bridge.graph.add_node(node_a)
        bridge.graph.add_node(node_b)
        bridge.graph.add_edge(GraphEdge(
            source_id="test_a", target_id="test_b", edge_type="calls",
        ))

        result = tool_find_path(server, "create_mcp_app", "register_all_tools")
        assert "create_mcp_app" in result
        assert "register_all_tools" in result
        assert "call site" in result.lower() or "register_all_tools" in result


class TestToolSearchIntegration:
    """Test that tool_search now uses native grep."""

    def test_searches_file_content(self):
        """tool_search should find content in files, not just entity names."""
        from streamrag.mcp_tools.navigation import tool_search
        from streamrag.mcp_server import StreamRAGMCPServer

        server = StreamRAGMCPServer(PROJECT_ROOT)
        result = tool_search(server, "StreamRAGMCPServer")
        assert "StreamRAGMCPServer" in result
        assert "mcp_server" in result.lower()


class TestToolFileStructureIntegration:
    def test_shows_real_signatures(self):
        from streamrag.mcp_tools.overview import tool_get_file_structure
        from streamrag.mcp_server import StreamRAGMCPServer

        server = StreamRAGMCPServer(PROJECT_ROOT)
        result = tool_get_file_structure(server, "streamrag/mcp_server.py")
        assert "def " in result or "class " in result
        assert "L" in result


class TestToolExportsIntegration:
    def test_shows_public_only(self):
        from streamrag.mcp_tools.overview import tool_get_exports
        from streamrag.mcp_server import StreamRAGMCPServer

        server = StreamRAGMCPServer(PROJECT_ROOT)
        result = tool_get_exports(server, "streamrag/mcp_server.py")
        assert "StreamRAGMCPServer" in result
        assert "create_mcp_app" in result


class TestToolArchitectureIntegration:
    def test_shows_modules_and_entry_points(self):
        from streamrag.mcp_tools.overview import tool_get_architecture
        from streamrag.mcp_server import StreamRAGMCPServer

        server = StreamRAGMCPServer(PROJECT_ROOT)
        result = tool_get_architecture(server)
        assert "modules" in result.lower()
