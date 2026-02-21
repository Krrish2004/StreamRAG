"""Tests for StreamRAG MCP server skeleton.

Tests focus on the StreamRAGMCPServer class methods:
- Lazy bridge creation and caching
- Daemon query fallback behavior
- Graph loading from persisted state
- Socket/state path generation

These tests do NOT require the ``mcp`` package or a running daemon.
"""

import hashlib
import json
import os
import socket
import tempfile
import threading
import time

import pytest

from streamrag.mcp_server import StreamRAGMCPServer


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _project_hash(project_path: str) -> str:
    """Mirror the hash logic used by the server."""
    return hashlib.sha256(os.path.abspath(project_path).encode()).hexdigest()[:12]


class FakeUnixServer:
    """Minimal Unix domain socket server for testing daemon queries."""

    def __init__(self, sock_path: str, response: dict):
        self.sock_path = sock_path
        self.response = response
        self.received: list[bytes] = []
        self._server_sock = None
        self._thread = None

    def start(self):
        self._server_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server_sock.bind(self.sock_path)
        self._server_sock.listen(1)
        self._server_sock.settimeout(5.0)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        try:
            conn, _ = self._server_sock.accept()
            buf = b""
            while b"\n" not in buf:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
            self.received.append(buf)
            resp = json.dumps(self.response).encode() + b"\n"
            conn.sendall(resp)
            conn.close()
        except (socket.timeout, OSError):
            pass

    def stop(self):
        if self._server_sock:
            self._server_sock.close()
        if self._thread:
            self._thread.join(timeout=2.0)


# ---------------------------------------------------------------------------
# Path generation tests
# ---------------------------------------------------------------------------

class TestPathGeneration:
    """Test socket and state path generation."""

    def test_socket_path_uses_project_hash(self, tmp_path):
        project = str(tmp_path / "myproject")
        server = StreamRAGMCPServer(project)

        expected_hash = _project_hash(project)
        sock_path = server._get_socket_path()

        assert expected_hash in sock_path
        assert sock_path.endswith(".sock")
        assert "daemon_" in sock_path

    def test_state_path_uses_project_hash(self, tmp_path):
        project = str(tmp_path / "myproject")
        server = StreamRAGMCPServer(project)

        expected_hash = _project_hash(project)
        state_path = server._get_state_path()

        assert expected_hash in state_path
        assert state_path.endswith(".json")
        assert "graph_" in state_path

    def test_project_path_is_absolutified(self):
        server = StreamRAGMCPServer("relative/path")
        assert os.path.isabs(server.project_path)

    def test_different_projects_get_different_paths(self, tmp_path):
        server_a = StreamRAGMCPServer(str(tmp_path / "project_a"))
        server_b = StreamRAGMCPServer(str(tmp_path / "project_b"))

        assert server_a._get_socket_path() != server_b._get_socket_path()
        assert server_a._get_state_path() != server_b._get_state_path()


# ---------------------------------------------------------------------------
# Lazy bridge tests
# ---------------------------------------------------------------------------

class TestLazyBridge:
    """Test lazy bridge creation and caching."""

    def test_bridge_is_none_initially(self, tmp_path):
        server = StreamRAGMCPServer(str(tmp_path))
        assert server._bridge is None

    def test_get_bridge_creates_bridge(self, tmp_path):
        server = StreamRAGMCPServer(str(tmp_path))
        bridge = server._get_bridge()

        assert bridge is not None
        assert server._bridge is bridge

    def test_get_bridge_returns_same_instance(self, tmp_path):
        server = StreamRAGMCPServer(str(tmp_path))
        bridge1 = server._get_bridge()
        bridge2 = server._get_bridge()

        assert bridge1 is bridge2

    def test_get_bridge_creates_empty_graph(self, tmp_path):
        server = StreamRAGMCPServer(str(tmp_path))
        bridge = server._get_bridge()

        assert len(bridge.graph._nodes) == 0


# ---------------------------------------------------------------------------
# Daemon query tests
# ---------------------------------------------------------------------------

class TestDaemonQuery:
    """Test daemon query via Unix socket."""

    def test_returns_none_when_no_socket(self, tmp_path):
        server = StreamRAGMCPServer(str(tmp_path))
        result = server._query_daemon({"cmd": "ping"})
        assert result is None

    def test_successful_query(self, tmp_path):
        """Test a real Unix socket query/response."""
        server = StreamRAGMCPServer(str(tmp_path))

        # Create a fake socket at the expected path
        sock_path = server._get_socket_path()
        os.makedirs(os.path.dirname(sock_path), exist_ok=True)

        expected_response = {"status": "ok", "data": [1, 2, 3]}
        fake = FakeUnixServer(sock_path, expected_response)
        fake.start()

        try:
            result = server._query_daemon({"cmd": "test"}, timeout=2.0)
            assert result == expected_response

            # Verify the request was received correctly
            assert len(fake.received) == 1
            received_data = json.loads(fake.received[0].strip())
            assert received_data == {"cmd": "test"}
        finally:
            fake.stop()
            try:
                os.unlink(sock_path)
            except OSError:
                pass

    def test_returns_none_on_connection_refused(self, tmp_path):
        """If socket file exists but nobody is listening, returns None."""
        server = StreamRAGMCPServer(str(tmp_path))
        sock_path = server._get_socket_path()
        os.makedirs(os.path.dirname(sock_path), exist_ok=True)

        # Create socket file but don't bind/listen (stale socket file)
        # Just create an empty file — connect will fail
        with open(sock_path, "w") as f:
            f.write("")

        try:
            result = server._query_daemon({"cmd": "ping"})
            assert result is None
        finally:
            try:
                os.unlink(sock_path)
            except OSError:
                pass

    def test_returns_none_on_timeout(self, tmp_path):
        """If daemon is slow, query should timeout and return None."""
        server = StreamRAGMCPServer(str(tmp_path))
        sock_path = server._get_socket_path()
        os.makedirs(os.path.dirname(sock_path), exist_ok=True)

        # Create a socket that accepts but never responds
        srv_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv_sock.bind(sock_path)
        srv_sock.listen(1)

        def _accept_and_hang():
            try:
                conn, _ = srv_sock.accept()
                time.sleep(5)  # hang
                conn.close()
            except (socket.timeout, OSError):
                pass

        t = threading.Thread(target=_accept_and_hang, daemon=True)
        t.start()

        try:
            result = server._query_daemon({"cmd": "ping"}, timeout=0.2)
            assert result is None
        finally:
            srv_sock.close()
            t.join(timeout=1.0)
            try:
                os.unlink(sock_path)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Graph loading tests
# ---------------------------------------------------------------------------

class TestEnsureGraphLoaded:
    """Test graph loading from persisted state."""

    def test_returns_empty_bridge_when_no_state(self, tmp_path):
        server = StreamRAGMCPServer(str(tmp_path))
        bridge = server._ensure_graph_loaded()

        assert bridge is not None
        assert len(bridge.graph._nodes) == 0

    def test_loads_from_state_file(self, tmp_path):
        """If a state file exists, _ensure_graph_loaded populates the bridge."""
        from streamrag.graph import LiquidGraph
        from streamrag.models import GraphNode, GraphEdge
        from streamrag.bridge import DeltaGraphBridge
        from streamrag.storage.memory import save_project_state

        project = str(tmp_path / "myproject")
        os.makedirs(project, exist_ok=True)

        # Build a bridge with some data and save it
        graph = LiquidGraph()
        graph.add_node(GraphNode(
            id="n1", type="function", name="foo",
            file_path="main.py", line_start=1, line_end=5,
        ))
        graph.add_node(GraphNode(
            id="n2", type="function", name="bar",
            file_path="main.py", line_start=10, line_end=15,
        ))
        graph.add_edge(GraphEdge(
            source_id="n1", target_id="n2", edge_type="calls",
        ))
        original_bridge = DeltaGraphBridge(graph=graph)
        save_project_state(original_bridge, project)

        # Now create a server and load
        server = StreamRAGMCPServer(project)
        bridge = server._ensure_graph_loaded()

        assert len(bridge.graph._nodes) == 2
        assert "n1" in bridge.graph._nodes
        assert "n2" in bridge.graph._nodes

    def test_loaded_graph_is_cached(self, tmp_path):
        """After loading, subsequent calls return the same bridge."""
        from streamrag.graph import LiquidGraph
        from streamrag.models import GraphNode
        from streamrag.bridge import DeltaGraphBridge
        from streamrag.storage.memory import save_project_state

        project = str(tmp_path / "myproject")
        os.makedirs(project, exist_ok=True)

        graph = LiquidGraph()
        graph.add_node(GraphNode(
            id="n1", type="function", name="foo",
            file_path="main.py", line_start=1, line_end=5,
        ))
        bridge = DeltaGraphBridge(graph=graph)
        save_project_state(bridge, project)

        server = StreamRAGMCPServer(project)
        bridge1 = server._ensure_graph_loaded()
        bridge2 = server._ensure_graph_loaded()

        assert bridge1 is bridge2
        assert len(bridge1.graph._nodes) == 1

    def test_skips_loading_if_already_populated(self, tmp_path):
        """If bridge already has nodes, don't reload from disk."""
        from streamrag.graph import LiquidGraph
        from streamrag.models import GraphNode
        from streamrag.bridge import DeltaGraphBridge

        project = str(tmp_path / "myproject")
        os.makedirs(project, exist_ok=True)

        server = StreamRAGMCPServer(project)

        # Pre-populate the bridge
        graph = LiquidGraph()
        graph.add_node(GraphNode(
            id="existing", type="class", name="MyClass",
            file_path="lib.py", line_start=1, line_end=50,
        ))
        server._bridge = DeltaGraphBridge(graph=graph)

        bridge = server._ensure_graph_loaded()
        assert len(bridge.graph._nodes) == 1
        assert "existing" in bridge.graph._nodes

    def test_handles_corrupt_state_file(self, tmp_path):
        """If the state file is corrupt, returns empty bridge gracefully."""
        project = str(tmp_path / "myproject")
        os.makedirs(project, exist_ok=True)

        server = StreamRAGMCPServer(project)
        state_path = server._get_state_path()
        os.makedirs(os.path.dirname(state_path), exist_ok=True)

        # Write corrupt JSON
        with open(state_path, "w") as f:
            f.write("{corrupt json!!!")

        bridge = server._ensure_graph_loaded()
        # Should not crash — returns empty bridge
        assert bridge is not None


# ---------------------------------------------------------------------------
# register_all_tools stub
# ---------------------------------------------------------------------------

class TestRegisterAllTools:
    """Test that register_all_tools is importable and registers tools."""

    def test_import_and_call(self):
        from unittest.mock import MagicMock

        from streamrag.mcp_tools import register_all_tools

        fake_mcp = MagicMock()
        # mcp.tool() returns a decorator, which is called with the function
        fake_mcp.tool.return_value = lambda fn: fn
        fake_server = MagicMock()

        register_all_tools(fake_mcp, fake_server)
        # Should have called mcp.tool() at least once (navigation tools)
        assert fake_mcp.tool.call_count >= 5


# ---------------------------------------------------------------------------
# create_mcp_app tests (import-guarded)
# ---------------------------------------------------------------------------

class TestCreateMCPApp:
    """Test create_mcp_app behavior."""

    def test_raises_import_error_without_mcp_package(self, tmp_path, monkeypatch):
        """If the mcp package isn't installed, create_mcp_app raises ImportError."""
        import importlib
        import streamrag.mcp_server as mod

        # Block the mcp import
        original_import = __builtins__.__import__ if hasattr(__builtins__, '__import__') else __import__

        def fake_import(name, *args, **kwargs):
            if name == "mcp.server.fastmcp" or name == "mcp":
                raise ImportError("No module named 'mcp'")
            return original_import(name, *args, **kwargs)

        monkeypatch.setattr("builtins.__import__", fake_import)

        with pytest.raises(ImportError):
            mod.create_mcp_app(str(tmp_path))
