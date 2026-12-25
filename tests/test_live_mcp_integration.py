"""Regression coverage for live MCP graph snapshots and daemon restarts."""

from unittest.mock import patch

from streamrag.bridge import DeltaGraphBridge
from streamrag.daemon import StreamRAGDaemon
from streamrag.mcp_server import StreamRAGMCPServer
from streamrag.models import CodeChange
from streamrag.storage.memory import serialize_graph, deserialize_graph


def _snapshot(source: str) -> dict:
    bridge = DeltaGraphBridge()
    bridge.process_change(CodeChange(
        file_path="example.py",
        old_content="",
        new_content=source,
    ))
    return serialize_graph(bridge)


def test_mcp_reads_live_graph_without_waiting_for_disk(tmp_path):
    server = StreamRAGMCPServer(str(tmp_path))
    data = _snapshot("def first():\n    return 1\n")
    with patch("streamrag.daemon_client.ensure_daemon", return_value=True), patch.object(
        server, "_query_daemon",
        side_effect=[
            {"alive": True, "revision": 1, "instance": 10},
            {"revision": 1, "graph": data},
            {"alive": True, "revision": 1, "instance": 10},
        ],
    ) as query:
        initial = server._ensure_graph_loaded()
        assert initial.graph.node_count > 0
        assert server._ensure_graph_loaded() is initial
        assert query.call_count == 3  # snapshot requested once


def test_mcp_refreshes_after_edit_and_daemon_restart(tmp_path):
    server = StreamRAGMCPServer(str(tmp_path))
    first = _snapshot("def first():\n    return 1\n")
    second = _snapshot("def second():\n    return 2\n")
    with patch("streamrag.daemon_client.ensure_daemon", return_value=True), patch.object(
        server, "_query_daemon",
        side_effect=[
            {"alive": True, "revision": 1, "instance": 10},
            {"revision": 1, "graph": first},
            {"alive": True, "revision": 2, "instance": 10},
            {"revision": 2, "graph": second},
            {"alive": True, "revision": 2, "instance": 11},
            {"revision": 2, "graph": first},
        ],
    ):
        bridge = server._ensure_graph_loaded()
        assert bridge.graph.get_nodes_by_name("first")
        bridge = server._ensure_graph_loaded()
        assert bridge.graph.get_nodes_by_name("second")
        assert not bridge.graph.get_nodes_by_name("first")
        bridge = server._ensure_graph_loaded()
        assert bridge.graph.get_nodes_by_name("first")


def test_daemon_snapshot_is_serializable_and_revision_advances(tmp_path):
    daemon = StreamRAGDaemon(str(tmp_path))
    daemon._initialized = True
    source = tmp_path / "example.py"
    source.write_text("def example():\n    return 1\n", encoding="utf-8")
    before = daemon.handle_ping({})
    response = daemon.handle_process_change({
        "file_path": "example.py",
        "abs_file_path": str(source),
        "project_path": str(tmp_path),
    })
    assert "error" not in response
    after = daemon.handle_ping({})
    assert after["revision"] > before["revision"]
    snapshot = daemon.dispatch({"cmd": "get_graph_snapshot"})
    assert snapshot["graph"]["nodes"]
    assert snapshot["revision"] == after["revision"]


def test_watcher_reconciles_existing_sources_on_first_scan(tmp_path):
    (tmp_path / "example.py").write_text("def original():\n    return 1\n", encoding="utf-8")
    daemon = StreamRAGDaemon(str(tmp_path))
    daemon._initialized = True
    count = daemon._scan_for_file_changes()
    assert count >= 1
    assert daemon._ensure_bridge().graph.node_count > 0


def test_persisted_source_cache_supports_incremental_rename():
    before = "def old_name():\\n    return 1\\n".replace("\\n", "\n")
    after = "def new_name():\\n    return 1\\n".replace("\\n", "\n")
    bridge = DeltaGraphBridge()
    bridge.process_change(CodeChange(
        file_path="example.py", old_content="", new_content=before,
    ))
    restored = deserialize_graph(serialize_graph(bridge))
    assert restored._file_contents["example.py"] == before
    restored.process_change(CodeChange(
        file_path="example.py",
        old_content=restored._file_contents["example.py"],
        new_content=after,
    ))
    assert restored.graph.get_nodes_by_name("new_name")
    assert not restored.graph.get_nodes_by_name("old_name")
