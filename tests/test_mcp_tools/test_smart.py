"""Tests for the ask_graph smart MCP tool.

Uses parse_query to route NL questions to existing tool functions.
Tests verify correct routing, fallback behavior, and error handling.

Test graph (chain):
    src/main.py::startup --calls--> src/api.py::handle_request
    src/api.py::handle_request --calls--> src/auth.py::validate
    src/auth.py::validate --calls--> src/db.py::query
    src/orphan.py::unused_func  (no edges)
"""

import pytest

from streamrag.graph import LiquidGraph
from streamrag.models import GraphEdge, GraphNode
from streamrag.mcp_tools.smart import (
    _dispatch,
    _keyword_fallback,
    tool_ask_graph,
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
        self._dependency_index = {}

    def get_affected_files_structured(
        self, changed_file, changed_entity_name, max_depth=3,
    ):
        from collections import deque

        direct_set = set()
        queue = deque()
        changed_nodes = self.graph.get_nodes_by_file(changed_file)
        for node in changed_nodes:
            for edge in self.graph.get_incoming_edges(node.id):
                source_node = self.graph.get_node(edge.source_id)
                if source_node and source_node.file_path != changed_file:
                    if source_node.file_path not in direct_set:
                        direct_set.add(source_node.file_path)
                        queue.append((source_node.file_path, 1))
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
        return {"direct": list(direct_set), "transitive": list(transitive_set)}


class FakeServer:
    def __init__(self, graph: LiquidGraph) -> None:
        self._bridge = FakeBridge(graph)

    def _ensure_graph_loaded(self):
        return self._bridge


def _build_chain_graph() -> LiquidGraph:
    graph = LiquidGraph()

    startup = _make_node("startup", "function", "src/main.py", 5, 15)
    handle_request = _make_node("handle_request", "function", "src/api.py", 10, 30)
    validate = _make_node("validate", "function", "src/auth.py", 5, 20)
    query = _make_node("query", "function", "src/db.py", 1, 10)
    unused_func = _make_node("unused_func", "function", "src/orphan.py", 1, 5)

    for n in [startup, handle_request, validate, query, unused_func]:
        graph.add_node(n)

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


@pytest.fixture
def graph() -> LiquidGraph:
    return _build_chain_graph()


@pytest.fixture
def server(graph) -> FakeServer:
    return FakeServer(graph)


# ===================================================================
# Routing: questions that match parse_query patterns
# ===================================================================


class TestAskGraphRouting:
    def test_who_calls(self, server):
        """'who calls validate' -> routes to get_callers, shows <- arrow."""
        result = tool_ask_graph(server, "who calls validate")
        assert "<-" in result
        assert "handle_request" in result

    def test_what_does_call(self, server):
        """'what does handle_request call' -> routes to get_callees, shows -> arrow."""
        result = tool_ask_graph(server, "what does handle_request call")
        assert "->" in result
        assert "validate" in result

    def test_dependencies_of_file(self, server):
        """'dependencies of src/api.py' -> routes to get_file_deps."""
        result = tool_ask_graph(server, "dependencies of src/api.py")
        assert "src/auth.py" in result

    def test_what_depends_on(self, server):
        """'what depends on src/db.py' -> routes to get_file_rdeps."""
        result = tool_ask_graph(server, "what depends on src/db.py")
        assert "src/auth.py" in result

    def test_impact_of(self, server):
        """'impact of src/db.py' -> routes to analyze_impact."""
        result = tool_ask_graph(server, "impact of src/db.py")
        assert "IMPACT" in result
        assert "src/auth.py" in result

    def test_path_from_to(self, server):
        """'path from startup to query' -> routes to find_path."""
        result = tool_ask_graph(server, "path from startup to query")
        assert "startup" in result
        assert "query" in result

    def test_find_dead_code(self, server):
        """'find dead code' -> routes to find_dead_code."""
        result = tool_ask_graph(server, "find dead code")
        assert "dead code" in result.lower()
        assert "unused_func" in result

    def test_find_cycles(self, server):
        """'find cycles' -> routes to find_cycles."""
        result = tool_ask_graph(server, "find cycles")
        assert "cycles" in result.lower()

    def test_summary(self, server):
        """'summary' -> routes to get_architecture."""
        result = tool_ask_graph(server, "summary")
        assert "architecture" in result.lower()

    def test_search(self, server):
        """'search validate' -> routes to find_symbol."""
        result = tool_ask_graph(server, "search validate")
        assert "validate" in result
        assert "src/auth.py" in result

    def test_callers_of(self, server):
        """'callers of validate' -> routes to get_callers."""
        result = tool_ask_graph(server, "callers of validate")
        assert "handle_request" in result
        assert "<-" in result

    def test_callees_of(self, server):
        """'callees of startup' -> routes to get_callees."""
        result = tool_ask_graph(server, "callees of startup")
        assert "handle_request" in result
        assert "->" in result

    def test_unused_code(self, server):
        """'unused functions' -> routes to find_dead_code."""
        result = tool_ask_graph(server, "unused functions")
        assert "dead code" in result.lower()

    def test_circular_deps(self, server):
        """'circular dependencies' -> routes to find_cycles."""
        result = tool_ask_graph(server, "circular dependencies")
        assert "cycles" in result.lower()


# ===================================================================
# Routing: case insensitivity
# ===================================================================


class TestAskGraphCaseInsensitive:
    def test_uppercase_who_calls(self, server):
        """'WHO CALLS validate' should work."""
        result = tool_ask_graph(server, "WHO CALLS validate")
        assert "handle_request" in result

    def test_mixed_case(self, server):
        """'What Does handle_request Call' should work."""
        result = tool_ask_graph(server, "What Does handle_request Call")
        assert "validate" in result


# ===================================================================
# Fallback behavior
# ===================================================================


class TestAskGraphFallback:
    def test_unrecognized_question_with_keywords(self, server):
        """An unrecognized question with meaningful keywords -> scope_task or help."""
        result = tool_ask_graph(server, "tell me about the auth validation module")
        # Should try keyword extraction and find relevant files, or show help
        assert "auth" in result.lower() or "couldn't understand" in result.lower()

    def test_completely_unrecognized(self, server):
        """A completely meaningless question -> help text."""
        result = tool_ask_graph(server, "quantum flux capacitor")
        assert "couldn't understand" in result.lower() or "try" in result.lower()

    def test_empty_question(self, server):
        """Empty question -> help text."""
        result = tool_ask_graph(server, "")
        # Empty string won't match any pattern, and extract_keywords returns []
        assert "couldn't understand" in result.lower() or "try" in result.lower()

    def test_only_stop_words(self, server):
        """Question with only stop words -> help text."""
        result = tool_ask_graph(server, "the is a an")
        assert "couldn't understand" in result.lower() or "try" in result.lower()


# ===================================================================
# _dispatch edge cases
# ===================================================================


class TestDispatch:
    def test_unknown_command_with_args(self, server):
        """Unknown command with args falls back to scope_task."""
        result = _dispatch(server, "unknown_cmd", ["validate", "auth"])
        # Should try scope_task with args
        assert "validate" in result.lower() or "no relevant" in result.lower()

    def test_unknown_command_no_args(self, server):
        """Unknown command without args returns help text."""
        result = _dispatch(server, "unknown_cmd", [])
        assert "couldn't understand" in result.lower()

    def test_callers_missing_args(self, server):
        """callers command without args falls through to help."""
        result = _dispatch(server, "callers", [])
        assert "couldn't understand" in result.lower()

    def test_path_missing_second_arg(self, server):
        """path command with only 1 arg falls through to scope_task."""
        result = _dispatch(server, "path", ["startup"])
        # Falls through to scope_task since args has 1 element
        assert "scope" in result.lower() or "startup" in result.lower()

    def test_entity_command(self, server):
        """entity command routes to find_symbol."""
        result = _dispatch(server, "entity", ["validate"])
        assert "validate" in result
        assert "src/auth.py" in result

    def test_exports_command(self, server):
        """exports command routes to get_file_structure."""
        result = _dispatch(server, "exports", ["src/api.py"])
        assert "handle_request" in result


# ===================================================================
# _keyword_fallback
# ===================================================================


class TestKeywordFallback:
    def test_meaningful_keywords(self, server):
        """Keywords that match entities -> scope result."""
        result = _keyword_fallback(server, "auth validation module")
        # "auth" and "validation" should match entities
        assert "scope" in result.lower() or "auth" in result.lower()

    def test_no_keywords(self, server):
        """No extractable keywords -> help text."""
        result = _keyword_fallback(server, "the is a")
        assert "couldn't understand" in result.lower()

    def test_keywords_no_match(self, server):
        """Keywords that don't match anything -> help text."""
        result = _keyword_fallback(server, "quantum entanglement plasma")
        assert "couldn't understand" in result.lower()


# ===================================================================
# Not-found / entity resolution
# ===================================================================


class TestAskGraphNotFound:
    def test_callers_of_nonexistent(self, server):
        """'who calls nonexistent' -> not found message."""
        result = tool_ask_graph(server, "who calls nonexistent")
        assert "not found" in result.lower()

    def test_impact_of_nonexistent(self, server):
        """'impact of nonexistent' -> not found message."""
        result = tool_ask_graph(server, "impact of nonexistent")
        assert "not found" in result.lower()

    def test_path_nonexistent_source(self, server):
        """'path from nonexistent to query' -> source not found."""
        result = tool_ask_graph(server, "path from nonexistent to query")
        assert "not found" in result.lower()


# ===================================================================
# Integration with empty graph
# ===================================================================


class TestAskGraphEmptyGraph:
    def test_callers_empty(self):
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_ask_graph(srv, "who calls foo")
        assert "not found" in result.lower()

    def test_summary_empty(self):
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_ask_graph(srv, "summary")
        assert "0 nodes" in result

    def test_dead_code_empty(self):
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_ask_graph(srv, "find dead code")
        assert "none found" in result

    def test_cycles_empty(self):
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_ask_graph(srv, "find cycles")
        assert "none found" in result


# ===================================================================
# Question mark handling
# ===================================================================


class TestQuestionMarkHandling:
    def test_trailing_question_mark(self, server):
        """'who calls validate?' should work the same as without '?'."""
        result = tool_ask_graph(server, "who calls validate?")
        assert "handle_request" in result

    def test_what_does_x_call_question_mark(self, server):
        """'what does startup call?' should work."""
        result = tool_ask_graph(server, "what does startup call?")
        assert "handle_request" in result


# ===================================================================
# Enhanced NL pattern coverage
# ===================================================================


class TestAskGraphEnhancedRouting:
    """Tests for expanded NL pattern coverage."""

    def test_usages_of(self, server):
        result = tool_ask_graph(server, "usages of validate")
        assert "handle_request" in result

    def test_references_of(self, server):
        result = tool_ask_graph(server, "references of validate")
        assert "handle_request" in result

    def test_where_is_defined(self, server):
        result = tool_ask_graph(server, "where is validate defined")
        assert "validate" in result
        assert "src/auth.py" in result

    def test_what_is(self, server):
        result = tool_ask_graph(server, "what is validate")
        assert "validate" in result

    def test_arrow_syntax(self, server):
        result = tool_ask_graph(server, "startup -> query")
        assert "startup" in result
        assert "query" in result

    def test_relationship_between(self, server):
        result = tool_ask_graph(server, "relationship between startup and query")
        assert "startup" in result
        assert "query" in result

    def test_what_would_break(self, server):
        result = tool_ask_graph(server, "what would break if I change src/db.py")
        assert "src/auth.py" in result

    def test_how_risky_to_change(self, server):
        result = tool_ask_graph(server, "how risky is it to change src/db.py")
        assert "IMPACT" in result

    def test_whats_in_file(self, server):
        result = tool_ask_graph(server, "what is in src/api.py")
        assert "handle_request" in result

    def test_project_overview(self, server):
        result = tool_ask_graph(server, "how big is the project")
        assert "architecture" in result.lower()

    def test_import_loops(self, server):
        result = tool_ask_graph(server, "import loops")
        assert "cycles" in result.lower()

    def test_cleanup_candidates(self, server):
        result = tool_ask_graph(server, "cleanup candidates")
        assert "dead code" in result.lower()


# ===================================================================
# Context-aware help
# ===================================================================


class TestAskGraphContextAwareHelp:
    def test_help_includes_try(self, server):
        result = tool_ask_graph(server, "xyzzy nonsense gibberish")
        assert "couldn't understand" in result.lower() or "try" in result.lower()

    def test_empty_graph_still_shows_help(self):
        from streamrag.graph import LiquidGraph
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_ask_graph(srv, "xyzzy")
        assert "try" in result.lower()
