"""Tests for streamrag/storage/memory.py — graph serialization and persistence."""

import json
import os
import tempfile
import time
from collections import defaultdict
from unittest import mock

import pytest

from streamrag.graph import LiquidGraph
from streamrag.models import GraphEdge, GraphNode
from streamrag.storage.memory import (
    CURRENT_FORMAT_VERSION,
    _get_project_id,
    _get_project_state_path,
    deserialize_graph,
    is_state_stale,
    load_project_state,
    load_state,
    save_project_state,
    save_state,
    serialize_graph,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_bridge(nodes=None, edges=None, tracked_files=None,
                 dependency_index=None, module_file_index=None,
                 module_file_collisions=None, resolution_stats=None):
    """Build a DeltaGraphBridge with a pre-populated graph.

    Uses the real DeltaGraphBridge to ensure compatibility with
    serialization, but bypasses file processing.
    """
    from streamrag.bridge import DeltaGraphBridge

    graph = LiquidGraph()
    for n in (nodes or []):
        graph.add_node(n)
    for e in (edges or []):
        graph.add_edge(e)

    bridge = DeltaGraphBridge(graph=graph)
    # Override internals via the _original delegate
    bridge._file_contents = {}
    bridge._tracked_files = set(tracked_files or [])
    bridge._dependency_index = defaultdict(set)
    for k, v in (dependency_index or {}).items():
        bridge._dependency_index[k] = set(v)
    bridge._module_file_index = dict(module_file_index or {})
    bridge._module_file_collisions = set(module_file_collisions or [])
    if resolution_stats:
        bridge._resolution_stats = resolution_stats
    return bridge


def _sample_node(id="n1", name="foo", type="function",
                 file_path="src/main.py", line_start=1, line_end=10,
                 properties=None):
    return GraphNode(
        id=id, type=type, name=name, file_path=file_path,
        line_start=line_start, line_end=line_end,
        properties=properties or {},
    )


def _sample_edge(source_id="n1", target_id="n2", edge_type="calls",
                 properties=None):
    return GraphEdge(
        source_id=source_id, target_id=target_id,
        edge_type=edge_type, properties=properties or {},
    )


# ===================================================================
# serialize_graph
# ===================================================================

class TestSerializeGraph:
    """Tests for serialize_graph()."""

    def test_empty_graph(self):
        bridge = _make_bridge()
        data = serialize_graph(bridge)

        assert data["format_version"] == CURRENT_FORMAT_VERSION
        assert data["nodes"] == []
        assert data["edges"] == []
        assert data["file_contents_keys"] == []
        assert data["dependency_index"] == {}
        assert data["module_file_index"] == {}
        assert data["module_file_collisions"] == []

    def test_single_node(self):
        node = _sample_node(id="abc", name="hello", properties={"calls": ["x"]})
        bridge = _make_bridge(nodes=[node])
        data = serialize_graph(bridge)

        assert len(data["nodes"]) == 1
        n = data["nodes"][0]
        assert n["id"] == "abc"
        assert n["name"] == "hello"
        assert n["properties"] == {"calls": ["x"]}

    def test_nodes_and_edges(self):
        n1 = _sample_node(id="n1", name="alpha")
        n2 = _sample_node(id="n2", name="beta")
        e = _sample_edge(source_id="n1", target_id="n2", edge_type="imports")
        bridge = _make_bridge(nodes=[n1, n2], edges=[e])
        data = serialize_graph(bridge)

        assert len(data["nodes"]) == 2
        assert len(data["edges"]) == 1
        assert data["edges"][0]["edge_type"] == "imports"

    def test_tracked_files_serialized(self):
        bridge = _make_bridge(tracked_files=["a.py", "b.py"])
        data = serialize_graph(bridge)
        assert set(data["file_contents_keys"]) == {"a.py", "b.py"}

    def test_dependency_index_sets_to_lists(self):
        bridge = _make_bridge(dependency_index={"a.py": {"b.py", "c.py"}})
        data = serialize_graph(bridge)
        assert set(data["dependency_index"]["a.py"]) == {"b.py", "c.py"}

    def test_module_file_collisions_set_to_list(self):
        bridge = _make_bridge(module_file_collisions={"utils", "helpers"})
        data = serialize_graph(bridge)
        assert set(data["module_file_collisions"]) == {"utils", "helpers"}

    def test_resolution_stats_included(self):
        stats = {
            "total_attempted": 50,
            "resolved": 40,
            "ambiguous": 3,
            "to_test_file": 2,
            "external_skipped": 5,
        }
        bridge = _make_bridge(resolution_stats=stats)
        data = serialize_graph(bridge)
        assert data["resolution_stats"] == stats

    def test_versioned_graph_metadata(self):
        """When bridge._versioned is set, version info should be in output."""
        bridge = _make_bridge()
        # Simulate a versioned bridge
        versioned_mock = mock.MagicMock()
        versioned_mock.version = 42
        versioned_mock._version_vector = {"a.py": 3, "b.py": 7}
        bridge._original._versioned = versioned_mock

        data = serialize_graph(bridge)
        assert data["graph_version"] == 42
        assert data["version_vector"] == {"a.py": 3, "b.py": 7}

    def test_no_versioned_graph_metadata(self):
        """When bridge._versioned is None/falsy, no version keys."""
        bridge = _make_bridge()
        data = serialize_graph(bridge)
        assert "graph_version" not in data
        assert "version_vector" not in data

    def test_output_is_json_safe(self):
        node = _sample_node(properties={"nested": {"key": [1, 2, 3]}})
        bridge = _make_bridge(nodes=[node])
        data = serialize_graph(bridge)
        # Should round-trip through JSON without error
        text = json.dumps(data)
        assert json.loads(text) == data


# ===================================================================
# deserialize_graph
# ===================================================================

class TestDeserializeGraph:
    """Tests for deserialize_graph()."""

    def test_empty_data(self):
        data = {"format_version": CURRENT_FORMAT_VERSION, "nodes": [], "edges": []}
        bridge = deserialize_graph(data)
        assert len(bridge.graph._nodes) == 0

    def test_newer_format_raises(self):
        data = {"format_version": CURRENT_FORMAT_VERSION + 1}
        with pytest.raises(ValueError, match="newer than supported"):
            deserialize_graph(data)

    def test_old_format_version_accepted(self):
        """Older format versions (1, 2) should still be loadable."""
        data = {"format_version": 1, "nodes": [], "edges": []}
        bridge = deserialize_graph(data)
        assert len(bridge.graph._nodes) == 0

    def test_nodes_restored(self):
        data = {
            "format_version": CURRENT_FORMAT_VERSION,
            "nodes": [
                {"id": "n1", "type": "function", "name": "foo",
                 "file_path": "x.py", "line_start": 1, "line_end": 5,
                 "properties": {"calls": ["bar"]}},
            ],
            "edges": [],
        }
        bridge = deserialize_graph(data)
        assert "n1" in bridge.graph._nodes
        n = bridge.graph._nodes["n1"]
        assert n.name == "foo"
        assert n.properties["calls"] == ["bar"]

    def test_edges_restored(self):
        data = {
            "format_version": CURRENT_FORMAT_VERSION,
            "nodes": [
                {"id": "n1", "type": "function", "name": "a",
                 "file_path": "x.py", "line_start": 1, "line_end": 5},
                {"id": "n2", "type": "function", "name": "b",
                 "file_path": "x.py", "line_start": 6, "line_end": 10},
            ],
            "edges": [
                {"source_id": "n1", "target_id": "n2",
                 "edge_type": "calls", "properties": {}},
            ],
        }
        bridge = deserialize_graph(data)
        assert len(bridge.graph._outgoing_edges["n1"]) == 1
        assert bridge.graph._outgoing_edges["n1"][0].target_id == "n2"

    def test_file_contents_keys_backward_compat(self):
        """New format has file_contents_keys; old format has file_contents."""
        data = {
            "format_version": CURRENT_FORMAT_VERSION,
            "nodes": [], "edges": [],
            "file_contents_keys": ["a.py", "b.py"],
        }
        bridge = deserialize_graph(data)
        assert bridge._file_contents == {}
        assert bridge._tracked_files == {"a.py", "b.py"}

    def test_file_contents_backward_compat(self):
        """Old format stores full file_contents dict."""
        data = {
            "format_version": 1,
            "nodes": [], "edges": [],
            "file_contents": {"a.py": "print('hello')"},
        }
        bridge = deserialize_graph(data)
        assert bridge._file_contents == {"a.py": "print('hello')"}
        assert bridge._tracked_files == {"a.py"}

    def test_no_file_keys_at_all(self):
        """When neither key is present, both default to empty."""
        data = {"format_version": 1, "nodes": [], "edges": []}
        bridge = deserialize_graph(data)
        assert bridge._file_contents == {}
        assert bridge._tracked_files == set()

    def test_dependency_index_restored_as_sets(self):
        data = {
            "format_version": CURRENT_FORMAT_VERSION,
            "nodes": [], "edges": [],
            "dependency_index": {"x.py": ["y.py", "z.py"]},
        }
        bridge = deserialize_graph(data)
        assert bridge._dependency_index["x.py"] == {"y.py", "z.py"}

    def test_module_file_collisions_restored_as_set(self):
        data = {
            "format_version": CURRENT_FORMAT_VERSION,
            "nodes": [], "edges": [],
            "module_file_collisions": ["utils", "helpers"],
        }
        bridge = deserialize_graph(data)
        assert bridge._module_file_collisions == {"utils", "helpers"}

    def test_resolution_stats_defaults(self):
        """Missing stats keys should default to 0."""
        data = {
            "format_version": CURRENT_FORMAT_VERSION,
            "nodes": [], "edges": [],
            "resolution_stats": {"total_attempted": 10},
        }
        bridge = deserialize_graph(data)
        assert bridge._resolution_stats["total_attempted"] == 10
        assert bridge._resolution_stats["resolved"] == 0
        assert bridge._resolution_stats["external_skipped"] == 0

    def test_resolution_stats_missing(self):
        """No resolution_stats key at all — all zeros."""
        data = {
            "format_version": CURRENT_FORMAT_VERSION,
            "nodes": [], "edges": [],
        }
        bridge = deserialize_graph(data)
        assert bridge._resolution_stats["total_attempted"] == 0

    def test_missing_node_properties(self):
        """Node without 'properties' key should default to {}."""
        data = {
            "format_version": CURRENT_FORMAT_VERSION,
            "nodes": [
                {"id": "n1", "type": "function", "name": "f",
                 "file_path": "a.py", "line_start": 1, "line_end": 2},
            ],
            "edges": [],
        }
        bridge = deserialize_graph(data)
        assert bridge.graph._nodes["n1"].properties == {}

    def test_versioned_graph_restored(self):
        """Versioned graph state in data should be restored."""
        data = {
            "format_version": CURRENT_FORMAT_VERSION,
            "nodes": [], "edges": [],
            "graph_version": 99,
            "version_vector": {"a.py": 5},
        }
        bridge = deserialize_graph(data)
        assert bridge._versioned is not None
        assert bridge._versioned._version == 99
        assert bridge._versioned._version_vector == {"a.py": 5}

    def test_no_versioned_graph(self):
        data = {
            "format_version": CURRENT_FORMAT_VERSION,
            "nodes": [], "edges": [],
        }
        bridge = deserialize_graph(data)
        # _versioned should remain as-is from the constructor (None or falsy)
        # The original bridge constructor sets _versioned = None when versioned=False
        assert not bridge._versioned


# ===================================================================
# Round-trip: serialize -> deserialize
# ===================================================================

class TestRoundTrip:
    """Verify that serialize then deserialize is lossless."""

    def test_empty_graph_round_trip(self):
        original = _make_bridge()
        data = serialize_graph(original)
        restored = deserialize_graph(data)
        assert len(restored.graph._nodes) == 0
        assert sum(len(e) for e in restored.graph._outgoing_edges.values()) == 0

    def test_round_trip_with_content(self):
        n1 = _sample_node(id="n1", name="alpha", type="function",
                          file_path="a.py", line_start=1, line_end=10,
                          properties={"calls": ["beta"], "params": ["x"]})
        n2 = _sample_node(id="n2", name="beta", type="class",
                          file_path="b.py", line_start=5, line_end=20)
        e = _sample_edge(source_id="n1", target_id="n2", edge_type="calls",
                         properties={"confidence": "high"})
        bridge = _make_bridge(
            nodes=[n1, n2],
            edges=[e],
            tracked_files=["a.py", "b.py"],
            dependency_index={"a.py": {"b.py"}},
            module_file_index={"alpha": "a.py"},
            module_file_collisions={"utils"},
            resolution_stats={
                "total_attempted": 10, "resolved": 8,
                "ambiguous": 1, "to_test_file": 0, "external_skipped": 1,
            },
        )

        data = serialize_graph(bridge)
        restored = deserialize_graph(data)

        # Nodes
        assert set(restored.graph._nodes.keys()) == {"n1", "n2"}
        assert restored.graph._nodes["n1"].name == "alpha"
        assert restored.graph._nodes["n2"].type == "class"

        # Edges
        assert len(restored.graph._outgoing_edges["n1"]) == 1
        assert restored.graph._outgoing_edges["n1"][0].edge_type == "calls"

        # Metadata
        assert restored._dependency_index["a.py"] == {"b.py"}
        assert restored._module_file_index == {"alpha": "a.py"}
        assert restored._module_file_collisions == {"utils"}
        assert restored._resolution_stats["resolved"] == 8

    def test_round_trip_through_json(self):
        """Ensure serialized data survives JSON encode/decode."""
        n = _sample_node(id="x", properties={"nested": {"a": [1, 2]}})
        bridge = _make_bridge(nodes=[n])

        data = serialize_graph(bridge)
        json_text = json.dumps(data)
        reloaded = json.loads(json_text)
        restored = deserialize_graph(reloaded)

        assert restored.graph._nodes["x"].properties == {"nested": {"a": [1, 2]}}


# ===================================================================
# save_state / load_state
# ===================================================================

class TestSaveLoadState:
    """Tests for save_state() and load_state() with session IDs."""

    def test_save_creates_file(self, tmp_path):
        bridge = _make_bridge()
        with mock.patch("streamrag.storage.memory.os.path.expanduser",
                        return_value=str(tmp_path)):
            with mock.patch("streamrag.storage.memory.os.makedirs"):
                # We need to properly redirect tempfile and file paths
                path = save_state(bridge, "sess1")
        assert os.path.exists(path)

    def test_save_and_load_round_trip(self, tmp_path):
        """Full save -> load cycle using temp directory."""
        n = _sample_node(id="nn", name="test_fn")
        bridge = _make_bridge(nodes=[n])

        state_dir = str(tmp_path)

        with mock.patch("streamrag.storage.memory.os.path.expanduser",
                        return_value=state_dir):
            path = save_state(bridge, "rt1")
            assert os.path.isfile(path)

        # load_state constructs its own path via expanduser
        state_file = os.path.join(state_dir, "streamrag_graph_rt1.json")
        # Copy the saved file to where load_state expects it
        expected_file = os.path.expanduser("~/.claude/streamrag_graph_rt1.json")

        with mock.patch("streamrag.storage.memory.os.path.expanduser",
                        return_value=state_file):
            with mock.patch("streamrag.storage.memory.os.path.exists",
                            return_value=True):
                with mock.patch("builtins.open",
                                mock.mock_open(read_data=open(path).read())):
                    restored = load_state("rt1")

        assert restored is not None
        assert "nn" in restored.graph._nodes

    def test_load_missing_file_returns_none(self):
        with mock.patch("streamrag.storage.memory.os.path.expanduser",
                        return_value="/nonexistent/path.json"):
            result = load_state("nosession")
        assert result is None

    def test_load_corrupt_json_returns_none(self, tmp_path):
        """Corrupt JSON should be handled gracefully: return None and remove file."""
        bad_file = tmp_path / "streamrag_graph_bad.json"
        bad_file.write_text("{invalid json!!")

        with mock.patch("streamrag.storage.memory.os.path.expanduser",
                        return_value=str(bad_file)):
            result = load_state("bad")

        assert result is None
        # File should be removed on corruption
        assert not bad_file.exists()

    def test_load_version_mismatch_returns_none(self, tmp_path):
        """State with a future format_version triggers ValueError -> None."""
        future_data = {"format_version": CURRENT_FORMAT_VERSION + 99}
        bad_file = tmp_path / "streamrag_graph_vmm.json"
        bad_file.write_text(json.dumps(future_data))

        with mock.patch("streamrag.storage.memory.os.path.expanduser",
                        return_value=str(bad_file)):
            result = load_state("vmm")

        assert result is None
        assert not bad_file.exists()

    def test_save_atomic_write_on_failure(self, tmp_path):
        """If json.dump fails, the temp file should be cleaned up."""
        bridge = _make_bridge()
        state_dir = str(tmp_path)

        with mock.patch("streamrag.storage.memory.os.path.expanduser",
                        return_value=state_dir):
            with mock.patch("json.dump", side_effect=RuntimeError("boom")):
                with pytest.raises(RuntimeError, match="boom"):
                    save_state(bridge, "fail")

        # No leftover .tmp files
        tmp_files = [f for f in os.listdir(tmp_path) if f.endswith(".tmp")]
        assert tmp_files == []


# ===================================================================
# save_project_state / load_project_state
# ===================================================================

class TestProjectState:
    """Tests for project-level (cross-session) persistence."""

    def test_project_id_is_stable(self):
        """Same path always produces the same project ID."""
        id1 = _get_project_id("/some/path")
        id2 = _get_project_id("/some/path")
        assert id1 == id2
        assert len(id1) == 12

    def test_project_id_differs_for_different_paths(self):
        id1 = _get_project_id("/path/a")
        id2 = _get_project_id("/path/b")
        assert id1 != id2

    def test_project_state_path_format(self):
        path = _get_project_state_path("/my/project")
        assert "streamrag" in path
        assert path.endswith(".json")

    def test_save_and_load_project_state(self, tmp_path):
        n = _sample_node(id="pn1", name="project_fn")
        bridge = _make_bridge(nodes=[n])

        state_dir = str(tmp_path / "streamrag")
        state_file = os.path.join(state_dir, "graph_test123.json")

        with mock.patch("streamrag.storage.memory._get_project_state_path",
                        return_value=state_file):
            path = save_project_state(bridge, "/fake/project")
            assert os.path.isfile(path)

            # Verify project_path and saved_at are stored
            with open(path) as f:
                data = json.load(f)
            assert "project_path" in data
            assert "saved_at" in data

            restored = load_project_state("/fake/project")

        assert restored is not None
        assert "pn1" in restored.graph._nodes

    def test_load_project_state_missing_returns_none(self):
        with mock.patch("streamrag.storage.memory._get_project_state_path",
                        return_value="/does/not/exist.json"):
            result = load_project_state("/fake")
        assert result is None

    def test_load_project_state_corrupt_returns_none(self, tmp_path):
        bad_file = tmp_path / "graph_corrupt.json"
        bad_file.write_text("not json at all!!!")

        with mock.patch("streamrag.storage.memory._get_project_state_path",
                        return_value=str(bad_file)):
            result = load_project_state("/fake")

        assert result is None
        assert not bad_file.exists()

    def test_load_project_state_future_version_returns_none(self, tmp_path):
        bad_file = tmp_path / "graph_future.json"
        bad_file.write_text(json.dumps({"format_version": 9999}))

        with mock.patch("streamrag.storage.memory._get_project_state_path",
                        return_value=str(bad_file)):
            result = load_project_state("/fake")

        assert result is None
        assert not bad_file.exists()

    def test_save_project_state_atomic_cleanup(self, tmp_path):
        bridge = _make_bridge()
        state_dir = str(tmp_path / "streamrag")
        state_file = os.path.join(state_dir, "graph_fail.json")

        with mock.patch("streamrag.storage.memory._get_project_state_path",
                        return_value=state_file):
            with mock.patch("json.dump", side_effect=RuntimeError("disk full")):
                with pytest.raises(RuntimeError, match="disk full"):
                    save_project_state(bridge, "/fake")

        # No leftover .tmp files
        if os.path.isdir(state_dir):
            tmp_files = [f for f in os.listdir(state_dir) if f.endswith(".tmp")]
            assert tmp_files == []


# ===================================================================
# is_state_stale
# ===================================================================

class TestIsStateStale:

    def test_missing_file_is_stale(self):
        with mock.patch("streamrag.storage.memory._get_project_state_path",
                        return_value="/nonexistent/path.json"):
            assert is_state_stale("/fake") is True

    def test_recent_file_is_not_stale(self, tmp_path):
        f = tmp_path / "graph.json"
        f.write_text("{}")

        with mock.patch("streamrag.storage.memory._get_project_state_path",
                        return_value=str(f)):
            assert is_state_stale("/fake", max_age_hours=1.0) is False

    def test_old_file_is_stale(self, tmp_path):
        f = tmp_path / "graph.json"
        f.write_text("{}")
        # Set mtime to 48 hours ago
        old_time = time.time() - 48 * 3600
        os.utime(str(f), (old_time, old_time))

        with mock.patch("streamrag.storage.memory._get_project_state_path",
                        return_value=str(f)):
            assert is_state_stale("/fake", max_age_hours=24.0) is True

    def test_os_error_is_stale(self):
        with mock.patch("streamrag.storage.memory._get_project_state_path",
                        return_value="/some/path.json"):
            with mock.patch("streamrag.storage.memory.os.path.exists",
                            return_value=True):
                with mock.patch("streamrag.storage.memory.os.path.getmtime",
                                side_effect=OSError("permission denied")):
                    assert is_state_stale("/fake") is True
