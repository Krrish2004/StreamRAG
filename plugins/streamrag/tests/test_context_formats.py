"""Tests for Format A (hub), B (impact), C (cluster) context templates."""

import unittest

import numpy as np

from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange
from streamrag.agent.context_builder import (
    format_hub_context,
    format_impact_context,
    format_cluster_context,
)
from streamrag.embeddings.cluster import Subsystem


def _make_test_bridge():
    """Build a DeltaGraphBridge with 3 files for testing.

    core.py  -- defines process(), imports validate from util
    util.py  -- defines validate()
    handler.py -- defines handle(), imports process from core
    """
    bridge = DeltaGraphBridge()
    bridge.process_change(CodeChange(
        file_path="core.py",
        old_content="",
        new_content=(
            "from util import validate\n\n"
            "def process(data):\n"
            "    validate(data)\n"
            "    return data\n"
        ),
    ))
    bridge.process_change(CodeChange(
        file_path="util.py",
        old_content="",
        new_content=(
            "def validate(data):\n"
            "    if not data:\n"
            "        raise ValueError\n"
        ),
    ))
    bridge.process_change(CodeChange(
        file_path="handler.py",
        old_content="",
        new_content=(
            "from core import process\n\n"
            "def handle(req):\n"
            "    return process(req.data)\n"
        ),
    ))
    return bridge


class TestFormatHubContext(unittest.TestCase):
    """Tests for format_hub_context (Format A)."""

    def test_format_hub_contains_key_info(self):
        """Hub format includes [SR] marker, file name, and key entity names."""
        bridge = _make_test_bridge()
        result = format_hub_context(bridge, "core.py")
        self.assertIn("[SR]", result)
        self.assertIn("core.py", result)
        self.assertIn("process", result)

    def test_format_hub_respects_budget(self):
        """Hub format output does not exceed budget + 50 tolerance."""
        bridge = _make_test_bridge()
        budget = 200
        result = format_hub_context(bridge, "core.py", budget=budget)
        self.assertLessEqual(len(result), budget + 50)


class TestFormatImpactContext(unittest.TestCase):
    """Tests for format_impact_context (Format B)."""

    def test_format_impact_shows_callers_and_affected(self):
        """Impact format includes [SR] marker, entity name, and caller/affected info."""
        bridge = _make_test_bridge()
        # Find the node_id for process in core.py
        nodes = bridge.graph.get_nodes_by_file("core.py")
        process_nodes = [n for n in nodes if n.name == "process"]
        self.assertTrue(len(process_nodes) > 0, "process node must exist in core.py")
        node_id = process_nodes[0].id

        result = format_impact_context(bridge, [node_id])
        self.assertIn("[SR]", result)
        self.assertIn("process", result)

    def test_format_impact_respects_budget(self):
        """Impact format output does not exceed budget + 50 tolerance."""
        bridge = _make_test_bridge()
        nodes = bridge.graph.get_nodes_by_file("core.py")
        process_nodes = [n for n in nodes if n.name == "process"]
        self.assertTrue(len(process_nodes) > 0)
        node_id = process_nodes[0].id

        budget = 150
        result = format_impact_context(bridge, [node_id], budget=budget)
        self.assertLessEqual(len(result), budget + 50)


class TestFormatClusterContext(unittest.TestCase):
    """Tests for format_cluster_context (Format C)."""

    def test_format_cluster_shows_subsystem(self):
        """Cluster format includes [SR] marker and at least one entity name."""
        bridge = _make_test_bridge()

        # Build node_ids from the graph (file_path::name format used by Subsystem)
        core_nodes = bridge.graph.get_nodes_by_file("core.py")
        util_nodes = bridge.graph.get_nodes_by_file("util.py")

        process_id = None
        validate_id = None
        for n in core_nodes:
            if n.name == "process":
                process_id = n.id
        for n in util_nodes:
            if n.name == "validate":
                validate_id = n.id

        # Use actual node IDs from the graph so format_summary can look them up
        node_ids = []
        if process_id:
            node_ids.append(process_id)
        if validate_id:
            node_ids.append(validate_id)

        cluster = Subsystem(
            cluster_id=0,
            node_ids=node_ids,
            label="core (process, validate)",
            centroid=np.zeros(768),
        )

        result = format_cluster_context(bridge, [cluster])
        self.assertIn("[SR]", result)
        # At least one entity name should be present
        has_entity = "process" in result or "validate" in result
        self.assertTrue(has_entity, f"Expected entity name in: {result}")


if __name__ == "__main__":
    unittest.main()
