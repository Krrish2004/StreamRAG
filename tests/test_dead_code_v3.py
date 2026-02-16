"""Tests for Fix #3: Dead Code FP — Workspace Boundaries + Framework Decorators + Exclude Globs."""

import pytest

from streamrag.graph import LiquidGraph
from streamrag.models import GraphNode, GraphEdge, FRAMEWORK_ENTRY_DECORATORS


def _make_node(id, name, file_path, node_type="function", decorators=None, properties=None):
    props = properties or {}
    if decorators is not None:
        props["decorators"] = decorators
    return GraphNode(id=id, type=node_type, name=name, file_path=file_path,
                     line_start=1, line_end=10, properties=props)


class TestDecoratorBasedEntryPoints:
    """Decorated functions should NOT be flagged as dead code."""

    def test_command_decorated_rust_function_not_dead(self):
        """#[command] decorated Rust function → NOT flagged as dead."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "get_users", "commands.rs",
                                   decorators=["command"]))
        dead = graph.find_dead_code(exclude_tests=False)
        assert not any(n.name == "get_users" for n in dead)

    def test_tauri_command_decorated_not_dead(self):
        """#[tauri::command] decorated function → NOT flagged as dead."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "save_data", "lib.rs",
                                   decorators=["tauri::command"]))
        dead = graph.find_dead_code(exclude_tests=False)
        assert not any(n.name == "save_data" for n in dead)

    def test_flask_route_not_dead(self):
        """@app.route decorated Flask handler → NOT flagged as dead."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "index", "views.py",
                                   decorators=["app.route"]))
        dead = graph.find_dead_code(exclude_tests=False)
        assert not any(n.name == "index" for n in dead)

    def test_pytest_fixture_not_dead(self):
        """@pytest.fixture → NOT flagged as dead."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "db_session", "conftest.py",
                                   decorators=["pytest.fixture"]))
        dead = graph.find_dead_code(exclude_tests=False)
        assert not any(n.name == "db_session" for n in dead)

    def test_undecorated_function_still_dead(self):
        """A function without entry decorators IS flagged as dead."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "helper_fn", "utils.py",
                                   decorators=[]))
        dead = graph.find_dead_code(exclude_tests=False)
        assert any(n.name == "helper_fn" for n in dead)

    def test_custom_entry_decorators(self):
        """Custom entry_decorators parameter works."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "my_handler", "app.py",
                                   decorators=["custom_framework.on_startup"]))
        # Not in default decorators → dead
        dead = graph.find_dead_code(exclude_tests=False)
        assert any(n.name == "my_handler" for n in dead)

        # With custom decorator set → not dead
        dead = graph.find_dead_code(exclude_tests=False,
                                      entry_decorators={"on_startup"})
        assert not any(n.name == "my_handler" for n in dead)


class TestWorkspaceBoundary:
    """Workspace-aware dead code detection."""

    def test_function_used_within_own_workspace_not_dead(self):
        """Function in workspace A unused by B but used within A → NOT dead."""
        graph = LiquidGraph()
        graph.add_node(_make_node("a1", "util_fn", "src-a/utils.py"))
        graph.add_node(_make_node("a2", "caller_fn", "src-a/main.py"))
        graph.add_node(_make_node("b1", "other_fn", "src-b/index.py"))

        # a2 calls a1 (within workspace A)
        graph.add_edge(GraphEdge(source_id="a2", target_id="a1", edge_type="calls"))

        workspace_map = {
            "src-a/utils.py": "src-a",
            "src-a/main.py": "src-a",
            "src-b/index.py": "src-b",
        }

        # Analyze workspace A: util_fn has caller within same workspace
        dead = graph.find_dead_code(exclude_tests=False, workspace_root="src-a",
                                      workspace_map=workspace_map)
        assert not any(n.name == "util_fn" for n in dead)

    def test_function_unused_within_workspace_is_dead(self):
        """Function with no callers in its workspace IS dead."""
        graph = LiquidGraph()
        graph.add_node(_make_node("a1", "orphan_fn", "src-a/orphan.py"))
        graph.add_node(_make_node("b1", "caller_fn", "src-b/main.py"))

        # b1 calls a1 (cross-workspace — doesn't count when filtering by workspace)
        graph.add_edge(GraphEdge(source_id="b1", target_id="a1", edge_type="calls"))

        workspace_map = {
            "src-a/orphan.py": "src-a",
            "src-b/main.py": "src-b",
        }

        dead = graph.find_dead_code(exclude_tests=False, workspace_root="src-a",
                                      workspace_map=workspace_map)
        assert any(n.name == "orphan_fn" for n in dead)


class TestGlobExclude:
    """Glob-based file exclusion."""

    def test_glob_exclude_skips_matching_files(self):
        """Glob exclude 'public/*.js' → those nodes skipped."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "bundle_init", "public/app.js"))
        graph.add_node(_make_node("n2", "helper", "src/utils.py"))

        dead = graph.find_dead_code(exclude_tests=False,
                                      exclude_patterns=["public/*.js"])
        names = [n.name for n in dead]
        assert "bundle_init" not in names
        assert "helper" in names

    def test_no_exclude_patterns_shows_all(self):
        """Without exclude_patterns, all dead nodes shown."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "bundle_init", "public/app.js"))
        dead = graph.find_dead_code(exclude_tests=False)
        assert any(n.name == "bundle_init" for n in dead)


class TestMultipleExcludePatterns:
    """Multiple --exclude patterns applied simultaneously."""

    def test_multi_pattern_exclude(self):
        """Two exclude patterns → both sets of files excluded."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "bundle_init", "public/app.js"))
        graph.add_node(_make_node("n2", "vendor_fn", "vendor/lib.py"))
        graph.add_node(_make_node("n3", "helper", "src/utils.py"))

        dead = graph.find_dead_code(
            exclude_tests=False,
            exclude_patterns=["public/*.js", "vendor/*.py"],
        )
        names = [n.name for n in dead]
        assert "bundle_init" not in names
        assert "vendor_fn" not in names
        assert "helper" in names


class TestEmptyEntryDecorators:
    """entry_decorators=set() disables decorator exclusion."""

    def test_empty_entry_decorators_flags_decorated(self):
        """With entry_decorators=set(), decorated functions ARE flagged as dead."""
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "my_handler", "app.py",
                                   decorators=["app.route"]))

        # Default: app.route is an entry decorator → not dead
        dead = graph.find_dead_code(exclude_tests=False)
        assert not any(n.name == "my_handler" for n in dead)

        # With empty set: no entry decorators → dead
        dead = graph.find_dead_code(exclude_tests=False, entry_decorators=set())
        assert any(n.name == "my_handler" for n in dead)


class TestRegressionExistingDeadCode:
    """Regression: existing dead code tests pass with new parameters."""

    def test_basic_dead_code_unchanged(self):
        graph = LiquidGraph()
        graph.add_node(_make_node("n1", "used_fn", "mod.py"))
        graph.add_node(_make_node("n2", "caller", "main.py"))
        graph.add_edge(GraphEdge(source_id="n2", target_id="n1", edge_type="calls"))

        dead = graph.find_dead_code(exclude_tests=False)
        # used_fn has incoming edge → not dead
        assert not any(n.name == "used_fn" for n in dead)
        # caller has no incoming → dead
        assert any(n.name == "caller" for n in dead)

    def test_entry_decorators_constant_populated(self):
        """FRAMEWORK_ENTRY_DECORATORS has expected entries."""
        assert "command" in FRAMEWORK_ENTRY_DECORATORS
        assert "tauri::command" in FRAMEWORK_ENTRY_DECORATORS
        assert "app.route" in FRAMEWORK_ENTRY_DECORATORS
        assert "pytest.fixture" in FRAMEWORK_ENTRY_DECORATORS
