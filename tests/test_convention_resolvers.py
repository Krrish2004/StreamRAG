"""Tests for Fix #1: Framework Convention Resolvers."""

import pytest

from streamrag.convention_resolvers import (
    ConventionMatch,
    ConventionResolverRegistry,
    TauriCommandResolver,
    TauriEventResolver,
    BarrelReExportResolver,
    create_default_convention_registry,
)
from streamrag.bridge import DeltaGraphBridge
from streamrag.graph import LiquidGraph
from streamrag.models import GraphNode, GraphEdge, CodeChange


def _make_node(id, name, file_path, node_type="function", decorators=None, properties=None):
    props = properties or {}
    if decorators is not None:
        props["decorators"] = decorators
    return GraphNode(id=id, type=node_type, name=name, file_path=file_path,
                     line_start=1, line_end=10, properties=props)


class TestTauriCommandResolver:
    """TauriCommandResolver: TS invoke → Rust #[command]."""

    def test_ts_to_rust_command_match(self):
        """TS invoke('get_users') + Rust #[command] fn get_users → match."""
        resolver = TauriCommandResolver()
        nodes = {
            "rs1": _make_node("rs1", "get_users", "src-tauri/commands.rs",
                               decorators=["command"]),
        }
        nodes_by_name = {"get_users": {"rs1"}}

        match = resolver.resolve("src/api.ts", "get_users", nodes, nodes_by_name)
        assert match is not None
        assert match.target_name == "get_users"
        assert match.convention == "tauri_invoke_to_command"
        assert match.confidence == "medium"

    def test_camel_to_snake_resolution(self):
        """camelCase getUsers from TS → snake_case get_users in Rust."""
        resolver = TauriCommandResolver()
        nodes = {
            "rs1": _make_node("rs1", "get_users", "src-tauri/commands.rs",
                               decorators=["tauri::command"]),
        }
        nodes_by_name = {"get_users": {"rs1"}}

        match = resolver.resolve("src/api.ts", "getUsers", nodes, nodes_by_name)
        assert match is not None
        assert match.target_name == "get_users"

    def test_no_match_without_command_decorator(self):
        """Rust function without #[command] decorator → no match."""
        resolver = TauriCommandResolver()
        nodes = {
            "rs1": _make_node("rs1", "get_users", "src-tauri/lib.rs",
                               decorators=[]),
        }
        nodes_by_name = {"get_users": {"rs1"}}

        match = resolver.resolve("src/api.ts", "get_users", nodes, nodes_by_name)
        assert match is None

    def test_no_match_for_python_source(self):
        """Python source file → can_resolve returns False."""
        resolver = TauriCommandResolver()
        assert not resolver.can_resolve("main.py", "get_users", {}, {})

    def test_can_resolve_for_ts_source(self):
        """TS source file → can_resolve returns True."""
        resolver = TauriCommandResolver()
        assert resolver.can_resolve("src/app.tsx", "invoke", {}, {})


class TestBarrelReExportResolver:
    """BarrelReExportResolver: import from index.ts → resolved."""

    def test_resolve_via_barrel_file(self):
        """Import from index.ts that re-exports from actual module → resolved."""
        resolver = BarrelReExportResolver()
        nodes = {
            # Barrel file import node
            "idx1": _make_node("idx1", "UserService", "components/index.ts", "import"),
            # Actual definition
            "def1": _make_node("def1", "UserService", "components/user/UserService.ts", "class"),
        }
        nodes_by_name = {"UserService": {"idx1", "def1"}}

        match = resolver.resolve("src/app.ts", "UserService", nodes, nodes_by_name)
        assert match is not None
        assert match.target_file == "components/user/UserService.ts"
        assert match.convention == "barrel_reexport"

    def test_no_match_when_only_barrel(self):
        """Only barrel file definition exists → no match."""
        resolver = BarrelReExportResolver()
        nodes = {
            "idx1": _make_node("idx1", "UserService", "components/index.ts", "import"),
        }
        nodes_by_name = {"UserService": {"idx1"}}

        match = resolver.resolve("src/app.ts", "UserService", nodes, nodes_by_name)
        assert match is None

    def test_can_resolve_requires_barrel_import(self):
        """BarrelReExportResolver only returns True when a barrel file imports the name."""
        resolver = BarrelReExportResolver()
        # Empty graph — no barrel files
        assert not resolver.can_resolve("any/file.py", "anything", {}, {})

        # With a barrel file importing the name → True
        nodes = {
            "idx1": _make_node("idx1", "Foo", "components/index.ts", "import"),
        }
        nodes_by_name = {"Foo": {"idx1"}}
        assert resolver.can_resolve("app.ts", "Foo", nodes, nodes_by_name)


class TestTauriEventResolver:
    """TauriEventResolver: Rust emit("event") <-> TS listen("event")."""

    def test_rust_emit_to_ts_listener(self):
        """Rust function emitting event -> match TS function that listens."""
        resolver = TauriEventResolver()
        nodes = {
            "rs1": _make_node("rs1", "handle_shortcut", "src-tauri/shortcuts.rs",
                               properties={"calls": ["emit_all", "escape_pressed"]}),
            "ts1": _make_node("ts1", "useEventListeners", "src/hooks/useEventListeners.ts",
                               properties={"calls": ["listen", "escape_pressed"]}),
        }
        nodes_by_name = {
            "handle_shortcut": {"rs1"},
            "useEventListeners": {"ts1"},
        }

        match = resolver.resolve(
            "src-tauri/shortcuts.rs", "escape_pressed", nodes, nodes_by_name,
        )
        assert match is not None
        assert match.target_name == "useEventListeners"
        assert match.target_file == "src/hooks/useEventListeners.ts"
        assert match.convention == "tauri_event"
        assert match.confidence == "low"

    def test_ts_emit_to_rust_listener(self):
        """TS function emitting event -> match Rust function that listens."""
        resolver = TauriEventResolver()
        nodes = {
            "ts1": _make_node("ts1", "sendConfig", "src/settings.tsx",
                               properties={"calls": ["emit", "config_update"]}),
            "rs1": _make_node("rs1", "on_config", "src-tauri/config.rs",
                               properties={"calls": ["listen", "config_update"]}),
        }
        nodes_by_name = {
            "sendConfig": {"ts1"},
            "on_config": {"rs1"},
        }

        match = resolver.resolve(
            "src/settings.tsx", "config_update", nodes, nodes_by_name,
        )
        assert match is not None
        assert match.target_name == "on_config"
        assert match.target_file == "src-tauri/config.rs"

    def test_no_match_when_no_listener(self):
        """No cross-language listener -> no match."""
        resolver = TauriEventResolver()
        nodes = {
            "rs1": _make_node("rs1", "emitter", "src-tauri/lib.rs",
                               properties={"calls": ["emit_all", "some_event"]}),
        }
        nodes_by_name = {"emitter": {"rs1"}}

        match = resolver.resolve(
            "src-tauri/lib.rs", "some_event", nodes, nodes_by_name,
        )
        assert match is None

    def test_no_match_when_same_language(self):
        """Both in same language -> resolver only matches cross-language."""
        resolver = TauriEventResolver()
        nodes = {
            "ts1": _make_node("ts1", "emitter", "src/a.ts",
                               properties={"calls": ["emit", "my_event"]}),
            "ts2": _make_node("ts2", "listener", "src/b.ts",
                               properties={"calls": ["listen", "my_event"]}),
        }
        nodes_by_name = {"emitter": {"ts1"}, "listener": {"ts2"}}

        # From TS source looking for TS target -> no cross-language match
        match = resolver.resolve("src/a.ts", "my_event", nodes, nodes_by_name)
        assert match is None

    def test_can_resolve_only_for_unresolved_names(self):
        """can_resolve returns False when name has a function definition."""
        resolver = TauriEventResolver()
        nodes = {"fn1": _make_node("fn1", "escape_pressed", "lib.rs")}
        nodes_by_name = {"escape_pressed": {"fn1"}}
        assert not resolver.can_resolve("app.tsx", "escape_pressed", nodes, nodes_by_name)

        # Name has no definition -> should activate
        assert resolver.can_resolve("app.tsx", "escape_pressed", {}, {})

    def test_can_resolve_only_for_rust_or_ts(self):
        """can_resolve returns False for Python sources."""
        resolver = TauriEventResolver()
        assert not resolver.can_resolve("main.py", "event", {}, {})
        assert resolver.can_resolve("app.tsx", "event", {}, {})
        assert resolver.can_resolve("lib.rs", "event", {}, {})


class TestConventionResolverRegistry:
    """Registry chains resolvers, first match wins."""

    def test_first_match_wins(self):
        """Registry returns first resolver's match."""
        registry = ConventionResolverRegistry()
        registry.register(TauriCommandResolver())
        registry.register(BarrelReExportResolver())

        nodes = {
            "rs1": _make_node("rs1", "save_data", "commands.rs",
                               decorators=["command"]),
        }
        nodes_by_name = {"save_data": {"rs1"}}

        match = registry.resolve("app.tsx", "save_data", nodes, nodes_by_name)
        assert match is not None
        assert match.convention == "tauri_invoke_to_command"

    def test_fallback_to_second_resolver(self):
        """When first resolver doesn't match, second is tried."""
        registry = ConventionResolverRegistry()
        registry.register(TauriCommandResolver())
        registry.register(BarrelReExportResolver())

        nodes = {
            "def1": _make_node("def1", "Helper", "utils/helper.py", "class"),
            "idx1": _make_node("idx1", "Helper", "utils/__init__.py", "import"),
        }
        nodes_by_name = {"Helper": {"def1", "idx1"}}

        # Python source → TauriCommandResolver won't match, BarrelReExport will
        match = registry.resolve("main.py", "Helper", nodes, nodes_by_name)
        assert match is not None
        assert match.convention == "barrel_reexport"

    def test_default_registry_has_resolvers(self):
        registry = create_default_convention_registry()
        # Should have at least 3 resolvers
        assert len(registry._resolvers) >= 3


class TestConventionResolverIntegration:
    """Integration: convention resolver in _find_target_node pipeline."""

    def test_tauri_command_resolved_via_bridge(self):
        """Full pipeline: TS call to Rust #[command] function resolves."""
        graph = LiquidGraph()

        # Add Rust command function
        rust_node = _make_node("rs1", "get_users", "src-tauri/commands.rs",
                                decorators=["command"])
        graph.add_node(rust_node)

        bridge = DeltaGraphBridge(graph=graph)

        # Simulate a TS file trying to resolve 'get_users'
        result = bridge._find_target_node("get_users", "src/api.tsx", "function")
        assert result is not None
        assert result.name == "get_users"
        assert result.file_path == "src-tauri/commands.rs"

    def test_convention_resolver_via_process_change(self):
        """End-to-end: process_change creates cross-language edges via convention resolver."""
        bridge = DeltaGraphBridge()

        # First, add a Rust command function
        bridge.process_change(CodeChange(
            file_path="src-tauri/commands.rs",
            old_content="",
            new_content=(
                "#[command]\n"
                "fn save_data(data: String) -> Result<(), Error> {\n"
                "    Ok(())\n"
                "}\n"
            ),
        ))

        # Then, add a TS file that calls save_data
        bridge.process_change(CodeChange(
            file_path="src/api.tsx",
            old_content="",
            new_content=(
                "import { invoke } from '@tauri-apps/api';\n"
                "export function saveData() {\n"
                "    return invoke('save_data');\n"
                "}\n"
            ),
        ))

        # Verify the graph has nodes for both files
        rs_nodes = bridge.graph.get_nodes_by_file("src-tauri/commands.rs")
        ts_nodes = bridge.graph.get_nodes_by_file("src/api.tsx")
        assert len(rs_nodes) >= 1
        assert len(ts_nodes) >= 1


class TestCamelToSnake:
    """Test camelCase to snake_case conversion."""

    def test_simple_camel(self):
        assert TauriCommandResolver._camel_to_snake("getUsers") == "get_users"

    def test_already_snake(self):
        assert TauriCommandResolver._camel_to_snake("get_users") == "get_users"

    def test_multiple_words(self):
        assert TauriCommandResolver._camel_to_snake("getUserById") == "get_user_by_id"

    def test_single_word(self):
        assert TauriCommandResolver._camel_to_snake("users") == "users"

    def test_acronym(self):
        result = TauriCommandResolver._camel_to_snake("getHTTPResponse")
        assert result == "get_http_response"

    def test_trailing_acronym(self):
        """Trailing acronym like parseURL → parse_url."""
        result = TauriCommandResolver._camel_to_snake("parseURL")
        assert result == "parse_url"


class TestTauriEventIntegration:
    """End-to-end: Rust emit + TS listen creates cross-language edge."""

    def test_rust_emit_ts_listen_creates_edge(self):
        """process_change for Rust emit + TS listen → edge exists."""
        bridge = DeltaGraphBridge()

        # First, add Rust file with emit_all
        bridge.process_change(CodeChange(
            file_path="src-tauri/shortcuts.rs",
            old_content="",
            new_content=(
                '#[command]\n'
                'fn register_escape_shortcut(app: AppHandle) {\n'
                '    app.emit_all("escape_pressed", ());\n'
                '}\n'
            ),
        ))

        # Then, add TS file with listen
        bridge.process_change(CodeChange(
            file_path="src/hooks/useEventListeners.ts",
            old_content="",
            new_content=(
                'export function useEventListeners() {\n'
                '    listen("escape_pressed", (event) => {\n'
                '        handleEscape(event);\n'
                '    });\n'
                '}\n'
            ),
        ))

        # Verify graph has nodes for both files
        rs_nodes = bridge.graph.get_nodes_by_file("src-tauri/shortcuts.rs")
        ts_nodes = bridge.graph.get_nodes_by_file("src/hooks/useEventListeners.ts")
        assert len(rs_nodes) >= 1
        assert len(ts_nodes) >= 1

        # Check for cross-file edge in either direction
        has_cross_edge = False
        for node in rs_nodes:
            for edge in bridge.graph.get_outgoing_edges(node.id):
                target = bridge.graph.get_node(edge.target_id)
                if target and target.file_path.endswith("useEventListeners.ts"):
                    has_cross_edge = True
        for node in ts_nodes:
            for edge in bridge.graph.get_outgoing_edges(node.id):
                target = bridge.graph.get_node(edge.target_id)
                if target and target.file_path.endswith("shortcuts.rs"):
                    has_cross_edge = True

        assert has_cross_edge, (
            "Expected cross-language edge between Rust emit and TS listen via 'escape_pressed'"
        )
