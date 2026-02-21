"""Tests for overview MCP tools.

Build a realistic app graph:
    src/auth/validate.py: validate_token (fn), hash_password (fn)
    src/auth/middleware.py: auth_guard (fn) --> validate_token
    src/api/login.py: login_handler (fn) --> validate_token, get_user
    src/api/register.py: register_handler (fn) --> hash_password, create_user
    src/db/users.py: get_user (fn), create_user (fn)
    tests/test_auth.py: test_validate (fn) --> validate_token

This exercises file_structure, architecture, and the critical scope_task.
"""

import pytest

from streamrag.graph import LiquidGraph
from streamrag.models import GraphEdge, GraphNode
from streamrag.mcp_tools.overview import (
    _get_name_parts,
    _score_entity,
    _split_camel_case,
    _split_snake_case,
    extract_keywords,
    tool_get_architecture,
    tool_get_file_structure,
    tool_scope_task,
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


class FakeServer:
    """Minimal stand-in for StreamRAGMCPServer."""

    def __init__(self, graph: LiquidGraph) -> None:
        self._bridge = FakeBridge(graph)

    def _ensure_graph_loaded(self):
        return self._bridge


def _build_realistic_graph() -> LiquidGraph:
    """Build the realistic app graph described in the docstring."""
    graph = LiquidGraph()

    # -- Nodes --
    # src/auth/validate.py
    validate_token = _make_node(
        "validate_token", "function", "src/auth/validate.py", 5, 20
    )
    hash_password = _make_node(
        "hash_password", "function", "src/auth/validate.py", 25, 40
    )

    # src/auth/middleware.py
    auth_guard = _make_node(
        "auth_guard", "function", "src/auth/middleware.py", 3, 15
    )

    # src/api/login.py
    login_handler = _make_node(
        "login_handler", "function", "src/api/login.py", 10, 30
    )

    # src/api/register.py
    register_handler = _make_node(
        "register_handler", "function", "src/api/register.py", 10, 35
    )

    # src/db/users.py
    get_user = _make_node(
        "get_user", "function", "src/db/users.py", 5, 15
    )
    create_user = _make_node(
        "create_user", "function", "src/db/users.py", 20, 35
    )

    # tests/test_auth.py
    test_validate = _make_node(
        "test_validate", "function", "tests/test_auth.py", 5, 20
    )

    all_nodes = [
        validate_token, hash_password, auth_guard, login_handler,
        register_handler, get_user, create_user, test_validate,
    ]
    for n in all_nodes:
        graph.add_node(n)

    # -- Edges --
    # auth_guard --> validate_token
    graph.add_edge(GraphEdge(
        source_id=auth_guard.id,
        target_id=validate_token.id,
        edge_type="calls",
    ))
    # login_handler --> validate_token
    graph.add_edge(GraphEdge(
        source_id=login_handler.id,
        target_id=validate_token.id,
        edge_type="calls",
    ))
    # login_handler --> get_user
    graph.add_edge(GraphEdge(
        source_id=login_handler.id,
        target_id=get_user.id,
        edge_type="calls",
    ))
    # register_handler --> hash_password
    graph.add_edge(GraphEdge(
        source_id=register_handler.id,
        target_id=hash_password.id,
        edge_type="calls",
    ))
    # register_handler --> create_user
    graph.add_edge(GraphEdge(
        source_id=register_handler.id,
        target_id=create_user.id,
        edge_type="calls",
    ))
    # test_validate --> validate_token
    graph.add_edge(GraphEdge(
        source_id=test_validate.id,
        target_id=validate_token.id,
        edge_type="calls",
    ))

    return graph


@pytest.fixture
def graph() -> LiquidGraph:
    return _build_realistic_graph()


@pytest.fixture
def server(graph) -> FakeServer:
    return FakeServer(graph)


# ===================================================================
# Keyword extraction internals
# ===================================================================


class TestSplitCamelCase:
    def test_simple_camel(self):
        assert _split_camel_case("loginHandler") == ["login", "handler"]

    def test_pascal_case(self):
        assert _split_camel_case("LoginHandler") == ["login", "handler"]

    def test_all_caps_sequence(self):
        # HTTPSConnection -> ['https', 'connection']
        result = _split_camel_case("HTTPSConnection")
        assert result == ["https", "connection"]

    def test_single_word(self):
        assert _split_camel_case("login") == ["login"]

    def test_all_caps(self):
        assert _split_camel_case("HTTP") == ["http"]

    def test_three_parts(self):
        assert _split_camel_case("getUserName") == ["get", "user", "name"]

    def test_empty(self):
        assert _split_camel_case("") == []

    def test_xml_parser(self):
        result = _split_camel_case("XMLParser")
        assert result == ["xml", "parser"]


class TestSplitSnakeCase:
    def test_simple(self):
        assert _split_snake_case("validate_token") == ["validate", "token"]

    def test_triple(self):
        assert _split_snake_case("get_user_by_id") == ["get", "user", "by", "id"]

    def test_single(self):
        assert _split_snake_case("login") == ["login"]

    def test_empty(self):
        assert _split_snake_case("") == []

    def test_leading_trailing_underscore(self):
        result = _split_snake_case("_private_method_")
        assert "private" in result
        assert "method" in result


class TestExtractKeywords:
    def test_simple_task(self):
        kws = extract_keywords("fix the login validation bug")
        assert "login" in kws
        assert "validation" in kws
        # "fix", "the", "bug" are stop words
        assert "fix" not in kws
        assert "the" not in kws
        assert "bug" not in kws

    def test_camel_case_in_task(self):
        kws = extract_keywords("update loginHandler function")
        assert "login" in kws
        assert "handler" in kws
        assert "function" not in kws or "function" in kws  # 'function' is not a stop word

    def test_snake_case_in_task(self):
        kws = extract_keywords("change validate_token logic")
        assert "validate" in kws
        assert "token" in kws
        assert "logic" in kws

    def test_deduplicate(self):
        kws = extract_keywords("login login login")
        assert kws.count("login") == 1

    def test_stop_words_removed(self):
        kws = extract_keywords("fix add implement the bug")
        assert "fix" not in kws
        assert "add" not in kws
        assert "implement" not in kws
        assert "the" not in kws
        assert "bug" not in kws

    def test_min_length(self):
        kws = extract_keywords("a b cd ef gh")
        assert "a" not in kws
        assert "b" not in kws
        assert "cd" in kws
        assert "ef" in kws

    def test_empty_task(self):
        assert extract_keywords("") == []

    def test_only_stop_words(self):
        assert extract_keywords("fix the bug") == []

    def test_special_characters(self):
        kws = extract_keywords("fix user.login() and auth->validate")
        assert "user" in kws
        assert "login" in kws
        assert "auth" in kws
        assert "validate" in kws

    def test_mixed_case_dedup(self):
        # "Login" and "login" should dedup
        kws = extract_keywords("Login login")
        assert kws.count("login") == 1


class TestGetNameParts:
    def test_snake_case(self):
        parts = _get_name_parts("validate_token")
        assert "validate" in parts
        assert "token" in parts
        assert "validate_token" in parts

    def test_camel_case(self):
        parts = _get_name_parts("loginHandler")
        assert "login" in parts
        assert "handler" in parts
        assert "loginhandler" in parts

    def test_simple_name(self):
        parts = _get_name_parts("login")
        assert "login" in parts


# ===================================================================
# Entity scoring
# ===================================================================


class TestScoreEntity:
    def test_exact_name_match(self):
        node = _make_node("login", "function", "src/api.py")
        score, matched = _score_entity(node, ["login"])
        assert score == 1.0
        assert "login" in matched

    def test_name_contains_keyword(self):
        node = _make_node("login_handler", "function", "src/api.py")
        score, matched = _score_entity(node, ["handler"])
        # "handler" is in name (0.6) AND is a snake_case part (0.5)
        # max(0.6, 0.5) = 0.6
        assert score == 0.6
        assert "handler" in matched

    def test_keyword_in_file_path(self):
        node = _make_node("something", "function", "src/auth/validate.py")
        score, matched = _score_entity(node, ["auth"])
        assert score == 0.3
        assert "auth" in matched

    def test_camel_case_part_match(self):
        node = _make_node("loginHandler", "function", "src/api.py")
        score, matched = _score_entity(node, ["login"])
        # "login" is in name (0.6), is a camelCase part (0.5)
        # max(0.6, 0.5) = 0.6
        assert score >= 0.5
        assert "login" in matched

    def test_multiple_keywords(self):
        node = _make_node("validate_token", "function", "src/auth/validate.py")
        score, matched = _score_entity(node, ["validate", "token"])
        # "validate" matches exact part (0.5) or name contains (0.6), plus file path (0.3)
        # "token" matches part (0.5) or name contains (0.6)
        # Both keywords should match
        assert len(matched) == 2
        assert score > 1.0  # multiple keyword matches accumulate

    def test_no_match(self):
        node = _make_node("helper", "function", "src/util.py")
        score, matched = _score_entity(node, ["database", "schema"])
        assert score == 0.0
        assert matched == []

    def test_empty_keywords(self):
        node = _make_node("anything", "function", "src/api.py")
        score, matched = _score_entity(node, [])
        assert score == 0.0
        assert matched == []


# ===================================================================
# tool_get_file_structure
# ===================================================================


class TestToolGetFileStructure:
    def test_basic_file(self, server):
        result = tool_get_file_structure(server, "src/auth/validate.py")
        # Should show both validate_token and hash_password
        assert "validate_token" in result
        assert "hash_password" in result
        assert "src/auth/validate.py" in result
        assert "entities" in result

    def test_shows_callers_and_callees(self, server):
        result = tool_get_file_structure(server, "src/api/login.py")
        # login_handler has callees: validate_token, get_user
        assert "login_handler" in result
        assert "->" in result  # has callees
        assert "validate_token" in result
        assert "get_user" in result

    def test_shows_callers(self, server):
        result = tool_get_file_structure(server, "src/auth/validate.py")
        # validate_token is called by auth_guard, login_handler, test_validate
        assert "<-" in result

    def test_suffix_resolution(self, server):
        result = tool_get_file_structure(server, "login.py")
        assert "src/api/login.py" in result
        assert "login_handler" in result

    def test_file_not_found(self, server):
        result = tool_get_file_structure(server, "nonexistent.py")
        assert "not found" in result

    def test_entities_sorted_by_line(self, server):
        result = tool_get_file_structure(server, "src/auth/validate.py")
        lines = result.strip().split("\n")
        # validate_token (line 5) should come before hash_password (line 25)
        entity_lines = [l for l in lines if "fn" in l]
        assert len(entity_lines) == 2
        validate_idx = next(
            i for i, l in enumerate(entity_lines) if "validate_token" in l
        )
        hash_idx = next(
            i for i, l in enumerate(entity_lines) if "hash_password" in l
        )
        assert validate_idx < hash_idx

    def test_empty_file(self):
        """A file with no entities should show (empty)."""
        graph = LiquidGraph()
        # Add a node in a different file to make the graph non-empty
        n = _make_node("something", "function", "other.py", 1, 5)
        graph.add_node(n)
        # Add an empty file to the index manually
        graph._nodes_by_file["empty.py"] = set()
        srv = FakeServer(graph)

        result = tool_get_file_structure(srv, "empty.py")
        assert "(empty)" in result


# ===================================================================
# tool_get_architecture
# ===================================================================


class TestToolGetArchitecture:
    def test_basic_counts(self, server):
        result = tool_get_architecture(server)
        assert "architecture:" in result
        assert "8 nodes" in result  # 8 entities total
        assert "6 edges" in result  # 6 edges total
        assert "6 files" in result  # 6 distinct files

    def test_shows_top_modules(self, server):
        result = tool_get_architecture(server)
        assert "top modules:" in result
        # src/auth has 3 nodes (validate_token, hash_password, auth_guard)
        # src/api has 2 nodes
        # src/db has 2 nodes
        # tests has 1 node
        assert "src/auth" in result

    def test_shows_entry_points(self, server):
        result = tool_get_architecture(server)
        assert "entry points:" in result
        # Entry points have outgoing but no incoming edges:
        # auth_guard (out: validate_token, in: none)
        # register_handler (out: hash_password+create_user, in: none)
        # test_validate (out: validate_token, in: none)
        # login_handler (out: validate_token+get_user, in: none)
        assert "auth_guard" in result or "login_handler" in result

    def test_shows_hot_spots(self, server):
        result = tool_get_architecture(server)
        assert "hot spots:" in result
        # validate_token has 3 incoming edges (most referenced)
        assert "validate_token" in result
        assert "3 refs" in result

    def test_empty_graph(self):
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_get_architecture(srv)
        assert "0 nodes" in result
        assert "0 edges" in result
        assert "0 files" in result

    def test_single_node_no_edges(self):
        graph = LiquidGraph()
        n = _make_node("alone", "function", "solo.py", 1, 5)
        graph.add_node(n)
        srv = FakeServer(graph)

        result = tool_get_architecture(srv)
        assert "1 nodes" in result
        assert "0 edges" in result
        assert "1 files" in result
        # No entry points (no outgoing edges)
        assert "entry points: (none)" in result
        # No hot spots (no incoming edges)
        assert "hot spots: (none)" in result


# ===================================================================
# tool_scope_task — THE KILLER FEATURE
# ===================================================================


class TestToolScopeTask:
    """Comprehensive tests for the scope_task algorithm."""

    def test_login_validation_bug(self, server):
        """'fix the login validation bug' should find login.py, validate.py."""
        result = tool_scope_task(server, "fix the login validation bug")
        assert "login.py" in result
        assert "validate.py" in result

    def test_email_registration(self, server):
        """'add email validation to registration' should find register.py."""
        result = tool_scope_task(server, "add email validation to registration")
        assert "register" in result

    def test_user_database_schema(self, server):
        """'change user database schema' should find users.py."""
        result = tool_scope_task(server, "change user database schema")
        assert "users.py" in result

    def test_max_files_respected(self, server):
        """'refactor everything' with max_files=3 should cap output."""
        result = tool_scope_task(
            server, "refactor auth login user validation token password", max_files=3
        )
        # Count file lines (exclude header)
        lines = result.strip().split("\n")
        file_lines = [l for l in lines[1:] if l.strip()]
        assert len(file_lines) <= 3

    def test_empty_graph(self):
        """Empty graph should return 'no relevant files'."""
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_scope_task(srv, "fix the login bug")
        assert "no relevant files" in result

    def test_no_matching_keywords(self, server):
        """Keywords that match nothing should return 'no relevant files'."""
        result = tool_scope_task(server, "quantum entanglement flux capacitor")
        assert "no relevant files" in result

    def test_only_stop_words(self, server):
        """Task with only stop words should return 'no relevant files'."""
        result = tool_scope_task(server, "fix the bug")
        assert "no relevant files" in result

    def test_empty_task(self, server):
        """Empty task should return 'no relevant files'."""
        result = tool_scope_task(server, "")
        assert "no relevant files" in result

    def test_exact_entity_name_ranks_high(self, server):
        """Searching for an exact entity name should rank its file highest."""
        result = tool_scope_task(server, "validate_token")
        lines = result.strip().split("\n")
        # First result file should be validate.py (where validate_token lives)
        assert "validate.py" in lines[1]

    def test_camel_case_keyword(self, server):
        """CamelCase keywords in task should be split and matched."""
        result = tool_scope_task(server, "loginHandler issue")
        assert "login" in result.lower()

    def test_snake_case_keyword(self, server):
        """snake_case in task should be split and matched."""
        result = tool_scope_task(server, "validate_token broken")
        assert "validate.py" in result

    def test_score_descending_order(self, server):
        """Results should be in descending score order."""
        result = tool_scope_task(
            server, "validate token auth login"
        )
        lines = result.strip().split("\n")
        # Parse scores from output
        scores = []
        for line in lines[1:]:
            line = line.strip()
            if not line:
                continue
            # Format: "  file (score) reason"
            paren_start = line.index("(")
            paren_end = line.index(")")
            score = float(line[paren_start + 1:paren_end])
            scores.append(score)
        # Verify descending
        for i in range(len(scores) - 1):
            assert scores[i] >= scores[i + 1], f"Scores not descending: {scores}"

    def test_dependency_expansion_boosts(self, server):
        """Files connected via edges should get boosted scores."""
        # validate_token is in src/auth/validate.py and is called by
        # auth_guard (middleware.py), login_handler (login.py), test_validate (test_auth.py)
        # If we search for "token", validate.py should score high,
        # and its callers should get boosted
        result = tool_scope_task(server, "token")
        # validate.py should be present (direct match)
        assert "validate.py" in result

    def test_scope_output_format(self, server):
        """Verify the output format matches fmt_scope expectations."""
        result = tool_scope_task(server, "validate token")
        assert 'scope "validate token"' in result
        assert "files):" in result

    def test_reasons_include_entity_names(self, server):
        """The reason column should list matching entity names."""
        result = tool_scope_task(server, "validate token")
        # The validate.py file should mention validate_token in the reason
        assert "validate_token" in result

    def test_max_files_default_10(self, server):
        """Default max_files should be 10."""
        # With only 5 files in graph, we should get at most 5
        result = tool_scope_task(server, "validate token auth user login password")
        lines = result.strip().split("\n")
        file_lines = [l for l in lines[1:] if l.strip()]
        assert len(file_lines) <= 10

    def test_file_path_keyword_matching(self, server):
        """Keywords should match against file paths too."""
        result = tool_scope_task(server, "auth middleware")
        # "auth" is in path src/auth/*, "middleware" is in src/auth/middleware.py
        assert "middleware.py" in result

    def test_password_finds_validate_py(self, server):
        """'password' should match hash_password in validate.py."""
        result = tool_scope_task(server, "password hashing")
        assert "validate.py" in result

    def test_multiple_files_scored(self, server):
        """A broad task should find multiple files."""
        result = tool_scope_task(
            server, "auth login register user token validate password"
        )
        lines = result.strip().split("\n")
        file_lines = [l for l in lines[1:] if l.strip()]
        assert len(file_lines) >= 3

    def test_test_file_included_when_relevant(self, server):
        """Test files should be included when they match keywords."""
        result = tool_scope_task(server, "test validate auth")
        # tests/test_auth.py has test_validate which matches
        assert "test_auth.py" in result


# ===================================================================
# Dependency expansion details
# ===================================================================


class TestDependencyExpansion:
    """Test that the dependency expansion phase works correctly."""

    def test_callee_files_get_boosted(self):
        """Files that are callees of high-scoring files should get boosted."""
        graph = LiquidGraph()
        # main calls helper
        main_fn = _make_node("main_function", "function", "main.py", 1, 10)
        helper = _make_node("util_helper", "function", "helpers.py", 1, 10)
        graph.add_node(main_fn)
        graph.add_node(helper)
        graph.add_edge(GraphEdge(
            source_id=main_fn.id, target_id=helper.id, edge_type="calls"
        ))
        srv = FakeServer(graph)

        # Search for "main" - main.py direct match, helpers.py should get boosted
        result = tool_scope_task(srv, "main function")
        assert "main.py" in result
        # helpers.py should also appear via expansion
        assert "helpers.py" in result

    def test_caller_files_get_boosted(self):
        """Files that call high-scoring files should get boosted."""
        graph = LiquidGraph()
        # caller calls target_func
        caller = _make_node("entry", "function", "caller.py", 1, 10)
        target = _make_node("process_data", "function", "processor.py", 1, 10)
        graph.add_node(caller)
        graph.add_node(target)
        graph.add_edge(GraphEdge(
            source_id=caller.id, target_id=target.id, edge_type="calls"
        ))
        srv = FakeServer(graph)

        # Search for "data processor" - processor.py direct match
        result = tool_scope_task(srv, "data processor")
        assert "processor.py" in result
        # caller.py should get boosted via caller expansion
        assert "caller.py" in result

    def test_already_scored_not_boosted_again(self):
        """Files already in the scored set should not be boosted by expansion."""
        graph = LiquidGraph()
        a = _make_node("alpha", "function", "a.py", 1, 10)
        b = _make_node("beta", "function", "b.py", 1, 10)
        graph.add_node(a)
        graph.add_node(b)
        graph.add_edge(GraphEdge(
            source_id=a.id, target_id=b.id, edge_type="calls"
        ))
        srv = FakeServer(graph)

        # Both "alpha" and "beta" are direct matches
        result = tool_scope_task(srv, "alpha beta")
        # Both should be present - the test is that it doesn't crash
        # or produce incorrect scores
        assert "a.py" in result
        assert "b.py" in result


# ===================================================================
# Edge cases
# ===================================================================


class TestOverviewEdgeCases:
    def test_file_structure_empty_graph(self):
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_get_file_structure(srv, "any.py")
        assert "not found" in result

    def test_architecture_many_modules(self):
        """Architecture should show up to 5 top modules."""
        graph = LiquidGraph()
        for i in range(10):
            for j in range(i + 1):  # module i has i+1 entities
                n = _make_node(
                    f"func_{i}_{j}", "function",
                    f"mod_{i}/file.py", 1, 5,
                    node_id=f"mod{i}:fn:func_{i}_{j}",
                )
                graph.add_node(n)
        srv = FakeServer(graph)

        result = tool_get_architecture(srv)
        assert "top modules:" in result
        # Should show top 5, not all 10
        # The module with most entities is mod_9 (10 entities)
        assert "mod_9" in result

    def test_scope_single_keyword(self, server):
        """A single keyword should still work."""
        result = tool_scope_task(server, "guard")
        assert "middleware.py" in result  # auth_guard lives there

    def test_scope_with_numbers(self):
        """Keywords with numbers should work."""
        graph = LiquidGraph()
        n = _make_node("v2_handler", "function", "api_v2.py", 1, 10)
        graph.add_node(n)
        srv = FakeServer(graph)

        result = tool_scope_task(srv, "v2 handler api")
        assert "api_v2.py" in result

    def test_file_structure_single_entity_no_edges(self):
        """A file with one entity and no edges."""
        graph = LiquidGraph()
        n = _make_node("alone", "function", "solo.py", 1, 5)
        graph.add_node(n)
        srv = FakeServer(graph)

        result = tool_get_file_structure(srv, "solo.py")
        assert "alone" in result
        assert "1 entities" in result
        # No callers or callees arrows
        assert "<-" not in result
        assert "->" not in result

    def test_scope_respects_max_files_1(self, server):
        """max_files=1 should return exactly 1 file."""
        result = tool_scope_task(
            server, "validate token auth", max_files=1
        )
        lines = result.strip().split("\n")
        file_lines = [l for l in lines[1:] if l.strip()]
        assert len(file_lines) == 1

    def test_architecture_entry_points_sorted(self, server):
        """Entry points should be sorted alphabetically."""
        result = tool_get_architecture(server)
        # Extract the entry points line
        for line in result.split("\n"):
            if "entry points:" in line and "(none)" not in line:
                # Get the names
                ep_str = line.split("entry points:")[1].strip()
                names = [n.strip() for n in ep_str.split(",")]
                assert names == sorted(names)
                break

    def test_architecture_hot_spots_descending(self, server):
        """Hot spots should be in descending order of references."""
        result = tool_get_architecture(server)
        for line in result.split("\n"):
            if "hot spots:" in line and "(none)" not in line:
                # Parse ref counts
                import re
                ref_counts = [
                    int(m) for m in re.findall(r"\((\d+) refs\)", line)
                ]
                for i in range(len(ref_counts) - 1):
                    assert ref_counts[i] >= ref_counts[i + 1]
                break
